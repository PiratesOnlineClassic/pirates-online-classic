import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

builtins.__dev__ = False

from pirates.makeapirate import TattooGlobals
from pirates.quest import QuestDB
from pirates.quest.QuestReward import TattooQuestReward
from tests.pirates.quest.test_quest_manager_ai_progression import load_manager

QuestManagerAI = load_manager().QuestManagerAI


class FakeAccessoriesManager:

    def __init__(self, owned=None):
        self.calls = []
        self.owned = list(owned or [])

    def getTattoos(self, avatarId, callback, useCache=False):
        callback(list(self.owned))

    def addTattoo(self, avatarId, tattooId, cost=0, location=0, callback=None):
        def wrappedCallback(success):
            if success and tattooId not in self.owned:
                self.owned.append(tattooId)
            if callback:
                callback(success)

        self.calls.append((avatarId, tattooId, cost, location, wrappedCallback))


class TattooQuestRewardAITests(unittest.TestCase):

    def _make_harness(self, questId, questDoId=900):
        accessoriesManager = FakeAccessoriesManager()
        avatar = SimpleNamespace(
            doId=42,
            getDoId=lambda: 42,
            questHistory=[],
            getQuestHistory=lambda: list(avatar.questHistory),
            b_setQuestHistory=lambda history: setattr(avatar, 'questHistory', list(history)),
            getTutorial=lambda: 0,
            b_setTutorial=Mock(),
            giveTattooMessage=Mock(),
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

    def test_ll1_visitLala3_persists_before_notifying_and_completing(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness('ll1.visitLala3')

        manager.completeQuest(avatar, quest)
        # Re-entering while persistence is pending must not double-award.
        manager.completeQuest(avatar, quest)

        self.assertEqual(len(accessoriesManager.calls), 1)
        avId, tattooId, _, _, callback = accessoriesManager.calls[0]
        self.assertEqual((avId, tattooId), (42, TattooGlobals.questDrops[TattooGlobals.LALA_LOVEL_QUEST_A][0]))
        avatar.giveTattooMessage.assert_not_called()
        self.assertEqual(avatar.questHistory, [])
        stub.handleQuestComplete.assert_not_called()

        callback(True)

        avatar.giveTattooMessage.assert_called_once_with(tattooId)
        air.writeServerEvent.assert_called_once_with('QUEST_TATTOO_ADDED', 42, 'UID=%s|' % tattooId)
        self.assertEqual(avatar.questHistory, [24418])
        stub.handleQuestComplete.assert_called_once()
        self.assertNotIn(quest.doId, manager.completingQuests)

    def test_ll2_visitLala_awards_both_tattoos_then_completes(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness('ll2.visitLala')
        expected = TattooGlobals.questDrops[TattooGlobals.LALA_LOVEL_QUEST_B]
        self.assertEqual(expected, [10036, 20036])

        manager.completeQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 1)
        self.assertEqual(accessoriesManager.calls[0][1], 10036)

        accessoriesManager.calls[0][4](True)
        avatar.giveTattooMessage.assert_called_once_with(10036)
        self.assertEqual(avatar.questHistory, [])
        self.assertEqual(len(accessoriesManager.calls), 2)
        self.assertEqual(accessoriesManager.calls[1][1], 20036)

        accessoriesManager.calls[1][4](True)
        self.assertEqual(
            [c.args[0] for c in avatar.giveTattooMessage.call_args_list],
            [10036, 20036],
        )
        self.assertEqual(avatar.questHistory, [25015])
        stub.handleQuestComplete.assert_called_once()

    def test_failed_tattoo_write_does_not_notify_or_consume_reward(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness('ll1.visitLala3')

        manager.completeQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 1)
        accessoriesManager.calls[0][4](False)

        avatar.giveTattooMessage.assert_not_called()
        air.writeServerEvent.assert_not_called()
        self.assertEqual(avatar.questHistory, [])
        stub.handleQuestComplete.assert_not_called()
        self.assertNotIn(quest.doId, manager.completingQuests)

        # Retrying after a failed write can award and complete cleanly.
        manager.completeQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 2)
        accessoriesManager.calls[1][4](True)
        self.assertEqual(avatar.questHistory, [24418])
        avatar.giveTattooMessage.assert_called_once_with(18)

    def test_ll2_visitLala_partial_failure_retry_does_not_duplicate_first_tattoo(self):
        manager, avatar, quest, stub, accessoriesManager, air = self._make_harness('ll2.visitLala')

        # First attempt: first tattoo saves, second tattoo write fails.
        manager.completeQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 1)
        self.assertEqual(accessoriesManager.calls[0][1], 10036)
        accessoriesManager.calls[0][4](True)

        self.assertEqual(accessoriesManager.owned, [10036])
        self.assertEqual(len(accessoriesManager.calls), 2)
        self.assertEqual(accessoriesManager.calls[1][1], 20036)
        accessoriesManager.calls[1][4](False)

        # Quest remains retryable and not yet completed.
        self.assertEqual(avatar.questHistory, [])
        stub.handleQuestComplete.assert_not_called()
        self.assertNotIn(quest.doId, manager.completingQuests)

        # Retry: first tattoo is already owned, so only the second tattoo is
        # saved, toasted, and audited.
        manager.completeQuest(avatar, quest)
        self.assertEqual(len(accessoriesManager.calls), 3)
        self.assertEqual(accessoriesManager.calls[2][1], 20036)
        accessoriesManager.calls[2][4](True)

        self.assertEqual(accessoriesManager.owned, [10036, 20036])
        self.assertEqual(
            [c.args[0] for c in avatar.giveTattooMessage.call_args_list],
            [10036, 20036],
        )
        self.assertEqual(
            [c.args for c in air.writeServerEvent.call_args_list],
            [('QUEST_TATTOO_ADDED', 42, 'UID=10036|'), ('QUEST_TATTOO_ADDED', 42, 'UID=20036|')],
        )
        self.assertEqual(avatar.questHistory, [25015])
        stub.handleQuestComplete.assert_called_once()

    def test_tattoo_reward_fails_cleanly_without_accessories_manager(self):
        reward = TattooQuestReward(TattooGlobals.LALA_LOVEL_QUEST_A)
        avatar = SimpleNamespace(doId=42, getDoId=lambda: 42, air=SimpleNamespace(), giveTattooMessage=Mock())
        results = []
        reward.applyTo(None, avatar, callback=results.append)
        self.assertEqual(results, [False])
        avatar.giveTattooMessage.assert_not_called()


if __name__ == '__main__':
    unittest.main()
