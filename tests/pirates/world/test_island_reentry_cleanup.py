import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from panda3d.core import CollisionNode, NodePath, Plane, PlaneNode, Point3, Vec3, loadPrcFile, loadPrcFileData

loadPrcFile('config/general.prc')
loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

# the client area stack must be imported through LocalPirate first
# (the same order the game uses; importing it directly is circular)...
from pirates.pirate.LocalPirate import LocalPirate  # noqa: F401
from pirates.world import ClientArea as clientAreaModule
from pirates.world import DistributedGameArea as gameAreaModule
from pirates.world import DistributedIsland as islandModule
from pirates.world.ClientArea import ClientArea
from pirates.world.DistributedGameArea import DistributedGameArea
from pirates.world.DistributedIsland import DistributedIsland


def makeFakeBase():
    return SimpleNamespace(
        config=SimpleNamespace(GetBool=lambda key, default=0: False))


class FakeArea(NodePath):
    pass


def makeArea():
    area = FakeArea('area')
    area.AREA_NOT_LOADED = ClientArea.AREA_NOT_LOADED
    area.GridLOD = {}
    area.largeObjects = []
    area.mediumObjects = []
    area.smallObjects = []
    area.sfxNodes = []
    area.toBeLoaded = {}
    area.anims = {}
    area.animNode = NodePath('animations')
    area.animNode.reparentTo(area)
    area.collisions = NodePath('collisions')
    area.collisions.reparentTo(area)
    area.buildSpheres = []
    area.namedAreas = {}
    area.uniqueNum = 0
    return area


class AnimCycleTests(unittest.TestCase):

    def makePadresIsland(self, islandLowLod=None):
        island = DistributedIsland.__new__(DistributedIsland)
        island.uniqueId = '1142018473.22dxschafe'
        island.geom = NodePath('island-geom')
        island.islandLowLod = islandLowLod
        island.volcanoEffect = NodePath('volcano-effect')
        island.startPadresBasicEffects = Mock()
        island.startPadresAdvancedEffects = Mock()
        island.stopPadresAdvancedEffects = Mock()
        return island

    def test_padres_incoming_teleport_skips_missing_far_parent_then_uses_near_parent(self):
        island = self.makePadresIsland()

        DistributedIsland.updateCustomEffects(island, 3)
        self.assertTrue(island.volcanoEffect.getParent().isEmpty())

        DistributedIsland.updateCustomEffects(island, 0)

        self.assertEqual(island.volcanoEffect.getParent(), island.geom)
        self.assertEqual(island.volcanoEffect.getPos(), Vec3(-40, 75, 600))
        island.startPadresAdvancedEffects.assert_called_once_with()
        island.stopPadresAdvancedEffects.assert_called_once_with()

    def test_padres_far_effect_uses_loaded_low_lod_and_ignores_empty_parent(self):
        lowLod = NodePath('island-low-lod')
        island = self.makePadresIsland(lowLod)

        DistributedIsland.updateCustomEffects(island, 0)
        self.assertEqual(island.volcanoEffect.getParent(), island.geom)

        DistributedIsland.updateCustomEffects(island, 3)

        self.assertEqual(island.volcanoEffect.getParent(), lowLod)
        self.assertEqual(island.volcanoEffect.getPos(), Vec3(-40, 75, 600))
        island.stopPadresAdvancedEffects.assert_called_once_with()

        island.islandLowLod = NodePath()
        DistributedIsland.updateCustomEffects(island, 3)

        self.assertEqual(island.volcanoEffect.getParent(), lowLod)

    def test_island_teleport_through_level_three_skips_low_lod_load(self):
        island = DistributedIsland.__new__(DistributedIsland)
        island._zoneLevelTransitionTarget = 0
        island.allEnabled = True
        island.loadIslandLowLod = Mock()
        island.showName = Mock()
        island.updateCustomEffects = Mock()

        DistributedIsland.loadZoneLevel(island, 3)

        self.assertFalse(island.allEnabled)
        island.loadIslandLowLod.assert_not_called()
        island.showName.assert_called_once_with()

    def test_outer_teleport_cleans_terrain_without_loading_low_lod(self):
        island = DistributedIsland.__new__(DistributedIsland)
        island.outerSphere = 3
        island._zoneLevelTransitionTarget = 4
        for method in ('showName', 'removeFromOceanSeapatch',
                       'setIslandWaterParameters', 'cleanupTerrain',
                       'loadIslandLowLod', 'updateCustomEffects'):
            setattr(island, method, Mock())

        DistributedIsland.unloadZoneLevel(island, 2)

        island.removeFromOceanSeapatch.assert_called_once_with()
        island.setIslandWaterParameters.assert_called_once_with(False)
        island.cleanupTerrain.assert_called_once_with()
        island.loadIslandLowLod.assert_not_called()

    def test_unload_clears_anims_so_reentry_reloads_bundles(self):
        area = makeArea()
        fakeLoader = Mock()

        def makeAnim():
            anim = Mock()
            anim.isEmpty.return_value = False
            anim.getParent.return_value = None
            return anim

        fakeLoader.loadModel.side_effect = lambda name: makeAnim()
        actor = SimpleNamespace(getName=lambda: 'tree', renamePartBundles=Mock())

        with patch.object(builtins, 'loader', fakeLoader, create=True), \
                patch.object(clientAreaModule, 'base', makeFakeBase(), create=True):
            ClientArea.setupUniqueActor(area, actor, 'palm_sway')
            firstAnim = area.anims['palm_sway'][0]
            self.assertEqual(fakeLoader.loadModel.call_count, 1)

            # unload: bundles are detached by the caller afterwards
            ClientArea.unloadZoneObjects(area)
            self.assertEqual(area.anims, {})
            area.animNode.get_children().detach()

            # re-entry must load and parent a fresh bundle, not reuse
            # the detached one (which autoBind cannot find under self)
            ClientArea.setupUniqueActor(area, actor, 'palm_sway')
            self.assertEqual(fakeLoader.loadModel.call_count, 2)
            secondAnim = area.anims['palm_sway'][0]
            self.assertIsNot(secondAnim, firstAnim)
            secondAnim.reparentTo.assert_called_with(area.animNode)


