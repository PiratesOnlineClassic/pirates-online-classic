import builtins
import math
import importlib.util
import importlib.abc
import importlib.machinery
import pickle
import random
import sys
import unittest
import zlib
from types import SimpleNamespace
from unittest.mock import ANY, MagicMock, Mock, call, patch

from panda3d.core import (CollisionNode, CollisionSphere, ExecutionEnvironment, NodePath, Point3, Vec3,
                          Filename, VirtualFileMountRamdisk, VirtualFileSystem, getModelPath, loadPrcFile,
                          loadPrcFileData)
from panda3d.direct import DCFile, DCPacker

from tests import REPO_ROOT

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')


def _bootstrapGameResources():
    # the game resources are not available in the test environment, so provide an
    # empty WeaponGlobals table and stub out the client-only native modules...
    if 'pirates.battle.WeaponGlobals' not in sys.modules:
        vfs = VirtualFileSystem.getGlobalPtr()
        vfs.mount(VirtualFileMountRamdisk(), Filename('/ship_test_stub'), 0)
        vfs.writeFile(Filename('/ship_test_stub/WeaponGlobals.pkl'),
            zlib.compress(pickle.dumps({'columnHeadings': {}})), False)
        cwd = ExecutionEnvironment.getCwd()
        vfs.chdir(Filename('/ship_test_stub'))
        try:
            import pirates.battle.WeaponGlobals
        finally:
            vfs.chdir(cwd)

    class _NativeStubFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):

        def find_spec(self, fullname, path, target=None):
            if fullname == 'libotp' or fullname.startswith('libotp.'):
                return importlib.machinery.ModuleSpec(fullname, self, is_package=True)

        def create_module(self, spec):
            module = MagicMock()
            module.__path__ = []
            module.__spec__ = spec
            return module

        def exec_module(self, module):
            pass

    if not any(type(finder).__name__ == '_NativeStubFinder' for finder in sys.meta_path):
        sys.meta_path.insert(0, _NativeStubFinder())

    if not hasattr(builtins, 'base'):
        from direct.showbase.ShowBase import ShowBase
        ShowBase(windowType='none')

    from direct.showbase import Loader
    for name in ('loadFont', 'loadModel', 'loadSfx', 'loadTexture'):
        setattr(Loader.Loader, name, lambda *args, **kwargs: MagicMock())


_bootstrapGameResources()

from pirates.battle import WeaponGlobals
from pirates.battle.DistributedShipBroadsideAI import DistributedShipBroadsideAI, _BroadsideShot, _loadShipModel
from pirates.battle.DistributedPCCannonAI import DistributedPCCannonAI
from pirates.flag import DistributedFlagAI as flag_module
from pirates.flag.FlagDNA import FlagDNA
from pirates.piratesbase import PiratesGlobals
from pirates.ship import FlagshipGlobals, ShipGlobals
from pirates.ship.DistributedShipAI import DistributedShipAI
from pirates.ship.GameFSMShipAI import GameFSMShipAI
from direct.task import Task
from pirates.ship.NPCShipAI import DeckCrewPost, NPCShipAI
from pirates.ship.PlayerShipAI import PlayerShipAI
from pirates.ship.ShipManagerAI import ShipManagerAI
from pirates.shipparts.DistributedSailAI import DistributedSailAI
from pirates.shipparts.DistributedShipRepairSpotAI import DistributedShipRepairSpotAI
from pirates.uberdog import DistributedShipLoaderAI as loader_ai
from pirates.uberdog import DistributedShipLoaderUD as loader_ud
from pirates.uberdog.UberDogGlobals import InventoryCategory


def makeAir(**kwargs):
    air = SimpleNamespace(doId2do={}, writeServerEvent=Mock(),
        getAvatarIdFromSender=Mock(return_value=0))
    for key, value in kwargs.items():
        setattr(air, key, value)

    return air


def makeShip(cls=PlayerShipAI, doId=1000, air=None, **kwargs):
    ship = cls.__new__(cls)
    NodePath.__init__(ship, 'ship-%d' % doId)
    ship._team = -1
    ship._pvpTeam = 0
    ship._siegeTeam = kwargs.pop('siegeTeam', 0)
    ship.air = air or makeAir()
    ship.doId = doId
    ship.__dict__.update(dict(
        uniqueId='', baseTeam=0, level=0, shipClass=ShipGlobals.INTERCEPTORL1, name='',
        inventoryId=0, npcShip=0, isBoardable=0, isExitable=0, shipInfoId=0, isFlagship=0,
        maxHp=1000, hp=1000, maxSp=500, sp=500, hullCondition=0, maxCargo=0, cargo=[],
        maxCrew=4, crew=[], gameState=['Adrift', 0, 0], badge=[0, 0], isInBoardingPosition=0,
        landedGrapples=[], wishName='', wishNameState='', clientControllerDoId=0, pilotOwner=0, captainId=0,
        deployState=0, skillEffects=[], _skillEffectTasks={}, sinkTimer=[0, 0], repairCount=0,
        flagDNAString=b'', bandId=[0, 0], guildId=0, boardableShipId=0,
        respectDeployBarriers=[False, 0], parentingRules=['', ''], lastAttackerShipId=0,
        attackerDamage={}, cabin=None, bowSprit=None, hull=None, masts=[], sails=[],
        cannons=[], broadside=None, steeringWheel=None, ownerId=0,
        allowCrewState=True, allowFriendState=True, allowGuildState=False,
        allowPublicState=False, siegeBounty=0, lastAttacked=0, pendingRespawnCrew=set(),
        repairSpots=[], skillRechargeTimes={}, pendingBroadsides={}, missionStartTime=0,
        shipKills=0, cannonAttackerIds=set()))
    ship.__dict__.update(kwargs)
    ship.gameFSM = Mock()
    ship.gameFSM.getCurrentOrNextState.return_value = ship.gameState[0]
    ship.sendUpdate = Mock()
    ship.sendUpdateToAvatarId = Mock()
    ship.uniqueName = lambda name: '%s-%d' % (name, ship.doId)
    ship.isGenerated = lambda: True
    ship.air.doId2do[doId] = ship
    return ship


class DistributedShipAITests(unittest.TestCase):

    def test_disconnect_before_client_boarding_ack_puts_away_empty_ship(self):
        air = makeAir(worldGridManager=Mock(), shipManager=Mock())
        ship = makeShip(air=air, deployState=1, parentId=4000)
        ship.getParentObj = lambda: None
        ship.b_setLocation = Mock()
        avatar = SimpleNamespace(doId=42, getDeleteEvent=lambda: 'delete-42',
            b_setShipId=Mock(), b_setActiveShipId=Mock(),
            b_setCrewShipId=Mock(), b_setCurrentIsland=Mock())
        self.addCleanup(ship.ignoreAll)
        with patch('pirates.ship.DistributedShipAI.DistributedPlayerPirateAI', SimpleNamespace):
            ship._playerBoarded(avatar)
            builtins.messenger.send(avatar.getDeleteEvent())
            self.assertEqual(ship.crew, [])
            ship._playerDeparted(avatar)

        self.assertEqual(ship.crew, [])
        self.assertEqual(ship.deployState, 0)
        ship.b_setLocation.assert_called_once_with(4000, 0)
        air.shipManager.removePlayerShip.assert_called_once_with(ship)
        avatar.b_setShipId.assert_has_calls([call(1000), call(0)])
        self.assertEqual(avatar.b_setShipId.call_count, 2)

    def test_disconnect_keeps_ship_deployed_until_last_crew_member_leaves(self):
        air = makeAir(worldGridManager=Mock(), shipManager=Mock())
        ship = makeShip(air=air, deployState=1, parentId=4000, crew=[43])
        ship.getParentObj = lambda: None
        ship.b_setLocation = Mock()
        avatar = SimpleNamespace(doId=42, getDeleteEvent=lambda: 'delete-42',
            b_setShipId=Mock(), b_setActiveShipId=Mock(),
            b_setCrewShipId=Mock(), b_setCurrentIsland=Mock())
        self.addCleanup(ship.ignoreAll)
        with patch('pirates.ship.DistributedShipAI.DistributedPlayerPirateAI', SimpleNamespace):
            ship._playerBoarded(avatar)
            builtins.messenger.send(avatar.getDeleteEvent())
            self.assertEqual(ship.crew, [43])
            self.assertEqual(ship.deployState, 1)
            ship.b_setLocation.assert_not_called()
            air.shipManager.removePlayerShip.assert_not_called()
            avatar.doId = 43
            ship._playerDeparted(avatar)

        self.assertEqual(ship.crew, [])
        self.assertEqual(ship.deployState, 0)
        ship.b_setLocation.assert_called_once_with(4000, 0)

    def test_set_hp_is_clamped_and_sinks_once(self):
        ship = makeShip()
        ship.setHp(5000)
        self.assertEqual(ship.hp, 1000)
        ship.b_setGameState = Mock()
        ship.setHp(-50)
        self.assertEqual(ship.hp, 0)
        ship.b_setGameState.assert_called_once_with('Sinking', 0)
        ship.setHp(0)
        ship.b_setGameState.assert_called_once_with('Sinking', 0)

    def test_damage_tracks_final_blow_and_assist_for_siege(self):
        siegeManager = Mock()
        air = makeAir(siegeManager=siegeManager)
        ship = makeShip(air=air, siegeTeam=1)
        ship.b_setGameState = Mock()
        attacker = makeShip(doId=2000, air=air)
        assist = makeShip(doId=3000, air=air)

        ship.handleShipDamage(-600, assist)
        ship.handleShipDamage(-100, attacker)
        siegeManager.handleShipSunk.assert_not_called()
        ship.handleShipDamage(-500, attacker)

        siegeManager.handleShipSunk.assert_called_once_with(ship, attacker, assist)
        ship.b_setGameState.assert_called_once_with('Sinking', 0)

    def test_damage_ignored_with_spawn_buff_or_while_sinking(self):
        ship = makeShip(skillEffects=[[WeaponGlobals.C_SPAWN, 8, 0, 0]])
        ship.handleShipDamage(-100)
        self.assertEqual(ship.hp, 1000)

        ship = makeShip()
        ship.gameFSM.getCurrentOrNextState.return_value = 'Sinking'
        ship.handleShipDamage(-100)
        self.assertEqual(ship.hp, 1000)

    def test_purchase_repair_all(self):
        inventory = Mock()
        inventory.getGoldInPocket.return_value = 1000
        air = makeAir(inventoryManager=SimpleNamespace(getInventory=lambda avId: inventory))
        ship = makeShip(air=air, captainId=42, hp=500, sp=250)
        ship.air.doId2do[42] = SimpleNamespace(doId=42)
        hull = Mock()
        hull.getMaxArrayHp.return_value = [10, 20]
        ship.hull = hull
        air.getAvatarIdFromSender.return_value = 42

        cost = ship.getRepairCost()
        self.assertGreater(cost, 0)
        ship.purchaseRepairAll()

        inventory.setGoldInPocket.assert_called_once_with(1000 - cost)
        self.assertEqual(ship.hp, 1000)
        self.assertEqual(ship.sp, 500)
        hull.b_setArrayHp.assert_called_once_with([10, 20])
        self.assertEqual(ship.repairCount, 1)

    def test_purchase_repair_all_rejected(self):
        inventory = Mock()
        inventory.getGoldInPocket.return_value = 0
        air = makeAir(inventoryManager=SimpleNamespace(getInventory=lambda avId: inventory))
        ship = makeShip(air=air, captainId=42, hp=500)
        ship.air.doId2do[42] = SimpleNamespace(doId=42)
        ship.air.doId2do[43] = SimpleNamespace(doId=43)

        air.getAvatarIdFromSender.return_value = 43
        ship.purchaseRepairAll()
        air.getAvatarIdFromSender.return_value = 42
        ship.purchaseRepairAll()

        inventory.setGoldInPocket.assert_not_called()
        self.assertEqual(ship.hp, 500)

    def test_ship_ram_requires_ramming_speed(self):
        battleMgr = Mock()
        battleMgr.getModifiedHullDamage.return_value = -200
        air = makeAir(battleMgr=battleMgr)
        ship = makeShip(air=air, clientControllerDoId=42)
        target = makeShip(doId=2000, air=air)
        parent = object()
        ship.getParentObj = target.getParentObj = lambda: parent
        ship.getDistance = lambda other: 100
        air.doId2do[42] = SimpleNamespace(doId=42)
        air.getAvatarIdFromSender.return_value = 42

        ship.requestShipRam(target.doId, [0, 0, 0], 0)
        self.assertEqual(target.hp, 1000)
        air.writeServerEvent.assert_called_once()

        ship.skillEffects = [[WeaponGlobals.C_RAM, 10, 0, 0]]
        ship.requestShipRam(target.doId, [1, 2, 3], 0)
        self.assertEqual(target.hp, 800)
        self.assertFalse(ship.hasSkillEffect(WeaponGlobals.C_RAM))
        target.sendUpdate.assert_any_call('useShipRam', [[1, 2, 3]])
        self.assertEqual(target.lastAttackerShipId, ship.doId)

    def test_request_board_validates_sender(self):
        air = makeAir()
        ship = makeShip(air=air, isBoardable=1)
        avatar = SimpleNamespace(doId=42, getCrewShipId=lambda: 0)
        air.doId2do[42] = avatar
        air.getAvatarIdFromSender.return_value = 42
        ship.d_setMovie = Mock()

        ship.requestBoard(43)
        ship.d_setMovie.assert_not_called()
        ship.requestBoard(42)
        ship.d_setMovie.assert_called_once_with(ShipGlobals.SHIP_MOVIE_BOARD, 42, 0, 0)

    def test_drop_anchor_requires_crew(self):
        air = makeAir()
        ship = makeShip(air=air)
        air.doId2do[42] = SimpleNamespace(doId=42)
        air.getAvatarIdFromSender.return_value = 42
        ship.d_sendCrewToIsland = Mock()
        ship.dropAnchor(5)
        air.writeServerEvent.assert_called_once()
        ship.d_sendCrewToIsland.assert_not_called()

    def test_relay_teleport_info(self):
        air = makeAir(districtId=77)
        ship = makeShip(air=air)
        world = SimpleNamespace(doId=88)
        ship.getParentObj = lambda: SimpleNamespace(getParentObj=lambda: world)
        ship.relayTeleportInfo()
        ship.sendUpdate.assert_called_once_with('sendTeleportInfo', [77, 88])

    def test_sinking_state_uses_ship_sink_hooks(self):
        ship = makeShip(cls=NPCShipAI)
        ship.getSinkDuration = Mock(return_value=12.0)
        fsm = GameFSMShipAI.__new__(GameFSMShipAI)
        fsm.ship = ship
        fsm._stopAllTasks = Mock()
        with patch.object(builtins, 'taskMgr', Mock(), create=True) as taskMgr:
            fsm.enterSinking()
            delay, callback, name = taskMgr.doMethodLater.call_args[0]

        self.assertEqual(delay, 12.0)
        ship.handleShipSunk = Mock()
        callback(None)
        ship.handleShipSunk.assert_called_once_with()


