from types import SimpleNamespace
import unittest
from unittest.mock import patch

from panda3d.core import Point3

from pirates.battle import EnemyGlobals
from pirates.battle.DistributedBattleAvatarAI import DistributedBattleAvatarAI
from pirates.battle.DistributedBattleNPCAI import DistributedBattleNPCAI
from pirates.battle.NPCFactionBattleMgrAI import NPCFactionBattleMgrAI
from pirates.pirate import AvatarTypes
from pirates.piratesbase import PiratesGlobals
from pirates.ship import ShipGlobals
from pirates.ship.GameFSMShipAI import GameFSMShipAI


class _FakeParent:
    def __init__(self, doId):
        self.doId = doId

    def isEmpty(self):
        return False


class _FakeEmptyParent:
    def isEmpty(self):
        return True


class _FakeNPC:
    def __init__(self, doId, parentId, parentObj, team, avatarType, pos, state='Idle', currentTarget=None):
        self.doId = doId
        self.parentId = parentId
        self._parentObj = parentObj
        self._team = team
        self.avatarType = avatarType
        self._pos = pos
        self.aggroMode = EnemyGlobals.AGGRO_MODE_FORCED
        self.currentTarget = currentTarget
        self.joined = []
        self.aggroed = []
        self.gameFSM = SimpleNamespace(
            getCurrentOrNextState=lambda: state,
            getUsableSkills=lambda: [1],
            joinFight=lambda t: self.joined.append(t),
        )

    def getLevel(self):
        return 10

    def getTeam(self):
        return self._team

    def getAggroRadius(self):
        return 25.0

    def isDeleted(self):
        return False

    def getHp(self):
        return (100, 100)

    def getDamagable(self):
        return True

    def getImmortal(self):
        return False

    def getParent(self):
        return self._parentObj

    def getParentObj(self):
        return None if self._parentObj.isEmpty() else self._parentObj

    def getPos(self, other=None):
        return self._pos

    def isStationary(self):
        return False

    def handleClientAggro(self, other):
        self.aggroed.append(other)