class SphereSweepTests(unittest.TestCase):

    def test_unload_removes_tracked_spheres_and_listeners(self):
        area = makeArea()
        owner = Mock()
        eventNode = area.collisions.attachNewNode(CollisionNode('dock-123'))
        locationNode = area.collisions.attachNewNode(CollisionNode('locSphere-1'))
        area.namedAreas['loc-uid'] = (1, 2, 3)
        area.buildSpheres = [
            (eventNode, 'dock-123', owner, None),
            (locationNode, 'locSphere-1', None, 'loc-uid'),
        ]

        with patch.object(clientAreaModule, 'base', makeFakeBase(), create=True):
            ClientArea.unloadZoneObjects(area)

        self.assertTrue(eventNode.isEmpty())
        self.assertTrue(locationNode.isEmpty())
        owner.ignore.assert_any_call('enterdock-123')
        owner.ignore.assert_any_call('exitdock-123')
        self.assertEqual(area.buildSpheres, [])
        self.assertNotIn('loc-uid', area.namedAreas)
        self.assertEqual(area.collisions.getNumChildren(), 0)

    def test_unload_with_disk_cache_on_leaves_spheres_alone(self):
        # cache-on behavior is the pre-existing one: restored sphere
        # copies rely on the original build's listeners and namedAreas
        # entries, so unload must not unregister them...
        area = makeArea()
        owner = Mock()
        eventNode = area.collisions.attachNewNode(CollisionNode('dock-123'))
        locationNode = area.collisions.attachNewNode(CollisionNode('locSphere-1'))
        area.namedAreas['loc-uid'] = (1, 2, 3)
        area.buildSpheres = [
            (eventNode, 'dock-123', owner, None),
            (locationNode, 'locSphere-1', None, 'loc-uid'),
        ]
        cacheOnBase = SimpleNamespace(
            config=SimpleNamespace(GetBool=lambda key, default=0: True))

        with patch.object(clientAreaModule, 'base', cacheOnBase, create=True):
            ClientArea.unloadZoneObjects(area)

        self.assertFalse(eventNode.isEmpty())
        self.assertFalse(locationNode.isEmpty())
        owner.ignore.assert_not_called()
        self.assertIn('loc-uid', area.namedAreas)
        self.assertEqual(area.buildSpheres, [])