class PlayerShipAITests(unittest.TestCase):

    def test_sunk_player_ship_is_kept_and_crew_sent_to_jail(self):
        teleportMgr = Mock()
        shipManager = ShipManagerAI.__new__(ShipManagerAI)
        shipManager.playerShips = set()
        air = makeAir(teleportMgr=teleportMgr, shipManager=shipManager)
        ship = makeShip(air=air, crew=[42, 43])
        shipManager.playerShips.add(ship)
        self.assertTrue(shipManager.hasActiveShip(ship.doId))

        # crew are defeated (hp 0), which enters the Death state: its jail
        # branch sends them to their return island's jail, groggy...
        air.doId2do[42] = SimpleNamespace(
            doId=42, getImmortal=lambda: False, b_setHp=Mock())
        air.doId2do[43] = SimpleNamespace(
            doId=43, getImmortal=lambda: False, b_setHp=Mock())
        ship.requestDelete = Mock()

        ship.handleShipSunk()

        ship.requestDelete.assert_not_called()
        self.assertEqual(ship.gameState[0], 'Sunk')
        self.assertFalse(shipManager.hasActiveShip(ship.doId))
        air.doId2do[42].b_setHp.assert_called_once_with(0)
        air.doId2do[43].b_setHp.assert_called_once_with(0)
        teleportMgr.d_initiateTeleport.assert_not_called()

    def test_attacked_is_broadcast(self):
        ship = makeShip()
        with patch.object(builtins, 'globalClock', Mock(getFrameTime=lambda: 100.0), create=True):
            ship.handleShipDamage(-10)

        ship.sendUpdate.assert_any_call('attacked', [])
        self.assertEqual(ship.lastAttacked, 100.0)
        ship._clearDockTimer()
        self.assertEqual(ship.getAttackTimerRemaining(), 0)

    def test_band_id_follows_captain(self):
        air = makeAir()
        ship = makeShip(air=air)
        ship.accept = Mock()
        ship.ignore = Mock()
        captain = SimpleNamespace(doId=42, getBandId=lambda: (5, 6))
        air.doId2do[42] = captain

        ship.setCaptainId(42)
        ship.accept.assert_called_once_with('bandIdChanged-42', ship._captainBandIdChanged)
        ship.sendUpdate.assert_any_call('setBandId', [5, 6])

        captain.getBandId = lambda: (0, 0)
        ship._captainBandIdChanged(0, 0)
        ship.sendUpdate.assert_any_call('setBandId', [0, 0])

    def test_respawn_waits_for_crew(self):
        ship = makeShip(crew=[42, 43])
        ship.b_setLocation = Mock()
        ship._respawnComplete = Mock()
        ship.respawnShip(10, 20)
        ship.sendUpdateToAvatarId.assert_any_call(42, 'setRespawnLocation', [10, 20])

        ship.air.getAvatarIdFromSender.return_value = 42
        ship.clientReachedRespawnLocation()
        ship._respawnComplete.assert_not_called()
        ship.air.getAvatarIdFromSender.return_value = 43
        ship.clientReachedRespawnLocation()
        ship._respawnComplete.assert_called_once_with()


class ShipPartAITests(unittest.TestCase):

    def test_sail_anim_state_only_from_crew(self):
        air = makeAir()
        ship = makeShip(air=air, crew=[42])
        sail = DistributedSailAI.__new__(DistributedSailAI)
        NodePath.__init__(sail, 'sail')
        sail.air = air
        sail.shipId = ship.doId
        sail.ship = ship
        sail.maxHp = 100
        sail.hp = 100
        sail.animState = ''
        sail.sendUpdate = Mock()
        sail.doId = 5
        air.doId2do[42] = SimpleNamespace(doId=42)
        air.doId2do[43] = SimpleNamespace(doId=43)

        air.getAvatarIdFromSender.return_value = 43
        sail.requestSetAnimState('Idle')
        self.assertEqual(sail.animState, '')
        air.getAvatarIdFromSender.return_value = 42
        sail.requestSetAnimState('Idle')
        self.assertEqual(sail.animState, 'Idle')

        sail.setHp(-5)
        self.assertEqual(sail.hp, 0)

    def test_broadside_cannon_port_disable(self):
        air = makeAir()
        broadside = DistributedShipBroadsideAI.__new__(DistributedShipBroadsideAI)
        broadside.air = air
        broadside.doId = 7
        broadside.leftBroadsideEnabledState = [1, 1]
        broadside.rightBroadsideEnabledState = [1]
        broadside.sendUpdate = Mock()
        air.doId2do[42] = SimpleNamespace(doId=42)
        air.getAvatarIdFromSender.return_value = 42

        broadside.requestCannonEnabledState(ShipGlobals.BROADSIDE_LEFT, 1, 0)
        self.assertEqual(broadside.leftBroadsideEnabledState, [1, 0])
        broadside.requestCannonEnabledState(ShipGlobals.BROADSIDE_RIGHT, 5, 0)
        broadside.requestCannonEnabledState(ShipGlobals.BROADSIDE_RIGHT, 0, 1)
        self.assertEqual(broadside.rightBroadsideEnabledState, [1])
        air.writeServerEvent.assert_called_once()
        broadside.setCannonAnim(0, 0, 1, 0)

    def test_pc_cannon_gain_skill_is_rejected(self):
        air = makeAir()
        cannon = DistributedPCCannonAI.__new__(DistributedPCCannonAI)
        cannon.air = air
        cannon.doId = 9
        cannon.gainSkill(1)
        air.writeServerEvent.assert_called_once()

    def test_repair_spot_heals_ship(self):
        air = makeAir()
        ship = makeShip(air=air, crew=[42], hp=900, sp=490)
        spot = DistributedShipRepairSpotAI.__new__(DistributedShipRepairSpotAI)
        NodePath.__init__(spot, 'spot')
        spot.sendUpdate = Mock()
        spot.air = air
        spot.shipId = ship.doId
        spot.userId = 0
        spot.repairTask = None
        ship.repairSpots = [spot]
        avatar = SimpleNamespace(doId=42)
        self.assertEqual(spot.handleRequestInteraction(avatar, 0, 0), spot.ACCEPT)
        self.assertEqual(spot.handleRequestInteraction(SimpleNamespace(doId=43), 0, 0), spot.DENY)

        spot.userId = 42
        spot.getRepairAmount = lambda ship: 50
        spot._DistributedShipRepairSpotAI__repairShip(None)
        self.assertEqual(ship.hp, 950)
        self.assertEqual(ship.sp, 500)


class FlagAITests(unittest.TestCase):

    def makeDNAString(self, **kwargs):
        dna = FlagDNA()
        dna.setEmblem(0, 1, 2, 3, 4, 5)
        return dna.getDNAString()

    def test_valid_flag_dna(self):
        dnaString = self.makeDNAString()
        self.assertEqual(flag_module.getValidatedFlagDNAString(dnaString), dnaString)

    def test_invalid_flag_dna(self):
        dnaString = bytearray(self.makeDNAString())
        dnaString[0] = 200
        self.assertIsNone(flag_module.getValidatedFlagDNAString(bytes(dnaString)))
        self.assertIsNone(flag_module.getValidatedFlagDNAString(b'\x00'))

        dnaString = bytearray(self.makeDNAString())
        dnaString += bytes([0, 0, 0, 0, 0]) * 3
        self.assertIsNone(flag_module.getValidatedFlagDNAString(bytes(dnaString)))

    def test_request_dna_string_requires_ownership(self):
        inventory = Mock()
        inventory.getDoIdListCategory.return_value = []
        air = makeAir(inventoryManager=SimpleNamespace(getInventory=lambda avId: inventory))
        flag = flag_module.DistributedFlagAI.__new__(flag_module.DistributedFlagAI)
        flag.air = air
        flag.doId = 500
        flag.dnaString = b''
        flag.sendUpdate = Mock()
        air.doId2do[42] = SimpleNamespace(doId=42)
        air.getAvatarIdFromSender.return_value = 42

        dnaString = self.makeDNAString()
        flag.requestDNAString(dnaString)
        flag.sendUpdate.assert_not_called()

        inventory.getDoIdListCategory.return_value = [500]
        flag.requestDNAString(dnaString)
        inventory.getDoIdListCategory.assert_called_with(InventoryCategory.FLAGS)
        flag.sendUpdate.assert_called_once_with('setDNAString', [dnaString])


