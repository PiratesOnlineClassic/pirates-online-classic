from types import SimpleNamespace
from unittest.mock import Mock, patch

from panda3d.core import CardMaker, CollisionNode, CollisionSphere, ModelNode, NodePath, RenderState, Texture, TextureStage
from panda3d.fx import ProjectionScreen

from tests.pirates.ship.test_ship_ai import _TaskPatchedTestCase
from pirates.shipparts import SplattableObject as splattable
from pirates.ship import ShipGlobals


class PreparedHullGeometryTests(_TaskPatchedTestCase):

    def setUp(self):
        super().setUp()
        splattable.clearPreparedGeometry()
        self.addCleanup(splattable.clearPreparedGeometry)

    def makePart(self, color=1):
        part = splattable.SplattableObject.__new__(splattable.SplattableObject)
        NodePath.__init__(part, 'part')
        dna = {name: [] for name in splattable.ColorFields}
        dna['hullColorIndex'] = [color]
        part.dna = SimpleNamespace(modelClass=ShipGlobals.WARSHIPL1, **dna)
        part.ship = SimpleNamespace(highStatic=NodePath('high'), mediumStatic=NodePath('medium'),
                                    lowStatic=NodePath('low'))
        part.changeColor = Mock()
        part.panelsHigh = []
        part.panelsMed = []
        part.projScreens = {}
        part.projScreensNodePaths = {}
        part._preparedLods = set()
        part.holeLayer = TextureStage('holeLayer')
        part.blankTex = Texture('blank')
        return part

    def models(self):
        result = {}
        for lod in ('High', 'Medium', 'Low'):
            geom = NodePath('geom')
            static = NodePath('static')
            static.attachNewNode(CardMaker('static-card').generate())
            parent = geom.attachNewNode(ProjectionScreen('projection')) if lod == 'Medium' else geom
            panel = parent.attachNewNode(ModelNode('panel_High_0'))
            panel.attachNewNode(CardMaker('panel-card').generate())
            result['hull-geometry-' + lod] = (geom, static)
            if lod == 'Low':
                result['hull-geometry-' + lod] = (geom,)
        # Use the same filenames as ShipGlobals.
        return {k.replace('geometry-', 'geometry_'): v for k, v in result.items()}

    def test_material_recipe_reuses_prepared_geometry_but_damage_is_private(self):
        first = self.makePart()
        second = self.makePart()
        third = self.makePart(color=2)
        with patch.object(ShipGlobals, 'shipGeoms', self.models()):
            for lod in ('High', 'Medium', 'Low'):
                self.assertTrue(first.loadPreparedGeometry('hull', lod))
                self.assertTrue(second.loadPreparedGeometry('hull', lod))
                self.assertTrue(third.loadPreparedGeometry('hull', lod))
        self.assertTrue(first.hasPreparedGeometry())
        self.assertTrue(second.hasPreparedGeometry())
        self.assertEqual(len(splattable._preparedGeometry), 6)
        self.assertGreater(first.changeColor.call_count, 0)
        second.changeColor.assert_not_called()
        self.assertGreater(third.changeColor.call_count, 0)
        self.assertNotEqual(first.panelsMed[0].node(), second.panelsMed[0].node())
        self.assertNotEqual(first.projScreens[0], second.projScreens[0])
        other = second.panelsMed[0].getState()
        first.panelsMed[0].setState(RenderState.makeEmpty())
        self.assertEqual(second.panelsMed[0].getState(), other)
        self.assertNotEqual(int(first.holeLayer.this), int(second.holeLayer.this))

    def test_collision_template_copies_keep_tags_and_nodes_independent(self):
        source = NodePath('collisions')
        source.attachNewNode(CollisionNode('wall')).node().addSolid(CollisionSphere(0, 0, 0, 1))
        fakeLoader = Mock()
        fakeLoader.loadModelCopy.return_value = source
        with patch.object(splattable, 'loader', fakeLoader, create=True):
            first = splattable.copyHullCollisions('hull-collisions')
            second = splattable.copyHullCollisions('hull-collisions')
        fakeLoader.loadModelCopy.assert_called_once()
        firstWall = first.find('**/wall')
        secondWall = second.find('**/wall')
        firstWall.setTag('shipId', '1')
        secondWall.setTag('shipId', '2')
        self.assertNotEqual(firstWall.node(), secondWall.node())
        self.assertEqual(firstWall.getTag('shipId'), '1')
        self.assertEqual(source.find('**/wall').getTag('shipId'), '')
