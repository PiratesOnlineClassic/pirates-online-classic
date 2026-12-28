import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from tests.pirates.pirate.test_player_pirate_ai import makePlayer  # noqa: F401
from direct.distributed.RelatedObjectMgr import RelatedObjectMgr
from panda3d.core import GeomNode, ModelNode, NodePath, TextNode
from pirates.battle import WeaponGlobals
from pirates.piratesbase import PiratesGlobals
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
    from pirates.shipparts import Sail as sailModule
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


class ShipCannonStopTests(unittest.TestCase):

    def makeCannon(self, ship, avatar):
        cannon = DistributedShipCannon.__new__(DistributedShipCannon)
        NodePath.__init__(cannon, 'cannon')
        cannon.ship = ship
        cannon.pendingDoMovie = None
        cannon.localAvatarUsingWeapon = 1
        cannon.modeFSM = Mock()
        cannon.prop = Mock()
        cannon.setLocalAvatarUsingWeapon = Mock()
        avatar.cannon = cannon
        return cannon

    def test_late_stop_after_ship_hull_unloads_still_cleans_up_cannon(self):
        avatar = SimpleNamespace(doId=101, cannon=None, gameFSM=SimpleNamespace(
            state='Cannon', defaultState='LandRoam'), b_setGameState=Mock(), startSmooth=Mock())
        ship = SimpleNamespace(hull=None, showMasts=Mock(), listenForFloorEvents=Mock())
        cannon = self.makeCannon(ship, avatar)
        cr = SimpleNamespace(doId2do={avatar.doId: avatar})
        cr.relatedObjectMgr = RelatedObjectMgr(cr)
        self.addCleanup(cr.relatedObjectMgr.destroy)

        with patch.object(builtins, 'base', SimpleNamespace(cr=cr, localAvatar=avatar)):
            cannon.setMovie(WeaponGlobals.WEAPON_MOVIE_STOP, avatar.doId)

        self.assertIsNone(avatar.cannon)
        avatar.b_setGameState.assert_called_once_with('LandRoam')
        avatar.startSmooth.assert_called_once_with()
        cannon.modeFSM.request.assert_called_once_with('off')
        cannon.setLocalAvatarUsingWeapon.assert_called_once_with(0)
        cannon.prop.hNode.setHpr.assert_called_once_with(0, 0, 0)
        cannon.prop.pivot.setHpr.assert_called_once_with(0, 0, 0)
        ship.showMasts.assert_not_called()
        ship.listenForFloorEvents.assert_not_called()

    def test_local_stop_keeps_ship_visual_cleanup(self):
        avatar = SimpleNamespace(doId=102, cannon=None, gameFSM=SimpleNamespace(
            state='Cannon', defaultState='LandRoam'), b_setGameState=Mock(), startSmooth=Mock())
        hull = SimpleNamespace(showSmoke=Mock())
        ship = SimpleNamespace(hull=[hull], showMasts=Mock(), listenForFloorEvents=Mock())
        cannon = self.makeCannon(ship, avatar)
        cr = SimpleNamespace(doId2do={avatar.doId: avatar})
        cr.relatedObjectMgr = RelatedObjectMgr(cr)
        self.addCleanup(cr.relatedObjectMgr.destroy)

        with patch.object(builtins, 'base', SimpleNamespace(cr=cr, localAvatar=avatar)):
            cannon.setMovie(WeaponGlobals.WEAPON_MOVIE_STOP, avatar.doId)

        hull.showSmoke.assert_called_once_with()
        ship.showMasts.assert_called_once_with()
        ship.listenForFloorEvents.assert_called_once_with(1)
        cannon.setLocalAvatarUsingWeapon.assert_called_once_with(0)

    def test_duplicate_stop_does_not_reenable_ship_floor_events(self):
        avatar = SimpleNamespace(doId=103, cannon=None, gameFSM=SimpleNamespace(
            state='LandRoam', defaultState='LandRoam'))
        hull = SimpleNamespace(showSmoke=Mock())
        ship = SimpleNamespace(hull=[hull], showMasts=Mock(), listenForFloorEvents=Mock())
        cannon = self.makeCannon(ship, avatar)
        avatar.cannon = None
        cr = SimpleNamespace(doId2do={avatar.doId: avatar})
        cr.relatedObjectMgr = RelatedObjectMgr(cr)
        self.addCleanup(cr.relatedObjectMgr.destroy)

        with patch.object(builtins, 'base', SimpleNamespace(cr=cr, localAvatar=avatar)):
            cannon.setMovie(WeaponGlobals.WEAPON_MOVIE_STOP, avatar.doId)

        hull.showSmoke.assert_not_called()
        ship.showMasts.assert_not_called()
        ship.listenForFloorEvents.assert_not_called()
        cannon.setLocalAvatarUsingWeapon.assert_not_called()

    def test_missing_ship_or_hull_prop_skips_visuals_but_still_stops(self):
        for ship in (None,
                     SimpleNamespace(hull=[], showMasts=Mock(), listenForFloorEvents=Mock()),
                     SimpleNamespace(hull=[None], showMasts=Mock(), listenForFloorEvents=Mock())):
            with self.subTest(ship=ship):
                avatar = SimpleNamespace(doId=104, cannon=None, gameFSM=SimpleNamespace(
                    state='Cannon', defaultState='LandRoam'), b_setGameState=Mock(), startSmooth=Mock())
                cannon = self.makeCannon(ship, avatar)
                cr = SimpleNamespace(doId2do={avatar.doId: avatar})
                cr.relatedObjectMgr = RelatedObjectMgr(cr)
                self.addCleanup(cr.relatedObjectMgr.destroy)

                with patch.object(builtins, 'base', SimpleNamespace(cr=cr, localAvatar=avatar)):
                    cannon.setMovie(WeaponGlobals.WEAPON_MOVIE_STOP, avatar.doId)

                self.assertIsNone(avatar.cannon)
                cannon.setLocalAvatarUsingWeapon.assert_called_once_with(0)
                if ship:
                    ship.showMasts.assert_not_called()
                    ship.listenForFloorEvents.assert_not_called()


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