class ShipLoaderTests(unittest.TestCase):

    def makeLoader(self):
        air = Mock(dbId=1, ourChannel=4000)
        air.dclassesByName = {
            'DistributedPlayerPirateUD': object(), 'PlayerShipUD': object(),
            'DistributedInventoryUD': object(),
        }
        loader = loader_ud.DistributedShipLoaderUD.__new__(loader_ud.DistributedShipLoaderUD)
        loader.air = air
        loader.avatar2fsm = {}
        loader.avatar2objects = {}
        air.shipLoader = loader
        return loader

    def test_avatar_exit_cancels_pending_ship_activation(self):
        for exitMethod in ('unloadAvatarObjects', 'forgetAvatarObjects'):
            with self.subTest(exitMethod=exitMethod):
                loader = self.makeLoader()
                air = loader.air
                callback = Mock()
                loader.runShipLoaderFSM(loader_ud.ActivateShipFSM, 42, 1000, callback=callback)
                queryCallback = air.dbInterface.queryObject.call_args[0][2]

                getattr(loader, exitMethod)(42)
                queryCallback(air.dclassesByName['DistributedPlayerPirateUD'], {'setDISLid': (7,)})

                self.assertEqual(loader.avatar2fsm, {})
                callback.assert_called_once_with(False)
                self.assertEqual(air.dbInterface.queryObject.call_count, 1)
                air.sendActivate.assert_not_called()
                air.setOwner.assert_not_called()
                self.assertEqual(loader.avatar2objects, {})

    def test_late_activation_checks_cannot_restore_ships_or_parts_after_exit(self):
        for shippart in (False, True):
            with self.subTest(shippart=shippart):
                loader = self.makeLoader()
                air = loader.air
                callback = Mock()
                loader.runShipLoaderFSM(loader_ud.ActivateShipFSM, 42, 1000, callback=callback)
                fsm = loader.avatar2fsm[42]
                fsm.accountId = 7
                fsm.inventoryId = 2000
                fsm.pendingShipparts = [100]
                if shippart:
                    loader.trackAvatarObject(42, 1000)
                    fsm._shippartQueryCallback(100, object(), {'setShipId': (1000,)})
                else:
                    fsm._shipInventoryActivatedCallback(2000)
                checkCallback = air.getActivated.call_args[0][1]

                loader.unloadAvatarObjects(42)
                checkCallback(100 if shippart else 1000, False)

                callback.assert_called_once_with(False)
                air.sendActivate.assert_not_called()
                air.setOwner.assert_not_called()
                self.assertEqual(loader.avatar2objects, {})
                self.assertEqual(loader.avatar2fsm, {})

    def test_late_activation_request_for_offline_avatar_is_rejected(self):
        loader = self.makeLoader()
        loader.air.csm.isAvatarActive.return_value = False
        loader.activateShip(42, 1000)
        loader.air.netMessenger.send.assert_called_once_with('activateShipResponse', [42, 1000, False])
        loader.air.dbInterface.queryObject.assert_not_called()
        self.assertEqual(loader.avatar2fsm, {})

    def test_reconnect_refreshes_ship_owner_view_and_unloads_with_owner(self):
        from direct.distributed.PyDatagram import PyDatagram
        from otp.distributed.MsgTypes import CLIENTAGENT_ADD_POST_REMOVE, STATESERVER_OBJECT_DELETE_RAM

        air = Mock(ourChannel=4000)
        air.getActivated.side_effect = lambda doId, callback: callback(doId, True)
        air.dclassesByName = {'PlayerShipUD': object(), 'DistributedInventoryUD': object()}
        fsm = loader_ud.ActivateShipFSM.__new__(loader_ud.ActivateShipFSM)
        fsm.air = air
        fsm.shipId = 1000
        fsm.avatarId = 42
        fsm.accountId = 7
        fsm.inventoryId = 2000
        channel = 7 << 32 | 42

        fsm._shipInventoryActivatedCallback(2000)
        air.sendActivate.assert_not_called()
        self.assertEqual(air.setOwner.call_args_list, [call(1000, 0), call(1000, channel)])
        cleanup = PyDatagram()
        cleanup.addServerHeader(1000, channel, STATESERVER_OBJECT_DELETE_RAM)
        cleanup.addUint32(1000)
        postRemove = PyDatagram()
        postRemove.addServerHeader(channel, 4000, CLIENTAGENT_ADD_POST_REMOVE)
        postRemove.addBlob(cleanup.getMessage())
        self.assertEqual(air.send.call_args[0][0].getMessage(), postRemove.getMessage())
        air.shipLoader.trackAvatarObject.assert_called_once_with(42, 1000)

    def test_fresh_activation_sets_bottled_state_before_generating_owner_view(self):
        from direct.distributed.DistributedObjectOV import DistributedObjectOV
        from pirates.ship.PlayerShipOV import PlayerShipOV

        loader = self.makeLoader()
        air = loader.air
        air.getActivated.side_effect = lambda doId, callback: callback(doId, False)
        fsm = loader_ud.ActivateShipFSM.__new__(loader_ud.ActivateShipFSM)
        fsm.air = air
        fsm.shipId = 1000
        fsm.avatarId = 42
        fsm.accountId = 7
        fsm.inventoryId = 2000

        fsm._shipInventoryActivatedCallback(2000)

        fields = air.sendActivate.call_args[0][4]
        self.assertEqual(fields['setGameState'], ('Off', 0, 0))

        avatar = Mock()
        avatar.getActiveShipId.return_value = 0
        avatar.b_setActiveShipId.side_effect = lambda shipId: setattr(avatar.getActiveShipId, 'return_value', shipId)
        ownerView = PlayerShipOV.__new__(PlayerShipOV)
        ownerView.doId = 1000
        with patch.object(builtins, 'localAvatar', avatar, create=True), \
                patch.object(DistributedObjectOV, 'announceGenerate'):
            ownerView.setGameState(*fields['setGameState'])
            ownerView.announceGenerate()

        avatar.b_setActiveShipId.assert_not_called()
        self.assertEqual(avatar.getActiveShipId(), 0)

    def test_logout_unloads_tracked_ship_objects(self):
        from direct.distributed.PyDatagram import PyDatagram
        from otp.distributed.MsgTypes import STATESERVER_OBJECT_DELETE_RAM

        loader = loader_ud.DistributedShipLoaderUD.__new__(loader_ud.DistributedShipLoaderUD)
        loader.air = Mock(ourChannel=4000)
        loader.avatar2fsm = {}
        loader.avatar2objects = {}
        for doId in (1000, 100, 101):
            loader.trackAvatarObject(42, doId)
        loader.trackAvatarObject(43, 2000)

        loader.unloadAvatarObjects(42)
        expected = []
        for doId in (100, 101, 1000):
            datagram = PyDatagram()
            datagram.addServerHeader(doId, 4000, STATESERVER_OBJECT_DELETE_RAM)
            datagram.addUint32(doId)
            expected.append(datagram.getMessage())
        self.assertEqual([c[0][0].getMessage() for c in loader.air.send.call_args_list], expected)

        # a disconnect already unloaded them through the post removes:
        loader.forgetAvatarObjects(43)
        loader.unloadAvatarObjects(43)
        self.assertEqual(loader.air.send.call_count, 3)
        self.assertEqual(loader.avatar2objects, {})

    def test_ai_queues_ship_activation(self):
        loader = loader_ai.DistributedShipLoaderAI.__new__(loader_ai.DistributedShipLoaderAI)
        loader.avatar2fsm = {}
        loader.avatar2pendingShips = {}
        loader.air = SimpleNamespace(shipLoader=loader)
        loader.sendActivateShip = Mock()
        avatar = SimpleNamespace(doId=42, getInventory=lambda: object(), isDeleted=lambda: False)

        with patch.object(loader_ai.ActivateShipFSM, 'ignoreAll', create=True):
            loader.activateShip(avatar, 1)
            loader.activateShip(avatar, 2)
            loader.activateShip(avatar, 3)
            loader.sendActivateShip.assert_called_once_with(42, 1)

            loader.activateShipResponse(42, 1, True)
            loader.sendActivateShip.assert_called_with(42, 2)
            loader.activateShipResponse(42, 2, False)
            loader.sendActivateShip.assert_called_with(42, 3)
            loader.activateShipResponse(42, 3, True)

        self.assertEqual(loader.avatar2fsm, {})
        self.assertEqual(loader.avatar2pendingShips, {})

    def test_ai_loads_a_put_away_ship_and_its_parts(self):
        from direct.showbase.MessengerGlobal import messenger
        loader = loader_ai.DistributedShipLoaderAI.__new__(loader_ai.DistributedShipLoaderAI)
        loader.shipLoads = {}
        inventory = SimpleNamespace(getShipMainpartsDoIdList=lambda: [100, 101])
        air = SimpleNamespace(doId2do={2000: inventory}, sendSetObjectLocation=Mock(),
            shipManager=SimpleNamespace(world=SimpleNamespace(oceanGrid=SimpleNamespace(doId=300))))
        loader.air = air
        first, second = Mock(), Mock()
        with patch.object(builtins, 'taskMgr', Mock(), create=True) as taskMgr:
            loader.loadShip(1000, first)
            loader.loadShip(1000, second)
            air.sendSetObjectLocation.assert_called_once_with(1000, 300, 0)

            ship = SimpleNamespace(doId=1000, inventoryId=2000)
            air.doId2do[1000] = ship
            messenger.send('generate-1000', [ship])
            air.sendSetObjectLocation.assert_has_calls([
                call(100, 1000, loader_ai.PiratesGlobals.ShipZoneSilhouette),
                call(101, 1000, loader_ai.PiratesGlobals.ShipZoneSilhouette)])

            messenger.send('generate-100', [object()])
            first.assert_not_called()
            messenger.send('generate-101', [object()])

            taskMgr.remove.assert_called_once_with('loadShip-1000')

        first.assert_called_once_with(ship)
        second.assert_called_once_with(ship)
        self.assertEqual(loader.shipLoads, {})

        # a ship already on the AI is handed straight back...
        third = Mock()
        loader.loadShip(1000, third)
        third.assert_called_once_with(ship)

    def test_ai_ship_load_times_out(self):
        loader = loader_ai.DistributedShipLoaderAI.__new__(loader_ai.DistributedShipLoaderAI)
        loader.shipLoads = {}
        loader.air = SimpleNamespace(doId2do={}, sendSetObjectLocation=Mock(),
            shipManager=SimpleNamespace(world=SimpleNamespace(oceanGrid=SimpleNamespace(doId=300))))
        callback = Mock()
        with patch.object(builtins, 'taskMgr', Mock(), create=True) as taskMgr:
            loader.loadShip(1000, callback)
            timeout, extraArgs = taskMgr.doMethodLater.call_args[0][1], taskMgr.doMethodLater.call_args[1]['extraArgs']
            timeout(*extraArgs)

        callback.assert_called_once_with(None)
        self.assertEqual(loader.shipLoads, {})

    def test_ud_activation_without_shipparts_finishes(self):
        fsm = loader_ud.ActivateShipFSM.__new__(loader_ud.ActivateShipFSM)
        fsm.shipId = 1
        fsm.avatarId = 42
        fsm.cleanup = Mock()
        fsm.loadShippart = Mock()
        fsm._shipInventoryQueryCallback(object(), {'setDoIds': ([[InventoryCategory.QUESTS, 5]],)})
        fsm.cleanup.assert_called_once_with(True)
        fsm.loadShippart.assert_not_called()

    def test_ud_shippart_activation_sends_post_remove(self):
        air = Mock(ourChannel=4000)
        air.getActivated.side_effect = lambda doId, callback: callback(doId, False)
        fsm = loader_ud.ActivateShipFSM.__new__(loader_ud.ActivateShipFSM)
        fsm.air = air
        fsm.shipId = 1
        fsm.avatarId = 42
        fsm.accountId = 7
        fsm.pendingShipparts = [100, 101]
        fsm.cleanup = Mock()

        fsm._shippartQueryCallback(100, object(), {'setOwnerId': (42,)})
        self.assertEqual(air.send.call_count, 1)
        self.assertEqual(air.setOwner.call_args_list,
            [call(100, 0), call(100, 7 << 32 | 42)])
        fsm.cleanup.assert_not_called()
        fsm._shippartQueryCallback(101, object(), {'setOwnerId': (42,)})
        fsm.cleanup.assert_called_once_with(True)

        fsm._shippartQueryCallback(102, None, None)
        fsm.cleanup.assert_called_with(False)

    def test_reconnect_does_not_move_active_shipparts_out_of_the_ship(self):
        air = Mock(ourChannel=4000)
        air.getActivated.side_effect = lambda doId, callback: callback(doId, True)
        fsm = loader_ud.ActivateShipFSM.__new__(loader_ud.ActivateShipFSM)
        fsm.air = air
        fsm.shipId = 1000
        fsm.avatarId = 42
        fsm.accountId = 7
        fsm.pendingShipparts = [100]
        fsm.cleanup = Mock()

        fsm._shippartQueryCallback(100, object(), {'setOwnerId': (42,)})
        air.sendActivate.assert_not_called()
        self.assertEqual(air.setOwner.call_args_list,
            [call(100, 0), call(100, 7 << 32 | 42)])
        fsm.cleanup.assert_called_once_with(True)


