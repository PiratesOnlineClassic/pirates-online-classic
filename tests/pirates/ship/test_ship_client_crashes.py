import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from tests.pirates.pirate.test_player_pirate_ai import makePlayer  # noqa: F401
from direct.distributed.RelatedObjectMgr import RelatedObjectMgr
from panda3d.core import NodePath, TextNode
from pirates.battle import WeaponGlobals
from pirates.ship import ShipGlobals

# test_ship_ai stubs out an empty WeaponGlobals table, which PVPGlobals reads on import...
with patch.object(builtins.loader, 'loadModel', MagicMock()), \
        patch.object(builtins.loader, 'loadFont', Mock(return_value=TextNode.getDefaultFont())), \
        patch.object(WeaponGlobals, 'getAttackHullHP', Mock(return_value=0)), \
        patch.object(WeaponGlobals, 'getAttackSailHP', Mock(return_value=0)):
    from pirates.ship.DistributedShip import DistributedShip
    from pirates.ship.DistributedFormation import DistributedFormation
    from pirates.pvp.SiegeManager import SiegeManager
    from pirates.ship.DistributedShip import CachedShipData
    from pirates.shipparts.Sail import Sail
    from pirates.shipparts.DistributedSail import DistributedSail
    from pirates.shipparts.DistributedMast import DistributedMast
    from pirates.shipparts.DistributedShippart import DistributedShippart
    from pirates.battle.DistributedShipCannon import DistributedShipCannon
    from pirates.battle.DistributedShipBroadside import DistributedShipBroadside
    from pirates.shipparts.DistributedSteeringWheel import DistributedSteeringWheel


class ShipBoardingMovieTests(unittest.TestCase):

    def setUp(self):
        self.avatar = SimpleNamespace(doId=100, gameFSM=Mock())
        self.avatar.gameFSM.getCurrentOrNextState.return_value = 'LandRoam'
        self.fromShip = SimpleNamespace(doId=200)
        self.cr = SimpleNamespace(doId2do={100: self.avatar, 200: self.fromShip})
        self.cr.relatedObjectMgr = RelatedObjectMgr(self.cr)
        self.addCleanup(self.cr.relatedObjectMgr.destroy)
        self.ship = DistributedShip.__new__(DistributedShip)
        self.ship.doId = 300
        self.ship.cr = self.cr
        self.ship.pendingDoMovie = None

    def assertBoardingRequested(self, fromShip, mode, instant=0, elapsed=0.0):
        self.avatar.gameFSM.request.assert_called_once_with('ShipBoarding', [
            self.ship, fromShip, mode, instant, elapsed])

    def test_boarding_from_ship_uses_both_related_objects(self):
        with patch('pirates.ship.DistributedShip.globalClockDelta.localElapsedTime',
                return_value=1.5):
            self.ship.setMovie(ShipGlobals.SHIP_MOVIE_BOARD, 100, 200, 0, 123)
        self.assertBoardingRequested(self.fromShip, ShipGlobals.SHIP_BOARD_FROM_WALK,
            elapsed=1.5)

    def test_boarding_waits_for_the_source_ship(self):
        del self.cr.doId2do[200]
        self.ship.setMovie(ShipGlobals.SHIP_MOVIE_BOARD, 100, 200, 0, None)
        self.avatar.gameFSM.request.assert_not_called()

        self.cr.doId2do[200] = self.fromShip
        builtins.messenger.send('generate-200', [self.fromShip])
        self.assertBoardingRequested(self.fromShip, ShipGlobals.SHIP_BOARD_FROM_WALK)

    def test_boarding_waits_for_the_avatar(self):
        del self.cr.doId2do[100]
        self.ship.setMovie(ShipGlobals.SHIP_MOVIE_BOARD, 100, 200, 0, None)
        self.avatar.gameFSM.request.assert_not_called()

        self.cr.doId2do[100] = self.avatar
        builtins.messenger.send('generate-100', [self.avatar])
        self.assertBoardingRequested(self.fromShip, ShipGlobals.SHIP_BOARD_FROM_WALK)

    def test_timeout_with_missing_related_objects_does_not_board(self):
        for missingId in (100, 200):
            with self.subTest(missingId=missingId):
                missing = self.cr.doId2do.pop(missingId)
                with patch.object(builtins.taskMgr, 'doMethodLater') as schedule:
                    self.ship.setMovie(ShipGlobals.SHIP_MOVIE_BOARD, 100, 200, 0, None)
                callback = schedule.call_args.args[1]
                callback(*schedule.call_args.kwargs['extraArgs'])
                self.cr.doId2do[missingId] = missing
                self.avatar.gameFSM.request.assert_not_called()

    def test_boarding_from_water_keeps_single_object_callback(self):
        self.avatar.gameFSM.getCurrentOrNextState.return_value = 'WaterRoam'
        self.ship.setMovie(ShipGlobals.SHIP_MOVIE_BOARD, 100, 0, 1, None)
        self.assertBoardingRequested(None, ShipGlobals.SHIP_BOARD_FROM_SWIM, instant=1)

    def test_avatar_already_boarding_does_not_restart_the_movie(self):
        self.avatar.gameFSM.getCurrentOrNextState.return_value = 'ShipBoarding'
        self.ship.setMovie(ShipGlobals.SHIP_MOVIE_BOARD, 100, 200, 0, None)
        self.avatar.gameFSM.request.assert_not_called()


