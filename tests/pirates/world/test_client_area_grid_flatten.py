import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from panda3d.core import NodePath, loadPrcFile, loadPrcFileData

loadPrcFile('config/general.prc')
loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

# the client area stack must be imported through LocalPirate first
# (the same order the game uses; importing it directly is circular)...
from pirates.pirate.LocalPirate import LocalPirate  # noqa: F401
from pirates.world.ClientArea import ClientArea


class ParentGridNodesTests(unittest.TestCase):

    def test_grid_node_is_flattened_before_parenting(self):
        # flattenGridNode already ends with gridNode.flattenStrong(), so
        # parentGridNodes must not need a second one: the nested grid
        # transforms arrive merged into a single child node...
        area = ClientArea.__new__(ClientArea)
        gridNode = NodePath('grid')
        mid = NodePath('mid')
        mid.setPos(5, 0, 0)
        mid.reparentTo(gridNode)
        leaf = NodePath('leaf')
        leaf.setPos(0, 3, 0)
        leaf.reparentTo(mid)
        area.GridLOD = {0: SimpleNamespace(
            gridNode=gridNode, children=[None, None, NodePath('drain')])}
        area.staticGridRoot = NodePath('staticGridRoot')

        area.parentGridNodes()

        self.assertEqual(gridNode.getParent(), area.staticGridRoot)
        self.assertEqual(gridNode.getNumChildren(), 1)
        self.assertEqual(gridNode.getChild(0).getNumChildren(), 0)


class LoadZoneObjectsFinalizationTests(unittest.TestCase):

    def makeArea(self, initialLoad):
        area = ClientArea.__new__(ClientArea)
        area.areaInitialLoad = initialLoad
        area.isGridLod = True
        area.toBeLoaded = {}
        area.GridLOD = {}
        area.uniqueId = 'test-island'
        area.parentGridNodes = Mock()
        area.findAllMatches = Mock(return_value=Mock())
        area.cr = SimpleNamespace(distributedDistrict=SimpleNamespace(
            worldCreator=Mock()))
        return area

    def test_fresh_all_zones_load_finalizes_grid_batch_once(self):
        area = self.makeArea(ClientArea.AREA_NOT_LOADED)
        area.loadZoneObjects(-1)
        area.parentGridNodes.assert_called_once_with()
        area.cr.distributedDistrict.worldCreator.processPostLoadCalls.assert_called_once()

    def test_already_loaded_all_zones_finalizes_once(self):
        area = self.makeArea(2)
        area.loadZoneObjects(-1)
        area.parentGridNodes.assert_called_once_with()

    def test_single_zone_finalizes_once(self):
        area = self.makeArea(2)
        area.loadZoneObjects(0)
        area.parentGridNodes.assert_called_once_with()

    def test_fresh_single_zone_does_not_finalize(self):
        # preserved upstream quirk: the initial-load branch never
        # finalizes; the following all-zones load does
        area = self.makeArea(ClientArea.AREA_NOT_LOADED)
        area.loadZoneObjects(2)
        area.parentGridNodes.assert_not_called()


if __name__ == '__main__':
    unittest.main()
