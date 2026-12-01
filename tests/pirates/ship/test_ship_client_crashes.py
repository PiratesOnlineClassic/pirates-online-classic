import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from tests.pirates.pirate.test_player_pirate_ai import makePlayer  # noqa: F401
from panda3d.core import TextNode
from pirates.battle import WeaponGlobals

# test_ship_ai stubs out an empty WeaponGlobals table, which PVPGlobals reads on import...
with patch.object(builtins.loader, 'loadModel', MagicMock()), \
        patch.object(builtins.loader, 'loadFont', Mock(return_value=TextNode.getDefaultFont())), \
        patch.object(WeaponGlobals, 'getAttackHullHP', Mock(return_value=0)), \
        patch.object(WeaponGlobals, 'getAttackSailHP', Mock(return_value=0)):
    from pirates.ship.DistributedShip import DistributedShip
    from pirates.ship.DistributedFormation import DistributedFormation
    from pirates.pvp.SiegeManager import SiegeManager


class ShipWakeTests(unittest.TestCase):

    def makeShip(self):
        ship = DistributedShip.__new__(DistributedShip)
        ship.doId = 401004520
        ship.wake = None
        ship.getLocation = lambda: (401000019, 2509)
        return ship

    def test_create_wake_without_ocean_patch_is_skipped(self):
        # the ocean grid's water isn't set up yet, this used to raise via notify.error:
        for world in (None, SimpleNamespace(getWater=lambda: None)):
            cr = SimpleNamespace(activeWorld=world, wantSpecialEffects=True)
            with patch.object(builtins.base, 'cr', cr, create=True):
                ship = self.makeShip()
                ship.createWake()
                self.assertIsNone(ship.wake)


class FormationDisableTests(unittest.TestCase):

    def test_disable_while_formed_stops_smoothing_first(self):
        # a fleet sailing out of view is disabled while it is still smoothing,
        # DistributedSmoothNode.disable deletes the smoother stopSmooth needs:
        from direct.distributed.DistributedSmoothNode import DistributedSmoothNode

        formation = DistributedFormation.__new__(DistributedFormation)
        formation.doId = 100000262
        formation.cSphere = None
        formation.cSphereNodePath = None
        formation.smoothStarted = 1
        formation.smoother = Mock()
        formation.isLocal = lambda: False
        formation.taskName = lambda name: '%s-%d' % (name, formation.doId)

        def disable(node):
            del node.smoother

        with patch.object(DistributedSmoothNode, 'disable', disable):
            formation.disable()

        self.assertEqual(formation.smoothStarted, 0)


class SiegeManagerDeleteTests(unittest.TestCase):

    def makeManager(self, district):
        manager = SiegeManager.__new__(SiegeManager)
        manager._siegeTeamUpdater = Mock()
        manager._pvpTeamJoinable = {}
        manager._announcerInterest = None
        if district is not None:
            district.siegeManager = manager
        return manager

    def test_delete_after_district_is_gone(self):
        manager = self.makeManager(None)
        cr = SimpleNamespace(distributedDistrict=None)
        with patch.object(builtins.base, 'cr', cr, create=True), \
                patch('direct.distributed.DistributedObject.DistributedObject.delete'):
            manager.delete()

    def test_delete_clears_district_reference(self):
        district = SimpleNamespace()
        manager = self.makeManager(district)
        cr = SimpleNamespace(distributedDistrict=district)
        with patch.object(builtins.base, 'cr', cr, create=True), \
                patch('direct.distributed.DistributedObject.DistributedObject.delete'):
            manager.delete()
        self.assertFalse(hasattr(district, 'siegeManager'))