def trackGameState(ship):
    def b_setGameState(stateName, avId, timeStamp=0):
        ship.gameState = [stateName, avId, timeStamp]
        ship.gameFSM.getCurrentOrNextState.return_value = stateName

    ship.b_setGameState = Mock(side_effect=b_setGameState)


def makeFSM(ship, state='Patrol'):
    fsm = GameFSMShipAI(ship.air, ship)
    fsm.state = state
    fsm.oceanGrid = ship.getParentObj()
    ship.gameFSM = fsm
    return fsm


class _TaskPatchedTestCase(unittest.TestCase):

    def setUp(self):
        self.taskMgr = Mock()
        self.patches = [
            patch.object(builtins, 'taskMgr', self.taskMgr, create=True),
            patch.object(builtins, 'globalClock', Mock(getFrameTime=lambda: 100.0), create=True)]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()


class GameFSMShipAITests(_TaskPatchedTestCase):

    def makeShips(self):
        air = makeAir(shipManager=SimpleNamespace(getPlayerShips=lambda: [self.target]))
        grid = NodePath('grid')
        self.ship = makeShip(cls=NPCShipAI, air=air, npcShip=1, baseTeam=ShipGlobals.NAVY_TEAM,
            shipClass=ShipGlobals.NAVY_FERRET)
        self.target = makeShip(doId=2000, air=air, baseTeam=ShipGlobals.PLAYER_TEAM)
        for ship in (self.ship, self.target):
            ship.reparentTo(grid)
            ship.getParentObj = lambda: grid
            ship.isDeleted = lambda: False

        trackGameState(self.ship)
        fsm = makeFSM(self.ship)
        fsm.getCurrentOrNextState = lambda: 'Patrol'
        fsm._islandSpheres = []
        fsm.world = SimpleNamespace()
        return fsm

    def test_ship_sails_at_ai_speed_and_turns_at_turn_rate(self):
        fsm = self.makeShips()
        speeds, turnRates = ShipGlobals.getAIShipSpeed(ShipGlobals.NAVY_FERRET)
        fsm._startMovementTo(Point3(5000, 0, 0), fsm._getShipSpeed())
        fsm._moveTask(None)

        self.assertAlmostEqual(abs(self.ship.getH()), turnRates[0] * fsm.MovePeriod, places=3)
        self.assertAlmostEqual(self.ship.getPos().length(), speeds[1] * fsm.MovePeriod, places=3)

    def test_ai_speeds_are_kept_within_the_hull_top_speed(self):
        # the AI speed table has a war frigate chasing at 125, faster than the 96 it's hull sails at:
        fsm = self.makeShips()
        self.ship.shipClass = ShipGlobals.SKEL_DEATH_OMEN
        speeds, turnRates = ShipGlobals.getAIShipSpeed(ShipGlobals.SKEL_DEATH_OMEN)
        hullMaxSpeed = ShipGlobals.getHullStats(ShipGlobals.SKEL_DEATH_OMEN)['maxSpeed']
        self.assertGreater(speeds[2], hullMaxSpeed)

        self.assertAlmostEqual(fsm._getShipSpeed(combatMode=True), hullMaxSpeed)
        self.assertAlmostEqual(fsm._getShipSpeed(), hullMaxSpeed * speeds[1] / speeds[2])

    def test_ship_sails_in_ocean_grid_space_from_a_cell_origin(self):
        # like DistributedNodeAI.setLocation, the ship sits under the cell origin of
        # it's grid zone, so it's own position is relative to that cell...
        fsm = self.makeShips()
        grid = self.ship.getParentObj()
        cellOrigin = grid.attachNewNode('cellOrigin-1234')
        cellOrigin.setPos(20000, -14000, 0)
        self.ship.reparentTo(cellOrigin)
        self.ship.setPos(grid, 20000, -14000, 0)
        fsm.oceanGrid = grid

        fsm._startMovementTo(Point3(20000, -13000, 0), 100.0)
        for _ in range(200):
            if fsm._moveTask(None) == Task.done:
                break

        pos = self.ship.getPos(grid)
        self.assertLess((pos - Point3(20000, -13000, 0)).length(), fsm.WaypointRadius)
        self.assertIsNone(fsm._currentDestination)

    def test_ship_steers_around_islands(self):
        fsm = self.makeShips()
        fsm._islandSpheres = [(0, 1000, 500)]
        fsm._startMovementTo(Point3(0, 5000, 0), fsm._getShipSpeed())
        self.ship.setY(300)
        self.assertNotAlmostEqual(fsm._getDesiredHeading(), 0.0)

    def sailTo(self, fsm, destination, speed, steps=2000):
        closest = {}
        fsm._startMovementTo(destination, speed)
        for _ in range(steps):
            pos = self.ship.getPos()
            for centerX, centerY, radius in fsm._islandSpheres:
                dist = math.hypot(pos[0] - centerX, pos[1] - centerY)
                closest[(centerX, centerY)] = min(closest.get((centerX, centerY), dist), dist)

            if fsm._moveTask(None) == Task.done:
                return True, closest

        return False, closest

    def test_ship_sails_around_an_island_in_its_way(self):
        fsm = self.makeShips()
        fsm._islandSpheres = [(0, 3000, 1000)]
        arrived, closest = self.sailTo(fsm, Point3(0, 6000, 0), fsm._getShipSpeed(combatMode=True))
        self.assertTrue(arrived)
        self.assertGreater(closest[(0, 3000)], 1000)

    def test_ship_threads_between_two_islands(self):
        fsm = self.makeShips()
        fsm._islandSpheres = [(-1600, 3000, 1000), (1600, 3000, 1000)]
        arrived, closest = self.sailTo(fsm, Point3(0, 6000, 0), fsm._getShipSpeed())
        self.assertTrue(arrived)
        for dist in closest.values():
            self.assertGreater(dist, 1000)

    def test_ship_inside_an_islands_buffer_heads_back_out(self):
        fsm = self.makeShips()
        fsm._islandSpheres = [(0, 0, 1000)]
        self.ship.setPos(0, -1100, 0)
        fsm._startMovementTo(Point3(0, 5000, 0), fsm._getShipSpeed())
        self.assertAlmostEqual(abs(fsm._normalizeAngle(fsm._getDesiredHeading())), 180.0, places=3)

    def test_ship_never_sails_further_into_an_island(self):
        fsm = self.makeShips()
        fsm._islandSpheres = [(0, 0, 1000)]
        self.ship.setPos(0, -900, 0)
        self.assertTrue(fsm._isRunningAground(0, -900, 0, -850))
        self.assertFalse(fsm._isRunningAground(0, -900, 0, -950))

    def test_patrol_engages_player_ship_within_aggro_radius(self):
        fsm = self.makeShips()
        self.target.setPos(500, 0, 0)
        self.assertIs(fsm._findNearestEnemy(), self.target)
        fsm._GameFSMShipAI__patrolThink(None)
        self.ship.b_setGameState.assert_called_once_with('AttackChase', 0)
        self.assertIs(fsm.targetShip, self.target)

        self.target.setPos(50000, 0, 0)
        self.assertIsNone(fsm._findNearestEnemy())

    def test_npc_ships_ignore_each_other(self):
        fsm = self.makeShips()
        self.target.baseTeam = ShipGlobals.NAVY_TEAM
        self.assertFalse(fsm._isValidTarget(self.target))

    def test_broadside_fires_when_target_is_abeam(self):
        fsm = self.makeShips()
        self.ship.broadside = Mock()
        self.ship.broadside.fireAtTarget.return_value = True

        self.target.setPos(0, 500, 0)
        self.assertFalse(fsm._attemptBroadside(self.target))

        self.target.setPos(500, 0, 0)
        self.assertTrue(fsm._attemptBroadside(self.target))
        self.ship.broadside.fireAtTarget.assert_called_once_with(
            self.target, ShipGlobals.BROADSIDE_RIGHT, Vec3(0))
        self.assertFalse(fsm._attemptBroadside(self.target))

    def test_broadside_leads_a_moving_target(self):
        fsm = self.makeShips()
        self.ship.broadside = Mock()
        self.ship.broadside.fireAtTarget.return_value = True
        self.target.setPos(500, 0, 0)
        with patch.object(builtins, 'globalClock') as clock:
            clock.getFrameTime.return_value = 100
            self.assertTrue(fsm._attemptBroadside(self.target))
            clock.getFrameTime.return_value = 109
            self.target.setPos(770, 0, 0)
            self.assertFalse(fsm._attemptBroadside(self.target))
            clock.getFrameTime.return_value = 110
            self.target.setPos(800, 0, 0)
            self.assertTrue(fsm._attemptBroadside(self.target))

        self.ship.broadside.fireAtTarget.assert_called_with(
            self.target, ShipGlobals.BROADSIDE_RIGHT, Vec3(30, 0, 0))

    def makeBroadside(self, targetClass=PlayerShipAI):
        fsm = self.makeShips()
        if targetClass is NPCShipAI:
            self.target = makeShip(cls=NPCShipAI, doId=2000, air=self.ship.air,
                npcShip=1, baseTeam=ShipGlobals.NAVY_TEAM)

        broadside = DistributedShipBroadsideAI.__new__(DistributedShipBroadsideAI)
        NodePath.__init__(broadside, 'broadside')
        broadside.air = self.ship.air
        broadside.doId = 77
        broadside.shipId = self.ship.doId
        broadside.leftBroadside = [1, 1]
        broadside.rightBroadside = [1, 1, 1]
        broadside.leftBroadsideEnabledState = [1, 1]
        broadside.rightBroadsideEnabledState = [1, 1, 1]
        broadside.sendUpdate = Mock()

        locators = NodePath('locators')
        for side in ('left', 'right'):
            group = locators.attachNewNode('broadsides_' + side)
            for index in range(3):
                group.attachNewNode('broadside_%s_%d' % (side, index)).setZ(10)

        collisionModel = NodePath('hull')
        panel = CollisionNode('collision_panel_0')
        panel.addSolid(CollisionSphere(0, 0, 10, 10))
        collisionModel.attachNewNode(panel)
        patcher = patch('pirates.battle.DistributedShipBroadsideAI._loadShipModel',
            side_effect=lambda modelClass, suffix: locators if suffix == 'locators' else collisionModel)
        patcher.start()
        self.addCleanup(patcher.stop)

        class Grid(NodePath):
            def getZoneFromXYZ(self, pos):
                return 100 if pos[0] < 2000 else 101

            def getZoneCellOrigin(self, zoneId):
                return (200, 300, 0)

        grid = Grid('grid')
        cell = grid.attachNewNode('cell')
        cell.setPos(2000, 0, 0)
        self.ship.reparentTo(grid)
        self.ship.getParentObj = lambda: grid
        self.target.reparentTo(cell)
        self.target.getParentObj = lambda: grid
        self.target.isDeleted = lambda: False
        self.target.setPos(grid, 500, 0, 0)
        return broadside, grid

    def launchBroadsideShots(self):
        launches = list(self.taskMgr.doMethodLater.call_args_list)
        self.taskMgr.doMethodLater.reset_mock()
        for shot in launches:
            shot.args[1](*shot.kwargs['extraArgs'])

        return list(self.taskMgr.doMethodLater.call_args_list)

    def runBroadsideShot(self, scheduled, move=None):
        task = SimpleNamespace(delayTime=0)
        with patch.object(builtins, 'globalClock') as clock:
            for step in range(1, 201):
                elapsed = step * 0.05
                clock.getFrameTime.return_value = 100.0 + elapsed
                if move is not None:
                    move(elapsed)
                result = scheduled.args[1](*scheduled.kwargs['extraArgs'], task)
                if result == Task.done:
                    return elapsed

        self.fail('Broadside projectile did not finish')

    def test_broadside_checks_each_transmitted_impact_and_delay(self):
        broadside, grid = self.makeBroadside()
        self.target.handleShipDamage = Mock()
        # Two aimed shots and one deliberately wide miss.
        with patch('random.random', side_effect=[0.0, 1.0, 0.0]), \
                patch('random.uniform', return_value=0.0), \
                patch('random.choice', side_effect=[0, 1, 0]):
            self.assertTrue(broadside.fireAtTarget(self.target, ShipGlobals.BROADSIDE_RIGHT))

        args = broadside.sendUpdate.call_args[0][1]
        self.assertEqual(args[1], [0, 1, 0])
        self.assertEqual(args[3], 100)
        self.assertEqual(len(self.taskMgr.doMethodLater.call_args_list), 3)
        launches = list(self.taskMgr.doMethodLater.call_args_list)
        for i, scheduled in enumerate(launches):
            self.assertEqual(scheduled.args[0], 0.5 + args[1][i])

        for scheduled in self.launchBroadsideShots():
            self.assertEqual(scheduled.args[0], broadside.ShotCollisionPeriod)
            self.runBroadsideShot(scheduled)

        self.assertEqual(self.target.handleShipDamage.call_count, 2)
        self.assertLess(self.target.handleShipDamage.call_args.args[0], 0)

    def test_broadside_hits_a_ship_before_the_aim_point(self):
        broadside, grid = self.makeBroadside()
        self.target.handleShipDamage = Mock()
        # Use the synthetic test hull, independent of installed game assets.
        collisionModel = NodePath('hull')
        panel = CollisionNode('collision_panel_0')
        panel.addSolid(CollisionSphere(0, 0, 10, 10))
        collisionModel.attachNewNode(panel)
        shot = _BroadsideShot(self.target, grid, collisionModel,
            Point3(0, 0, 6), Point3(1000, 0, 6), 2)
        scheduled = SimpleNamespace(args=(0.05, broadside._DistributedShipBroadsideAI__trackBroadsideShot),
            kwargs={'extraArgs': [shot, 50]})
        elapsed = self.runBroadsideShot(scheduled)
        self.assertLess(elapsed, 2.0)
        self.target.handleShipDamage.assert_called_once()

    def test_broadside_hits_a_ship_that_moves_into_the_projectile_path(self):
        broadside, grid = self.makeBroadside()
        self.target.setPos(grid, 500, 80, 0)
        self.target.handleShipDamage = Mock()
        collisionModel = NodePath('hull')
        panel = CollisionNode('collision_panel_0')
        panel.addSolid(CollisionSphere(0, 0, 10, 10))
        collisionModel.attachNewNode(panel)
        shot = _BroadsideShot(self.target, grid, collisionModel,
            Point3(0, 0, 6), Point3(1000, 0, 6), 2)
        scheduled = SimpleNamespace(args=(0.05, broadside._DistributedShipBroadsideAI__trackBroadsideShot),
            kwargs={'extraArgs': [shot, 50]})
        self.runBroadsideShot(scheduled,
            lambda elapsed: self.target.setPos(grid, 500, 80 * (1 - elapsed), 0))
        self.target.handleShipDamage.assert_called_once()

    def test_broadside_stops_at_water_before_reaching_a_ship(self):
        broadside, grid = self.makeBroadside()
        self.target.handleShipDamage = Mock()
        collisionModel = NodePath('hull')
        panel = CollisionNode('collision_panel_0')
        panel.addSolid(CollisionSphere(0, 0, 10, 10))
        collisionModel.attachNewNode(panel)
        shot = _BroadsideShot(self.target, grid, collisionModel,
            Point3(0, 0, 6), Point3(500, 0, -20), 1)
        scheduled = SimpleNamespace(args=(0.05, broadside._DistributedShipBroadsideAI__trackBroadsideShot),
            kwargs={'extraArgs': [shot, 50]})
        self.runBroadsideShot(scheduled)
        self.target.handleShipDamage.assert_not_called()

    def test_broadside_can_hit_above_the_client_water_collision_plane(self):
        broadside, grid = self.makeBroadside()
        self.target.setPos(grid, 500, 0, -7)
        self.target.handleShipDamage = Mock()
        collisionModel = NodePath('hull')
        panel = CollisionNode('collision_panel_0')
        panel.addSolid(CollisionSphere(0, 0, 10, 3))
        collisionModel.attachNewNode(panel)
        shot = _BroadsideShot(self.target, grid, collisionModel,
            Point3(0, 0, 6), Point3(500, 0, -2), 1)
        scheduled = SimpleNamespace(args=(0.05, broadside._DistributedShipBroadsideAI__trackBroadsideShot),
            kwargs={'extraArgs': [shot, 50]})
        self.runBroadsideShot(scheduled)
        self.target.handleShipDamage.assert_called_once()

    def test_broadside_aims_wide_more_often_at_long_range(self):
        broadside, grid = self.makeBroadside()
        rng = random.Random(127)
        rates = []
        with patch('random.random', side_effect=rng.random), \
                patch('random.uniform', side_effect=rng.uniform), \
                patch('random.choice', side_effect=rng.choice):
            for distance in (500, 2000):
                self.target.setPos(grid, distance, 0, 0)
                aimed = 0
                for _ in range(200):
                    broadside.fireAtTarget(self.target, ShipGlobals.BROADSIDE_RIGHT)
                    points = broadside.sendUpdate.call_args.args[1][2]
                    aimed += sum(abs(point[1] + 300) < 3 for point in points)
                    self.taskMgr.doMethodLater.reset_mock()

                rates.append(aimed / 600)

        self.assertGreater(rates[0], rates[1] + 0.1)
        self.assertGreater(rates[1], 0.3)
        self.assertLess(rates[0], 0.7)

    def test_broadside_wire_points_match_the_tracked_shots(self):
        broadside, grid = self.makeBroadside()
        with patch('random.random', return_value=0.0), \
                patch('random.uniform', return_value=0.14), \
                patch('random.choice', return_value=1):
            broadside.fireAtTarget(self.target, ShipGlobals.BROADSIDE_RIGHT)

        args = broadside.sendUpdate.call_args.args[1]
        dc = DCFile()
        self.assertTrue(dc.read('astron/dclass/otp.dc'))
        self.assertTrue(dc.read('astron/dclass/pirates.dc'))
        field = dc.getClassByName('DistributedShipBroadside').getFieldByName('doBroadside')
        packer = DCPacker()
        packer.beginPack(field)
        field.packArgs(packer, args)
        self.assertTrue(packer.endPack())
        unpacker = DCPacker()
        unpacker.setUnpackData(packer.getBytes())
        unpacker.beginUnpack(field)
        decoded = field.unpackArgs(unpacker)
        self.assertTrue(unpacker.endUnpack())
        self.assertEqual(decoded[1], args[1])
        self.assertEqual(decoded[2], args[2])
        self.assertEqual(decoded[4], args[4])
        for index, scheduled in enumerate(self.taskMgr.doMethodLater.call_args_list):
            point = scheduled.kwargs['extraArgs'][6]
            expected = Point3(*decoded[2][index]) + Point3(*grid.getZoneCellOrigin(decoded[3]))
            self.assertLess((point - expected).length(), 0.001)

    def test_broadside_hits_real_hull_collision_when_assets_are_available(self):
        path = Filename('models/shipparts/interceptorL1-collisions.bam')
        if not VirtualFileSystem.getGlobalPtr().resolveFilename(path, getModelPath().getValue()):
            self.skipTest('ship collision assets are not installed')

        broadside, grid = self.makeBroadside()
        broadside.rightBroadside = [1, 1, 0]
        self.target.handleShipDamage = Mock()
        with patch('pirates.battle.DistributedShipBroadsideAI._loadShipModel', side_effect=_loadShipModel), \
                patch('random.random', side_effect=[0.0, 1.0]), \
                patch('random.uniform', return_value=0.0), \
                patch('random.choice', return_value=0):
            self.assertTrue(broadside.fireAtTarget(self.target, ShipGlobals.BROADSIDE_RIGHT))

        scheduled = self.launchBroadsideShots()
        self.assertEqual(len(scheduled), 2)
        elapsed = self.runBroadsideShot(scheduled[0])
        self.assertLessEqual(elapsed, 1.0)
        self.runBroadsideShot(scheduled[1])
        self.target.handleShipDamage.assert_called_once()

    def test_broadside_misses_when_ship_moves_before_impact(self):
        broadside, grid = self.makeBroadside()
        self.target.handleShipDamage = Mock()
        with patch('random.random', return_value=0.0), \
                patch('random.uniform', return_value=0.0), \
                patch('random.choice', return_value=0):
            broadside.fireAtTarget(self.target, ShipGlobals.BROADSIDE_RIGHT)

        impacts = self.launchBroadsideShots()
        self.target.setPos(grid, 700, 0, 0)
        for scheduled in impacts:
            self.runBroadsideShot(scheduled)
        self.target.handleShipDamage.assert_not_called()

    def test_broadside_leads_and_hits_a_steadily_moving_ship(self):
        broadside, grid = self.makeBroadside()
        self.target.handleShipDamage = Mock()
        with patch('random.random', return_value=0.0), \
                patch('random.uniform', return_value=0.0), \
                patch('random.choice', return_value=0):
            broadside.fireAtTarget(self.target, ShipGlobals.BROADSIDE_RIGHT, Vec3(30, 0, 0))

        self.target.setPos(grid, 515, 0, 0)
        impacts = self.launchBroadsideShots()
        for shot in impacts:
            self.target.setPos(grid, 515, 0, 0)
            self.runBroadsideShot(shot, lambda elapsed: self.target.setPos(grid, 515 + 30 * elapsed, 0, 0))
        self.assertEqual(self.target.handleShipDamage.call_count, 3)

    def test_broadside_only_fires_enabled_ports_at_npc_ship(self):
        broadside, grid = self.makeBroadside(NPCShipAI)
        broadside.rightBroadside = [1, 0, 1]
        broadside.rightBroadsideEnabledState = [1, 1, 0]
        self.target.takeDamage = Mock()
        with patch('random.random', return_value=0.0), \
                patch('random.uniform', return_value=0.0), \
                patch('random.choice', return_value=0):
            self.assertTrue(broadside.fireAtTarget(self.target, ShipGlobals.BROADSIDE_RIGHT))

        scheduled = self.launchBroadsideShots()
        self.assertEqual(len(scheduled), 1)
        self.runBroadsideShot(scheduled[0])
        self.target.takeDamage.assert_called_once()
        self.assertEqual(self.target.takeDamage.call_args.kwargs, {'applyModifiers': False})

    def test_broadside_cannon_disabled_before_launch_cannot_damage(self):
        broadside, grid = self.makeBroadside()
        with patch('random.random', return_value=0.0), \
                patch('random.uniform', return_value=0.0), \
                patch('random.choice', return_value=1):
            broadside.fireAtTarget(self.target, ShipGlobals.BROADSIDE_RIGHT)

        broadside.rightBroadsideEnabledState = [0, 0, 0]
        self.assertEqual(self.launchBroadsideShots(), [])

    def test_broadside_does_not_fire_without_collision_assets(self):
        broadside, grid = self.makeBroadside()
        with patch('pirates.battle.DistributedShipBroadsideAI._loadShipModel', return_value=None):
            self.assertFalse(broadside.fireAtTarget(self.target, ShipGlobals.BROADSIDE_RIGHT))

        broadside.sendUpdate.assert_not_called()
        self.taskMgr.doMethodLater.assert_not_called()

    def test_broadside_does_not_fire_with_an_empty_collision_model(self):
        broadside, grid = self.makeBroadside()
        with patch('pirates.battle.DistributedShipBroadsideAI._loadShipModel', return_value=NodePath('empty')):
            self.assertFalse(broadside.fireAtTarget(self.target, ShipGlobals.BROADSIDE_RIGHT))

        broadside.sendUpdate.assert_not_called()

    def test_broadside_does_not_damage_a_protected_or_removed_target(self):
        broadside, grid = self.makeBroadside()
        self.target.handleShipDamage = Mock()
        with patch('random.random', return_value=0.0), \
                patch('random.uniform', return_value=0.0), \
                patch('random.choice', return_value=0):
            broadside.fireAtTarget(self.target, ShipGlobals.BROADSIDE_RIGHT)

        impacts = self.launchBroadsideShots()
        self.target.hasSpawnBuff = lambda: True
        self.runBroadsideShot(impacts[0])
        self.target.hasSpawnBuff = lambda: False
        del self.target.air.doId2do[self.target.doId]
        self.runBroadsideShot(impacts[1])
        broadside.air = None
        self.runBroadsideShot(impacts[2])
        self.target.handleShipDamage.assert_not_called()

    def test_damage_engages_attacker(self):
        fsm = self.makeShips()
        fsm.onDamageReceived(self.target.doId, 50)
        self.ship.b_setGameState.assert_called_once_with('AttackChase', 0)


