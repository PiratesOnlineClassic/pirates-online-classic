import math

from panda3d.core import Point3, Vec3

from direct.distributed.ClockDelta import globalClockDelta
from direct.distributed.DistributedSmoothNodeAI import DistributedSmoothNodeAI
from direct.directnotify import DirectNotifyGlobal
from direct.task import Task

from pirates.ship import FleetGlobals


def getSlotOffset(layout, index, count, spacing):
    """
    The (right, forward) offset from the fleet's leader of the escort at index.
    """

    if layout == FleetGlobals.LAYOUT_SURROUND:
        # the escorts are spread evenly around the leader, starting forward of it's beam:
        angle = math.radians((index + 0.5) * 360.0 / max(count, 1))
        return (math.sin(angle) * spacing, math.cos(angle) * spacing)

    # the escorts trail the leader in pairs, one either side, making up a V:
    rank = index // 2 + 1
    side = -1 if index % 2 == 0 else 1
    return (side * rank * spacing, -rank * spacing)


class DistributedFormationAI(DistributedSmoothNodeAI):
    """
    An NPC fleet: a leader that sails the fleet's route, and the escorts that keep station
    around it. The fleet leaves passing ships alone, but should any of it's ships be
    attacked, the whole fleet breaks formation to go after the attacker, forming up
    again around the leader once the fight is over.
    """

    notify = DirectNotifyGlobal.directNotify.newCategory('DistributedFormationAI')

    # the client's formation states, the fleet follows it's leader while formed:
    FormedState = 'AIPathFollow'
    BrokenState = 'Off'

    ThinkPeriod = 1.0

    # how far apart the fleet's ships sail:
    Spacing = 350.0

    # the escorts steer for a point this far ahead of their station, and speed
    # up or slow down by this much for each foot they are behind or ahead of it:
    StationLookahead = 400.0
    CatchUpRate = 0.25

    # the fleet sails slower than it's slowest ship, so the escorts can keep up,
    # the leader slows down further to wait for escorts this far off station:
    FleetSpeedFactor = 0.9
    StragglerRange = Spacing * 2
    StragglerSpeedFactor = 0.5

    def __init__(self, air, fleetType=None):
        DistributedSmoothNodeAI.__init__(self, air)

        self.state = [self.FormedState, 0]
        self.radius = 0

        self.fleetType = fleetType
        self.layout = FleetGlobals.FleetDefs.get(fleetType, {}).get('layout', FleetGlobals.LAYOUT_V)
        self.leader = None
        self.escorts = []
        self.slots = {}
        self.route = None
        self._thinkTask = None

    def delete(self):
        self._stopThinking()
        self.stopPosHprBroadcast()
        self._releaseShips()
        DistributedSmoothNodeAI.delete(self)

    def setState(self, stateName, timeStamp):
        self.state = [stateName, timeStamp]

    def d_setState(self, stateName, timeStamp):
        self.sendUpdate('setState', [stateName, timeStamp])

    def b_setState(self, stateName, timeStamp):
        self.setState(stateName, timeStamp)
        self.d_setState(stateName, timeStamp)

    def getState(self):
        return self.state

    def setRadius(self, radius):
        self.radius = radius

    def d_setRadius(self, radius):
        self.sendUpdate('setRadius', [radius])

    def b_setRadius(self, radius):
        self.setRadius(radius)
        self.d_setRadius(radius)

    def getRadius(self):
        return self.radius

    # The fleet's ships:

    def getShips(self):
        return ([self.leader] if self.leader else []) + list(self.escorts)

    def setLeader(self, ship):
        self.leader = ship
        ship.formation = self
        self._layoutSlots()
        if self.route:
            ship.gameFSM.setPatrolRoute(self.route)

    def addEscort(self, ship):
        self.escorts.append(ship)
        ship.formation = self
        self._layoutSlots()

    def setRoute(self, route):
        self.route = list(route) if route else None
        if self.leader:
            self.leader.gameFSM.setPatrolRoute(self.route)

    def removeShip(self, ship):
        if ship is self.leader:
            # the next escort in line takes the lead, and carries on along the route:
            self.leader = None
            if self.escorts:
                self.setLeader(self.escorts.pop(0))
        elif ship in self.escorts:
            self.escorts.remove(ship)
        else:
            return

        if getattr(ship, 'formation', None) is self:
            ship.formation = None

        self._layoutSlots()
        if not self.leader:
            self.disband()

    def isDisbanded(self):
        return self.leader is None

    def disband(self):
        self._stopThinking()
        self._releaseShips()
        if self.isGenerated():
            self.requestDelete()

    def _releaseShips(self):
        for ship in self.getShips():
            if getattr(ship, 'formation', None) is self:
                ship.formation = None

        self.leader = None
        self.escorts = []
        self.slots = {}

    def _layoutSlots(self):
        self.slots = {}
        for index, ship in enumerate(self.escorts):
            self.slots[ship] = getSlotOffset(self.layout, index, len(self.escorts), self.Spacing)

        offsets = [math.hypot(*offset) for offset in self.slots.values()]
        radius = int(max(offsets or [0]) + self.Spacing / 2)
        if self.isGenerated():
            self.b_setRadius(radius)
        else:
            self.setRadius(radius)

    def _isSinking(self, ship):
        return ship.gameFSM.getCurrentOrNextState() in ship.gameFSM.SinkingStates

    def _pruneShips(self):
        for ship in self.getShips():
            if ship.isEmpty() or ship.isDeleted() or self._isSinking(ship):
                self.removeShip(ship)

    # Sailing in formation:

    def _getGridPos(self, ship):
        return ship.gameFSM._getGridPos(ship)

    def _getLeaderAxes(self):
        heading = math.radians(self.leader.getH())
        forward = Vec3(-math.sin(heading), math.cos(heading), 0)
        right = Vec3(math.cos(heading), math.sin(heading), 0)
        return forward, right

    def getStationPos(self, ship):
        offset = self.slots.get(ship)
        if offset is None or not self.leader:
            return None

        forward, right = self._getLeaderAxes()
        leaderPos = self._getGridPos(self.leader)
        return Point3(leaderPos[0], leaderPos[1], 0) + right * offset[0] + forward * offset[1]

    def getFleetSpeed(self):
        return min(ship.gameFSM._getShipSpeed() for ship in self.getShips()) * self.FleetSpeedFactor

    def _getStationError(self, ship):
        station = self.getStationPos(ship)
        shipPos = self._getGridPos(ship)
        return station - Point3(shipPos[0], shipPos[1], 0)

    def _hasStragglers(self):
        # escorts that have fallen far behind their station, those ahead of it just slow down:
        forward, right = self._getLeaderAxes()
        return any(self._getStationError(ship).dot(forward) > self.StragglerRange for ship in self.escorts)

    def _getLeaderSpeed(self):
        fleetSpeed = self.getFleetSpeed()
        if self._hasStragglers():
            return fleetSpeed * self.StragglerSpeedFactor

        return fleetSpeed

    def getPatrolCourse(self, ship):
        """
        The (destination, speed) the ship sails at while the fleet is formed, the
        leader keeps to it's route so it's destination is left up to it (None).
        """

        leaderSpeed = self._getLeaderSpeed()
        if ship is self.leader:
            return None, leaderSpeed

        # the escorts match the leader's speed, speeding up when behind their station
        # and slowing down when ahead of it, while steering back onto it's line:
        forward, right = self._getLeaderAxes()
        along = self._getStationError(ship).dot(forward)
        speed = max(self.getFleetSpeed() * self.StragglerSpeedFactor,
            min(ship.gameFSM._getShipSpeed(combatMode=True), leaderSpeed + along * self.CatchUpRate))

        return self.getStationPos(ship) + forward * (max(0.0, -along) + self.StationLookahead), speed

    # Fighting:

    def isFormed(self):
        return self.state[0] == self.FormedState

    def _setFleetState(self, stateName):
        timestamp = globalClockDelta.getRealNetworkTime(bits=16)
        if self.isGenerated():
            self.b_setState(stateName, timestamp)
        else:
            self.setState(stateName, timestamp)

    def handleShipAttacked(self, ship, attackerDoId):
        # an attack on any one of the fleet's ships is an attack on the whole fleet:
        attacker = self.air.doId2do.get(attackerDoId)
        if attacker is None:
            return

        engaged = False
        for member in self.getShips():
            fsm = member.gameFSM
            if self._isSinking(member) or not fsm._isValidTarget(attacker):
                continue

            fsm.addThreat(attackerDoId, 0)
            if fsm.getCurrentOrNextState() in fsm.EngageStates:
                fsm.engageTarget(attacker)

            engaged = True

        if engaged and self.isFormed():
            self._setFleetState(self.BrokenState)

    def getFleetTarget(self, ship):
        # while the fleet is fighting, it's ships join in on each other's targets:
        fsm = ship.gameFSM
        for member in self.getShips():
            target = member.gameFSM.targetShip
            if target is not None and fsm._isValidTarget(target) and \
                    fsm._getDistanceToTarget(target) <= fsm.LoseTargetRadius:
                return target

        return None

    def _isFighting(self):
        return any(ship.gameFSM.getCurrentOrNextState() == 'AttackChase' for ship in self.getShips())

    # Thinking:

    def start(self):
        self._stopThinking()
        self._thinkTask = taskMgr.doMethodLater(self.ThinkPeriod, self.__think,
            self.uniqueName('formation-think'))

    def _stopThinking(self):
        if self._thinkTask:
            taskMgr.remove(self._thinkTask)
            self._thinkTask = None

    def __think(self, task):
        self._pruneShips()
        if self.isDisbanded():
            self._thinkTask = None
            return Task.done

        # the formation itself follows the leader about:
        grid = self.getParentObj() if self.isGenerated() else None
        leaderPos = self._getGridPos(self.leader)
        if grid is not None:
            self.setPosHpr(grid, leaderPos[0], leaderPos[1], 0, self.leader.getH(), 0, 0)

        if not self.isFormed() and not self._isFighting():
            self._setFleetState(self.FormedState)

        return Task.again
