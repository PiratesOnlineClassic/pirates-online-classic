import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from tests.pirates.pirate.test_player_pirate_ai import makePlayer  # noqa: F401
from panda3d.core import AmbientLight, LightAttrib, NodePath, TextNode
with patch.object(builtins.loader, 'loadModel', MagicMock()), \
        patch.object(builtins.loader, 'loadFont', Mock(return_value=TextNode.getDefaultFont())):
    from pirates.pirate import LocalPirate  # noqa: F401
    from pirates.world import DistributedGAInterior as interiorModule
    from pirates.world import DistributedGameArea as areaModule


class GameAreaLightingTests(unittest.TestCase):

    def setUp(self):
        self.scene = NodePath('scene')
        self.ambient = self.scene.attachNewNode(AmbientLight('ambient'))
        self.scene.setLight(self.ambient)
        self.tod = Mock()
        self.tod.request.side_effect = lambda state: self.scene.clearLight(self.ambient)
        self.tod.setEnvironment.side_effect = lambda environment: self.scene.setLight(self.ambient)
        self.avatar = SimpleNamespace(interior=None, guiMgr=Mock())
        self.base = SimpleNamespace(localAvatar=self.avatar, options=SimpleNamespace(terrain_detail_level=1),
            loader=Mock(), ambientMgr=Mock(), musicMgr=Mock())
        for module in (interiorModule, areaModule):
            patcher = patch.object(module, 'base', self.base, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        avatarPatch = patch.object(interiorModule, 'localAvatar', self.avatar, create=True)
        avatarPatch.start()
        self.addCleanup(avatarPatch.stop)
        effectsPatch = patch.object(areaModule.EnvironmentEffects, 'EnvironmentEffects', Mock())
        effectsPatch.start()
        self.addCleanup(effectsPatch.stop)
        self.addCleanup(self.scene.removeNode)

    def makeArea(self):
        area = interiorModule.DistributedGAInterior.__new__(interiorModule.DistributedGAInterior)
        NodePath.__init__(area, 'area')
        area.reparentTo(self.scene)
        area.doId = 100
        area.cr = SimpleNamespace(timeOfDayManager=self.tod, distributedDistrict=Mock())
        area.modelPath = 'models/buildings/tavern_interior'
        area.uniqueId = 'test-interior'
        area.envEffects = None
        area.staticGridRoot = NodePath('grid')
        area.geom = NodePath('geom')
        area.locatorNodes = NodePath('locators').findAllMatches('*')
        area.musicName = None
        for name in ('getParentObj', 'loadModel', 'setupLODs', 'enableFloors',
                'startProcessVisibility', 'loadZoneObjects', 'loadConnectors',
                'initBlockers', 'resumeSFX', 'addObjectToGrid', 'removeObjectFromGrid',
                'stopProcessVisibility', 'fadeOutAmbientSound'):
            setattr(area, name, Mock())
        self.addCleanup(area.removeNode)
        self.addCleanup(area.staticGridRoot.removeNode)
        self.addCleanup(area.geom.removeNode)
        return area

    def generateArea(self, area):
        with patch.object(areaModule.DistributedGameArea, 'announceGenerate'), \
                patch.object(interiorModule.DistributedCartesianGrid.DistributedCartesianGrid, 'announceGenerate'):
            area.announceGenerate()

    def enterArea(self, area):
        with patch.object(areaModule.DistributedGameArea, 'handleEnterGameArea'):
            area.handleEnterGameArea(None)

    def test_loading_an_inactive_interior_preserves_scene_lighting(self):
        area = self.makeArea()
        self.generateArea(area)
        self.assertTrue(self.scene.hasLight(self.ambient))
        self.tod.request.assert_not_called()

        self.enterArea(area)
        self.tod.request.assert_called_once_with('NoLighting')
        self.assertFalse(self.scene.hasLight(self.ambient))
        self.enterArea(area)
        self.tod.request.assert_called_once()

    def test_loading_another_interior_does_not_override_the_active_forest(self):
        forest = self.makeArea()
        forest.modelPath = 'models/jungles/jungle_b_zero'
        with patch.object(areaModule.ForestEffects, 'ForestEffects') as effects:
            self.enterArea(forest)
            effects.assert_called_once_with(forest, forest.modelPath)
            self.generateArea(self.makeArea())
        self.assertIs(self.avatar.interior, forest)
        self.tod.request.assert_not_called()
        self.assertTrue(self.scene.getAttrib(LightAttrib).hasOnLight(self.ambient))

    def test_leaving_an_inactive_interior_does_not_clear_the_active_area(self):
        active = self.makeArea()
        self.avatar.interior = active
        inactive = self.makeArea()
        with patch.object(areaModule.DistributedGameArea, 'handleExitGameArea'):
            inactive.handleExitGameArea(None)
        self.assertIs(self.avatar.interior, active)
        self.avatar.guiMgr.radarGui.unloadMap.assert_not_called()

    def test_leaving_the_active_interior_restores_outdoor_lighting(self):
        area = self.makeArea()
        self.enterArea(area)
        effects = area.envEffects
        with patch.object(areaModule.DistributedGameArea, 'handleExitGameArea'):
            area.handleExitGameArea(None)
        effects.delete.assert_called_once()
        self.assertIsNone(self.avatar.interior)
        self.assertIsNone(area.envEffects)
        self.tod.setEnvironment.assert_called_once_with(interiorModule.TODGlobals.ENV_DEFAULT)
        self.assertTrue(self.scene.hasLight(self.ambient))

    def test_door_locator_falls_back_to_first_door_then_interior(self):
        area = self.makeArea()
        with patch.object(area.notify, 'warning'):
            self.assertEqual(area._findDoorLocator(2), area)
        doorLeft = area.attachNewNode('door_left')
        self.assertEqual(area._findDoorLocator(2), doorLeft)
        locator = area.attachNewNode('door_locator_3')
        self.assertEqual(area._findDoorLocator(2), locator)

    def test_announce_generate_enables_floors_after_loading_zone_objects_once(self):
        area = self.makeArea()
        self.generateArea(area)
        area.enableFloors.assert_called_once_with()
        area.loadZoneObjects.assert_called_once_with(-1)

    def test_turn_off_disables_both_game_area_components(self):
        area = self.makeArea()
        with patch.object(areaModule.DistributedGameArea, 'turnOff') as gameAreaOff, \
                patch.object(interiorModule.DistributedCartesianGrid.DistributedCartesianGrid,
                    'turnOff') as gridOff, \
                patch.object(areaModule.DistributedGameArea, 'turnOn') as gameAreaOn, \
                patch.object(interiorModule.DistributedCartesianGrid.DistributedCartesianGrid,
                    'turnOn') as gridOn:
            area.turnOff()
        gameAreaOff.assert_called_once_with(area)
        gridOff.assert_called_once_with(area)
        gameAreaOn.assert_not_called()
        gridOn.assert_not_called()


if __name__ == '__main__':
    unittest.main()