class BroadsideClientTests(unittest.TestCase):

    def test_disabled_port_does_not_hide_later_cannon_shots(self):
        import types

        shipModule = types.ModuleType('pirates.ship.DistributedShip')
        shipModule.DistributedShip = type('DistributedShip', (), {})
        spec = importlib.util.spec_from_file_location('pirates.battle._broadside_test',
            'pirates/battle/DistributedShipBroadside.py')
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'pirates.ship.DistributedShip': shipModule}):
            spec.loader.exec_module(module)

        disabled = Mock(isEnabled=Mock(return_value=False))
        enabled = Mock(isEnabled=Mock(return_value=True))
        grid = SimpleNamespace(getZoneCellOrigin=lambda zone: (0, 0, 0))
        for side in (ShipGlobals.BROADSIDE_LEFT, ShipGlobals.BROADSIDE_RIGHT):
            broadside = SimpleNamespace(localAvatarUsingWeapon=False,
                cr=SimpleNamespace(activeWorld=SimpleNamespace(worldGrid=grid)),
                leftPlayShots=[], rightPlayShots=[], leftBroadside=[disabled, enabled],
                rightBroadside=[disabled, enabled], setCannonAnim=Mock(),
                _DistributedShipBroadside__requestAttack=Mock())
            with patch.object(module, 'Sequence', return_value=Mock()) as sequence:
                module.DistributedShipBroadside.doBroadside(broadside, side, [0, 0],
                    [(10, 10, 10), (20, 20, 20)], 100, 1)

            self.assertEqual(sequence.call_count, 1)
            sequence.return_value.start.assert_called_once_with(0.0)