class BlockerResetTests(unittest.TestCase):

    def makeGameArea(self):
        area = DistributedGameArea.__new__(DistributedGameArea)
        area.blockerColls = [NodePath('stale-blocker')]
        area.accept = Mock()
        return area

    def test_init_blockers_replaces_previous_generation(self):
        area = self.makeGameArea()
        geom = NodePath('geom')
        for name in ('blocker_0', 'blocker_1'):
            geom.attachNewNode(CollisionNode(name))

        with patch.object(gameAreaModule, 'base', makeFakeBase(), create=True):
            area.initBlockers(geom)
            self.assertEqual(len(area.blockerColls), 2)
            area.initBlockers(geom)
            self.assertEqual(len(area.blockerColls), 2)

            # an empty probe must not drop the live generation
            area.initBlockers(NodePath('empty'))
            self.assertEqual(len(area.blockerColls), 2)


class FakeRecord:
    def __init__(self, node):
        self._node = node

    def hasData(self):
        return True

    def getData(self):
        return self._node


def makeCacheIsland(collisionChildren):
    island = DistributedIsland.__new__(DistributedIsland)
    NodePath.__init__(island, 'island')
    island.doId = 42
    island.cr = SimpleNamespace(activeWorld=Mock())
    island.buildSpheres = []
    island.collisions = NodePath('collisions')
    island.collisions.reparentTo(island)
    for attr in ('staticGridRoot', 'largeObjectsHigh', 'largeObjectsLow',
                 'animNode', 'allDetails'):
        node = NodePath(attr)
        node.reparentTo(island)
        setattr(island, attr, node)

    core = NodePath('core')
    collisions = NodePath('collisions')
    collisions.reparentTo(core)
    for child in collisionChildren:
        child.reparentTo(collisions)

    def recordWithChildren(name, count):
        root = NodePath(name)
        for i in range(count):
            NodePath('%s-child%d' % (name, i)).reparentTo(root)
        return FakeRecord(root.node())

    island.getCoreCache = Mock(return_value=FakeRecord(core.node()))
    island.getGridCache = Mock(return_value=recordWithChildren('grid', 1))
    large = NodePath('large')
    high = NodePath('high')
    high.reparentTo(large)
    NodePath('highGeom').reparentTo(high)
    low = NodePath('low')
    low.reparentTo(large)
    NodePath('lowGeom').reparentTo(low)
    island.getLargeObjectsCache = Mock(return_value=FakeRecord(large.node()))
    island.getAnimCache = Mock(return_value=recordWithChildren('anims', 1))
    return island


class CacheRestoreTests(unittest.TestCase):

    def runRestore(self, island):
        fakeBase = SimpleNamespace(
            config=SimpleNamespace(GetBool=lambda key, default=0: True),
            bamCache=Mock(),
            farCull=NodePath(PlaneNode('farCull', Plane(Vec3(0, 0, -1), Point3(0, 0, 0)))))
        with patch.object(islandModule, 'base', fakeBase, create=True):
            island.retrieveCacheData()

    def test_restore_with_no_spheres_restores_everything(self):
        island = makeCacheIsland([])
        self.runRestore(island)
        self.assertEqual(island.buildSpheres, [])
        self.assertEqual(island.staticGridRoot.getNumChildren(), 1)
        self.assertEqual(island.largeObjectsHigh.getNumChildren(), 1)
        self.assertEqual(island.animNode.getNumChildren(), 1)

    def test_restore_with_spheres_registers_nothing(self):
        # cache-on restore is exactly the upstream behavior: sphere
        # copies land under the restored collisions root and nothing
        # is tracked or unregistered by the restore itself...
        locationNode = NodePath(CollisionNode('locSphere-9'))
        locationNode.setTag('uid', 'loc-uid-9')
        eventNode = NodePath(CollisionNode('dock-123'))
        island = makeCacheIsland([locationNode, eventNode])

        self.runRestore(island)

        self.assertEqual(island.buildSpheres, [])
        self.assertEqual(island.staticGridRoot.getNumChildren(), 1)
        self.assertEqual(island.largeObjectsHigh.getNumChildren(), 1)
        self.assertEqual(island.animNode.getNumChildren(), 1)
        self.assertEqual(island.collisions.getNumChildren(), 2)


if __name__ == '__main__':
    unittest.main()
