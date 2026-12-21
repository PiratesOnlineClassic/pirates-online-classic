import math
import random
from collections import OrderedDict

from direct.directnotify import DirectNotifyGlobal
from direct.distributed.ClockDelta import *
from direct.interval.ProjectileInterval import ProjectileInterval
from direct.task import Task
from panda3d.core import (BitMask32, CollisionHandlerQueue, CollisionNode, CollisionSegment,
    CollisionTraverser, Filename, Loader, NodePath, Point3, Vec3)

from pirates.battle.DistributedWeaponAI import DistributedWeaponAI
from pirates.ship import ShipGlobals
from pirates.ship import ShipBalance
from pirates.shipparts.HullDNA import HullDict


_shipModels = {}


def _loadShipModel(modelClass, suffix):
    key = (modelClass, suffix)
    if key not in _shipModels:
        prefix = HullDict.get(modelClass)
        if not prefix:
            return None

        model = Loader.getGlobalPtr().loadSync(Filename('%s-%s.bam' % (prefix, suffix)))
        if model is None:
            return None

        _shipModels[key] = NodePath(model)

    return _shipModels[key]


class _BroadsideShot:
    _broadsideCollisionTemplates = OrderedDict()
    _BroadsideTemplateLimit = 32
    CollisionMask = BitMask32.bit(1)
    SeaCollisionZ = -3.0
    TargetPatterns = ('**/collision_panel_*', '**/collision_cannoncoll',
        '**/collision_walls', '**/collision_floors/*')

    @classmethod
    def _collisionTemplate(cls, collisionModel, waterline):
        key = (collisionModel, waterline, cls.CollisionMask, cls.TargetPatterns)
        template = cls._broadsideCollisionTemplates.get(key)
        if template is not None:
            cls._broadsideCollisionTemplates.move_to_end(key)
            return template

        template = collisionModel.copyTo(NodePath('broadside-hull-template'))
        template.setH(180)
        template.setZ(waterline)
        template.setCollideMask(BitMask32.allOff())
        for pattern in cls.TargetPatterns:
            for node in template.findAllMatches(pattern):
                node.setCollideMask(cls.CollisionMask)
        cls._broadsideCollisionTemplates[key] = template
        cls._broadsideCollisionTemplates.move_to_end(key)
        while len(cls._broadsideCollisionTemplates) > cls._BroadsideTemplateLimit:
            cls._broadsideCollisionTemplates.popitem(last=False)
        return template

    @classmethod
    def hasHullCollisions(cls, model):
        for pattern in cls.TargetPatterns:
            for path in model.findAllMatches(pattern):
                nodes = [path] + list(path.findAllMatches('**/+CollisionNode'))
                if any(isinstance(node.node(), CollisionNode) and node.node().getNumSolids() for node in nodes):
                    return True

        return False

    def __init__(self, target, grid, collisionModel, startPos, aimPos, flightTime):
        self.target = target
        self.grid = grid
        self.root = NodePath('broadside-shot-collisions')
        waterline = ShipGlobals.WaterlineOffsets[ShipGlobals.getModelClass(target.shipClass)]
        self._collisionTemplate(collisionModel, waterline).instanceTo(self.root)

        node = CollisionNode('broadside-shot')
        node.setFromCollideMask(self.CollisionMask)
        node.setIntoCollideMask(BitMask32.allOff())
        self.collider = self.root.attachNewNode(node)
        self.queue = CollisionHandlerQueue()
        self.traverser = CollisionTraverser()
        self.traverser.addCollider(self.collider, self.queue)
        self.projectile = ProjectileInterval(NodePath('broadside-projectile'), startPos=startPos,
            wayPoint=aimPos, timeToWayPoint=flightTime, endZ=-10, gravityMult=0.5)
        self.started = globalClock.getFrameTime()
        self.previousPoint = startPos
        self.previousLocal = target.getRelativePoint(grid, startPos)
        self.previousTime = 0.0

    def cleanup(self):
        self.traverser.removeCollider(self.collider)
        self.root.removeNode()

    def advance(self):
        elapsed = min(globalClock.getFrameTime() - self.started, self.projectile.duration)
        if elapsed <= self.previousTime:
            return False, False

        point = self.projectile.parabola.calcPoint(elapsed)
        # SeaPatch places the client's projectile collision plane at z = -3.
        hitWater = self.previousPoint[2] > self.SeaCollisionZ and point[2] <= self.SeaCollisionZ
        if hitWater:
            fraction = (self.previousPoint[2] - self.SeaCollisionZ) / (self.previousPoint[2] - point[2])
            point = self.previousPoint + (point - self.previousPoint) * fraction

        # Sweep between successive target-local positions as the ship moves.
        local = self.target.getRelativePoint(self.grid, point)
        hit = False
        if elapsed >= 0.1 and (local - self.previousLocal).lengthSquared() > 0:
            node = self.collider.node()
            node.clearSolids()
            node.addSolid(CollisionSegment(self.previousLocal, local))
            self.queue.clearEntries()
            self.traverser.traverse(self.root)
            hit = self.queue.getNumEntries() > 0

        self.previousPoint = point
        self.previousLocal = local
        self.previousTime = elapsed
        return hit, hit or hitWater or elapsed >= self.projectile.duration


