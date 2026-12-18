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
from pirates.uberdog.UberDogGlobals import InventoryCategory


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


class QuestStatusClientRemovalTests(unittest.TestCase):

    def setUp(self):
        self.quests = []
        self.questDoIds = []
        self.inventory = SimpleNamespace(
            getQuestList=lambda: list(self.quests),
            getDoIdListCategory=lambda category: list(self.questDoIds) if category == InventoryCategory.QUESTS else [],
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

    def test_dropping_quest_prunes_only_abandoned_ladder_and_reoffers_black_mack(self):
        from pirates.quest.DistributedQuestGiver import DistributedQuestGiver

        storyQuest = makeFakeQuest('c2_visit_will_turner', 1, droppable=False)
        blackMackQuest = makeFakeQuest('ccbm.1poker', 2, droppable=True)
        self.quests[:] = [storyQuest, blackMackQuest]
        self.questDoIds[:] = [1, 2]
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
            self.questDoIds[:] = [1]
            self.status.handleInventoryQuestRemoved(2)

            self.assertNotIn('BlackMack', self.status.ladders)
            self.assertFalse(self.status.hasLadderQuestId('ccbm.1poker'))
            self.assertIn('MainStory', self.status.ladders)
            self.assertTrue(giver.hasQuestOffers())
            self.assertEqual(
                giver.hasQuestOffersForLocalAvatar(),
                (DistributedQuestGiver.QuestIconWork, DistributedQuestGiver.QuestIconNew))

    def test_dropping_last_quest_handles_empty_inventory(self):
        blackMackQuest = makeFakeQuest('ccbm.1poker', 2, droppable=True)
        self.quests[:] = [blackMackQuest]
        self.questDoIds[:] = [2]
        self.status.assignQuest(blackMackQuest)

        self.quests[:] = []
        self.questDoIds[:] = []
        self.status.handleInventoryQuestRemoved(2)

        self.assertNotIn('BlackMack', self.status.ladders)
        self.assertFalse(self.status.hasLadderQuestId('ccbm.1poker'))

    def test_late_arriving_next_quest_keeps_ladder_alive_during_progression(self):
        firstQuest = makeFakeQuest('ccbm.1poker', 2, droppable=True)
        nextQuest = makeFakeQuest('ccbm.2defeatSkeleton', 3, droppable=True)
        self.quests[:] = [firstQuest]
        self.questDoIds[:] = [2]
        self.status.assignQuest(firstQuest)

        # Server swaps quest 2 for quest 3 in inventory, but quest 3 has not
        # generated on the client yet when inventoryRemoveDoId fires for 2.
        self.quests[:] = []
        self.questDoIds[:] = [3]
        self.status.handleInventoryQuestRemoved(2)

        self.assertIn('BlackMack', self.status.ladders)
        self.assertIn('BlackMack', self.status.pendingPruneLadders)

        # Quest 3 now generates and joins the same ladder.
        self.quests[:] = [nextQuest]
        self.status.handleInventoryQuestAdded(nextQuest)

        self.assertIn('BlackMack', self.status.ladders)
        self.assertNotIn('BlackMack', self.status.pendingPruneLadders)
        self.assertIs(self.status.getQuestStub('ccbm.2defeatSkeleton').quest, nextQuest)

    def test_late_arriving_unrelated_quest_still_prunes_abandoned_ladder_once_generated(self):
        blackMackQuest = makeFakeQuest('ccbm.1poker', 2, droppable=True)
        storyQuest = makeFakeQuest('c2_visit_will_turner', 4, droppable=False)
        self.quests[:] = [blackMackQuest]
        self.questDoIds[:] = [2]
        self.status.assignQuest(blackMackQuest)

        # Black Mack is dropped while unrelated quest 4 is still generating.
        self.quests[:] = []
        self.questDoIds[:] = [4]
        self.status.handleInventoryQuestRemoved(2)
        self.assertIn('BlackMack', self.status.ladders)

        # Once quest 4 generates, BlackMack is confirmed abandoned and pruned.
        self.quests[:] = [storyQuest]
        self.status.handleInventoryQuestAdded(storyQuest)
        self.assertNotIn('BlackMack', self.status.ladders)
        self.assertIn('MainStory', self.status.ladders)

    def test_deleting_abandoned_ladder_clears_stale_choice_containers(self):
        choiceQuest = makeFakeQuest('tptr1.1recoverBat', 10, droppable=True)
        self.quests[:] = [choiceQuest]
        self.questDoIds[:] = [10]
        self.status.assignQuest(choiceQuest)
        choiceContainer = self.status.getContainer('tptr2Payment')
        self.assertIsNotNone(choiceContainer)
        self.status.choiceContainers[choiceContainer.getName()] = choiceContainer

        self.quests[:] = []
        self.questDoIds[:] = []
        self.status.handleInventoryQuestRemoved(10)

        self.assertNotIn('TeleportTotem', self.status.ladders)
        self.assertNotIn('tptr2Payment', self.status.choiceContainers)


if __name__ == '__main__':
    unittest.main()
