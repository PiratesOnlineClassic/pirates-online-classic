import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from tests.pirates.pirate.test_player_pirate_ai import makePlayer  # noqa: F401
from panda3d.core import Point3, TextNode
from direct.distributed.DistributedCartesianGrid import DistributedCartesianGrid
from direct.distributed.DoInterestManager import DoInterestManager
from direct.distributed.PyDatagram import PyDatagram
from direct.distributed.PyDatagramIterator import PyDatagramIterator
from direct.showbase.DirectObject import DirectObject

with patch.object(builtins.loader, 'loadModel', MagicMock()), \
        patch.object(builtins.loader, 'loadFont', Mock(return_value=TextNode.getDefaultFont())):
    from pirates.pirate import LocalPirate  # noqa: F401
    from pirates.instance import DistributedTeleportMgr as teleportModule
    from pirates.piratesbase import LoadingScreen as loadingModule


class ShipTeleportClientTests(unittest.TestCase):

    def setUp(self):
        interests = patch.object(DoInterestManager, '_interests', {})
        interests.start()
        self.addCleanup(interests.stop)
        self.cr = DoInterestManager()
        self.cr.getGameDoId = lambda: 900
        self.cr.getVerbose = lambda: False
        self.cr._sendAddInterest = Mock()
        self.cr._sendRemoveInterest = Mock()
        self.cr.noNewInterests = lambda: False
        self.cr.StopVisibilityEvent = 'test-ship-stop-visibility'
        self.addCleanup(self.cr.ignoreAll)
        self.addCleanup(self.cr.cleanupWaitAllInterestsComplete)
        self.grid = DistributedCartesianGrid(self.cr)
        self.grid.doId = 900
        self.grid.gridSize = 100
        self.grid.cellWidth = 100
        self.grid.startingZone = 1000
        self.grid.turnOn()
        self.addCleanup(self.grid.stopProcessVisibility)
        self.addCleanup(self.grid.removeNode)
        self.avatar = Mock()
        self.avatar.gameFSM.state = 'LandRoam'
        self.avatar.isDisabled.return_value = False
        self.avatar.getPos.return_value = Point3(0, 0, 0)
        self.avatar.getParentObj.return_value = None
        self.avatar.placeOnShip.side_effect = lambda ship: self.grid.startProcessVisibility(self.avatar)
        self.ship = Mock(spec=teleportModule.DistributedShip.DistributedShip, gameFSM=Mock())
        self.ship.gameFSM.getCurrentOrNextState.return_value = 'Docked'
        self.ship.getParentObj.return_value = self.grid
        self.mainBuiltCallbacks = []
        self.ship.registerMainBuiltFunction.side_effect = (
            lambda function, extraArgs=[]: self.mainBuiltCallbacks.append((function, extraArgs)))
        self.cr.doId2do = {800: self.ship}
        self.loading = DirectObject()
        self.loading.state = True
        self.loading.hide = Mock(side_effect=lambda: setattr(self.loading, 'state', False))
        self.loading.scheduleHide = lambda event: loadingModule.LoadingScreen.scheduleHide(self.loading, event)
        self.cr.loadingScreen = self.loading
        self.addCleanup(self.loading.ignoreAll)
        self.base = SimpleNamespace(cr=self.cr, setLocationCode=Mock())
        for module in (teleportModule, loadingModule):
            patcher = patch.object(module, 'base', self.base, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        avatarPatch = patch.object(teleportModule, 'localAvatar', self.avatar, create=True)
        avatarPatch.start()
        self.addCleanup(avatarPatch.stop)
        self.manager = teleportModule.DistributedTeleportMgr(self.cr)
        self.manager.doId = 700
        self.manager.localTeleportId = 800
        self.manager.localTeleportingObj = self.avatar
        self.addCleanup(self.manager.ignoreAll)

    def finishMainBuild(self):
        for function, args in self.mainBuiltCallbacks:
            function(*args)

    def completeGridInterest(self):
        handle = self.grid.gridVisContext.asInt()
        datagram = PyDatagram()
        datagram.addUint32(self.cr._interests[handle].context)
        datagram.addUint16(handle)
        self.cr.handleInterestDoneMessage(PyDatagramIterator(datagram))
        for _ in range(12):
            builtins.taskMgr.step()

    def test_ship_moving_cells_during_boarding_does_not_strand_loading(self):
        self.manager._localTeleportToIdInterestComplete()
        self.avatar.placeOnShip.assert_not_called()
        self.finishMainBuild()
        self.avatar.placeOnShip.assert_called_once_with(self.ship)
        self.assertTrue(self.loading.state)

        # Initial smoothing can move a newly deployed ship into another cell
        # before its first visibility interest completes.
        self.avatar.getPos.return_value = Point3(200, 0, 0)
        self.grid.processVisibility(None)
        self.assertNotIn(self.grid.uniqueName('visibility'),
            self.cr._interests[self.grid.gridVisContext.asInt()].events)
        self.completeGridInterest()
        self.assertFalse(self.loading.state)
        self.assertIsNone(self.manager.localTeleportId)

    def test_stationary_ship_waits_for_main_build_and_ocean_interest(self):
        self.manager._localTeleportToIdInterestComplete()
        self.assertTrue(self.loading.state)
        self.finishMainBuild()
        self.assertTrue(self.loading.state)
        self.completeGridInterest()
        self.assertFalse(self.loading.state)


class ShipControlsCleanupTests(unittest.TestCase):

    def setUp(self):
        shipModule = teleportModule.DistributedShip
        self.avatar = Mock()
        self.avatar.cameraFSM.getOrbitCamera.return_value.getSubject.return_value = None
        self.avatar.currentWeaponId = 101
        self.worldGrid = SimpleNamespace(visAvatar=None)
        base = SimpleNamespace(
            cr=SimpleNamespace(activeWorld=SimpleNamespace(worldGrid=self.worldGrid)),
            localAvatar=self.avatar)
        self.base = base
        for name, value in (('base', base), ('localAvatar', self.avatar)):
            patcher = patch.object(shipModule, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.disableShipControls = shipModule.DistributedShip.disableShipControls
        self.ship = SimpleNamespace(controlManager=None, notify=Mock())
        self.worldGrid.visAvatar = self.ship

    def assertAvatarControlsRestored(self):
        self.avatar.controlManager.enable.assert_called_once_with()
        self.avatar.controlManager.use.assert_called_once_with('walk', self.avatar)
        self.avatar.startListenAutoRun.assert_called_once_with()
        self.assertIs(self.worldGrid.visAvatar, self.avatar)
        self.avatar.guiMgr.combatTray.skillTray.hideSkillTray.assert_called_once_with()
        self.avatar.guiMgr.combatTray.initCombatTray.assert_called_once_with(101)

    def test_ship_deleted_after_control_manager_is_removed(self):
        self.disableShipControls(self.ship)
        self.assertAvatarControlsRestored()

    def test_active_ship_controls_are_disabled_before_restoring_avatar(self):
        self.ship.controlManager = Mock()
        self.disableShipControls(self.ship)
        self.ship.controlManager.currentControls.disableAvatarControls.assert_called_once_with()
        self.ship.controlManager.disable.assert_called_once_with()
        self.assertAvatarControlsRestored()

    def test_teardown_without_active_world_grid_still_restores_avatar_controls(self):
        self.worldGrid.visAvatar = self.ship
        self.base.cr.activeWorld = SimpleNamespace()

        self.disableShipControls(self.ship)

        self.avatar.controlManager.enable.assert_called_once_with()
        self.avatar.controlManager.use.assert_called_once_with('walk', self.avatar)
        self.avatar.startListenAutoRun.assert_called_once_with()
        self.avatar.guiMgr.combatTray.skillTray.hideSkillTray.assert_called_once_with()
        self.avatar.guiMgr.combatTray.initCombatTray.assert_called_once_with(101)

    def test_teardown_does_not_claim_a_grid_owned_by_another_object(self):
        existingOwner = object()
        self.worldGrid.visAvatar = existingOwner

        self.disableShipControls(self.ship)

        self.assertIs(self.worldGrid.visAvatar, existingOwner)
        self.avatar.controlManager.enable.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