class FlagshipBoardingTests(_TaskPatchedTestCase):

    def setUp(self):
        _TaskPatchedTestCase.setUp(self)
        air = makeAir(battleMgr=Mock(), questMgr=Mock())
        grid = NodePath('grid')
        self.flagship = makeShip(cls=NPCShipAI, air=air, npcShip=1, isFlagship=1, isBoardable=1,
            baseTeam=ShipGlobals.NAVY_TEAM, shipClass=ShipGlobals.NAVY_FERRET, deckCrew=[], objectData={})
        self.attacker = makeShip(doId=2000, air=air, captainId=42, crew=[42, 43])
        for ship in (self.flagship, self.attacker):
            ship.reparentTo(grid)
            ship.getParentObj = lambda: grid
            ship.getDeleteEvent = lambda ship=ship: 'delete-%d' % ship.doId
            ship.accept = Mock()
            ship.ignore = Mock()
            trackGameState(ship)

        makeFSM(self.flagship, 'AttackChase')
        self.flagship.gameState = ['AttackChase', 0, 0]
        self.flagship.gameFSM.getCurrentOrNextState = lambda: self.flagship.gameState[0]
        self.captain = SimpleNamespace(doId=42, getCrewShipId=lambda: 2000)
        air.doId2do[42] = self.captain

    def cripple(self):
        self.flagship.handleShipDamage(-5000, self.attacker)
        self.assertEqual(self.flagship.gameState[0], 'WaitingForGrapple')

    def test_crippled_flagship_waits_for_grapples(self):
        self.cripple()
        self.assertEqual(self.flagship.boardableShipId, self.attacker.doId)
        self.assertEqual(self.attacker.boardableShipId, self.flagship.doId)
        self.flagship.sendUpdate.assert_any_call('setSinkTimer', [int(self.flagship.CrippledTimeout), ANY])

    def test_regular_ship_still_sinks(self):
        self.flagship.isFlagship = 0
        self.flagship.handleShipDamage(-5000, self.attacker)
        self.assertEqual(self.flagship.gameState[0], 'Sinking')

    def test_grapples_pull_the_flagship_into_position(self):
        self.cripple()
        stranger = SimpleNamespace(doId=99, getCrewShipId=lambda: 0)
        self.flagship.handleGrappleHit(stranger, 1)
        self.assertEqual(self.attacker.landedGrapples, [])

        self.flagship.handleGrappleHit(self.captain, 1)
        self.assertEqual(self.attacker.landedGrapples, [[self.flagship.doId, 1]])
        self.assertEqual(self.flagship.gameState[0], 'GrappleLerping')
        self.flagship.handleGrappleHit(self.captain, 2)
        self.assertEqual(len(self.attacker.landedGrapples), 2)
        self.assertEqual(self.flagship.grappleArriveTime, 100.0 + self.flagship.GrapplePullTime / 2)

        self.flagship.setPos(500, 0, 0)
        self.flagship.grappleArriveTime = 0
        self.flagship._NPCShipAI__grappleLerpTask(None)
        self.assertEqual(self.flagship.gameState[0], 'InPosition')
        self.assertEqual(self.attacker.gameState[0], 'InBoardingPosition')
        self.assertTrue(self.attacker.isInBoardingPosition)
        self.assertAlmostEqual(self.flagship.getX(), self.flagship.BoardingOffset)

    def test_captain_starts_boarding_and_crew_swing_over(self):
        self.cripple()
        self.flagship.gameState = ['InPosition', 0, 0]
        self.flagship.spawnDeckCrew = Mock()
        self.attacker.air.getAvatarIdFromSender.return_value = 42
        self.attacker.requestBoardFlagship(self.flagship.doId)

        self.assertEqual(self.flagship.gameState[0], 'Boarded')
        self.flagship.spawnDeckCrew.assert_called_once_with()
        self.attacker.sendUpdate.assert_any_call('setBoardingSuccess', [self.flagship.doId, ANY])

        self.flagship.d_setMovie = Mock()
        self.flagship.requestBoard(42)
        self.flagship.d_setMovie.assert_called_once_with(ShipGlobals.SHIP_MOVIE_BOARD, 42, self.attacker.doId, 0)

    def test_npc_ships_cannot_be_boarded_directly(self):
        self.attacker.boardableShipId = 0
        self.flagship.air.getAvatarIdFromSender.return_value = 42
        self.flagship.d_setMovie = Mock()
        self.flagship.requestBoard(42)
        self.flagship.d_setMovie.assert_not_called()

    def test_defeating_the_crew_sinks_the_flagship(self):
        self.cripple()
        self.flagship.gameState = ['Boarded', 0, 0]
        self.flagship.crew = [42]
        npc = SimpleNamespace(getHp=lambda: [0, 0], isDeleted=lambda: False)
        self.flagship.deckCrew = [npc]
        self.attacker.d_setMovie = Mock()
        self.flagship._NPCShipAI__checkDeckCrew(None)

        self.assertEqual(self.flagship.gameState[0], 'Defeated')
        self.attacker.d_setMovie.assert_called_once_with(ShipGlobals.SHIP_MOVIE_BOARD, 42, self.flagship.doId, 0)

        self.flagship._NPCShipAI__defeatedSink(None)
        self.assertEqual(self.flagship.gameState[0], 'Sinking')
        self.assertEqual(self.attacker.boardableShipId, 0)

    def test_boarding_does_not_put_away_empty_attacker_ship_and_wheel_works_after_return(self):
        from pirates.pirate.DistributedPlayerPirateAI import DistributedPlayerPirateAI
        from pirates.shipparts.DistributedSteeringWheelAI import DistributedSteeringWheelAI

        self.cripple()
        self.attacker.b_setGameState('InBoardingPosition', 0)
        self.attacker.isInBoardingPosition = 1
        self.attacker.PutAwayWhenEmpty = True
        self.attacker.crew = [42]
        self.attacker.parentId = 900
        self.attacker.b_setLocation = Mock()
        self.attacker.air.worldGridManager = Mock()

        captain = DistributedPlayerPirateAI.__new__(DistributedPlayerPirateAI)
        captain.doId = 42
        captain.getDeleteEvent = lambda: 'delete-42'
        captain.b_setShipId = Mock()
        captain.b_setActiveShipId = Mock()
        captain.b_setCrewShipId = Mock()

        # Solo captain swings over to the flagship, emptying their own ship:
        self.attacker._playerDeparted(captain)
        self.assertEqual(self.attacker.crew, [])
        self.assertEqual(self.attacker.gameState[0], 'InBoardingPosition')
        self.assertTrue(self.attacker.isSailable())
        self.attacker.b_setLocation.assert_not_called()

        # Captain defeats the flagship crew and swings back onto their ship:
        self.flagship.gameState = ['Boarded', 0, 0]
        self.flagship.crew = [42]
        npc = SimpleNamespace(getHp=lambda: [0, 0], isDeleted=lambda: False)
        self.flagship.deckCrew = [npc]
        self.attacker.d_setMovie = Mock()
        self.flagship._NPCShipAI__checkDeckCrew(None)

        self.flagship.crew = []
        self.attacker.crew = [42]
        self.flagship._NPCShipAI__defeatedSink(None)

        self.assertEqual(self.attacker.gameState[0], 'Adrift')
        self.assertTrue(self.attacker.isSailable())

        wheel = DistributedSteeringWheelAI.__new__(DistributedSteeringWheelAI)
        wheel.ship = self.attacker
        wheel.userId = 0
        wheel.air = self.attacker.air
        self.assertEqual(wheel.handleRequestInteraction(captain, 0, False), wheel.ACCEPT)

    def test_release_boarding_ship_puts_away_empty_attacker_when_crew_never_returns(self):
        self.cripple()
        self.attacker.b_setGameState('InBoardingPosition', 0)
        self.attacker.isInBoardingPosition = 1
        self.attacker.PutAwayWhenEmpty = True
        self.attacker.crew = []
        self.attacker.parentId = 900
        self.attacker.b_setLocation = Mock()
        self.flagship.crew = []

        self.flagship.releaseBoardingShip()
        self.assertEqual(self.attacker.gameState[0], 'PutAway')
        self.attacker.b_setLocation.assert_called_once_with(900, 0)

    def test_boarding_timeout_sinks_the_flagship(self):
        self.cripple()
        self.flagship._NPCShipAI__crippledTimeout(None)
        self.assertEqual(self.flagship.gameState[0], 'Sinking')
        self.assertEqual(self.attacker.landedGrapples, [])

    def test_grapple_projectile_is_routed_to_the_flagship(self):
        from pirates.battle.WeaponBaseAI import WeaponBaseAI
        from pirates.uberdog.UberDogGlobals import InventoryType

        weapon = WeaponBaseAI.__new__(WeaponBaseAI)
        weapon.air = self.flagship.air
        weapon.air.targetMgr = Mock()
        weapon.air.getAvatarIdFromSender.return_value = 42
        weapon.sendUpdate = Mock()
        self.flagship.handleGrappleHit = Mock()
        weapon.suggestProjectileSkillResult(InventoryType.CannonShoot, InventoryType.CannonGrappleHook,
            0, self.flagship.doId, [], [0, 0, 0], [0, 0, 1], [0, 99, 3], 0)

        self.flagship.handleGrappleHit.assert_called_once_with(self.captain, 3)
        self.flagship.air.battleMgr.willWeaponHit.assert_not_called()


