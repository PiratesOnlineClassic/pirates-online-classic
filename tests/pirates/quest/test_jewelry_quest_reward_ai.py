import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

builtins.__dev__ = False

from pirates.makeapirate import JewelryGlobals
from pirates.quest import QuestDB
from pirates.quest.QuestReward import JewelryQuestReward
from tests.pirates.quest.test_quest_manager_ai_progression import load_manager

QuestManagerAI = load_manager().QuestManagerAI


class FakeAccessoriesManager:

    def __init__(self, owned=None):
        self.calls = []
        self.owned = set(owned or ())

    def addJewelry(self, avatarId, jewelryId, cost=0, location=0, callback=None):
        def wrappedCallback(success):
            if success:
                self.owned.add(jewelryId)
            if callback:
                callback(success)

        self.calls.append((avatarId, jewelryId, cost, location, wrappedCallback))


class JewelryQuestRewardAITests(unittest.TestCase):

    def setUp(self):
        self.messengerPatcher = patch.object(builtins, 'messenger', Mock(), create=True)
        self.messengerPatcher.start()
        self.addCleanup(self.messengerPatcher.stop)

    def _make_harness(self, gender='m'):
        accessoriesManager = FakeAccessoriesManager()
        avatar = SimpleNamespace(
            doId=42,
            getDoId=lambda: 42,
            getGender=lambda: gender,
            questHistory=[],
            getQuestHistory=lambda: list(avatar.questHistory),
            b_setQuestHistory=lambda history: setattr(avatar, 'questHistory', list(history)),
            getTutorial=lambda: 0,
            b_setTutorial=Mock(),
            giveJewelryMessage=Mock(),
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

        questId = 'pa1.defeatPerlasEnemy'
        questDNA = QuestDB.QuestDict[questId]
        quest = SimpleNamespace(
            doId=900,
            getQuestId=lambda: questId,
            getQuestDNA=lambda: questDNA,
            getRewards=lambda: questDNA.getRewards(),
            isComplete=lambda: True,
            getCompleteEventString=lambda: 'quest-complete-900',
        )
        stub = SimpleNamespace(complete=False, handleQuestComplete=Mock())

        manager = QuestManagerAI.__new__(QuestManagerAI)
        manager.air = air
        manager.avatar2fsm = {}
        manager.deferredQuestCompletions = {}
        manager.finalizingQuests = set()
        manager.completingQuests = set()
        manager.sharedQuestInts = set()
        manager.quests = {42: {900: quest}}
        manager.handleChoiceQuestComplete = Mock()
        manager.handleLaddersComplete = Mock()
        manager.dropQuest = Mock()
        return manager, avatar, quest, stub, accessoriesManager, air

    def test_perla_reward_persists_before_quest_history_and_notification(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness()
        uid = JewelryGlobals.questDrops[JewelryGlobals.PERLA_ALODIA_QUEST_A][0]

        manager.completeQuest(avatar, quest)
        manager.completeQuest(avatar, quest)

        self.assertEqual(len(accessoriesManager.calls), 1)
        self.assertEqual(accessoriesManager.calls[0][0:2], (42, uid))
        avatar.giveJewelryMessage.assert_not_called()
        self.assertEqual(avatar.questHistory, [])
        stub.handleQuestComplete.assert_not_called()

        accessoriesManager.calls[0][4](True)

        avatar.giveJewelryMessage.assert_called_once_with(uid)
        air.writeServerEvent.assert_called_once_with('QUEST_JEWELRY_ADDED', 42, 'UID=%s|' % uid)
        self.assertEqual(avatar.questHistory, [24007])
        stub.handleQuestComplete.assert_called_once()
        self.assertNotIn(quest.doId, manager.completingQuests)

    def test_perla_reward_uses_female_jewelry(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness(gender='f')
        uid = JewelryGlobals.questDrops[JewelryGlobals.PERLA_ALODIA_QUEST_A][1]

        self.assertIn(uid, JewelryGlobals.jewelry_id)
        self.assertGreaterEqual(uid, JewelryGlobals.FEMALE_RBROW)
        manager.completeQuest(avatar, quest)
        self.assertEqual(accessoriesManager.calls[0][1], uid)
        accessoriesManager.calls[0][4](True)
        avatar.giveJewelryMessage.assert_called_once_with(uid)
        self.assertEqual(avatar.questHistory, [24007])

    def test_perla_reward_uses_valid_male_jewelry(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness()
        uid = JewelryGlobals.questDrops[JewelryGlobals.PERLA_ALODIA_QUEST_A][0]

        self.assertIn(uid, JewelryGlobals.jewelry_id)
        self.assertLess(uid, JewelryGlobals.FEMALE_RBROW)
        manager.completeQuest(avatar, quest)
        self.assertEqual(accessoriesManager.calls[0][1], uid)
        accessoriesManager.calls[0][4](True)
        self.assertEqual(avatar.questHistory, [24007])

    def test_failed_write_leaves_quest_uncompleted_and_retryable(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness()

        manager.completeQuest(avatar, quest)
        accessoriesManager.calls[0][4](False)
        self.assertEqual(avatar.questHistory, [])
        avatar.giveJewelryMessage.assert_not_called()
        air.writeServerEvent.assert_not_called()
        stub.handleQuestComplete.assert_not_called()
        self.assertNotIn(quest.doId, manager.completingQuests)

        manager.completeQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 2)
        accessoriesManager.calls[1][4](True)
        self.assertEqual(avatar.questHistory, [24007])
        stub.handleQuestComplete.assert_called_once()

    def test_already_owned_quest_jewelry_is_idempotently_accepted(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness()
        uid = JewelryGlobals.questDrops[JewelryGlobals.PERLA_ALODIA_QUEST_A][0]
        accessoriesManager.owned.add(uid)

        manager.completeQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 1)
        accessoriesManager.calls[0][4](True)
        self.assertEqual(accessoriesManager.owned, {uid})
        self.assertEqual(avatar.questHistory, [24007])

    def test_full_wardrobe_failure_does_not_complete_quest(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness()

        manager.completeQuest(avatar, quest)
        # The current accessories API rejects a new item at its 64-item cap.
        accessoriesManager.calls[0][4](False)

        self.assertEqual(avatar.questHistory, [])
        avatar.giveJewelryMessage.assert_not_called()
        stub.handleQuestComplete.assert_not_called()
        self.assertNotIn(quest.doId, manager.completingQuests)

    def test_disconnected_avatar_is_not_notified_or_completed(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness()

        manager.completeQuest(avatar, quest)
        del air.doId2do[avatar.doId]
        accessoriesManager.calls[0][4](True)

        avatar.giveJewelryMessage.assert_not_called()
        self.assertEqual(avatar.questHistory, [])
        stub.handleQuestComplete.assert_not_called()
        self.assertNotIn(quest.doId, manager.completingQuests)

    def test_single_quest_completion_waits_for_jewelry_write(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness()

        manager.completeSingleQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 1)
        self.assertEqual(avatar.questHistory, [])
        manager.dropQuest.assert_not_called()

        accessoriesManager.calls[0][4](True)

        self.assertEqual(avatar.questHistory, [24007])
        manager.dropQuest.assert_called_once_with(avatar, quest, completed=True)


if __name__ == '__main__':
    unittest.main()
