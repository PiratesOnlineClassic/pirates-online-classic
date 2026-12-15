import math
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from panda3d.core import NodePath, Point3
from direct.task import Task

from tests.pirates.ship.test_ship_ai import _TaskPatchedTestCase, makeAir, makeFSM, makeShip, trackGameState

from pirates.ship import FleetGlobals
from pirates.ship import ShipGlobals
from pirates.ship.DistributedFormationAI import DistributedFormationAI, getSlotOffset
from pirates.ship.NPCShipAI import NPCShipAI


class FleetFormationTests(_TaskPatchedTestCase):

    def makeFleet(self, fleetType=FleetGlobals.EXPEDITION_FLEET, escorts=2):
        air = makeAir(battleMgr=Mock(), questMgr=Mock(), dclassesByName=MagicMock(),
            shipManager=SimpleNamespace(getPlayerShips=lambda: [self.player]))
        self.grid = NodePath('grid')
        self.player = makeShip(doId=2000, air=air, baseTeam=ShipGlobals.PLAYER_TEAM, captainId=42, crew=[42])
        self.ships = [makeShip(cls=NPCShipAI, doId=1000 + index, air=air, npcShip=1,
            baseTeam=ShipGlobals.TRADING_CO_TEAM, shipClass=ShipGlobals.EITC_WARLORD, deckCrew=[], objectData={})
            for index in range(escorts + 1)]

        for ship in self.ships + [self.player]:
            ship.reparentTo(self.grid)
            ship.getParentObj = lambda: self.grid
            ship.isDeleted = lambda: False
            ship.setSailAnimState = Mock()
            trackGameState(ship)

        for ship in self.ships:
            fsm = makeFSM(ship)
            fsm.getCurrentOrNextState = lambda ship=ship: ship.gameState[0]
            fsm._islandSpheres = []
            fsm.world = SimpleNamespace()
            fsm.homePos = Point3(0, 0, 0)
            ship.gameState = ['Patrol', 0, 0]

        self.formation = DistributedFormationAI(air, fleetType)
        self.formation.setLeader(self.ships[0])
        for ship in self.ships[1:]:
            self.formation.addEscort(ship)

        self.leader = self.ships[0]
        self.escorts = self.ships[1:]
        return self.formation

    def patrolThink(self, ship):
        return ship.gameFSM._GameFSMShipAI__patrolThink(None)

    def test_escorts_trail_the_leader_in_a_v_or_surround_it(self):
        self.assertEqual(getSlotOffset(FleetGlobals.LAYOUT_V, 0, 4, 100), (-100, -100))
        self.assertEqual(getSlotOffset(FleetGlobals.LAYOUT_V, 1, 4, 100), (100, -100))
        self.assertEqual(getSlotOffset(FleetGlobals.LAYOUT_V, 3, 4, 100), (200, -200))

        offsets = [getSlotOffset(FleetGlobals.LAYOUT_SURROUND, index, 4, 100) for index in range(4)]
        for x, y in offsets:
            self.assertAlmostEqual(math.hypot(x, y), 100)

        # one escort off each bow and each quarter:
        self.assertEqual(sorted((x > 0, y > 0) for x, y in offsets),
            [(False, False), (False, True), (True, False), (True, True)])

    def test_escorts_keep_station_while_the_leader_sails_its_route(self):
        self.makeFleet()
        self.leader.setH(-90)
        self.escorts[0].setPos(-2000, 1500, 0)
        self.escorts[1].setPos(800, -900, 0)
        self.formation.setRoute([(0, 0), (40000, 0)])

        for ship in self.ships:
            ship.gameFSM.enterPatrol()

        thinkEvery = int(round(1.0 / self.leader.gameFSM.MovePeriod))
        for step in range(300 * thinkEvery):
            for ship in self.ships:
                if step % thinkEvery == 0:
                    self.patrolThink(ship)

                ship.gameFSM._moveTask(None)

        # the fleet has sailed off along the route, with it's escorts in formation:
        self.assertGreater(self.leader.getX(), 10000)
        for escort in self.escorts:
            error = (self.formation.getStationPos(escort) - escort.getPos()).length()
            self.assertLess(error, 50, escort.doId)
            self.assertAlmostEqual(escort.getH(), self.leader.getH(), delta=10)

    def test_fleet_leaves_passing_ships_alone(self):
        self.makeFleet()
        self.player.setPos(300, 300, 0)
        for ship in self.ships:
            self.patrolThink(ship)
            self.assertEqual(ship.gameState[0], 'Patrol')

        # a lone ship goes after them:
        loner = self.escorts[0]
        self.formation.removeShip(loner)
        self.patrolThink(loner)
        self.assertEqual(loner.gameState[0], 'AttackChase')

    def test_attacking_one_ship_brings_the_whole_fleet_down_on_the_attacker(self):
        self.makeFleet()
        self.player.setPos(300, 300, 0)
        self.escorts[-1].handleShipDamage(-100, self.player)

        for ship in self.ships:
            self.assertEqual(ship.gameState[0], 'AttackChase')
            self.assertIs(ship.gameFSM.targetShip, self.player)

        self.assertEqual(self.formation.getState()[0], DistributedFormationAI.BrokenState)

        # the fleet keeps fighting until it's ships are all done, then forms up again:
        think = self.formation._DistributedFormationAI__think
        self.leader.gameState = ['Patrol', 0, 0]
        think(None)
        self.assertEqual(self.formation.getState()[0], DistributedFormationAI.BrokenState)
        self.assertEqual(self.patrolThink(self.leader), Task.done)
        self.assertIs(self.leader.gameFSM.targetShip, self.player)

        for ship in self.ships:
            ship.gameState = ['Patrol', 0, 0]

        think(None)
        self.assertEqual(self.formation.getState()[0], DistributedFormationAI.FormedState)

    def test_an_escort_takes_over_when_the_leader_is_lost(self):
        self.makeFleet()
        self.formation.setRoute([(0, 0), (5000, 0)])
        leader, first, second = self.ships
        leader.gameState = ['Sinking', 0, 0]
        self.formation._DistributedFormationAI__think(None)

        self.assertIs(self.formation.leader, first)
        self.assertIsNone(leader.formation)
        self.assertEqual(self.formation.escorts, [second])
        self.assertEqual([tuple(point)[:2] for point in first.gameFSM.patrolRoute], [(0, 0), (5000, 0)])

        self.formation.removeShip(first)
        self.formation.removeShip(second)
        self.assertTrue(self.formation.isDisbanded())
        self.assertIsNone(second.formation)

    def test_treasure_fleet_leader_carries_flagship_loot(self):
        self.makeFleet(FleetGlobals.TREASURE_FLEET)
        self.leader.carriesTreasure = True
        self.player.getCargo = lambda: []
        self.player.getMaxCargo = lambda: 5
        self.player.getOwnerId = lambda: 0
        self.player.b_setCargo = Mock()
        self.player.d_notifyReceivedLoot = Mock()
        with patch('pirates.ship.NPCShipAI.LootGlobals.getShipLoot', return_value=[1]) as getShipLoot:
            self.leader.plunderShip(self.player)

        self.assertTrue(getShipLoot.call_args[0][0])


