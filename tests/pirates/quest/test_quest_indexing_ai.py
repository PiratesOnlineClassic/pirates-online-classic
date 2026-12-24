import builtins
import collections
from types import SimpleNamespace
import unittest

from direct.directnotify.DirectNotifyGlobal import directNotify
from panda3d.core import NodePath, Point3

if not hasattr(builtins, 'render'):
    builtins.render = NodePath('render')
if not hasattr(builtins, 'loader'):
    builtins.loader = SimpleNamespace(
        loadSfx=lambda *a, **k: None,
        loadModel=lambda *a, **k: None,
        loadFont=lambda *a, **k: None,
    )
if not hasattr(builtins, 'directNotify'):
    builtins.directNotify = directNotify

from pirates.battle.DistributedBattleAvatarAI import DistributedBattleAvatarAI
from pirates.pirate import AvatarTypes
from pirates.quest import QuestDB
from pirates.quest.QuestManagerAI import QuestManagerAI
from pirates.quest.QuestPath import QuestGoal
from pirates.world.DistributedBuildingDoorAI import DistributedBuildingDoorAI
from pirates.world.DistributedIslandAI import DistributedIslandAI


class _FakeInventory:
    def getQuestList(self):
        return []

    def getStackQuantity(self, stackType):
        return 0

    def getCategoryLimit(self, category):
        return 10

    def getDoIdListCategory(self, category):
        return []

    def getAccumulator(self, acc):
        return 0

    def getReputation(self, repType):
        return 0


class _FakeAvatar:
    def __init__(self, doId, level=10, parentObj=None):
        self.doId = doId
        self.level = level
        self.parentId = parentObj.doId if parentObj is not None else 0
        self._parentObj = parentObj
        self._inv = _FakeInventory()
        self._history = []
        self._ladderHistory = []
        self.questStatus = SimpleNamespace(hasLadderQuestId=lambda qid: False)

    def getInventory(self):
        return self._inv

    def getQuestHistory(self):
        return list(self._history)

    def getQuestLadderHistory(self):
        return list(self._ladderHistory)

    def getLevel(self):
        return self.level

    def getTutorial(self):
        return 3

    def getAccess(self):
        return 2

    def getParentObj(self):
        return self._parentObj

    def isEmpty(self):
        return True

    def getPos(self, other=None):
        return Point3(0, 0, 0)


class _MockIsland(DistributedIslandAI):
    def __init__(self, doId):
        self.doId = doId
        self.parentId = 1

    def getParentObj(self):
        return None

    def isEmpty(self):
        return True

    def getPos(self, other=None):
        return Point3(0, 0, 0)


class _MockEnemy(DistributedBattleAvatarAI):
    def __init__(self, doId, parentId, pos, avatarType):
        self.doId = doId
        self.parentId = parentId
        self._pos = pos
        self._avatarType = avatarType

    def getAvatarType(self):
        return self._avatarType

    def getHp(self):
        return (100, 100)

    def isEmpty(self):
        return True

    def getPos(self, other=None):
        return self._pos


class _MockDoor(DistributedBuildingDoorAI):
    def __init__(self, doId, parentId):
        self.doId = doId
        self.parentId = parentId
        self.interiorDoId = 0
        self._deleted = False

    def isDeleted(self):
        return self._deleted


