import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from panda3d.core import BamFile, Filename, NodePath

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

    def loadModel(self, name):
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


if __name__ == '__main__':
    unittest.main()