class FlagshipDeckCrewTests(_TaskPatchedTestCase):

    # however many of the crew come aboard, they stand at least this far from each other...
    MinCrewSpacing = 6.0

    # ...and this far clear of the masts, wheel and cannons on the deck:
    ObstacleClearance = 5.0

    def setUp(self):
        _TaskPatchedTestCase.setUp(self)

        # the crew are the real npc classes, the clients see them through their dclasses...
        self.dcFile = DCFile()
        self.assertTrue(self.dcFile.read('astron/dclass/otp.dc'))
        self.assertTrue(self.dcFile.read('astron/dclass/pirates.dc'))
        dclasses = [self.dcFile.getClass(i) for i in range(self.dcFile.getNumClasses())]
        self.air = makeAir(dclassesByName={dclass.getName() + 'AI': dclass for dclass in dclasses},
            sendUpdate=Mock(), battleMgr=Mock(), targetMgr=Mock())
        self.grid = NodePath('grid')
        self.crew = []

    def tearDown(self):
        for npc in self.crew:
            npc.gameFSM.ignoreAll()

        _TaskPatchedTestCase.tearDown(self)

    def makeFlagship(self, shipClass):
        flagship = makeShip(cls=NPCShipAI, air=self.air, npcShip=1, isFlagship=1, isBoardable=1,
            baseTeam=FlagshipGlobals.getFlagshipTeam(shipClass), shipClass=shipClass, deckCrew=[])

        # out on the ocean grid and turned about, the posts on it's deck are relative to it:
        flagship.reparentTo(self.grid)
        flagship.setPosHpr(1200, -800, 0, 37, 0, 0)
        return flagship

    def getRequiredField(self, obj, fieldName):
        # the value of a required field the clients are sent as the object is generated,
        # packed from it's getter as the AI repository does (DCClass.aiFormatGenerate)...
        field = obj.dclass.getFieldByName(fieldName)
        packer = DCPacker()
        packer.beginPack(field)
        self.assertTrue(obj.dclass.packRequiredField(packer, obj, field))
        self.assertTrue(packer.endPack())
        unpacker = DCPacker()
        unpacker.setUnpackData(packer.getBytes())
        unpacker.beginUnpack(field)
        value = field.unpackArgs(unpacker)
        self.assertTrue(unpacker.endUnpack())
        return value[0]

    def spawnDeckCrew(self, flagship):
        generated = []

        def generateChildWithRequired(npc, zoneId):
            npc.doId = 5000 + len(generated)
            posHpr = tuple(self.getRequiredField(npc, fieldName) for fieldName in ('setX', 'setY', 'setZ', 'setH'))
            generated.append((npc, zoneId, posHpr))

        flagship.generateChildWithRequired = Mock(side_effect=generateChildWithRequired)
        flagship.spawnDeckCrew()
        self.crew.extend(flagship.deckCrew)
        return generated

    def getSentUpdates(self, obj, fieldName):
        return [args for sender, name, args in (sent.args for sent in self.air.sendUpdate.call_args_list)
            if sender is obj and name == fieldName]

    def test_crew_is_generated_at_their_own_posts_on_the_deck(self):
        for shipClass in (ShipGlobals.NAVY_MAN_O_WAR, ShipGlobals.SKEL_BLOOD_SCOURGE_FR):
            flagship = self.makeFlagship(shipClass)
            generated = self.spawnDeckCrew(flagship)
            posts = NPCShipAI.DeckCrewPositions[ShipGlobals.getModelClass(shipClass)]
            self.assertEqual(len(generated), FlagshipGlobals.getFlagshipCrewSize(shipClass))
            self.assertEqual([npc for npc, zoneId, posHpr in generated], flagship.deckCrew)

            # each of the crew is generated standing at a post of it's own on the deck, relative
            # to the flagship wherever it is on the ocean (as the clients place them on it)...
            standing = set()
            for npc, zoneId, (x, y, z, h) in generated:
                self.assertEqual(zoneId, PiratesGlobals.ShipZoneOnDeck)
                self.assertIn((x, y, z), posts)
                self.assertNotIn((x, y, z), standing)
                standing.add((x, y, z))
                self.assertEqual(h, NPCShipAI.getDeckCrewHpr((x, y, z))[0])
                self.assertEqual(list(npc.getSpawnPos()), [x, y, z])
                self.assertAlmostEqual(npc.getInitZ(), z)

                # ...which the state server holds for the boarders gaining interest in the deck later on:
                sent = self.getSentUpdates(npc, 'setSmPosHpr')
                self.assertEqual(len(sent), 1)
                self.assertEqual([round(value, 1) for value in sent[0][:3]], [x, y, z])
                self.assertAlmostEqual(sent[0][3] % 360, h, places=1)

    def test_crew_holds_their_posts_and_reports_their_deaths_to_the_flagship(self):
        flagship = self.makeFlagship(ShipGlobals.EITC_CORVETTE)
        npc, zoneId, (x, y, z, h) = self.spawnDeckCrew(flagship)[0]

        # their post on deck is their spawn node, they stand guard over it rather than wander...
        post = npc.getSpawnNode()
        self.assertIsInstance(post, DeckCrewPost)
        self.assertEqual(tuple(post.objectData['Pos']), (x, y, z))
        self.assertEqual(npc.gameFSM.getGuardRadius(), DeckCrewPost.GuardRadius)
        self.assertFalse(npc.canWander())

        # ...face the way they did once they are back at it after a fight...
        npc.setPosHpr(x + 3, y - 2, z, 10, 0, 0)
        npc.gameFSM.exitBreakCombat()
        self.assertEqual(self.getRequiredField(npc, 'setH'), h)

        # ...and the flagship checks on the crew left standing as each of them dies:
        npc.gameFSM.enterDeath()
        self.taskMgr.doMethodLater.assert_any_call(0, ANY, flagship.uniqueName('check-deck-crew'))

    def test_every_flagship_hull_has_posts_spread_over_its_deck_for_the_whole_crew(self):
        for shipClass in FlagshipGlobals.ALL_FLAGSHIPS:
            with patch.object(NPCShipAI.notify, 'warning') as warning:
                posts = self.makeFlagship(shipClass).getDeckCrewPositions()

            warning.assert_not_called()
            self.assertGreaterEqual(len(posts), FlagshipGlobals.getFlagshipCrewSize(shipClass))
            for index, (x, y, z) in enumerate(posts):
                for otherX, otherY, otherZ in posts[index + 1:]:
                    self.assertGreaterEqual(math.hypot(x - otherX, y - otherY), self.MinCrewSpacing)

        # the crew of any other hull stands at the default hull's posts, rather than all in one place:
        with patch.object(NPCShipAI.notify, 'warning') as warning:
            posts = self.makeFlagship(ShipGlobals.NAVY_FERRET).getDeckCrewPositions()

        warning.assert_called_once()
        self.assertEqual(posts, NPCShipAI.DeckCrewPositions[NPCShipAI.DefaultDeckCrewHull])

    def loadDeckFloors(self, shipClass):
        # what the crew's gravity ray hits on deck (DistributedBattleNPC.updateCollisions and
        # DistributedShip.handleChildArrive), the hull's floors and the plane it's deck lies in,
        # the cabin's floors and railing, set up as in Hull and Cabin.setupCollisions...
        from panda3d.core import Loader
        from pirates.shipparts import CabinDNA, HullDNA

        deck = NodePath('deck')
        models = [(HullDNA.HullDict[ShipGlobals.getModelClass(shipClass)], ('collision_floors', 'collision_deck'))]
        cabinType = ShipGlobals.getBaseShipConfig(shipClass).get('setCabinType')
        if cabinType:
            models.append((CabinDNA.CabinDict[cabinType], ('collision_floors', 'collision_railing')))

        for prefix, floorNames in models:
            model = NodePath(Loader.getGlobalPtr().loadSync(Filename(prefix + '-collisions.bam'))).copyTo(deck)
            for floorName in floorNames:
                floors = model.find('**/' + floorName)
                if not floors.isEmpty():
                    floors.setCollideMask(floors.getCollideMask() | PiratesGlobals.ShipFloorBitmask)

        return deck

    def getFloorHeights(self, deck, x, y):
        from panda3d.core import BitMask32, CollisionHandlerQueue, CollisionPlane, CollisionRay, CollisionTraverser

        ray = CollisionNode('floor-ray')
        ray.addSolid(CollisionRay(x, y, 4000, 0, 0, -1))
        ray.setFromCollideMask(PiratesGlobals.ShipFloorBitmask)
        ray.setIntoCollideMask(BitMask32.allOff())
        rayPath = deck.attachNewNode(ray)
        queue = CollisionHandlerQueue()
        traverser = CollisionTraverser()
        traverser.addCollider(rayPath, queue)
        traverser.traverse(deck)
        rayPath.removeNode()
        return [(entry.getSurfacePoint(deck).getZ(), type(entry.getInto()) is CollisionPlane)
            for entry in queue.getEntries() if entry.hasSurfacePoint()]

    def getDeckObstacles(self, modelClass):
        from panda3d.core import Loader
        from pirates.shipparts import HullDNA

        locators = NodePath(Loader.getGlobalPtr().loadSync(Filename(HullDNA.HullDict[modelClass] + '-locators.bam')))
        obstacles = []
        for pattern in ('**/location_*mast*;+s', '**/location_wheel;+s', '**/cannon_*;+s'):
            for locator in locators.findAllMatches(pattern):
                pos = locator.getPos(locators)
                if pos.length() > 0.1:
                    obstacles.append(pos)

        return obstacles

    def test_crew_posts_are_clear_spots_on_the_real_decks_when_assets_are_available(self):
        from pirates.shipparts import HullDNA

        for resources in (REPO_ROOT / 'resources', REPO_ROOT.parent / 'resources'):
            if resources.is_dir():
                getModelPath().appendDirectory(Filename.fromOsSpecific(str(resources)))
            for name in ('phase_2', 'phase_3', 'phase_4', 'phase_5'):
                phase = resources / name
                if phase.is_dir():
                    getModelPath().appendDirectory(Filename.fromOsSpecific(str(phase)))

        path = Filename(HullDNA.HullDict[NPCShipAI.DefaultDeckCrewHull] + '-collisions.bam')
        if not VirtualFileSystem.getGlobalPtr().resolveFilename(path, getModelPath().getValue()):
            self.skipTest('ship collision assets are not installed')

        decks = {}
        for shipClass in FlagshipGlobals.ALL_FLAGSHIPS:
            decks.setdefault((ShipGlobals.getModelClass(shipClass),
                ShipGlobals.getBaseShipConfig(shipClass).get('setCabinType')), shipClass)

        for (modelClass, cabinType), shipClass in decks.items():
            deck = self.loadDeckFloors(shipClass)
            obstacles = self.getDeckObstacles(modelClass)
            for x, y, z in NPCShipAI.DeckCrewPositions[modelClass]:
                msg = '%s post %s' % (HullDNA.HullDict[modelClass], (x, y, z))

                # the client's gravity stands the crew member on the highest floor below
                # it's reach (DistributedBattleNPC.getFloorRayReach) above it's post...
                heights = self.getFloorHeights(deck, x, y)
                reachable = [height for height, isPlane in heights if height < z + 8.0]
                self.assertTrue(reachable, msg)
                self.assertAlmostEqual(max(reachable), z, delta=0.3, msg=msg)

                # ...which is the deck itself there, not just the plane it lies in, clear of everything on it:
                self.assertTrue(any(not isPlane and abs(height - z) <= 0.3 for height, isPlane in heights), msg)
                for obstacle in obstacles:
                    if abs(obstacle.getZ() - z) < 15.0:
                        self.assertGreaterEqual(math.hypot(obstacle.getX() - x, obstacle.getY() - y),
                            self.ObstacleClearance, msg)


class ShipSpawnNodeTests(unittest.TestCase):

    def makeShipManager(self):
        import importlib
        from pirates.ship import ShipManagerAI as shipManagerModule
        openFile = lambda name: importlib.import_module(
            'pirates.leveleditor.worldData.' + name[:-3]).objectStruct
        shipManager = shipManagerModule.ShipManagerAI(
            SimpleNamespace(worldCreator=SimpleNamespace(openFile=openFile)))
        shipManager.world = SimpleNamespace(getFileName=lambda: 'piratesWorld')
        return shipManager

    def test_spawn_nodes_and_their_routes_come_from_the_world_data(self):
        spawnNodes = self.makeShipManager().getShipSpawnNodes()
        self.assertEqual(len(spawnNodes), 12)

        kingfisher = [node for node in spawnNodes if node['uid'] == '1185235968.0dxschafe0'][0]
        self.assertEqual(kingfisher['shipClass'], ShipGlobals.NAVY_KINGFISHER)
        self.assertTrue(kingfisher['flagship'])
        self.assertEqual([tuple(round(c) for c in point) for point in kingfisher['route']],
            [(7537, 20772), (-20006, 15829)])

        # every node has a route to patrol, starting at the node itself...
        for spawnNode in spawnNodes:
            self.assertGreaterEqual(len(spawnNode['route']), 2)

    def test_each_spawn_node_keeps_one_ship_on_its_route(self):
        shipManager = self.makeShipManager()
        ships = []

        def spawnEnemyShip(shipClass, isFlagship=False, pos=None, patrolRoute=None):
            ship = SimpleNamespace(shipClass=shipClass, route=patrolRoute, pos=pos,
                isEmpty=lambda: False, isDeleted=lambda: False)
            ships.append(ship)
            return ship

        shipManager._spawnEnemyShip = spawnEnemyShip
        task = SimpleNamespace(again='again')
        shipManager._upkeepFlagshipPop(task)
        self.assertEqual(len(ships), 12)
        for ship in ships:
            self.assertEqual(ship.pos, ship.route[0])

        # nothing more while they're all out at sea, a sunk one is replaced...
        shipManager._upkeepFlagshipPop(task)
        self.assertEqual(len(ships), 12)
        ships[0].isDeleted = lambda: True
        shipManager._upkeepFlagshipPop(task)
        self.assertEqual(len(ships), 13)
        self.assertEqual(ships[-1].shipClass, ships[0].shipClass)