class QuestIndexingTests(unittest.TestCase):
    def _makeManager(self, with_get_do_list=False):
        air = SimpleNamespace(doId2do={})
        if with_get_do_list:
            air.getDoList = lambda parentId: [
                obj for obj in air.doId2do.values()
                if getattr(obj, 'parentId', None) == parentId
            ]
        return QuestManagerAI(air), air

    def test_get_quest_offers_matches_full_scan_for_all_givers_and_dynamic_changes(self):
        qm, _ = self._makeManager()
        givers = sorted({
            gid
            for q in QuestDB.QuestDict.values()
            for p in q.getPrereqs()
            if p.giverMatters()
            for gid in getattr(p, 'questGivers', ())
        })
        self.assertGreater(len(givers), 0)

        av = _FakeAvatar(1001, level=1)
        for level in (1, 15, 40):
            av.level = level
            for giverId in givers:
                expected = [
                    questId
                    for questId, questDNA in QuestDB.QuestDict.items()
                    if qm.canOfferQuest(av, questId, questDNA, giverId)
                ]
                actual = [offer.getQuestId() for offer in qm.getQuestOffers(av, giverId)]
                self.assertEqual(actual, expected)

    def test_find_quest_goal_object_tracks_moving_targets_with_get_do_list(self):
        qm, air = self._makeManager(with_get_do_list=True)
        island = _MockIsland(500)
        air.doId2do[island.doId] = island
        e1 = _MockEnemy(601, island.doId, Point3(50, 0, 0), AvatarTypes.Undead)
        e2 = _MockEnemy(602, island.doId, Point3(20, 0, 0), AvatarTypes.Undead)
        air.doId2do[e1.doId] = e1
        air.doId2do[e2.doId] = e2

        av = _FakeAvatar(1002, parentObj=island)
        goal = QuestGoal((0, AvatarTypes.Undead))
        self.assertIs(qm.findQuestGoalObject(av, goal, area=island), e2)

        # Moving targets must not be cached across calls.
        e1._pos = Point3(5, 0, 0)
        self.assertIs(qm.findQuestGoalObject(av, goal, area=island), e1)

    def test_quest_step_connectors_lifecycle_reparent_delete_and_fallback(self):
        qm, air = self._makeManager()
        door = _MockDoor(701, 500)
        air.doId2do[door.doId] = door

        # Fallback scan when no connector has registered yet.
        fallback = qm.getQuestStepConnectors()
        self.assertEqual(fallback[500], [door])

        # Indexed path + reparenting included immediately.
        qm.registerQuestStepConnector(door)
        door.parentId = 501
        reparented = qm.getQuestStepConnectors()
        self.assertEqual(reparented[500], [])
        self.assertEqual(reparented[501], [door])

        # Missing object in doId2do is pruned cleanly.
        del air.doId2do[door.doId]
        pruned = qm.getQuestStepConnectors()
        self.assertEqual(pruned[501], [])
        self.assertEqual(qm._questStepConnectorParents, {})


if __name__ == '__main__':
    unittest.main()


class QuestIndexingReviewTests(unittest.TestCase):
    def test_equidistant_goal_targets_preserve_doId2do_order(self):
        air = SimpleNamespace(doId2do={})
        qm = QuestManagerAI(air)
        island = _MockIsland(500)
        e_first = _MockEnemy(601, island.doId, Point3(20, 0, 0), AvatarTypes.Undead)
        e_second = _MockEnemy(602, island.doId, Point3(-20, 0, 0), AvatarTypes.Undead)
        air.doId2do[island.doId] = island
        air.doId2do[e_first.doId] = e_first
        air.doId2do[e_second.doId] = e_second
        # getDoList returns reverse order; equidistant tie must still pick e_first.
        air.getDoList = lambda parentId: [e_second, e_first]

        av = _FakeAvatar(1003, parentObj=island)
        goal = QuestGoal((0, AvatarTypes.Undead))
        self.assertIs(qm.findQuestGoalObject(av, goal, area=island), e_first)

    def test_real_connector_announce_generate_reparent_and_delete(self):
        from unittest.mock import patch
        from pirates.world.DistributedDoorBaseAI import DistributedDoorBaseAI

        air = SimpleNamespace(doId2do={})
        qm = QuestManagerAI(air)
        air.questMgr = qm

        door = DistributedBuildingDoorAI.__new__(DistributedBuildingDoorAI)
        door.air = air
        door.doId = 710
        door.parentId = 500
        door._deleted = False
        door.isDeleted = lambda: door._deleted
        air.doId2do[door.doId] = door

        with patch.object(DistributedDoorBaseAI, 'announceGenerate', lambda self: None), \
                patch.object(DistributedDoorBaseAI, 'delete', lambda self: setattr(self, '_deleted', True)):
            door.announceGenerate()
            self.assertEqual(qm.getQuestStepConnectors()[500], [door])

            door.parentId = 501
            conns = qm.getQuestStepConnectors()
            self.assertEqual(conns[500], [])
            self.assertEqual(conns[501], [door])

            door.delete()
            self.assertEqual(qm._questStepConnectorParents, {})
