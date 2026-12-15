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

# the client area stack must be imported through LocalPirate first
# (the same order the game uses; importing it directly is circular)...
from pirates.pirate.LocalPirate import LocalPirate  # noqa: F401
from pirates.world import ClientArea as clientAreaModule
from pirates.world.ClientArea import ClientArea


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
    area.uniqueNum = 0
    return area


def makeFakeBase():
    return SimpleNamespace(
        config=SimpleNamespace(GetBool=lambda key, default=0: False))


class AnimCycleTests(unittest.TestCase):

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


if __name__ == '__main__':
    unittest.main()