class FakeSailModelLoader:

    def __init__(self):
        self.calls = []

    def loadModelCopy(self, fileName):
        self.calls.append(fileName)
        root = NodePath('source-' + fileName)
        root.attachNewNode(ModelNode('editor-model'))
        for faction in ('a', 'b', 'c'):
            root.attachNewNode(GeomNode('sail_0_%s_high' % faction))
        root.attachNewNode(GeomNode('sail_0_common'))
        return root


class FakeSailActor:

    def __init__(self):
        self.model = NodePath()

    def loadModel(self, model, copy=True):
        self.model = model.copyTo(NodePath()) if copy else model


class SailModelTemplateTests(unittest.TestCase):

    def setUp(self):
        self.oldLoader = getattr(sailModule, 'loader', None)
        self.loader = FakeSailModelLoader()
        sailModule.loader = self.loader
        sailModule._getSailModelTemplate.cache_clear()

    def tearDown(self):
        sailModule._getSailModelTemplate.cache_clear()
        if self.oldLoader is None:
            delattr(sailModule, 'loader')
        else:
            sailModule.loader = self.oldLoader

    def test_same_variant_uses_one_template_and_gives_sails_independent_copies(self):
        first = FakeSailActor()
        second = FakeSailActor()
        sailModule._loadSailActorModel(first, 'models/sail_h', PiratesGlobals.PLAYER_TEAM, 0)
        sailModule._loadSailActorModel(second, 'models/sail_h', PiratesGlobals.PLAYER_TEAM, 0)

        self.assertEqual(self.loader.calls, ['models/sail_h'])
        self.assertFalse(first.model.find('**/sail_0_a_high').isEmpty())
        self.assertFalse(second.model.find('**/sail_0_a_high').isEmpty())
        self.assertTrue(first.model.find('**/sail_0_b_high').isEmpty())
        self.assertTrue(first.model.find('**/editor-model').isEmpty())
        self.assertNotEqual(first.model.node(), second.model.node())

        # Damage-like state changes and removal on one instance stay private.
        first.model.find('**/sail_0_a_high').setTag('damaged', '1')
        first.model.find('**/sail_0_common').removeNode()
        self.assertEqual(second.model.find('**/sail_0_a_high').getTag('damaged'), '')
        self.assertFalse(second.model.find('**/sail_0_common').isEmpty())

        first.model.removeNode()
        self.assertFalse(second.model.find('**/sail_0_a_high').isEmpty())
        template = sailModule._getSailModelTemplate('models/sail_h', PiratesGlobals.PLAYER_TEAM, 0)
        self.assertFalse(template.find('**/sail_0_common').isEmpty())

    def test_different_assets_and_faction_variants_do_not_share_templates(self):
        player = sailModule._getSailModelTemplate('models/sail_h', PiratesGlobals.PLAYER_TEAM, 0)
        navy = sailModule._getSailModelTemplate('models/sail_h', PiratesGlobals.NAVY_TEAM, 0)
        otherAsset = sailModule._getSailModelTemplate('models/flag_h', PiratesGlobals.PLAYER_TEAM, 0)
        otherPosition = sailModule._getSailModelTemplate(
            'models/sail_h', PiratesGlobals.PLAYER_TEAM, 1)

        self.assertEqual(len(self.loader.calls), 4)
        self.assertEqual(sailModule._getSailModelTemplate.cache_info().maxsize, 32)
        self.assertIsNot(player, navy)
        self.assertIsNot(player, otherAsset)
        self.assertIsNot(player, otherPosition)
        self.assertFalse(player.find('**/sail_0_a_high').isEmpty())
        self.assertTrue(player.find('**/sail_0_b_high').isEmpty())
        self.assertFalse(navy.find('**/sail_0_b_high').isEmpty())
        self.assertTrue(navy.find('**/sail_0_a_high').isEmpty())