class SpatialQueriesTests(unittest.TestCase):
    def _makeFactionMgr(self):
        air = SimpleNamespace(
            doId2do={},
            battleMgr=SimpleNamespace(
                obeysPirateCode=lambda a, t: True,
                getModifiedExperienceGrade=lambda t, o: EnemyGlobals.GREEN,
            ),
        )
        mgr = NPCFactionBattleMgrAI(air)
        mgr.gangUpChance = 100.0
        air.npcFactionBattleMgr = mgr
        return mgr, air

    def test_count_gang_preserves_cross_parent_upstream_semantics(self):
        mgr, air = self._makeFactionMgr()
        p1, p2 = _FakeParent(100), _FakeParent(200)
        target = _FakeNPC(999, p1.doId, p1, PiratesGlobals.PLAYER_TEAM, AvatarTypes.Townfolk, Point3(0, 0, 0), state='Battle')
        n1 = _FakeNPC(1, p1.doId, p1, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Undead, Point3(1, 0, 0), state='Battle', currentTarget=target)
        n2 = _FakeNPC(2, p2.doId, p2, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Undead, Point3(1, 0, 0), state='Battle', currentTarget=target)
        for n in (n1, n2):
            air.doId2do[n.doId] = n
            mgr.addNPC(n)
        # Upstream countGang counts fighting NPCs targeting `target` across all parents.
        self.assertEqual(mgr.countGang(target), 2)

    def test_real_npc_set_location_updates_parent_index(self):
        mgr, air = self._makeFactionMgr()
        npc = DistributedBattleNPCAI.__new__(DistributedBattleNPCAI)
        npc.air = air
        npc.doId = 55
        npc.parentId = 100
        npc.zoneId = 1
        npc.isGenerated = lambda: False
        air.doId2do[npc.doId] = npc
        mgr.addNPC(npc)
        self.assertIn(55, mgr.npcsByParent[100])

        def fake_set_location(self_npc, parentId, zoneId):
            self_npc.parentId = parentId
            self_npc.zoneId = zoneId

        with patch.object(DistributedBattleAvatarAI, 'setLocation', fake_set_location):
            npc.setLocation(200, 2)

        self.assertNotIn(100, mgr.npcsByParent)
        self.assertIn(55, mgr.npcsByParent[200])

    def test_call_for_help_tie_breaking_and_deck_coords(self):
        mgr, air = self._makeFactionMgr()
        deck = _FakeEmptyParent()
        target = _FakeNPC(999, 500, deck, PiratesGlobals.PLAYER_TEAM, AvatarTypes.Townfolk, Point3(0, 0, 0), state='Battle')
        caller = _FakeNPC(10, 500, deck, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Undead, Point3(0, 0, 0), state='Battle', currentTarget=target)
        ally_hi = _FakeNPC(20, 500, deck, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Undead, Point3(5, 0, 0), state='Idle')
        ally_lo = _FakeNPC(15, 500, deck, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Undead, Point3(5, 0, 0), state='Idle')
        for n in (caller, ally_hi, ally_lo):
            air.doId2do[n.doId] = n
            mgr.addNPC(n)
        helpers = mgr.callForHelp(caller, target)
        self.assertEqual([h.doId for h in helpers[:2]], [15, 20])

    def test_ship_find_nearest_enemy_authoritative_lagging_zone_and_tie_order(self):
        class _Grid:
            doId = 700
            gridSize = 20
            cellWidth = 2000.0
            startingZone = 1000

            def getZoneFromXYZ(self, pos):
                dx = self.cellWidth * self.gridSize * 0.5
                col = int((pos[0] + dx) // self.cellWidth)
                row = int((pos[1] + dx) // self.cellWidth)
                return int(self.startingZone + row * self.gridSize + col)

        class _Ship:
            def __init__(self, doId, pos, team=ShipGlobals.PLAYER_TEAM):
                self.doId = doId
                self._pos = pos
                self._team = team
            def getPos(self, other=None):
                return self._pos
            def getParentObj(self):
                return grid
            def getBaseTeam(self):
                return self._team

        grid = _Grid()
        npc_ship = _Ship(1, Point3(0, 0, 0), team=ShipGlobals.NAVY_TEAM)
        # Create >32 registered player ships so the grid query path executes.
        far_ships = [_Ship(100 + i, Point3(15000, 15000, 0)) for i in range(35)]
        # Unregistered object with PLAYER_TEAM closer than any real player ship must be ignored!
        unregistered = _Ship(2, Point3(10, 0, 0))
        # Two equidistant registered ships: s_first listed earlier in registered must win tie.
        # s_first also has a lagging zoneId 1 cell outside SHIP_SEARCH_RADIUS (x=5500 -> cell +2..+3).
        s_first = _Ship(10, Point3(3500, 0, 0))
        s_second = _Ship(11, Point3(-3500, 0, 0))
        registered = [s_first, s_second] + far_ships

        zone_map = {
            grid.getZoneFromXYZ(unregistered._pos): [unregistered],
            grid.getZoneFromXYZ(Point3(5500, 0, 0)): [s_first],  # lagging zone by 1 cell!
            grid.getZoneFromXYZ(s_second._pos): [s_second],
        }
        for s in far_ships:
            zone_map.setdefault(grid.getZoneFromXYZ(s._pos), []).append(s)

        air = SimpleNamespace(
            getDoList=lambda parentId, zoneId: zone_map.get(zoneId, []),
            shipManager=SimpleNamespace(getPlayerShips=lambda: list(registered)),
        )
        fsm = GameFSMShipAI.__new__(GameFSMShipAI)
        fsm.air = air
        fsm.ship = npc_ship
        fsm._isValidTarget = lambda t: True
        fsm._getDistanceToTarget = lambda t: (t._pos - npc_ship._pos).length()
        fsm._getAggroRadius = lambda t: 4000.0

        self.assertIs(fsm._findNearestEnemy(), s_first)


if __name__ == '__main__':
    unittest.main()
