import builtins
import unittest
from unittest.mock import Mock, patch

from panda3d.core import AnimBundle, AnimBundleNode, BamFile, CollisionNode, CollisionPolygon, CollisionSphere
from panda3d.core import Filename, NodePath, VirtualFileSystem, loadPrcFile, loadPrcFileData

loadPrcFile('config/general.prc')
loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

from tests import REPO_ROOT
loadPrcFileData('', 'model-path %s' %
                (REPO_ROOT.parent / 'resources' / 'phase_3').as_posix())

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

HAVE_RESOURCES = VirtualFileSystem.getGlobalPtr().exists(
    Filename('../resources/phase_3/models/shipparts/cannon_zero_collisions.bam'))

with patch.object(builtins.loader, 'loadFont', Mock()):
    from pirates.battle import Cannon as cannonModule
    from pirates.shipparts import Mast as mastModule
    from pirates.battle.Cannon import _copyCannonCollisions
    from pirates.shipparts.Mast import _copyMastCollisions
from pirates.ship import ShipGlobals


class BamFakeLoader:
    """loadModelCopy stand-in backed by real BAM files.

    Some suites replace Loader methods with mocks at import time, so this
    test cannot rely on the global loader; it only needs the copy semantics
    (a fresh copy of the model's subgraph per call), which is what the
    template helpers must match.
    """

    def __init__(self):
        self.calls = {}

    def loadModelCopy(self, name):
        self.calls[name] = self.calls.get(name, 0) + 1
        path = '../resources/phase_3/' + name + '.bam'
        bam = BamFile()
        assert bam.openRead(Filename(path)), name
        try:
            return NodePath(bam.readNode().copySubgraph())
        finally:
            bam.close()


def structure(nodePath):
    """(name, type, tags, masks, local transform, solids) tree."""
    node = nodePath.node()
    solids = []
    masks = None
    if isinstance(node, CollisionNode):
        masks = (node.getFromCollideMask(), node.getIntoCollideMask())
        for i in range(node.getNumSolids()):
            solid = node.getSolid(i)
            if isinstance(solid, CollisionPolygon):
                solids.append(('polygon', tuple(
                    solid.getPoint(j) for j in range(solid.getNumPoints()))))
            elif isinstance(solid, CollisionSphere):
                solids.append(('sphere', solid.getRadius()))
            else:
                solids.append((type(solid).__name__,))
    tags = tuple(sorted((key, node.getTag(key)) for key in node.getTagKeys()))
    return (nodePath.getName(), type(node).__name__,
            tags, masks,
            (nodePath.getPos(), nodePath.getHpr(), nodePath.getScale()),
            tuple(solids),
            tuple(structure(child) for child in nodePath.getChildren()))


@unittest.skipUnless(HAVE_RESOURCES, 'needs the game resources')
class CollisionTemplateTests(unittest.TestCase):

    def setUp(self):
        self.fakeLoader = BamFakeLoader()
        for module in (cannonModule, mastModule):
            setattr(module, 'loader', self.fakeLoader)
            self.addCleanup(delattr, module, 'loader')
        cannonModule._cannonCollTemplate = None
        mastModule._mastCollTemplates.clear()
        self.addCleanup(setattr, cannonModule, '_cannonCollTemplate', None)
        self.addCleanup(mastModule._mastCollTemplates.clear)

    def test_cannon_collision_copy_matches_load_model_copy(self):
        expected = self.fakeLoader.loadModelCopy(
            'models/shipparts/cannon_zero_collisions')
        actual = _copyCannonCollisions()
        self.assertEqual(structure(actual), structure(expected))
        # copies are independent: tagging one does not touch the template
        actual.find('**/+CollisionNode').setTag('testOnly', '1')
        again = _copyCannonCollisions()
        self.assertEqual(structure(again), structure(expected))

    def test_mast_collision_copy_matches_load_model_copy(self):
        prefix = 'models/char/mainmast_square_'
        expected = self.fakeLoader.loadModelCopy(prefix + 'zero_collisions')
        actual = _copyMastCollisions(prefix)
        self.assertEqual(structure(actual), structure(expected))
        # copies are independent: tagging one does not touch the template
        actual.find('**/+CollisionNode').setTag('testOnly', '1')
        again = _copyMastCollisions(prefix)
        self.assertEqual(structure(again), structure(expected))

    def test_templates_are_loaded_once(self):
        # one retained template per model, no matter how many copies:
        # the retention is bounded by the distinct collision models...
        for _ in range(3):
            _copyCannonCollisions()
        self.assertEqual(
            self.fakeLoader.calls['models/shipparts/cannon_zero_collisions'], 1)

        for _ in range(3):
            _copyMastCollisions('models/char/mainmast_square_')
        self.assertEqual(
            self.fakeLoader.calls['models/char/mainmast_square_zero_collisions'], 1)
        self.assertEqual(list(mastModule._mastCollTemplates),
                         ['models/char/mainmast_square_'])

    def test_template_is_never_handed_out_or_reparented(self):
        copy = _copyCannonCollisions()
        template = cannonModule._cannonCollTemplate
        self.assertIsNotNone(template)
        self.assertTrue(template.getParent().isEmpty())

        copy.reparentTo(NodePath('somewhere'))
        self.assertTrue(template.getParent().isEmpty())
        again = _copyCannonCollisions()
        self.assertEqual(structure(again), structure(
            self.fakeLoader.loadModelCopy(
                'models/shipparts/cannon_zero_collisions')))


class CannonIdlePreprocessTests(unittest.TestCase):

    def test_optional_idle_is_registered_only_when_the_asset_exists(self):
        name = 'models/shipparts/test_cannon'
        for exists in (False, True):
            with self.subTest(exists=exists):
                actor = Mock()
                resolve = Mock(return_value=exists)
                vfs = Mock()
                vfs.getGlobalPtr.return_value.resolveFilename = resolve
                idle = NodePath(AnimBundleNode('zero', AnimBundle('zero', 1, 1)))
                fakeLoader = Mock()
                fakeLoader.loadModel.return_value = idle
                with (
                    patch.object(ShipGlobals.Actor, 'Actor', return_value=actor),
                    patch.object(ShipGlobals, 'VirtualFileSystem', vfs),
                    patch.object(ShipGlobals, 'loader', fakeLoader, create=True),
                    patch.dict(ShipGlobals.shipGeoms, {}, clear=True),
                ):
                    ShipGlobals.preprocessCannon(name)
                    self.assertIs(ShipGlobals.shipGeoms[name], actor)

                resolve.assert_called_once()
                if exists:
                    fakeLoader.loadModel.assert_called_once()
                    actor.loadAnims.assert_called_once_with({'zero': idle}, lodName='all')
                else:
                    fakeLoader.loadModel.assert_not_called()
                    actor.loadAnims.assert_not_called()


if __name__ == '__main__':
    unittest.main()
