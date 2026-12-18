import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

builtins.__dev__ = False

from pirates.makeapirate import ClothingGlobals
from pirates.quest import QuestDB
from pirates.quest.QuestReward import ClothingQuestReward
from tests.pirates.quest.test_quest_manager_ai_progression import load_manager

QuestManagerAI = load_manager().QuestManagerAI


class FakeAccessoriesManager:

    def __init__(self):
        self.calls = []

    def addClothing(self, avatarId, items, cost=0, location=0, callback=None):
        self.calls.append((avatarId, list(items), cost, location, callback))


class ClothingQuestRewardAITests(unittest.TestCase):

    def setUp(self):
        messenger = Mock()
        patcher = patch.object(builtins, 'messenger', messenger, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.messenger = messenger

    def _make_harness(self, questId, gender='m', questDoId=900):
        accessoriesManager = FakeAccessoriesManager()
        avatar = SimpleNamespace(
            doId=42,
            getDoId=lambda: 42,
            # the AI avatar is its own DNA (HumanDNAAI.getGender), it has
            # no separate dna object like the client-side avatar...
            getGender=lambda: gender,
            questHistory=[],
            getQuestHistory=lambda: list(avatar.questHistory),
            b_setQuestHistory=lambda history: setattr(avatar, 'questHistory', list(history)),
            getTutorial=lambda: 0,
            b_setTutorial=Mock(),
            giveClothingMessage=Mock(),
            getInventory=lambda: SimpleNamespace(),
            questStatus=SimpleNamespace(
                getQuestStub=lambda qid: stub,
                getNPCInteractMode=lambda: False,
            ),
        )
        air = SimpleNamespace(
            doId2do={42: avatar},
            accessoriesManager=accessoriesManager,
            writeServerEvent=Mock(),
            tradeMgr=SimpleNamespace(createTrade=Mock(return_value=Mock())),
        )
        avatar.air = air

        questDNA = QuestDB.QuestDict[questId]
        quest = SimpleNamespace(
            doId=questDoId,
            getQuestId=lambda: questId,
            getQuestDNA=lambda: questDNA,
            getRewards=lambda: questDNA.getRewards(),
            isComplete=lambda: True,
            getCompleteEventString=lambda: 'quest-complete-%d' % questDoId,
        )
        stub = SimpleNamespace(
            complete=False,
            handleQuestComplete=Mock(),
        )

        manager = QuestManagerAI.__new__(QuestManagerAI)
        manager.air = air
        manager.avatar2fsm = {}
        manager.deferredQuestCompletions = {}
        manager.finalizingQuests = set()
        manager.completingQuests = set()
        manager.sharedQuestInts = set()
        manager.quests = {42: {questDoId: quest}}
        manager.handleChoiceQuestComplete = Mock()
        manager.handleLaddersComplete = Mock()
        manager.dropQuest = Mock()
        return manager, avatar, quest, stub, accessoriesManager, air

    def test_lucky_deck_hat_persists_before_notifying_and_completing(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness(
            'OQB.deliverLuckyDeckToNathaniel')
        expected = ClothingGlobals.questDrops[ClothingGlobals.BASIC_OUTFIT_PART_A]['m']

        manager.completeQuest(avatar, quest)
        # Re-entering while persistence is pending must not double-award.
        manager.completeQuest(avatar, quest)

        self.assertEqual(len(accessoriesManager.calls), 1)
        avId, items, _, _, callback = accessoriesManager.calls[0]
        self.assertEqual(avId, 42)
        self.assertEqual(items, [(expected[0], expected[1])])
        avatar.giveClothingMessage.assert_not_called()
        self.assertEqual(avatar.questHistory, [])
        stub.handleQuestComplete.assert_not_called()

        callback(True)

        avatar.giveClothingMessage.assert_called_once_with(expected[0], expected[1])
        air.writeServerEvent.assert_called_once_with(
            'QUEST_CLOTHING_ADDED', 42, 'UID=%s|' % expected[0])
        self.assertEqual(avatar.questHistory, [30324])
        stub.handleQuestComplete.assert_called_once()
        self.assertNotIn(quest.doId, manager.completingQuests)

    def test_lucky_deck_hat_uses_the_female_drop_for_a_female_avatar(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness(
            'OQB.deliverLuckyDeckToNathaniel', gender='f')
        expected = ClothingGlobals.questDrops[ClothingGlobals.BASIC_OUTFIT_PART_A]['f']

        manager.completeQuest(avatar, quest)

        self.assertEqual(len(accessoriesManager.calls), 1)
        self.assertEqual(accessoriesManager.calls[0][1], [(expected[0], expected[1])])

        accessoriesManager.calls[0][4](True)
        avatar.giveClothingMessage.assert_called_once_with(expected[0], expected[1])
        self.assertEqual(avatar.questHistory, [30324])

    def test_failed_clothing_write_does_not_complete_and_can_be_retried(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness(
            'OQB.deliverLuckyDeckToNathaniel')

        manager.completeQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 1)
        accessoriesManager.calls[0][4](False)

        avatar.giveClothingMessage.assert_not_called()
        air.writeServerEvent.assert_not_called()
        self.assertEqual(avatar.questHistory, [])
        stub.handleQuestComplete.assert_not_called()
        manager.dropQuest.assert_not_called()
        self.assertNotIn(quest.doId, manager.completingQuests)

        # the turn-in can be retried after a failed write...
        manager.completeQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 2)

        accessoriesManager.calls[1][4](True)
        self.assertEqual(avatar.questHistory, [30324])
        stub.handleQuestComplete.assert_called_once()

    def test_multiple_clothing_rewards_are_awarded_in_turn(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness(
            'OQB.rewardOutfit')
        expected = [ClothingGlobals.questDrops[part]['m']
            for part in (ClothingGlobals.BASIC_OUTFIT_PART_A,
                         ClothingGlobals.BASIC_OUTFIT_PART_B,
                         ClothingGlobals.BASIC_OUTFIT_PART_C,
                         ClothingGlobals.BASIC_OUTFIT_PART_D,
                         ClothingGlobals.BASIC_OUTFIT_PART_E)]

        manager.completeQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 1)
        self.assertEqual(accessoriesManager.calls[0][1], [tuple(expected[0])])

        for index, want in enumerate(expected):
            accessoriesManager.calls[index][4](True)
            avatar.giveClothingMessage.assert_called_with(want[0], want[1])
            if index < len(expected) - 1:
                self.assertEqual(avatar.questHistory, [])

        self.assertEqual(
            [call[1] for call in accessoriesManager.calls],
            [[tuple(item)] for item in expected])
        self.assertEqual(avatar.questHistory, [30399])
        stub.handleQuestComplete.assert_called_once()

    def test_single_quest_waits_for_the_clothing_write(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness(
            'OQB.deliverLuckyDeckToNathaniel')

        manager.completeSingleQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 1)
        self.assertEqual(avatar.questHistory, [])
        manager.dropQuest.assert_not_called()

        accessoriesManager.calls[0][4](False)
        self.assertEqual(avatar.questHistory, [])
        manager.dropQuest.assert_not_called()
        self.assertNotIn(quest.doId, manager.completingQuests)

        manager.completeSingleQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 2)
        accessoriesManager.calls[1][4](True)
        self.assertEqual(avatar.questHistory, [30324])
        manager.dropQuest.assert_called_once_with(avatar, quest, completed=True)

    def test_avatar_without_a_gender_fails_without_raising(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness(
            'OQB.deliverLuckyDeckToNathaniel')
        del avatar.getGender

        manager.completeQuest(avatar, quest)

        self.assertEqual(accessoriesManager.calls, [])
        avatar.giveClothingMessage.assert_not_called()
        self.assertEqual(avatar.questHistory, [])
        stub.handleQuestComplete.assert_not_called()
        self.assertNotIn(quest.doId, manager.completingQuests)

    def test_legacy_dna_gender_is_still_accepted(self):
        accessoriesManager = FakeAccessoriesManager()
        avatar = SimpleNamespace(
            doId=42,
            getDoId=lambda: 42,
            dna=SimpleNamespace(getGender=lambda: 'f'),
            giveClothingMessage=Mock(),
        )
        avatar.air = SimpleNamespace(
            doId2do={42: avatar}, accessoriesManager=accessoriesManager,
            writeServerEvent=Mock())
        results = []

        reward = ClothingQuestReward(ClothingGlobals.BASIC_OUTFIT_PART_A)
        reward.applyTo(None, avatar, results.append)

        expected = ClothingGlobals.questDrops[ClothingGlobals.BASIC_OUTFIT_PART_A]['f']
        self.assertEqual(accessoriesManager.calls[0][1], [(expected[0], expected[1])])
        accessoriesManager.calls[0][4](True)
        self.assertEqual(results, [True])


if __name__ == '__main__':
    unittest.main()
