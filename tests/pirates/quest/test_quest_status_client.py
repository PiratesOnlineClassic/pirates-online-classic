import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from panda3d.core import loadPrcFile, loadPrcFileData

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')
if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

from pirates.quest import QuestDB
from pirates.quest.QuestConstants import NPCIds
from pirates.quest.QuestLadderDependency import QuestLadderDependency
from pirates.quest.QuestLadderDynMap import QuestLadderDynMap
from pirates.quest.QuestStatus import QuestStatus


def makeFakeQuest(questId, doId, droppable=True):
    questDNA = QuestDB.QuestDict[questId]
    return SimpleNamespace(
        doId=doId,
        questId=questId,
        questDNA=questDNA,
        tasks=questDNA.getTasks(),
        taskStates=[],
        getQuestId=lambda: questId,
        isDroppable=lambda: droppable,
        getDroppedEventString=lambda: 'questDropped-%d' % doId,
        canBeReturnedTo=lambda giverId: False,
        isComplete=lambda: False,
    )


class QuestStatusClientPruningTests(unittest.TestCase):

    def setUp(self):
        self.quests = []
        self.inventory = SimpleNamespace(
            getQuestList=lambda: list(self.quests),
            getReputation=lambda repType: 0,
        )
        self.avatar = SimpleNamespace(
            doId=100,
            inventoryId=200,
            level=25,
            getDoId=lambda: 100,
            getInventory=lambda: self.inventory,
            getQuestHistory=lambda: [],
            getQuestLadderHistory=lambda: [],
            getCurrentQuestChoiceContainers=lambda: [],
        )
        with patch('pirates.quest.QuestStatus.DistributedInventoryBase.DistributedInventoryBase.getInventory',
                   return_value=1):
            self.status = QuestStatus(self.avatar)
        self.avatar.questStatus = self.status

    def tearDown(self):
        with patch('pirates.quest.QuestStatus.DistributedInventoryBase.DistributedInventoryBase.cancelGetInventory'):
            self.status.delete()

    def test_pruning_dropped_quest_removes_empty_ladder_while_keeping_other_ladders(self):
        storyQuest = makeFakeQuest('c2_visit_will_turner', 1, droppable=False)
        blackMackQuest = makeFakeQuest('ccbm.1poker', 2, droppable=True)
        self.quests[:] = [storyQuest, blackMackQuest]
        self.status.assignQuest(storyQuest)
        self.status.assignQuest(blackMackQuest)

        self.assertIn('MainStory', self.status.ladders)
        self.assertIn('BlackMack', self.status.ladders)
        self.assertTrue(self.status.hasLadderQuestId('ccbm.1poker'))

        # Drop Black Mack's quest while still holding MainStory:
        self.quests[:] = [storyQuest]
        self.status.pruneInactiveLadders(['c2_visit_will_turner'], removedQuest=blackMackQuest)

        self.assertNotIn('BlackMack', self.status.ladders)
        self.assertFalse(self.status.hasLadderQuestId('ccbm.1poker'))
        self.assertIn('MainStory', self.status.ladders)

    def test_pruning_last_quest_handles_empty_quest_list(self):
        blackMackQuest = makeFakeQuest('ccbm.1poker', 2, droppable=True)
        self.quests[:] = [blackMackQuest]
        self.status.assignQuest(blackMackQuest)
        self.assertIn('BlackMack', self.status.ladders)

        self.quests[:] = []
        self.status.pruneInactiveLadders(removedQuest=blackMackQuest)
        self.assertNotIn('BlackMack', self.status.ladders)
        self.assertFalse(self.status.hasLadderQuestId('ccbm.1poker'))

    def test_quest_giver_offers_black_mack_again_after_drop_with_other_quests_active(self):
        from pirates.quest.DistributedQuestGiver import DistributedQuestGiver

        storyQuest = makeFakeQuest('c2_visit_will_turner', 1, droppable=False)
        blackMackQuest = makeFakeQuest('ccbm.1poker', 2, droppable=True)
        self.quests[:] = [storyQuest, blackMackQuest]
        self.status.assignQuest(storyQuest)
        self.status.assignQuest(blackMackQuest)

        giver = DistributedQuestGiver.__new__(DistributedQuestGiver)
        giver.getUniqueId = lambda: NPCIds.BLACK_MACK
        giver.notify = Mock()

        fakeCr = SimpleNamespace(
            questDependency=QuestLadderDependency(),
            questDynMap=QuestLadderDynMap(),
        )
        with patch.object(builtins, 'localAvatar', self.avatar, create=True), \
                patch.object(builtins.base, 'cr', fakeCr, create=True):
            self.assertFalse(giver.hasQuestOffers())
            self.assertFalse(giver.hasQuestOffersForLocalAvatar())

            self.quests[:] = [storyQuest]
            self.status.pruneInactiveLadders(['c2_visit_will_turner'], removedQuest=blackMackQuest)

            self.assertTrue(giver.hasQuestOffers())
            self.assertEqual(
                giver.hasQuestOffersForLocalAvatar(),
                (DistributedQuestGiver.QuestIconWork, DistributedQuestGiver.QuestIconNew))


if __name__ == '__main__':
    unittest.main()