class PatrolRouteTests(_TaskPatchedTestCase):

    def test_ship_patrols_back_and_forth_along_its_route(self):
        ship = makeShip(cls=NPCShipAI, npcShip=1, shipClass=ShipGlobals.NAVY_FERRET)
        ship.getParentObj = lambda: None
        fsm = makeFSM(ship)
        fsm.setPatrolRoute([(0, 0), (0, 5000), (5000, 5000)])
        ship.setPos(0, 4900, 0)

        points = [tuple(fsm._getRandomPatrolPos())[:2] for _ in range(6)]
        self.assertEqual(points, [(0, 5000), (5000, 5000), (0, 5000), (0, 0), (0, 5000), (5000, 5000)])

        # after a chase the ship rejoins it's route wherever is nearest...
        fsm.targetShip = None
        fsm._routeIndex = None
        ship.setPos(100, 100, 0)
        self.assertEqual(tuple(fsm._getRandomPatrolPos())[:2], (0, 0))


class SteeredShipGridZoneTests(unittest.TestCase):

    def makeOceanGrid(self):
        from pirates.world import WorldGlobals
        from pirates.world.DistributedOceanGridAI import DistributedOceanGridAI
        oceanGrid = DistributedOceanGridAI.__new__(DistributedOceanGridAI)
        NodePath.__init__(oceanGrid, 'oceanGrid')
        oceanGrid.doId = 4000
        oceanGrid.startingZone = WorldGlobals.OCEAN_GRID_STARTING_ZONE
        oceanGrid.gridSize = WorldGlobals.OCEAN_GRID_SIZE
        oceanGrid.gridRadius = WorldGlobals.OCEAN_GRID_RADIUS
        oceanGrid.cellWidth = WorldGlobals.OCEAN_CELL_SIZE
        oceanGrid.style = 'Cartesian'
        return oceanGrid

    def test_steered_ship_follows_its_position_into_the_next_cell(self):
        oceanGrid = self.makeOceanGrid()
        gridManager = Mock()
        air = makeAir(worldGridManager=gridManager)
        crew = SimpleNamespace(doId=42)
        air.doId2do[crew.doId] = crew
        ship = makeShip(air=air, crew=[42])

        # like the grid parent, the ship hangs off the origin of a cell far from the
        # centre of the grid, so it's own position is relative to that cell...
        cellOrigin = oceanGrid.attachNewNode('cellOrigin')
        cellOrigin.setPos(oceanGrid.cellWidth * 5, oceanGrid.cellWidth * 3, 0)
        ship.reparentTo(cellOrigin)
        ship.getParentObj = lambda: oceanGrid
        ship.zoneId = oceanGrid.getZoneFromXYZ(cellOrigin.getPos())
        ship.setPos(10, 10, 0)
        ship.b_setLocation = Mock()

        with patch.object(builtins, 'taskMgr', Mock(), create=True) as taskMgr:
            ship.setClientController(42)
            delay, callback, name = taskMgr.doMethodLater.call_args[0]

        self.assertEqual(name, 'updateGridZone-1000')
        task = Mock()

        # still in the cell the ship is in, nothing to do, even though it's position
        # relative to that cell would put it in the middle of the grid...
        self.assertIs(callback(task), task.again)
        callback(task)
        ship.b_setLocation.assert_not_called()

        # sailed a full cell east, the helmsman's client gets the first chance to move it...
        ship.setPos(oceanGrid.cellWidth + 10, 10, 0)
        callback(task)
        ship.b_setLocation.assert_not_called()

        # still there on the next check, the ship moves into that cell so everyone sees it there...
        callback(task)
        ship.b_setLocation.assert_called_once_with(
            oceanGrid.doId, oceanGrid.getZoneFromXYZ(ship.getPos(oceanGrid)))
        self.assertEqual(oceanGrid.getZoneFromXYZ(ship.getPos(oceanGrid)), ship.zoneId + 1)

    def test_steered_ship_leaves_moving_it_to_the_helmsmans_client(self):
        # the helmsman's client moved the ship into the next cell before it's position
        # caught up, the ship must not be dragged back into the cell it left...
        oceanGrid = self.makeOceanGrid()
        ship = makeShip(air=makeAir(worldGridManager=Mock()), crew=[42])
        ship.reparentTo(oceanGrid)
        ship.getParentObj = lambda: oceanGrid
        ship.zoneId = oceanGrid.getZoneFromXYZ((oceanGrid.cellWidth + 10, 0, 0))
        ship.setPos(oceanGrid.cellWidth - 10, 0, 0)
        ship.b_setLocation = Mock()

        with patch.object(builtins, 'taskMgr', Mock(), create=True) as taskMgr:
            ship.setClientController(42)
            callback = taskMgr.doMethodLater.call_args[0][1]

        task = Mock()
        callback(task)
        ship.setPos(oceanGrid.cellWidth + 10, 0, 0)
        callback(task)
        callback(task)
        ship.b_setLocation.assert_not_called()

    def test_crew_interest_follows_the_ship_into_each_cell(self):
        # the crew's clients only see a single cell of their own, if the cells around
        # the ship stayed where they boarded the client agent would delete the ship
        # from under them once it sailed out of those cells...
        from pirates.distributed.DistributedCharterableObjectAI import DistributedCharterableObjectAI
        from pirates.movement.DistributedMovingObjectAI import DistributedMovingObjectAI

        def setLocation(obj, parentId, zoneId):
            obj.parentId = parentId
            obj.zoneId = zoneId

        oceanGrid = self.makeOceanGrid()
        gridManager = Mock()
        air = makeAir(worldGridManager=gridManager, getMsgType=Mock(return_value=0))
        crew = SimpleNamespace(doId=42)
        air.doId2do[crew.doId] = crew
        ship = makeShip(air=air, crew=[42, 43], parentId=oceanGrid.doId, zoneId=0)
        ship.getParentObj = lambda: oceanGrid
        zoneId = oceanGrid.getZoneFromXYZ((oceanGrid.cellWidth * 5, 0, 0))

        with patch.object(DistributedMovingObjectAI, 'setLocation', setLocation), \
                patch.object(DistributedCharterableObjectAI, 'setLocation', Mock()):
            ship.setLocation(oceanGrid.doId, zoneId)
            gridManager.handleLocationChanged.assert_called_once_with(oceanGrid, crew, zoneId)

            # put away ships leave the grid's cells, there's nothing to follow...
            gridManager.handleLocationChanged.reset_mock()
            ship.setLocation(oceanGrid.doId, 0)
            gridManager.handleLocationChanged.assert_not_called()

    def relocate(self, ship, zoneId, sender):
        from otp.distributed.MsgTypes import STATESERVER_OBJECT_CHANGING_LOCATION
        from pirates.distributed.DistributedCharterableObjectAI import DistributedCharterableObjectAI
        from pirates.movement.DistributedMovingObjectAI import DistributedMovingObjectAI

        def setLocation(obj, parentId, zoneId):
            obj.parentId = parentId
            obj.zoneId = zoneId

        ship.air.getMsgType = Mock(return_value=STATESERVER_OBJECT_CHANGING_LOCATION)
        ship.air.getMsgSender = Mock(return_value=sender)
        with patch.object(DistributedMovingObjectAI, 'setLocation', setLocation), \
                patch.object(DistributedCharterableObjectAI, 'setLocation', Mock()):
            ship.setLocation(ship.parentId, zoneId)

    def test_helmsmans_client_agent_is_told_where_it_moved_the_ship(self):
        # the client agent ignores the location change the helmsman's own client
        # made, without this it deletes the ship once the cell it last knew of the
        # ship in leaves the helmsman's interest...
        from direct.distributed.PyDatagram import PyDatagram
        from otp.distributed.MsgTypes import STATESERVER_OBJECT_CHANGING_LOCATION

        oceanGrid = self.makeOceanGrid()
        air = makeAir(worldGridManager=Mock(), ourChannel=401000000, send=Mock())
        ship = makeShip(air=air, crew=[42], parentId=oceanGrid.doId, zoneId=2331)
        ship.getParentObj = lambda: oceanGrid
        helmsman = (7 << 32) | 42

        self.relocate(ship, 2332, helmsman)
        air.send.assert_called_once()
        expected = PyDatagram()
        expected.addServerHeader(helmsman, air.ourChannel, STATESERVER_OBJECT_CHANGING_LOCATION)
        for value in (ship.doId, oceanGrid.doId, 2332, oceanGrid.doId, 2331):
            expected.addUint32(value)
        self.assertEqual(air.send.call_args[0][0].getMessage(), expected.getMessage())

        # location changes made by us or by anyone not on board reach everyone's client agent...
        air.send.reset_mock()
        self.relocate(ship, 2333, air.ourChannel)
        self.relocate(ship, 2334, (8 << 32) | 99)
        air.send.assert_not_called()

    def test_ocean_grid_leaves_a_steered_ship_to_its_helmsman(self):
        # our position for a steered ship lags behind the helmsman's, the grid
        # would drag it back into the cell the helmsman just moved it out of...
        oceanGrid = self.makeOceanGrid()
        ship = Mock(doId=1000, clientControllerDoId=42)
        ship.getPos.return_value = (0, 0, 0)
        oceanGrid.handleAvatarZoneChange(ship)
        ship.b_setLocation.assert_not_called()

        explicitZone = oceanGrid.getZoneFromXYZ((oceanGrid.cellWidth, 0, 0))
        oceanGrid.handleAvatarZoneChange(ship, explicitZone)
        ship.b_setLocation.assert_called_once_with(oceanGrid.doId, explicitZone)

        ship.b_setLocation.reset_mock()
        ship.clientControllerDoId = 0
        oceanGrid.handleAvatarZoneChange(ship)
        ship.b_setLocation.assert_called_once_with(oceanGrid.doId, oceanGrid.getZoneFromXYZ((0, 0, 0)))

    def test_boarding_at_sea_opens_the_cells_around_the_ship(self):
        # the Black Pearl and the tutorial ships put their crew on board without a
        # dinghy, the crew's clients never get the ship without this...
        oceanGrid = self.makeOceanGrid()
        gridManager = Mock()
        ship = makeShip(air=makeAir(worldGridManager=gridManager))
        ship.reparentTo(oceanGrid)
        ship.getParentObj = lambda: oceanGrid
        ship.zoneId = oceanGrid.getZoneFromXYZ((0, 0, 0))
        ship.setPos(oceanGrid.cellWidth * 2, 0, 0)
        ship.addCrewMember = Mock()
        avatar = Mock(spec=['doId', 'b_setShipId', 'b_setActiveShipId',
            'b_setCrewShipId', 'b_setCurrentIsland', 'getDeleteEvent'], doId=42)
        avatar.getDeleteEvent.return_value = 'delete-42'
        self.addCleanup(ship.ignoreAll)

        with patch('pirates.ship.DistributedShipAI.isinstance',
                   lambda obj, cls: True if obj is avatar else builtins.isinstance(obj, cls),
                   create=True):
            ship._playerBoarded(avatar)

        ship.addCrewMember.assert_called_once_with(avatar)
        gridManager.handleLocationChanged.assert_called_once_with(
            oceanGrid, avatar, oceanGrid.getZoneFromXYZ((oceanGrid.cellWidth * 2, 0, 0)))

    def test_letting_go_of_the_wheel_stops_the_zone_checks(self):
        ship = makeShip()
        with patch.object(builtins, 'taskMgr', Mock(), create=True) as taskMgr:
            ship.setClientController(0)

        taskMgr.remove.assert_called_once_with('updateGridZone-1000')
        taskMgr.doMethodLater.assert_not_called()


if __name__ == '__main__':
    unittest.main()
