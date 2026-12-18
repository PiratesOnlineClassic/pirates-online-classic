import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from panda3d.core import NodePath, loadPrcFile, loadPrcFileData

loadPrcFile('config/general.prc')
loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

# the client island stack must be imported through LocalPirate first
# (the same order the game uses; importing it directly is circular)...
from pirates.pirate.LocalPirate import LocalPirate  # noqa: F401
from pirates.world import DistributedIsland as islandModule
from pirates.world.DistributedIsland import DistributedIsland


class FakeAvatar(NodePath):

    def __init__(self):
        NodePath.__init__(self, 'avatar')
        self.questStep = None


def makeIsland():
    island = DistributedIsland.__new__(DistributedIsland)
    NodePath.__init__(island, 'island')
    island.doId = 42
    island.uniqueId = 'test-island'
    island.playerBarrierNP = None
    island.loadZoneObjects = Mock()
    island.loadIslandParts = Mock()
    island.worldCreator = SimpleNamespace(
        getFilelistByUid=Mock(return_value=set()))

    for attr in ('largeObjectsHigh', 'largeObjectsLow', 'animNode',
                 'staticGridRoot', 'allDetails', 'nametag3d', 'geom'):
        node = NodePath(attr)
        node.reparentTo(island)
        setattr(island, attr, node)

    sphere = NodePath('sphere')
    sphere.reparentTo(island)
    island.zoneSphere = [sphere]

    caches = {}
    for name in ('getCoreCache', 'getGridCache', 'getLargeObjectsCache',
                 'getAnimCache', 'getIslandCache'):
        caches[name] = Mock(name=name)
        setattr(island, name, Mock(return_value=caches[name]))

    return island, caches


class IslandBamCacheTests(unittest.TestCase):

    def runBuilds(self, diskCache):
        island, caches = makeIsland()
        fakeBase = SimpleNamespace(
            config=SimpleNamespace(GetBool=lambda key, default=0: diskCache),
            bamCache=Mock())
        fakeAvatar = FakeAvatar()

        with patch.object(islandModule, 'base', fakeBase, create=True), \
                patch.object(islandModule, 'localAvatar', fakeAvatar, create=True):
            island.buildCacheData()
            island.buildIslandTerrain()

        return island, caches, fakeBase.bamCache

    def test_no_bam_cache_access_when_disk_cache_is_disabled(self):
        island, caches, bamCache = self.runBuilds(False)

        bamCache.store.assert_not_called()
        # records are not even looked up or filled when the disk
        # cache is off...
        for name in ('getCoreCache', 'getGridCache', 'getLargeObjectsCache',
                     'getAnimCache', 'getIslandCache'):
            getattr(island, name).assert_not_called()
        for cache in caches.values():
            cache.setData.assert_not_called()

    def test_bam_cache_writes_when_disk_cache_is_enabled(self):
        island, caches, bamCache = self.runBuilds(True)

        stored = [call.args[0] for call in bamCache.store.call_args_list]
        self.assertEqual(stored, [
            caches['getLargeObjectsCache'], caches['getGridCache'],
            caches['getAnimCache'], caches['getCoreCache'],
            caches['getIslandCache']])

    def test_build_does_not_look_up_unused_dependencies(self):
        island, caches, bamCache = self.runBuilds(False)
        island.worldCreator.getFilelistByUid.assert_not_called()

    def test_cache_disabled_does_not_isolate_scene_nodes(self):
        island, _, _ = self.runBuilds(False)
        self.assertEqual(island.getParent(), NodePath())
        for name in ('largeObjectsHigh', 'largeObjectsLow', 'animNode',
                     'staticGridRoot', 'allDetails', 'nametag3d', 'geom'):
            self.assertEqual(getattr(island, name).getParent(), island)

    def test_repeat_lookup_reuses_warm_record_for_same_bam_cache(self):
        island, _ = makeIsland()
        del island.getCoreCache
        island.name = 'Cache Test Island'
        fakeCache = Mock()
        record = Mock()
        record.hasData.return_value = True
        fakeCache.lookup.return_value = record
        fakeBase = SimpleNamespace(
            bamCache=fakeCache,
            launcher=SimpleNamespace(ServerVersion='test-version'),
            gridDetail='high')

        with patch.object(islandModule, 'base', fakeBase, create=True):
            first = island.getCoreCache()
            second = island.getCoreCache()

        self.assertIs(first, record)
        self.assertIs(second, record)
        fakeCache.lookup.assert_called_once()

    def test_repeat_cold_miss_does_not_retain_empty_record(self):
        island, _ = makeIsland()
        del island.getCoreCache
        island.name = 'Cold Cache Test Island'
        fakeCache = Mock()
        record = Mock()
        record.hasData.return_value = False
        fakeCache.lookup.return_value = record
        fakeBase = SimpleNamespace(
            bamCache=fakeCache,
            launcher=SimpleNamespace(ServerVersion='test-version'),
            gridDetail='high')

        with patch.object(islandModule, 'base', fakeBase, create=True):
            first = island.getCoreCache()
            second = island.getCoreCache()

        self.assertIs(first, record)
        self.assertIs(second, record)
        self.assertEqual(fakeCache.lookup.call_count, 2)


if __name__ == '__main__':
    unittest.main()
