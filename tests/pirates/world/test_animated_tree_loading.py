import builtins
import unittest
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
from pirates.world.ClientArea import ClientArea


class FakeActor(NodePath):

    def __init__(self):
        NodePath.__init__(self, 'tree')
        self.lods = []
        self.loaded = []

    def hasLOD(self):
        return False

    def setLODNode(self):
        pass

    def addLOD(self, *args):
        self.lods.append(args)

    def loadModel(self, modelName, partName, lodName):
        self.loaded.append((modelName, lodName))


class AnimatedTreeLoadingTests(unittest.TestCase):

    def test_missing_tier_is_skipped_without_probe_copies(self):
        area = ClientArea.__new__(ClientArea)
        area.setupUniqueActor = Mock()
        obj = FakeActor()
        collNode = NodePath('coll')

        def fakeLoadModel(name, loaderOptions=None, okMissing=False):
            self.assertIsNotNone(loaderOptions)
            self.assertTrue(loaderOptions.getFlags() & 128)  # LFAllowInstance: pooled, no copy
            if '_med' in name:
                return None
            return NodePath('model')

        fakeLoader = Mock()
        fakeLoader.loadModel.side_effect = fakeLoadModel
        fakeLoader.loadModelCopy.return_value = collNode

        with patch.object(builtins, 'loader', fakeLoader, create=True):
            area.loadAnimatedTree(obj, 'models/vegetation/palm_trunk_hi', 'palm_sway', 'part')

        # hi tier and low tier load, med tier is skipped...
        self.assertEqual(obj.lods, [(1, 200, 0), (3, 1000, 400)])
        self.assertEqual([lod for _, lod in obj.loaded], ['1', '3'])
        # the discarded probe must not copy subgraphs; the collision
        # model copy at the end is the only loadModelCopy...
        copied = [c.args[0] for c in fakeLoader.loadModelCopy.call_args_list]
        self.assertEqual(len(copied), 1)
        self.assertIn('_zero_coll', copied[0])
        self.assertEqual(collNode.getParent(), obj)


if __name__ == '__main__':
    unittest.main()