class SailAudioTests(unittest.TestCase):

    def test_fsm_does_not_load_sound_on_generation(self):
        with patch.object(builtins.loader, 'loadSfx', create=True) as loadSfx:
            fsm = sailModule.SailFSM(Mock())
            self.assertIsNone(fsm.sailFoldSfx)
            self.assertIsNone(fsm.sailUnfoldSfx)
            loadSfx.assert_not_called()
            fsm.cleanup()


    def test_duplicate_initial_stable_sail_state_is_not_reentered(self):
        for state, current, expected in (('Idle', 'Idle', False),
                                         ('TiedUp', 'TiedUp', False),
                                         ('Rolldown', 'Idle', True)):
            with self.subTest(state=state):
                part = DistributedSail.__new__(DistributedSail)
                part.animState = state
                part.dna = None
                part.prop = Mock(currAnim=state, sailFSM=SimpleNamespace(state=current))
                part.setAnimState = Mock()
                part.loadModel()
                part.prop.loadCollisions.assert_called_once_with()
                self.assertEqual(part.setAnimState.called, expected)

    def test_fold_unfold_sounds_are_loaded_once_when_used(self):
        sail = Mock()
        fsm = sailModule.SailFSM(sail)
        with patch.object(builtins.loader, 'loadSfx', return_value=Mock()) as loadSfx, \
                patch.object(sailModule, 'ActorInterval'), patch.object(sailModule, 'Sequence'), \
                patch.object(sailModule, 'Func'), \
                patch.object(sailModule, 'config', SimpleNamespace(GetBool=lambda *a: False), create=True):
            fsm.enterRollup()
            fsm.enterRollup()
            fsm.enterRolldown()
            fsm.enterRolldown()
            self.assertEqual([call.args[0] for call in loadSfx.call_args_list],
                             ['audio/sfx_ship_sails-furl.mp3', 'audio/sfx_ship_sails-unfurl.mp3'])


class StaticShipFlattenTests(unittest.TestCase):

    def test_static_path_does_not_reflatten_or_rebind_animating_parts(self):
        idle = Mock(sailFSM=SimpleNamespace(state='Idle'))
        tied = Mock(sailFSM=SimpleNamespace(state='TiedUp'))
        ship = SimpleNamespace(highStatic=Mock(), mediumStatic=Mock(), lowStatic=Mock(),
                               modelGeom=Mock(), sails={0: {0: (idle, None), 1: (tied, None)}})
        DistributedShip._optimizeStaticShipGeom(ship)
        for static in (ship.highStatic, ship.mediumStatic, ship.lowStatic):
            static.flattenStrong.assert_called_once_with()
        ship.modelGeom.flattenStrong.assert_not_called()
        ship.modelGeom.getBounds.assert_called_once_with()
        idle.setAnimState.assert_not_called()
        self.assertEqual([call.args[0] for call in tied.setAnimState.call_args_list],
                         ['Off', 'Idle', 'Off', 'TiedUp'])
        for sail in (idle, tied):
            sail.sailActor.fixBounds.assert_called_once()
            sail.sailActor.postFlatten.assert_not_called()