class _FakeOceanGrid(NodePath):

    def __init__(self):
        NodePath.__init__(self, 'oceanGrid')
        self.generateChildWithRequired = Mock(side_effect=lambda do, zoneId: setattr(do, 'doId', 5000))
        self.addObjectToOceanGrid = Mock()

    def getZoneFromXYZ(self, pos):
        return 2000

    def getParentObj(self):
        return None


class FleetSpawnTests(_TaskPatchedTestCase):

    def test_spawned_fleet_sails_in_formation_along_its_route(self):
        from pirates.ship.ShipManagerAI import ShipManagerAI
        air = makeAir(dclassesByName=MagicMock())
        shipManager = ShipManagerAI(air)
        oceanGrid = _FakeOceanGrid()
        shipManager.world = SimpleNamespace(oceanGrid=oceanGrid)
        route = iter([(0, 0), (0, 20000), (20000, 20000), (20000, 0)])
        shipManager._getValidSpawnPosition = lambda grid, world: next(route)

        spawned = []

        def spawnEnemyShip(shipClass, pos=None, heading=0, joinFleet=None):
            ship = makeShip(cls=NPCShipAI, doId=1000 + len(spawned), air=air, npcShip=1, shipClass=shipClass)
            ship.setPosHpr(pos[0], pos[1], 0, heading, 0, 0)
            ship.gameFSM._getGridPos = lambda obj: obj.getPos()
            joinFleet(ship)
            spawned.append(ship)
            return ship

        shipManager._spawnEnemyShip = spawnEnemyShip
        with patch.object(DistributedFormationAI, 'startPosHprBroadcast'):
            formation = shipManager.spawnFleet(FleetGlobals.TREASURE_FLEET)

        fleetDef = FleetGlobals.FleetDefs[FleetGlobals.TREASURE_FLEET]
        self.assertEqual([ship.shipClass for ship in formation.getShips()], [fleetDef['leader']] + fleetDef['escorts'])
        self.assertTrue(formation.leader.carriesTreasure)
        self.assertFalse(any(ship.carriesTreasure for ship in formation.escorts))
        formation.leader.gameFSM.setPatrolRoute.assert_called_with(
            [(0, 0), (0, 20000), (20000, 20000), (20000, 0)])

        # every escort starts out on it's station, facing the first leg of the route:
        for escort in formation.escorts:
            self.assertLess((formation.getStationPos(escort) - escort.getPos()).length(), 1)
            self.assertAlmostEqual(escort.getH(), 0)

        self.taskMgr.doMethodLater.assert_called_once()

    def test_spawned_fleet_accepts_a_point3_position(self):
        # the ~spawnFleet magic word passes the invoker's bow position as an
        # LPoint3f; _getFleetRoute used to slice it (pos[:2]), which Panda
        # vectors reject with "sequence index must be integer, not 'slice'"
        from pirates.ship.ShipManagerAI import ShipManagerAI
        air = makeAir(dclassesByName=MagicMock())
        shipManager = ShipManagerAI(air)
        oceanGrid = _FakeOceanGrid()
        shipManager.world = SimpleNamespace(oceanGrid=oceanGrid)
        route = iter([(0, 20000), (20000, 20000), (20000, 0)])
        shipManager._getValidSpawnPosition = lambda grid, world: next(route)

        spawned = []

        def spawnEnemyShip(shipClass, pos=None, heading=0, joinFleet=None):
            ship = makeShip(cls=NPCShipAI, doId=1000 + len(spawned), air=air, npcShip=1, shipClass=shipClass)
            ship.setPosHpr(pos[0], pos[1], 0, heading, 0, 0)
            ship.gameFSM._getGridPos = lambda obj: obj.getPos()
            joinFleet(ship)
            spawned.append(ship)
            return ship

        shipManager._spawnEnemyShip = spawnEnemyShip
        with patch.object(DistributedFormationAI, 'startPosHprBroadcast'):
            formation = shipManager.spawnFleet(
                FleetGlobals.TREASURE_FLEET, pos=Point3(5000, 6000, 0))

        self.assertIsNotNone(formation)
        route = formation.leader.gameFSM.setPatrolRoute.call_args[0][0]
        self.assertEqual(route[0], (5000, 6000))
        self.assertAlmostEqual(formation.leader.getX(), 5000)
        self.assertAlmostEqual(formation.leader.getY(), 6000)

    def test_ship_manager_keeps_one_of_each_fleet_at_sea(self):
        from pirates.ship.ShipManagerAI import ShipManagerAI
        shipManager = ShipManagerAI(SimpleNamespace())
        spawned = []

        def spawnFleet(fleetType, pos=None):
            fleet = SimpleNamespace(fleetType=fleetType, disbanded=False)
            fleet.isDisbanded = lambda: fleet.disbanded
            spawned.append(fleet)
            return fleet

        shipManager.spawnFleet = spawnFleet
        task = SimpleNamespace(again='again')
        with patch('pirates.ship.ShipManagerAI.NPC_FLEET_POP_MAX', 2):
            shipManager._upkeepFleetPop(task)
            self.assertEqual(sorted(fleet.fleetType for fleet in spawned), sorted(FleetGlobals.FLEET_TYPES))

            shipManager._upkeepFleetPop(task)
            self.assertEqual(len(spawned), 2)

            spawned[0].disbanded = True
            shipManager._upkeepFleetPop(task)
            self.assertEqual(len(spawned), 3)
            self.assertEqual(spawned[-1].fleetType, spawned[0].fleetType)

    def test_fleet_spawns_with_room_for_every_escort(self):
        from pirates.ship.ShipManagerAI import ShipManagerAI
        shipManager = ShipManagerAI(SimpleNamespace())
        fleetDef = FleetGlobals.FleetDefs[FleetGlobals.EXPEDITION_FLEET]
        slots = shipManager._getFleetSlotPositions(fleetDef, 1000, 2000, -90)
        self.assertEqual(len(slots), len(fleetDef['escorts']))

        # heading east, the V's arms trail off to the west:
        spacing = DistributedFormationAI.Spacing
        self.assertAlmostEqual(slots[0][0], 1000 - spacing)
        self.assertAlmostEqual(slots[0][1], 2000 + spacing)
        self.assertAlmostEqual(slots[1][1], 2000 - spacing)


if __name__ == '__main__':
    unittest.main()
