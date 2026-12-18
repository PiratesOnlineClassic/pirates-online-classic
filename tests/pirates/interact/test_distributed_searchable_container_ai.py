import builtins
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pirates.interact.DistributedSearchableContainerAI import DistributedSearchableContainerAI


class FakeTaskMgr:

    def __init__(self):
        self.tasks = {}

    def doMethodLater(self, delay, method, name, extraArgs=[]):
        self.tasks[name] = (method, extraArgs)

    def remove(self, name):
        self.tasks.pop(name, None)

    def removeTasksMatching(self, pattern):
        self.tasks.clear()

    def run(self, name):
        method, extraArgs = self.tasks.pop(name)
        method(*extraArgs)


class DistributedSearchableContainerAITests(unittest.TestCase):

    def setUp(self):
        self.taskMgr = FakeTaskMgr()
        self.taskPatch = patch.object(builtins, 'taskMgr', self.taskMgr, create=True)
        self.taskPatch.start()
        self.avatar = SimpleNamespace(doId=42)
        self.questMgr = SimpleNamespace(canSearchContainer=Mock(return_value=True),
                                        containerSearched=Mock(return_value=True))
        self.container = DistributedSearchableContainerAI.__new__(DistributedSearchableContainerAI)
        self.container.doId = 300
        self.container.searchTime = 2.0
        self.container.air = SimpleNamespace(questMgr=self.questMgr, doId2do={42: self.avatar})
        self.container.sendUpdateToAvatarId = Mock()
        self.container.b_setUserId = Mock()
        self.container.uniqueName = lambda name: '%s-%d' % (name, self.container.doId)

    def tearDown(self):
        self.taskPatch.stop()

    def test_containers_without_a_quest_cannot_be_searched(self):
        self.questMgr.canSearchContainer.return_value = False
        self.assertEqual(self.container.handleRequestInteraction(self.avatar, 0, False),
                         self.container.DENY)
        self.container.sendUpdateToAvatarId.assert_not_called()

    def test_search_reports_quest_progress_once_finished(self):
        self.assertEqual(self.container.handleRequestInteraction(self.avatar, 0, False),
                         self.container.ACCEPT)
        self.container.sendUpdateToAvatarId.assert_called_once_with(42, 'startSearching', [])
        self.questMgr.containerSearched.assert_not_called()
        self.taskMgr.run('avatarSearchTask-42-300')
        self.questMgr.containerSearched.assert_called_once_with(self.avatar, self.container)
        self.container.sendUpdateToAvatarId.assert_any_call(42, 'setUserId', [0])
        self.container.sendUpdateToAvatarId.assert_called_with(42, 'stopSearching', [1])

        # every avatar searches on it's own, the user is never broadcast
        self.assertTrue(self.container.MULTIUSE)
        self.container.b_setUserId.assert_not_called()

    def test_searching_again_restarts_the_search(self):
        self.container.handleRequestInteraction(self.avatar, 0, False)
        self.container.handleRequestInteraction(self.avatar, 0, False)
        self.assertEqual(list(self.taskMgr.tasks), ['avatarSearchTask-42-300'])

    def test_leaving_cancels_the_search(self):
        self.container.handleRequestInteraction(self.avatar, 0, False)
        self.assertEqual(self.container.handleRequestExit(self.avatar), self.container.ACCEPT)
        self.assertEqual(self.taskMgr.tasks, {})
        self.questMgr.containerSearched.assert_not_called()


class SearchableContainerBuilderTests(unittest.TestCase):

    def _build_container(self, objKey, objectData):
        stubObjectList = types.ModuleType('pirates.leveleditor.ObjectList')
        stubClientBuilder = types.ModuleType('pirates.world.ClientAreaBuilderAI')
        stubClientBuilder.ClientAreaBuilderAI = type('ClientAreaBuilderAI', (), {})
        with patch.dict(sys.modules, {
            'pirates.leveleditor.ObjectList': stubObjectList,
            'pirates.world.ClientAreaBuilderAI': stubClientBuilder,
        }):
            sys.modules.pop('pirates.world.GameAreaBuilderAI', None)
            from pirates.world.GameAreaBuilderAI import GameAreaBuilderAI
            sys.modules.pop('pirates.world.GameAreaBuilderAI', None)
        builder = GameAreaBuilderAI.__new__(GameAreaBuilderAI)
        worldCreator = SimpleNamespace(
            getObjectAreaPosHpr=Mock(return_value=((0, 0, 0), (0, 0, 0))))
        builder.air = SimpleNamespace(
            worldCreator=worldCreator,
            dclassesByName={'DistributedSearchableContainerAI': Mock()},
        )
        builder.parent = SimpleNamespace(getZoneFromXYZ=Mock(return_value=2500))
        builder.parentObjectToCell = Mock()
        builder.addObject = Mock()
        parent = SimpleNamespace(generateChildWithRequired=Mock())
        return builder.createSearchableContainer(parent, 'interior-uid', objKey, objectData)

    def test_missing_aggro_radius_uses_editor_default_sphere_scale(self):
        # T_EITC_DESK in tortuga_building_int_14 omits Aggro Radius.
        container = self._build_container('1186512896.0dxschafe', {
            'Type': 'Searchable Container',
            'Pos': (-0.58, -4.736, 0.0),
            'Hpr': (0.0, 0.0, 0.0),
            'Scale': (1.0, 1.0, 1.0),
            'searchTime': '6.2',
            'type': 'Desk',
        })
        self.assertEqual(container.getSphereScale(), 5.0)
        self.assertEqual(container.getType(), 'Desk')
        self.assertEqual(container.getSearchTime(), 6.2)

    def test_explicit_aggro_radius_is_preserved(self):
        container = self._build_container('1187057664.0dxschafe', {
            'Type': 'Searchable Container',
            'Aggro Radius': 7.5,
            'Pos': (-1.206, -5.335, 0.0),
            'Hpr': (-1.815, 0.0, 0.0),
            'Scale': (1.0, 1.0, 1.0),
            'searchTime': '6.2',
            'type': 'Desk',
        })
        self.assertEqual(container.getSphereScale(), 7.5)


if __name__ == '__main__':
    unittest.main()
