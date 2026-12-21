import builtins
from types import SimpleNamespace
import unittest

from direct.directnotify.DirectNotifyGlobal import directNotify
from panda3d.core import (BitMask32, CollisionNode, CollisionSegment,
                          CollisionTraverser, NodePath, Point3, loadPrcFileData)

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

from pirates.battle.DistributedShipBroadsideAI import _BroadsideShot


class BroadsideTemplateTest(unittest.TestCase):
    def setUp(self):
        _BroadsideShot._broadsideCollisionTemplates.clear()

    def hull(self, name='hull'):
        root = NodePath(name)
        node = CollisionNode('collision_panel_test')
        node.addSolid(CollisionSegment(Point3(-1, 0, 0), Point3(1, 0, 0)))
        root.attachNewNode(node)
        return root

    def test_key_separates_waterline_and_models_and_lru_is_bounded(self):
        first, second = self.hull('first'), self.hull('second')
        a = _BroadsideShot._collisionTemplate(first, -2)
        b = _BroadsideShot._collisionTemplate(first, -3)
        c = _BroadsideShot._collisionTemplate(second, -2)
        self.assertIsNot(a, b)
        self.assertIsNot(a, c)
        for offset in range(_BroadsideShot._BroadsideTemplateLimit + 5):
            _BroadsideShot._collisionTemplate(self.hull(str(offset)), offset)
        self.assertLessEqual(len(_BroadsideShot._broadsideCollisionTemplates),
                             _BroadsideShot._BroadsideTemplateLimit)

    def test_instances_share_template_and_cleanup_is_independent(self):
        source = self.hull()
        template = _BroadsideShot._collisionTemplate(source, -2)
        one, two = NodePath('one'), NodePath('two')
        template.instanceTo(one)
        template.instanceTo(two)
        self.assertEqual(len(_BroadsideShot._broadsideCollisionTemplates), 1)
        one.removeNode()
        self.assertFalse(two.isEmpty())
        self.assertFalse(template.isEmpty())

    def test_real_bam_hull_when_resources_exist(self):
        import os
        from pirates.ship import ShipGlobals
        from pirates.battle.DistributedShipBroadsideAI import _loadShipModel
        if not os.path.isdir('../resources'):
            self.skipTest('BAM resources are unavailable')
        from panda3d.core import loadPrcFile
        for prc in ('config/general.prc', 'config/dev.prc'):
            if os.path.isfile(prc):
                loadPrcFile(prc)
        model_class = ShipGlobals.getModelClass(ShipGlobals.INTERCEPTORL1)
        model = _loadShipModel(model_class, 'collisions')
        self.assertIsNotNone(model)
        template = _BroadsideShot._collisionTemplate(
            model, ShipGlobals.WaterlineOffsets[model_class])
        self.assertFalse(template.isEmpty())
        self.assertTrue(_BroadsideShot.hasHullCollisions(template))


if __name__ == '__main__':
    unittest.main()