class FlushedShipPartTests(unittest.TestCase):
    # A ship is deleted (and it's models cached) before it's parts leave, the cache
    # can then delete the models while a part is still receiving field updates.

    def makeSail(self):
        sail = Sail.__new__(Sail)
        NodePath.__init__(sail, 'sail')
        sail.cr = None
        sail.sailTearSfx = ()
        sail.sailFSM = Mock()
        sail.SailAnimDict = {}
        sail.sailActor = Mock()
        sail.clearTargetableCollisions = Mock()
        return sail

    def flush(self, sails={}, masts={}):
        CachedShipData(0, None, None, None, masts, sails, {}, None, None, None, None, None,
                       None, None, None, None, None, None, None, None, None, Mock()).flush()

    def test_sail_anim_state_after_the_cache_is_flushed(self):
        part = DistributedSail.__new__(DistributedSail)
        part.prop = self.makeSail()
        self.flush(sails={0: {0: [part.prop, part]}})

        part.setAnimState('Rolldown')
        self.assertEqual(part.getAnimState(), 'Rolldown')
        self.assertIsNone(part.prop)

    def test_mast_break_after_the_cache_is_flushed(self):
        part = DistributedMast.__new__(DistributedMast)
        part.prop = Mock()
        self.flush(masts={0: [part.prop, part]})

        part.setBreakAnim(0, 1.0)
        part.playDeath(0)
        self.assertIsNone(part.prop)

    def test_flush_leaves_a_part_that_has_a_new_model(self):
        newProp = Mock()
        part = SimpleNamespace(prop=newProp)
        self.flush(masts={0: [Mock(), part]})
        self.assertIs(part.prop, newProp)

    def test_every_ship_part_waits_for_its_ship(self):
        for partClass in (DistributedShippart, DistributedSail, DistributedMast,
                          DistributedShipCannon, DistributedShipBroadside, DistributedSteeringWheel):
            self.assertTrue(partClass.requiresParentObj, partClass.__name__)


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


class ShipBadgeTests(unittest.TestCase):

    def test_unset_and_rank_zero_badges_do_not_create_missing_graphics(self):
        ship = SimpleNamespace(name='Test ship', setName=Mock())

        for titleId, rank in ((0, 0), (1, 0), (-1, -1)):
            with self.subTest(titleId=titleId, rank=rank):
                DistributedShip.setBadge(ship, titleId, rank)
                self.assertIsNone(ship.badge)

        DistributedShip.setBadge(ship, 1, 1)
        self.assertEqual(ship.badge, (1, 1))


class PirateBadgeTests(unittest.TestCase):

    def test_unset_and_rank_zero_badges_do_not_activate_a_title(self):
        with patch.object(builtins.loader, 'loadModel', MagicMock()), \
                patch.object(builtins.loader, 'loadFont', Mock(return_value=TextNode.getDefaultFont())):
            from pirates.pirate.LocalPirate import LocalPirate

        page = SimpleNamespace(initLandTitleActive=Mock(), initSeaTitleActive=Mock())
        avatar = SimpleNamespace(guiMgr=SimpleNamespace(titlesPage=page), refreshName=Mock())
        with patch.object(builtins, 'localAvatar', avatar, create=True):
            for titleId, rank in ((0, 0), (1, 0), (-1, -1), (1, 1)):
                with self.subTest(titleId=titleId, rank=rank):
                    LocalPirate.setBadgeIcon(avatar, titleId, rank)
                    LocalPirate.setShipBadgeIcon(avatar, titleId, rank)
                    expected = (titleId, rank) if titleId > 0 and rank > 0 else None
                    self.assertEqual(avatar.badge, expected)
                    self.assertEqual(avatar.shipBadge, expected)
                    page.initLandTitleActive.assert_called_with(titleId if expected else -1)
                    page.initSeaTitleActive.assert_called_with(titleId if expected else -1)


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