class DistributedShipBroadsideAI(DistributedWeaponAI):
    notify = DirectNotifyGlobal.directNotify.newCategory('DistributedShipBroadsideAI')

    CannonballSpeed = 500.0
    CannonballDamage = 50
    BaseAccuracy = 0.65
    AimHeight = 6.0
    CannonFireDelay = 0.5
    ShotCollisionPeriod = 0.05

    def __init__(self, air):
        DistributedWeaponAI.__init__(self, air)

        self.shipId = 0
        self.geomParentId = 0

        self.leftBroadside = []
        self.rightBroadside = []

        self.leftBroadsideEnabledState = []
        self.rightBroadsideEnabledState = []

        self.baseTeam = 0
        self.ammoType = 0

    def requestBroadside(self, side, delays, hitPosList, zoneId, flightTime):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        ship = self.air.doId2do.get(self.shipId)
        if not ship:
            self.notify.warning('Cannot request broadside for unknown ship with doId: %d' % self.shipId)
            return

        if avatar.doId != ship.clientControllerDoId:
            return

        if not ship.isSailable():
            return

        if side not in (ShipGlobals.BROADSIDE_LEFT, ShipGlobals.BROADSIDE_RIGHT):
            return

        # the broadside is fired by the helmsman's broadside skill, which
        # recharges between each broadside (see DistributedShipAI.useShipSkill)...
        if not ship.consumeBroadside(side):
            self.notify.debug('Avatar %d requested broadside %d of ship %d without using '
                'the broadside skill!' % (avatar.doId, side, ship.doId))

            return

        timestamp = globalClockDelta.getRealNetworkTime(bits=16)
        self.sendUpdate('doBroadside', [side, delays, hitPosList, zoneId, flightTime, timestamp])

    def requestCannonEnabledState(self, side, index, state):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        # clients may only report a cannon port as being knocked out by a projectile,
        # the cannon ports are only ever re-enabled by repairing the ship...
        if state:
            self.air.writeServerEvent('suspicious', avId=avatar.doId,
                issue='Tried to enable cannon port %d:%d on broadside %d!' % (side, index, self.doId))

            return

        if side == ShipGlobals.BROADSIDE_LEFT:
            enabledState = list(self.leftBroadsideEnabledState)
        elif side == ShipGlobals.BROADSIDE_RIGHT:
            enabledState = list(self.rightBroadsideEnabledState)
        else:
            return

        if index >= len(enabledState) or not enabledState[index]:
            return

        enabledState[index] = 0
        if side == ShipGlobals.BROADSIDE_LEFT:
            self.b_setLeftBroadsideEnabledState(enabledState)
        else:
            self.b_setRightBroadsideEnabledState(enabledState)

    def setCannonAnim(self, index, side, anim, timestamp):
        # this field is relayed between the clients by the state server,
        # there is nothing for the AI to do with it...
        pass

    def setShipId(self, shipId):
        self.shipId = shipId

    def d_setShipId(self, shipId):
        self.sendUpdate('setShipId', [shipId])

    def b_setShipId(self, shipId):
        self.setShipId(shipId)
        self.d_setShipId(shipId)

    def getShipId(self):
        return self.shipId

    def getShip(self):
        return self.air.doId2do.get(self.shipId)

    def setGeomParentId(self, geomParentId):
        self.geomParentId = geomParentId

    def d_setGeomParentId(self, geomParentId):
        self.sendUpdate('setGeomParentId', [geomParentId])

    def b_setGeomParentId(self, geomParentId):
        self.setGeomParentId(geomParentId)
        self.d_setGeomParentId(geomParentId)

    def getGeomParentId(self):
        return self.geomParentId

    def setLeftBroadside(self, leftBroadside):
        self.leftBroadside = leftBroadside

    def getLeftBroadside(self):
        return self.leftBroadside

    def setRightBroadside(self, rightBroadside):
        self.rightBroadside = rightBroadside

    def getRightBroadside(self):
        return self.rightBroadside

    def setLeftBroadsideEnabledState(self, leftBroadsideEnabledState):
        self.leftBroadsideEnabledState = leftBroadsideEnabledState

    def d_setLeftBroadsideEnabledState(self, leftBroadsideEnabledState):
        self.sendUpdate('setLeftBroadsideEnabledState', [leftBroadsideEnabledState])

    def b_setLeftBroadsideEnabledState(self, leftBroadsideEnabledState):
        self.setLeftBroadsideEnabledState(leftBroadsideEnabledState)
        self.d_setLeftBroadsideEnabledState(leftBroadsideEnabledState)

    def getLeftBroadsideEnabledState(self):
        return self.leftBroadsideEnabledState

    def setRightBroadsideEnabledState(self, rightBroadsideEnabledState):
        self.rightBroadsideEnabledState = rightBroadsideEnabledState

    def d_setRightBroadsideEnabledState(self, rightBroadsideEnabledState):
        self.sendUpdate('setRightBroadsideEnabledState', [rightBroadsideEnabledState])

    def b_setRightBroadsideEnabledState(self, rightBroadsideEnabledState):
        self.setRightBroadsideEnabledState(rightBroadsideEnabledState)
        self.d_setRightBroadsideEnabledState(rightBroadsideEnabledState)

    def getRightBroadsideEnabledState(self):
        return self.rightBroadsideEnabledState

    def setBaseTeam(self, baseTeam):
        self.baseTeam = baseTeam

    def getBaseTeam(self):
        return self.baseTeam

    def setAmmoType(self, ammoType):
        self.ammoType = ammoType

    def getAmmoType(self):
        return self.ammoType

    def d_doBroadside(self, side, delays, hitPosList, zoneId, flightTime):
        timestamp = globalClockDelta.getRealNetworkTime(bits=16)
        self.sendUpdate('doBroadside', [side, delays, hitPosList, zoneId, flightTime, timestamp])

    def fireAtTarget(self, targetShip, side, targetVelocity=None):
        ship = self.getShip()
        if not ship or not targetShip or side not in (ShipGlobals.BROADSIDE_LEFT, ShipGlobals.BROADSIDE_RIGHT):
            return False

        if side == ShipGlobals.BROADSIDE_LEFT:
            cannons = self.leftBroadside
            enabled = self.leftBroadsideEnabledState
        else:
            cannons = self.rightBroadside
            enabled = self.rightBroadsideEnabledState

        if len(cannons) != len(enabled):
            self.notify.warning('Broadside %d has mismatched cannon and enabled state counts' % self.doId)
            return False

        if not any(cannon and enabled[index] for index, cannon in enumerate(cannons)):
            return False

        oceanGrid = ship.getParentObj()
        if not oceanGrid or targetShip.getParentObj() != oceanGrid:
            return False

        sourceClass = ShipGlobals.getModelClass(ship.shipClass)
        targetClass = ShipGlobals.getModelClass(targetShip.shipClass)
        if sourceClass not in ShipGlobals.WaterlineOffsets or targetClass not in ShipGlobals.WaterlineOffsets:
            self.notify.warning('Cannot fire broadside %d: unknown ship waterline' % self.doId)
            return False

        locators = _loadShipModel(sourceClass, 'locators')
        collisionModel = _loadShipModel(targetClass, 'collisions')
        if locators is None or collisionModel is None:
            self.notify.warning('Cannot fire broadside %d: missing ship locators or target collision model' % self.doId)
            return False

        if not _BroadsideShot.hasHullCollisions(collisionModel):
            self.notify.warning('Cannot fire broadside %d: target hull has no collision solids' % self.doId)
            return False

        targetPos = targetShip.getPos(oceanGrid)
        shipPos = ship.getPos(oceanGrid)
        if targetVelocity is None:
            targetVelocity = Vec3(0)

        zoneId = oceanGrid.getZoneFromXYZ(targetPos)
        zonePos = oceanGrid.getZoneCellOrigin(zoneId)
        distance = ship.getDistance(targetShip)
        rangeRatio = distance / ShipGlobals.BROADSIDE_MAX_AUTOAIM_DIST
        hitChance = self.BaseAccuracy * max(0.3, 1.0 - rangeRatio * 0.4)
        damage = int(self.CannonballDamage * ShipBalance.NPCDamageOut.getValue() *
            max(0.3, 1.0 - rangeRatio * 0.5))
        # doBroadside transmits delays and flight time as whole seconds.
        flightTime = max(1, int(distance / self.CannonballSpeed))

        delays = []
        hitPosList = []
        shots = []
        for index, cannon in enumerate(cannons):
            if not cannon or not enabled[index]:
                delays.append(0)
                hitPosList.append((100, 100, 100))
                continue

            locatorName = 'left' if side == ShipGlobals.BROADSIDE_LEFT else 'right'
            locator = locators.find('**/broadsides_%s/broadside_%s_%d;+s' %
                (locatorName, locatorName, index))
            if locator.isEmpty():
                self.notify.warning('Cannot fire broadside %d: missing %s cannon locator %d' %
                    (self.doId, locatorName, index))
                return False

            delay = random.choice((0, 1))
            if random.random() < hitChance:
                dx = random.uniform(-2.0, 2.0)
                dy = random.uniform(-2.0, 2.0)
            else:
                direction = targetPos - shipPos
                horizontalDistance = math.hypot(direction[0], direction[1])
                if not horizontalDistance:
                    self.notify.warning('Cannot aim broadside %d at the same position' % self.doId)
                    return False

                spread = 180.0 + random.uniform(0, 60.0)
                if random.uniform(-1.0, 1.0) < 0:
                    spread = -spread

                dx = -direction[1] / horizontalDistance * spread
                dy = direction[0] / horizontalDistance * spread

            # PosList is transmitted at one-tenth-unit precision.
            aimPos = targetPos + targetVelocity * (self.CannonFireDelay + delay + flightTime)
            point = (round(aimPos[0] - zonePos[0] + dx, 1),
                round(aimPos[1] - zonePos[1] + dy, 1),
                round(aimPos[2] - zonePos[2] + self.AimHeight, 1))
            delays.append(delay)
            hitPosList.append(point)
            shots.append((index, delay, locator.getPos(locators), Point3(*point) + Point3(*zonePos)))

        if not shots:
            return False

        self.d_doBroadside(side, delays, hitPosList, zoneId, flightTime)

        for index, delay, locatorPos, point in shots:
            taskMgr.doMethodLater(self.CannonFireDelay + delay, self.__launchBroadsideShot,
                self.uniqueName('broadside-launch-%d-%d' % (targetShip.doId, index)),
                extraArgs=[side, index, targetShip, oceanGrid, collisionModel, locatorPos, point, damage, flightTime])

        return True

    def __launchBroadsideShot(self, side, index, targetShip, oceanGrid, collisionModel,
            locatorPos, point, damage, flightTime):
        if self.air is None or not self.getShip():
            return

        ship = self.getShip()
        enabled = self.leftBroadsideEnabledState if side == ShipGlobals.BROADSIDE_LEFT \
            else self.rightBroadsideEnabledState
        if index >= len(enabled) or not enabled[index] or \
                self.air.doId2do.get(targetShip.doId) is not targetShip or \
                targetShip.isEmpty() or targetShip.isDeleted() or targetShip.getParentObj() != oceanGrid:
            return

        modelClass = ShipGlobals.getModelClass(ship.shipClass)
        localPos = Point3(-locatorPos[0], -locatorPos[1],
            locatorPos[2] + ShipGlobals.WaterlineOffsets[modelClass])
        startPos = oceanGrid.getRelativePoint(ship, localPos) + Vec3(0, -25, 0)
        shot = _BroadsideShot(targetShip, oceanGrid, collisionModel, startPos, point, flightTime)
        taskMgr.doMethodLater(self.ShotCollisionPeriod, self.__trackBroadsideShot,
            self.uniqueName('broadside-shot-%d-%d' % (targetShip.doId, index)),
            extraArgs=[shot, damage], appendTask=True)

    def __trackBroadsideShot(self, shot, damage, task):
        target = shot.target
        if self.air is None or not self.getShip() or \
                self.air.doId2do.get(target.doId) is not target or target.isEmpty() or \
                target.isDeleted() or target.getParentObj() != shot.grid or not target.isSailable():
            shot.cleanup()
            return Task.done

        hit, done = shot.advance()
        if hit and damage and not target.hasSpawnBuff():
            ship = self.getShip()
            if hasattr(target, 'takeDamage'):
                target.takeDamage(damage, ship.doId, applyModifiers=False)
            else:
                target.handleShipDamage(-damage, ship)

        if done:
            shot.cleanup()
            return Task.done

        task.delayTime = self.ShotCollisionPeriod
        return Task.again
