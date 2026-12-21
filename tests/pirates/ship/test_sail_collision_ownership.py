import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from panda3d.core import BamFile, Filename, NodePath, RenderState
from direct.actor.Actor import Actor

from tests.pirates.ship.test_ship_ai import _TaskPatchedTestCase

from pirates.shipparts import Sail as sailModule


class BamFakeLoader:
    """loadModel/loadModelCopy stand-in backed by real BAM files (some
    suites stub the Loader methods at import time). loadModel mimics the
    ModelPool: the same node object per name; loadModelCopy copies it."""

    def __init__(self):
        self._pool = {}

    def loadModelCopy(self, name):
        return NodePath(self.loadModel(name).node().copySubgraph())

    def loadModel(self, name, **kwargs):
        if name not in self._pool:
            self._pool[name] = self._load(name)

        return self._pool[name]

    def _load(self, name):
        path = '../resources/phase_3/' + name + '.bam'
        bam = BamFile()
        assert bam.openRead(Filename(path)), name
        try:
            return NodePath(bam.readNode())
        finally:
            bam.close()


class SailCollisionOwnershipTests(_TaskPatchedTestCase):
    """Two sails on the same mast type/posIndex must own independent
    collision nodes (loader.loadModel used to return the pooled node,
    which the second sail stole from the first)."""

    def setUp(self):
        super().setUp()
        self._oldLoader = getattr(sailModule, 'loader', None)
        sailModule.loader = BamFakeLoader()
        sailModule.loader.loadModelCopy = Mock(wraps=sailModule.loader.loadModelCopy)
        sailModule._getSailCollisionTemplate.cache_clear()
        self.addCleanup(sailModule.clearSailTemplates)
        self.addCleanup(self._restoreLoader)

    def _restoreLoader(self):
        if self._oldLoader is None:
            delattr(sailModule, 'loader')
        else:
            sailModule.loader = self._oldLoader

    def makeSail(self, doId):
        sail = sailModule.Sail.__new__(sailModule.Sail)
        NodePath.__init__(sail, 'sail')
        sail.collisions = None
        sail.prop = NodePath('prop')
        sail.prop.attachNewNode('child')
        sail.propCollisions = sail.attachNewNode('propCollisions')
        sail.dna = SimpleNamespace(sailType=1, posIndex=0)
        sail.currPrefix = 'models/char/mainmast_square_'
        sail.doId = doId
        sail.shipId = 777
        sail.sailFSM = None
        sail.addTargetableCollision = Mock()
        sail.setTargetBitmask = Mock()
        return sail

    def test_each_sail_owns_its_collision_node(self):
        first = self.makeSail(101)
        second = self.makeSail(102)
        first.loadCollisions()
        second.loadCollisions()

        sailModule.loader.loadModelCopy.assert_called_once_with(
            'models/char/mainmast_square_zero_coll_sail_0')
        self.assertIsNot(first.collisions, second.collisions)
        self.assertEqual(first.collisions.getParent(), first.propCollisions)
        self.assertEqual(second.collisions.getParent(), second.propCollisions)

        firstColl = first.collisions.find('**/collision*')
        secondColl = second.collisions.find('**/collision*')
        self.assertEqual(firstColl.getTag('propId'), '101')
        self.assertEqual(secondColl.getTag('propId'), '102')

        # unloading the first sail must not disturb the second
        first.unloadCollisions()
        self.assertEqual(second.collisions.getParent(), second.propCollisions)
        self.assertFalse(second.collisions.isEmpty())


    def test_tied_sail_does_not_create_then_discard_collisions(self):
        sail = self.makeSail(101)
        sail.clearTargetableCollisions()
        del sail.addTargetableCollision
        sail.sailFSM = SimpleNamespace(state='TiedUp')
        with patch.object(sailModule, 'config', SimpleNamespace(GetBool=lambda *a: False), create=True):
            sail.loadCollisions()
            sailModule.loader.loadModelCopy.assert_not_called()
            self.assertIsNone(sail.collisions)
            sail.sailFSM.state = 'Idle'
            sail.loadCollisions()
            self.assertTrue(sail.getTargetableCollisions())
            count = len(sail.getTargetableCollisions())
            sail.unloadCollisions()
            self.assertFalse(sail.getTargetableCollisions())
            sail.loadCollisions()
            self.assertEqual(len(sail.getTargetableCollisions()), count)
            sailModule.loader.loadModelCopy.assert_called_once()


    def test_prepared_sail_copies_own_animation_and_damage_state(self):
        from pirates.piratesbase import PiratesGlobals
        prefix = 'models/char/mainmast_square_'
        # The warmup allows absent optional animations to retain their
        # original filename. This BAM-backed loader mimics okMissing.
        realLoad = sailModule.loader.loadModel
        def load(name, **kwargs):
            if kwargs.get('okMissing') and not Filename('../resources/phase_3/' + name + '.bam').exists():
                return None
            return realLoad(name, **kwargs)
        sailModule.loader.loadModel = load
        sailModule.clearSailTemplates()
        template = sailModule._getPreparedSailActor(prefix, 'sail_0', PiratesGlobals.PLAYER_TEAM, 0)
        first, second = Actor(), Actor()
        try:
            first.copyActor(template, 1)
            second.copyActor(template, 1)
            self.assertNotEqual(first.getPartBundle('modelRoot'), second.getPartBundle('modelRoot'))
            firstControl = first.getAnimControls('Idle', partName='mast', allowAsyncBind=False)[0]
            secondControl = second.getAnimControls('Idle', partName='mast', allowAsyncBind=False)[0]
            self.assertNotEqual(firstControl, secondControl)
            firstControl.pose(0)
            secondControl.pose(3)
            self.assertEqual(firstControl.getFrame(), 0)
            self.assertEqual(secondControl.getFrame(), 3)
            firstGeom = first.find('**/+GeomNode').node()
            secondGeom = second.find('**/+GeomNode').node()
            templateGeom = template.find('**/+GeomNode').node()
            original = secondGeom.getGeomState(0)
            firstGeom.setGeomState(0, RenderState.makeEmpty())
            self.assertNotEqual(firstGeom, secondGeom)
            self.assertEqual(secondGeom.getGeomState(0), original)
            self.assertEqual(templateGeom.getGeomState(0), original)
            first.cleanup()
            self.assertEqual(secondControl.getFrame(), 3)
            self.assertFalse(second.find('**/+GeomNode').isEmpty())
            self.assertIs(template, sailModule._getPreparedSailActor(prefix, 'sail_0', PiratesGlobals.PLAYER_TEAM, 0))
        finally:
            first.cleanup()
            second.cleanup()


if __name__ == '__main__':
    unittest.main()
