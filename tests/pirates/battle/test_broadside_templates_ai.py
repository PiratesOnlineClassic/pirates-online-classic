import unittest

from panda3d.core import (BitMask32, CollisionNode, CollisionSegment,
                          CollisionTraverser, NodePath, Point3)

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
        from pirates.shipparts.HullDNA import HullDict
        from pirates.ship import ShipGlobals
        from pirates.battle.DistributedShipBroadsideAI import _loadShipModel
        model_class = next(iter(HullDict), None)
        if not model_class or not os.path.isdir('../resources'):
            self.skipTest('BAM resources are unavailable')
        model = _loadShipModel(model_class, 'collision')
        if model is None:
            self.skipTest('BAM hull is unavailable')
        self.assertIsNotNone(_BroadsideShot._collisionTemplate(model, ShipGlobals.SeaLevel))


if __name__ == '__main__':
    unittest.main()
