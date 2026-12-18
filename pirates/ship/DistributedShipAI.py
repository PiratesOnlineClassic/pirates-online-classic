from direct.directnotify import DirectNotifyGlobal
from direct.distributed.ClockDelta import *
from direct.distributed.PyDatagram import PyDatagram
from otp.distributed.MsgTypes import STATESERVER_OBJECT_CHANGING_LOCATION

from pirates.battle.Teamable import Teamable
from pirates.piratesbase import FreebooterAI
from pirates.battle import WeaponGlobals
from pirates.ship import ShipGlobals
from pirates.piratesbase import PiratesGlobals
from pirates.world.DistributedOceanGridAI import DistributedOceanGridAI
from pirates.movement.DistributedMovingObjectAI import DistributedMovingObjectAI
from pirates.movement.PosHprBroadcasterAI import PosHprBroadcasterAI
from pirates.distributed.DistributedCharterableObjectAI import DistributedCharterableObjectAI
from pirates.pirate.DistributedPlayerPirateAI import DistributedPlayerPirateAI
from pirates.shipparts.DistributedSteeringWheelAI import DistributedSteeringWheelAI
from pirates.shipparts.DistributedBowSpritAI import DistributedBowSpritAI
from pirates.shipparts.DistributedSailAI import DistributedSailAI
from pirates.shipparts.DistributedCabinAI import DistributedCabinAI
from pirates.shipparts.DistributedHullAI import DistributedHullAI
from pirates.shipparts.DistributedMastAI import DistributedMastAI
from pirates.battle.DistributedShipBroadsideAI import DistributedShipBroadsideAI
from pirates.battle.DistributedShipCannonAI import DistributedShipCannonAI
from pirates.battle.DistributedTutorialShipCannonAI import DistributedTutorialShipCannonAI
from pirates.world.DistributedIslandAI import DistributedIslandAI
from pirates.uberdog.DistributedInventoryBase import DistributedInventoryBase
from pirates.ship.GameFSMShipAI import GameFSMShipAI
from pirates.uberdog.UberDogGlobals import InventoryType


class DistributedShipAI(PosHprBroadcasterAI, DistributedMovingObjectAI, DistributedCharterableObjectAI, Teamable):
    notify = DirectNotifyGlobal.directNotify.newCategory('DistributedShipAI')

    SinkDuration = 60.0
    PutAwayWhenEmpty = True
    # ships without a persistent owner hand ownership to whoever is at the wheel:
    PilotOwnsShip = False
    MaxRamDistance = 1000.0

    # the client starts recharging a ship skill once it has been used locally,
    # allow for some leeway before the skill's request reaches us...
    ShipSkillRechargeTolerance = 1.0

    # the amount of time the helmsman's client has to fire a broadside once
    # the broadside skill has been used...
    BroadsideRequestWindow = 10.0

    def __init__(self, air):
        DistributedMovingObjectAI.__init__(self, air)
        DistributedCharterableObjectAI.__init__(self, air)
        Teamable.__init__(self)
        PosHprBroadcasterAI.__init__(self)

        self.uniqueId = ''
        self.baseTeam = ShipGlobals.INVALID_TEAM
        self.level = 0
        self.shipClass = 0
        self.name = ''
        self.inventoryId = 0
        self.npcShip = 0
        self.isBoardable = 0
        self.isExitable = 0
        self.shipInfoId = 0
        self.isFlagship = 0
        self.maxHp = 0
        self.hp = 0
        self.maxSp = 0
        self.sp = 0
        self.hullCondition = 0
        self.maxCargo = 0
        self.cargo = []
        self.maxCrew = 0
        self.crew = []
        self.gameState = ['Off', 0, 0]
        self.badge = [0, 0]
        self.isInBoardingPosition = 0
        self.landedGrapples = []
        self.wishName = ''
        self.wishNameState = ''
        self.clientControllerDoId = 0
        self.pilotOwner = 0
        self.pendingGridZoneId = 0
        self.captainId = 0
        self.deployState = 0
        self.skillEffects = []
        self._skillEffectTasks = {}
        self.sinkTimer = [0, 0]
        self.repairCount = 0
        self.flagDNAString = b''
        self.bandId = [0, 0]
        self.guildId = 0
        self.boardableShipId = 0
        self.respectDeployBarriers = [False, 0]
        self.parentingRules = ['', '']
        self.lastAttackerShipId = 0
        self.lastAttackSkillId = 0
        self.attackerDamage = {}
        self.skillRechargeTimes = {}
        self.pendingBroadsides = {}

        self.cabin = None
        self.bowSprit = None
        self.hull = None
        self.masts = []
        self.sails = []
        self.cannons = []
        self.broadside = None
        self.steeringWheel = None

    def setSkillEffects(self, skillEffects):
        self.skillEffects = skillEffects

    def d_setSkillEffects(self, skillEffects):
        self.sendUpdate('setSkillEffects', [skillEffects])

    def b_setSkillEffects(self, skillEffects):
        self.setSkillEffects(skillEffects)
        self.d_setSkillEffects(skillEffects)

    def hasSkillEffect(self, effectId):
        for skillEffect in self.skillEffects:
            if skillEffect[0] == effectId:
                return True

        return False

    def hasSpawnBuff(self):
        return WeaponGlobals.C_SPAWN in self.getSkillEffects()

    def getSkillEffects(self):
        buffIds = []
        for skillEffect in self.skillEffects:
            buffId = skillEffect[0]
            if buffId not in buffIds:
                buffIds.append(buffId)

        return buffIds

    def getSkillEffectIds(self):
        # see BattleManagerBase.getSkillEffectIds
        return self.getSkillEffects()

    def addSkillEffect(self, effectId, duration, attackerId):
        # the client keys it's buffs by their effect and attacker, it only reads a
        # buff's duration and timestamp when the buff first appears. renewing an
        # effect removes the old buff first so the buff tray restarts it, see
        # DistributedBattleAvatarAI.addSkillEffect...
        renewed = False
        for skillEffect in list(self.skillEffects):
            if skillEffect[0] == effectId and skillEffect[3] == attackerId:
                self.skillEffects.remove(skillEffect)
                renewed = True

        if renewed:
            self.d_setSkillEffects(self.skillEffects)

        # buff durations are sent in whole seconds (int16), their timestamps
        # are 16 bit network times, see BuffIcon.updateIconInfo...
        self.skillEffects.append([
            effectId,
            max(-32768, min(32767, int(duration))),
            globalClockDelta.getRealNetworkTime(bits=16),
            attackerId])

        self.d_setSkillEffects(self.skillEffects)

        if duration > 0:
            taskName = self.uniqueName('ship-skill-effect-%s-%s' % (effectId, attackerId))
            if taskName in self._skillEffectTasks:
                taskMgr.remove(taskName)

            self._skillEffectTasks[taskName] = True
            # appendTask=True => callback(effectId, attackerId, task)
            # Without it, doMethodLater replaces the task arg entirely with extraArgs.
            taskMgr.doMethodLater(
                duration,
                self._expireSkillEffectTask,
                taskName,
                extraArgs=[effectId, attackerId],
                appendTask=True)

    def _expireSkillEffectTask(self, effectId, attackerId, task):
        for skillEffect in list(self.skillEffects):
            if skillEffect[0] == effectId and skillEffect[3] == attackerId:
                self.skillEffects.remove(skillEffect)
                break

        self.d_setSkillEffects(self.skillEffects)
        self._skillEffectTasks.pop(task.name, None)
        return task.done

    def removeSkillEffect(self, effectId, attackerId=0):
        if attackerId == 0:
            for skillEffect in list(self.skillEffects):
                if skillEffect[0] == effectId:
                    self.skillEffects.remove(skillEffect)
                    break
        else:
            for skillEffect in list(self.skillEffects):
                if skillEffect[0] == effectId and skillEffect[3] == attackerId:
                    self.skillEffects.remove(skillEffect)
                    break

        self.d_setSkillEffects(self.skillEffects)

    def clearSkillEffects(self):
        self.skillEffects = []
        self.d_setSkillEffects(self.skillEffects)

    def clearSkillEffectTasks(self):
        for taskName in list(self._skillEffectTasks.keys()):
            taskMgr.remove(taskName)

        self._skillEffectTasks = {}

    def sendCurrentPosition(self):
        x, y, z = self.getPos()
        h, p, r = self.getHpr()
        timestamp = globalClockDelta.getRealNetworkTime(bits=16)
        self.sendUpdate('setSmPosHpr', [x, y, z, h, p, r, timestamp])

    def moveTo(self, pos, hpr):
        """
        Moves the ship to a new position on it's ocean grid. This even moves a ship that a
        client is steering, as long as the helmsman's client has stopped sailing it
        (a client that isn't smoothing the ship applies every position update it is
        sent straight away, see DistributedSmoothNode.setComponentTLive).
        """
        oceanGrid = self.getParentObj()
        zoneId = oceanGrid.getZoneFromXYZ(pos)
        if zoneId != self.zoneId:
            self.b_setLocation(oceanGrid.doId, zoneId)

        self.setPosHpr(oceanGrid, pos[0], pos[1], pos[2], hpr[0], hpr[1], hpr[2])
        self.sendUpdate('clearSmoothing', [0])
        self.sendCurrentPosition()

    def generate(self):
        if not self.npcShip:
            self.air.inventoryManager.initiateShipInventory(self)

        self.gameFSM = GameFSMShipAI(self.air, self)

        DistributedMovingObjectAI.generate(self)
        DistributedCharterableObjectAI.generate(self)

    def announceGenerate(self):
        DistributedMovingObjectAI.announceGenerate(self)
        DistributedCharterableObjectAI.announceGenerate(self)

        # we have to manually generate a hull and a mast for NPC ships,
        # this is normally handled by the ShipLoaderUD class on the UberDOG
        # which activates the object (therefor generating it):
        modelClass = ShipGlobals.getModelClass(self.shipClass)
        # Use shipClass for all config lookups to get the correct ship-specific data
        shipConfigAll = ShipGlobals.getShipConfigAll(self.shipClass)
        shipConfig = ShipGlobals.getShipConfig(self.shipClass)
        hullConfig = ShipGlobals.getHullConfig(self.shipClass)
        shipTeam = ShipGlobals.getShipTeam(self.shipClass)
        if self.npcShip:
            # Create the ship hull object:
            self.hull = DistributedHullAI(self.air)

            # DistributedShippart:
            self.hull.setOwnerId(0)
            self.hull.setShipId(self.doId)
            self.hull.setGeomParentId(0)

            # DistributedDestructibleArray:
            self.hull.setMaxArrayHp(hullConfig['setMaxArrayHp'][0])
            self.hull.setArrayHp(hullConfig['setArrayHp'][0])

            self.hull.setShipClass(self.shipClass)
            self.hull.setBaseTeam(shipTeam)
            for key, value in list(hullConfig.items()):
                if not hasattr(self.hull, key):
                    continue

                getattr(self.hull, key)(*value)

            self.generateChildWithRequired(self.hull, PiratesGlobals.ShipZoneSilhouette)

            # Create the mast objects (mainmasts, then foremast and aftmast):
            mastIndex = -1
            for mastConfigType in [shipConfigAll.get('setMastConfig1', 0),
                                   shipConfigAll.get('setMastConfig2', 0),
                                   shipConfigAll.get('setMastConfig3', 0),
                                   shipConfigAll.get('setForemastConfig', 0),
                                   shipConfigAll.get('setAftmastConfig', 0)]:

                mastIndex += 1
                if mastConfigType == 0:
                    continue

                mastConfig = ShipGlobals.getMastConfig(self.shipClass, mastIndex)
                mast = DistributedMastAI(self.air)

                # DistributedShippart:
                mast.setOwnerId(0)
                mast.setShipId(self.doId)
                mast.setGeomParentId(0)

                # DistributedDestructibleArray:
                mast.setMaxArrayHp(mastConfig['setMaxArrayHp'][0])
                mast.setArrayHp(mastConfig['setArrayHp'][0])

                mast.setShipClass(modelClass)
                mast.setBaseTeam(shipTeam)
                mast.setMastType(mastConfigType)
                for key, value in list(mastConfig.items()):
                    if not hasattr(mast, key):
                        continue

                    getattr(mast, key)(*value)

                self.generateChildWithRequired(mast, PiratesGlobals.ShipZoneSilhouette)
                self.masts.append(mast)
        else:
            def _gotInventory(inventory):
                if not inventory:
                    self.notify.warning("Failed to get inventory for ship: %d!" % self.doId)
                    return

                # get hull and mast objects from inventory:
                self.hull = self.getShipHull(inventory)
                self.masts = self.getShipMasts(inventory)
                
                # done.
                self.notify.debug("Successfully retrieved inventory for ship: %d" % self.doId)

            DistributedInventoryBase.getInventory(self.inventoryId, _gotInventory)

        cabinType = ShipGlobals.getCabinType(self.shipClass)
        if cabinType != -1:
            cabinConfig = ShipGlobals.getCabinConfig(self.shipClass)
            self.cabin = DistributedCabinAI(self.air)

            # DistributedShippart:
            self.cabin.setOwnerId(0)
            self.cabin.setShipId(self.doId)
            self.cabin.setGeomParentId(0)

            self.cabin.setShipClass(self.shipClass)
            self.cabin.setCabinType(cabinType)
            self.cabin.setBaseTeam(shipTeam)
            for key, value in list(cabinConfig.items()):
                if not hasattr(self.cabin, key):
                    continue

                if isinstance(value, list):
                    value = value[0]

                getattr(self.cabin, key)(value)

            self.cabin.setMaxHp(cabinConfig['setMaxHp'][0])
            self.cabin.setHp(cabinConfig['setHp'][0])
            self.cabin.setMaxCargo(cabinConfig['setMaxCargo'][0])
            self.generateChildWithRequired(self.cabin, PiratesGlobals.ShipZoneSilhouette)

        mastIndex = -1
        for configSailTypeList in [shipConfigAll.get('setSailConfig1', []),
                                   shipConfigAll.get('setSailConfig2', []),
                                   shipConfigAll.get('setSailConfig3', []),
                                   shipConfigAll.get('setForesailConfig', []),
                                   shipConfigAll.get('setAftsailConfig', [])]:

            mastIndex += 1
            if len(configSailTypeList) == 0:
                continue

            sailIndex = -1
            for configSailType in configSailTypeList:
                sailIndex += 1
                if configSailType == 0:
                    # tier placeholder (e.g. foresails [0, FORE, FORE]):
                    # no sail object, but the index still counts for posIndex
                    continue

                sailConfig = ShipGlobals.getSailConfig(self.shipClass, mastIndex, sailIndex)

                sail = DistributedSailAI(self.air)

                # DistributedShippart:
                sail.setOwnerId(0)
                sail.setShipId(self.doId)
                sail.setGeomParentId(0)

                sail.setBaseTeam(shipTeam)
                for key, value in list(sailConfig.items()):
                    if not hasattr(sail, key):
                        continue

                    if isinstance(value, list):
                        value = value[0]

                    getattr(sail, key)(value)

                sail.setMaxHp(sailConfig['setMaxHp'][0])
                sail.setHp(sailConfig['setHp'][0])
                sail.setMaxSp(sailConfig['setMaxSp'][0])
                sail.setSp(sailConfig['setSp'][0])
                sail.setAnimState('TiedUp')

                self.generateChildWithRequired(sail, PiratesGlobals.ShipZoneSilhouette)
                self.sails.append(sail)

        shipConfig = ShipGlobals.getShipConfigAll(self.shipClass)
        cannonIndex = -1
        for cannonType in shipConfig['setCannonConfig']:
            cannonIndex += 1
            if cannonType == ShipGlobals.TUTORIAL_CANNON:
                cannon = DistributedTutorialShipCannonAI(self.air)
            else:
                cannon = DistributedShipCannonAI(self.air)

            # DistributedShippart:
            cannon.setOwnerId(0)
            cannon.setShipId(self.doId)
            cannon.setGeomParentId(0)

            cannon.setBaseTeam(shipTeam)
            cannon.setCannonType(cannonType)
            cannon.setCannonIndex(cannonIndex)

            self.generateChildWithRequired(cannon, PiratesGlobals.ShipZoneSilhouette)
            self.cannons.append(cannon)

        self.broadside = DistributedShipBroadsideAI(self.air)
        self.broadside.setShipId(self.doId)

        leftBroadsideConfig = shipConfig['setLeftBroadsideConfig']
        rightBroadsideConfig = shipConfig['setRightBroadsideConfig']

        self.broadside.setLeftBroadside(leftBroadsideConfig)
        self.broadside.setRightBroadside(rightBroadsideConfig)

        self.broadside.setLeftBroadsideEnabledState([True] * len(leftBroadsideConfig))
        self.broadside.setRightBroadsideEnabledState([True] * len(rightBroadsideConfig))
        self.broadside.setBaseTeam(shipTeam)

        self.broadside.setAmmoType(shipConfig['setBroadsideAmmo'])
        self.generateChildWithRequired(self.broadside, PiratesGlobals.ShipZoneSilhouette)

        self.steeringWheel = DistributedSteeringWheelAI(self.air)
        self.steeringWheel.setShipId(self.doId)
        self.generateChildWithRequired(self.steeringWheel, PiratesGlobals.ShipZoneOnDeck)

    def setSailAnimState(self, animState):
        for sail in self.sails:
            sail.b_setAnimState(animState)

    def getShipHull(self, inventory):
        assert(inventory is not None)
        mainparts = inventory.getShipMainpartsList()
        hull = None
        for mainpart in mainparts:
            assert(mainpart is not None)
            if isinstance(mainpart, DistributedHullAI):
                hull = mainpart
                break

        return hull

    def getShipMasts(self, inventory):
        assert(inventory is not None)
        mainparts = inventory.getShipMainpartsList()
        masts = []
        for mainpart in mainparts:
            assert(mainpart is not None)
            if isinstance(mainpart, DistributedMastAI):
                masts.append(mainpart)

        return masts

    def _playerBoarded(self, avatar):
        assert(isinstance(avatar, DistributedPlayerPirateAI))
        self.addCrewMember(avatar)
        self.acceptOnce(avatar.getDeleteEvent(), self._playerDeparted, extraArgs=[avatar])
        avatar.b_setShipId(self.doId)
        avatar.b_setActiveShipId(self.doId)
        avatar.b_setCrewShipId(self.doId)
        avatar.b_setCurrentIsland('')

        # a crew member that boarded without a dinghy (put on board the Black Pearl or
        # a tutorial ship, teleported on board or moved from another ship) has to be
        # shown the ocean cells around the ship, or their client never gets the ship...
        parentObj = self.getParentObj()
        if isinstance(parentObj, DistributedOceanGridAI):
            zoneId = parentObj.getZoneFromXYZ(self.getPos(parentObj))
            if not parentObj.isValidZone(zoneId):
                zoneId = self.zoneId

            self.air.worldGridManager.handleLocationChanged(parentObj, avatar, zoneId)

    def _playerDeparted(self, avatar):
        assert(isinstance(avatar, DistributedPlayerPirateAI))
        if avatar.doId not in self.crew:
            return
        self.ignore(avatar.getDeleteEvent())

        # the helmsman left the ship without letting go of the wheel first:
        if avatar.doId == self.clientControllerDoId:
            self.releaseWheel(avatar.doId)

        self.removeCrewMember(avatar)
        avatar.b_setShipId(0)
        avatar.b_setActiveShipId(0)
        avatar.b_setCrewShipId(0)
        self.air.worldGridManager.clearAvatarInterest(self.getParentObj(), avatar)
        self._putAwayIfEmpty()

    def _putAwayIfEmpty(self):
        # properly handle disabling the ship when no players remain on it.
        # The ship must keep a parent: Astron silently drops the AI of an object
        # moved to (0, 0), so the AI would never hear the ship being deleted and
        # would later reuse a stale ship without its cannons, wheel or sails...
        # a sunk ship stays Sunk until it is repaired at the shipwright, and a
        # ship in boarding position stays deployed while its crew fights on the
        # grappled flagship (releaseBoardingShip calls us again if nobody returns)...
        if len(self.crew) == 0 and self.PutAwayWhenEmpty and \
                self.getCurrentGameState() not in ('Sunk', 'InBoardingPosition'):
            self.b_setGameState('PutAway', 0)
            self.b_setDeploy(0)
            self.b_setLocation(self.parentId, 0)

    def handleChildArrive(self, childObj, zoneId):
        if isinstance(childObj, DistributedPlayerPirateAI):
            self._playerBoarded(childObj)
            self._sendBoardingMovie(childObj)

        DistributedMovingObjectAI.handleChildArrive(self, childObj, zoneId)
        DistributedCharterableObjectAI.handleChildArrive(self, childObj, zoneId)

    def _sendBoardingMovie(self, avatar):
        self.sendUpdateToAvatarId(avatar.doId, 'setMovie', [0, avatar.doId, 0, 1, 0])

    def handleChildLeave(self, childObj, zoneId):
        if isinstance(childObj, DistributedPlayerPirateAI):
            self._playerDeparted(childObj)

        DistributedMovingObjectAI.handleChildLeave(self, childObj, zoneId)
        DistributedCharterableObjectAI.handleChildLeave(self, childObj, zoneId)

    def setLocation(self, parentId, zoneId):
        oldParentId, oldZoneId = self.parentId, self.zoneId
        DistributedMovingObjectAI.setLocation(self, parentId, zoneId)
        DistributedCharterableObjectAI.setLocation(self, parentId, zoneId)
        self._confirmClientRelocation(oldParentId, oldZoneId)
        self._updateCrewGridInterest()

    def _confirmClientRelocation(self, oldParentId, oldZoneId):
        # The helmsman's client moves the ship into each ocean cell it sails into itself.
        # Astron's client agent ignores the location change that comes back from the state
        # server for that, as it was sent from the client's own channel, so it still thinks
        # the ship is in the cell it was in before. As soon as that cell leaves the client's
        # interest the client agent deletes the ship out from under the helmsman, so tell
        # the helmsman's client agent where the ship really is now...
        if self.air.getMsgType() != STATESERVER_OBJECT_CHANGING_LOCATION:
            return

        sender = self.air.getMsgSender()
        if not sender >> 32 or (sender & 0xFFFFFFFF) not in self.crew:
            return

        if (oldParentId, oldZoneId) == (self.parentId, self.zoneId):
            return

        dg = PyDatagram()
        dg.addServerHeader(sender, self.air.ourChannel, STATESERVER_OBJECT_CHANGING_LOCATION)
        dg.addUint32(self.doId)
        dg.addUint32(self.parentId)
        dg.addUint32(self.zoneId)
        dg.addUint32(oldParentId or 0)
        dg.addUint32(oldZoneId or 0)
        self.air.send(dg)

    def _updateCrewGridInterest(self):
        # The crew are parented to the ship, so their own location never changes while
        # it sails. Their ocean cell interest has to follow the ship from cell to cell, or
        # the ship sails out of the cells opened around where they boarded, and the client
        # agent deletes it from under them as soon as it changes to a cell they don't see...
        parentObj = self.getParentObj()
        if not isinstance(parentObj, DistributedOceanGridAI) or not parentObj.isValidZone(self.zoneId):
            return

        for avatarId in list(self.crew):
            avatar = self.air.doId2do.get(avatarId)
            if avatar is not None:
                self.air.worldGridManager.handleLocationChanged(parentObj, avatar, self.zoneId)

    def delete(self):
        self.clearSkillEffectTasks()
        self.stopPosHprBroadcast()
        taskMgr.remove(self.uniqueName('updateGridZone'))
        for effectId in (WeaponGlobals.C_OPENFIRE, WeaponGlobals.C_TAKECOVER):
            taskMgr.remove(self.uniqueName('crew-skill-effect-%d' % effectId))
        if hasattr(self, 'gameFSM'):
            self.gameFSM.cleanup()

        if self.steeringWheel:
            self.steeringWheel.requestDelete()
            self.steeringWheel = None

        if self.broadside:
            self.broadside.requestDelete()
            self.broadside = None

        for sail in self.sails:
            sail.requestDelete()

        for mast in self.masts:
            mast.requestDelete()

        for cannon in self.cannons:
            cannon.requestDelete()

        self.sails = []
        self.masts = []
        self.cannons = []

        if self.bowSprit:
            self.bowSprit.requestDelete()
            self.bowSprit = None

        if self.cabin:
            self.cabin.requestDelete()
            self.cabin = None

        if self.hull:
            self.hull.requestDelete()
            self.hull = None

        inventory = self.getInventory()
        if inventory is not None:
            self.air.inventoryManager.removeInventory(inventory)

        DistributedMovingObjectAI.delete(self)
        DistributedCharterableObjectAI.delete(self)

    def setUniqueId(self, uniqueId):
        self.uniqueId = uniqueId

    def d_setUniqueId(self, uniqueId):
        self.sendUpdate('setUniqueId', [uniqueId])

    def b_setUniqueId(self, uniqueId):
        self.setUniqueId(uniqueId)
        self.d_setUniqueId(uniqueId)

    def getUniqueId(self):
        return self.uniqueId

    def setBaseTeam(self, baseTeam):
        self.baseTeam = baseTeam

    def d_setBaseTeam(self, baseTeam):
        self.sendUpdate('setBaseTeam', [baseTeam])

    def b_setBaseTeam(self, baseTeam):
        self.setBaseTeam(baseTeam)
        self.d_setBaseTeam(baseTeam)

    def getBaseTeam(self):
        return self.baseTeam

    def setLevel(self, level):
        self.level = level

    def d_setLevel(self, level):
        self.sendUpdate('setLevel', [level])

    def b_setLevel(self, level):
        self.setLevel(level)
        self.d_setLevel(level)

    def getLevel(self):
        return self.level

    def getCrewLevel(self):
        # the same weighting the client uses, the captain counts twice:
        captainWeight = 2
        crewLevel = 0
        for avatarId in self.crew:
            avatar = self.air.doId2do.get(avatarId)
            if avatar:
                avatarLevel = avatar.getLevel()
                if avatar.doId == self.captainId:
                    avatarLevel *= captainWeight

                crewLevel += avatarLevel

        return int(crewLevel / (len(self.crew) + captainWeight - 1))

    def setShipClass(self, shipClass):
        self.shipClass = shipClass

    def d_setShipClass(self, shipClass):
        self.sendUpdate('setShipClass', [shipClass])

    def b_setShipClass(self, shipClass):
        self.setShipClass(shipClass)
        self.d_setShipClass(shipClass)

    def getShipClass(self):
        return self.shipClass

    def setName(self, name):
        self.name = name

    def d_setName(self, name):
        self.sendUpdate('setName', [name])

    def b_setName(self, name):
        self.setName(name)
        self.d_setName(name)

    def getName(self):
        return self.name

    def getInventory(self):
        return self.air.inventoryManager.getInventory(self.inventoryId)

    def setInventoryId(self, inventoryId):
        self.inventoryId = inventoryId

    def d_setInventoryId(self, inventoryId):
        self.sendUpdate('setInventoryId', [inventoryId])

    def b_setInventoryId(self, inventoryId):
        self.setInventoryId(inventoryId)
        self.d_setInventoryId(inventoryId)

    def getInventoryId(self):
        return self.inventoryId

    def setNPCship(self, npcShip):
        self.npcShip = npcShip

    def d_setNPCship(self, npcShip):
        self.sendUpdate('setNPCship', [npcShip])

    def b_setNPCship(self, npcShip):
        self.setNPCship(npcShip)
        self.d_setNPCship(npcShip)

    def getNPCship(self):
        return self.npcShip

    def isCrewedByPlayers(self):
        # NPC ships are crewed by NPCs, apart from the quest ships players sail (the Black Pearl):
        return not self.npcShip

    def setIsBoardable(self, isBoardable):
        self.isBoardable = isBoardable

    def d_setIsBoardable(self, isBoardable):
        self.sendUpdate('setIsBoardable', [isBoardable])

    def b_setIsBoardable(self, isBoardable):
        self.setIsBoardable(isBoardable)
        self.d_setIsBoardable(isBoardable)

    def getIsBoardable(self):
        return self.isBoardable

    def setIsExitable(self, isExitable):
        self.isExitable = isExitable

    def d_setIsExitable(self, isExitable):
        self.sendUpdate('setIsExitable', [isExitable])

    def b_setIsExitable(self, isExitable):
        self.setIsExitable(isExitable)
        self.d_setIsExitable(isExitable)

    def getIsExitable(self):
        return self.isExitable

    def setShipInfoId(self, shipInfoId):
        self.shipInfoId = shipInfoId

    def d_setShipInfoId(self, shipInfoId):
        self.sendUpdate('setShipInfoId', [shipInfoId])

    def b_setShipInfoId(self, shipInfoId):
        self.setShipInfoId(shipInfoId)
        self.d_setShipInfoId(shipInfoId)

    def getShipInfoId(self):
        return self.shipInfoId

    def setIsFlagship(self, isFlagship):
        self.isFlagship = isFlagship

    def d_setIsFlagship(self, isFlagship):
        self.sendUpdate('setIsFlagship', [isFlagship])

    def b_setIsFlagship(self, isFlagship):
        self.setIsFlagship(isFlagship)
        self.d_setIsFlagship(isFlagship)

    def getIsFlagship(self):
        return self.isFlagship

    def setMaxHp(self, maxHp):
        self.maxHp = maxHp

    def d_setMaxHp(self, maxHp):
        self.sendUpdate('setMaxHp', [maxHp])

    def b_setMaxHp(self, maxHp):
        self.setMaxHp(maxHp)
        self.d_setMaxHp(maxHp)

    def getMaxHp(self):
        return self.maxHp

    def setHp(self, hp):
        oldHp = self.hp
        self.hp = max(min(int(hp), self.maxHp), 0)
        DidChange = oldHp != self.hp
        if self.hp == 0 and DidChange:
            self.handleHpDepleted()

    def d_setHp(self, hp):
        self.sendUpdate('setHp', [int(hp)])

    def b_setHp(self, hp):
        self.setHp(hp)
        self.d_setHp(hp)

    def getHp(self):
        return self.hp

    def setMaxSp(self, maxSp):
        self.maxSp = maxSp

    def d_setMaxSp(self, maxSp):
        self.sendUpdate('setMaxSp', [maxSp])

    def b_setMaxSp(self, maxSp):
        self.setMaxSp(maxSp)
        self.d_setMaxSp(maxSp)

    def getMaxSp(self):
        return self.maxSp

    def setSp(self, sp):
        self.sp = max(int(sp), 0)

    def d_setSp(self, sp):
        self.sendUpdate('setSp', [sp])

    def b_setSp(self, sp):
        self.setSp(sp)
        self.d_setSp(sp)

    def getSp(self):
        return self.sp

    def setHullCondition(self, hullCondition):
        self.hullCondition = hullCondition

    def d_setHullCondition(self, hullCondition):
        self.sendUpdate('setHullCondition', [hullCondition])

    def b_setHullCondition(self, hullCondition):
        self.setHullCondition(hullCondition)
        self.d_setHullCondition(hullCondition)

    def getHullCondition(self):
        return self.hullCondition

    def setMaxCargo(self, maxCargo):
        self.maxCargo = maxCargo

    def d_setMaxCargo(self, maxCargo):
        self.sendUpdate('setMaxCargo', [maxCargo])

    def b_setMaxCargo(self, maxCargo):
        self.setMaxCargo(maxCargo)
        self.d_setMaxCargo(maxCargo)

    def getMaxCargo(self):
        return self.maxCargo

    def setCargo(self, cargo):
        self.cargo = cargo

    def d_setCargo(self, cargo):
        self.sendUpdate('setCargo', [cargo])

    def b_setCargo(self, cargo):
        self.setCargo(cargo)
        self.d_setCargo(cargo)

    def getCargo(self):
        return self.cargo

    def setMaxCrew(self, maxCrew):
        self.maxCrew = maxCrew

    def d_setMaxCrew(self, maxCrew):
        self.sendUpdate('setMaxCrew', [maxCrew])

    def b_setMaxCrew(self, maxCrew):
        self.setMaxCrew(maxCrew)
        self.d_setMaxCrew(maxCrew)

    def getMaxCrew(self):
        return self.maxCrew

    def getWorldKey(self):
        return 0

    def setCrew(self, crew):
        self.crew = crew

    def d_setCrew(self, crew):
        self.sendUpdate('setCrew', [crew])

    def b_setCrew(self, crew):
        self.setCrew(crew)
        self.d_setCrew(crew)

    def getCrew(self):
        return self.crew

    def hasCrewMember(self, avatarId):
        return avatarId in self.crew

    def addCrewMember(self, avatar):
        if avatar.doId in self.crew:
            return

        self.crew.append(avatar.doId)
        self.d_setCrew(self.crew)

    def removeCrewMember(self, avatar):
        if avatar.doId not in self.crew:
            return

        self.crew.remove(avatar.doId)
        self.d_setCrew(self.crew)

    def setGameState(self, stateName, avId, timeStamp=0):
        if not stateName:
            return

        self.gameState = [stateName, avId, timeStamp]
        self.gameFSM.request(stateName)

    def d_setGameState(self, stateName, avId, timeStamp=0):
        self.sendUpdate('setGameState', [stateName, avId, timeStamp])

    def b_setGameState(self, stateName, avId, timeStamp=0):
        if not timeStamp:
            timeStamp = globalClockDelta.getRealNetworkTime(bits=16)

        self.setGameState(stateName, avId, timeStamp)
        self.d_setGameState(stateName, avId, timeStamp)

    def getGameState(self):
        return self.gameState

    def dropAnchor(self, islandDoId):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        if avatar.doId not in self.crew:
            self.air.writeServerEvent('suspicious', avId=avatar.doId,
                issue='Tried to drop anchor on ship %d they are not crew of!' % self.doId)

            return

        if avatar.doId != self.clientControllerDoId and avatar.doId != self.captainId:
            self.notify.debug('Cannot drop anchor for avatar: %d with ship: %d, '
                'avatar is not steering the ship!' % (avatar.doId, self.doId))

            return

        if not self.isSailable():
            return

        island = self.air.doId2do.get(islandDoId)
        if not island:
            return

        if not isinstance(island, DistributedIslandAI):
            self.notify.debug('Cannot drop anchor for avatar: %d with ship: %d, '
                'avatar wants to drop anchor at invalid island port: %d!' % (avatar.doId, self.doId, islandDoId))

            return

        if not self.canDock():
            self.notify.debug('Cannot drop anchor for avatar: %d with ship: %d, '
                'the ship was attacked too recently!' % (avatar.doId, self.doId))

            return

        # get a random spawn point
        parentObj = island.getParentObj()
        assert(parentObj is not None)
        spawnPt = parentObj.getSpawnPt(island.getUniqueId())

        # the crew have made it into port, they divide up the voyage's plunder
        # before going ashore (see PlayerShipAI.handleDockedAtPort)...
        self.handleDockedAtPort(island)

        # send everyone on the ship to the island
        for avatarId in self.crew:
            avatar = self.air.doId2do.get(avatarId)
            assert(avatar is not None)
            self.d_sendCrewToIsland(avatar.doId, islandDoId, spawnPt)
            self.air.questMgr.dockedAtPort(avatar, island)

    def canDock(self):
        return True

    def handleDockedAtPort(self, island):
        pass

    def d_sendCrewToIsland(self, avatarId, islandDoId, posH):
        self.sendUpdateToAvatarId(avatarId, 'sendCrewToIsland', [islandDoId, posH])

    # how often the cell of a ship steered by a client is checked against it's position...
    GridZoneCheckPeriod = 1.0

    def setClientController(self, clientControllerDoId):
        self.clientControllerDoId = clientControllerDoId

        # the helmsman's client only sends us the ship's position, keep the ship
        # in the ocean cell it has sailed into so everyone sees it where it is...
        taskMgr.remove(self.uniqueName('updateGridZone'))
        self.pendingGridZoneId = 0
        if clientControllerDoId:
            taskMgr.doMethodLater(self.GridZoneCheckPeriod, self.__updateGridZone,
                self.uniqueName('updateGridZone'))

    def __updateGridZone(self, task):
        oceanGrid = self.getParentObj()
        if not isinstance(oceanGrid, DistributedOceanGridAI):
            self.pendingGridZoneId = 0
            return task.again

        # the ship hangs off the origin of the cell it is in, so it's own position is
        # relative to that cell, the cell it has sailed into comes from it's position
        # on the ocean grid itself...
        zoneId = oceanGrid.getZoneFromXYZ(self.getPos(oceanGrid))
        if zoneId == self.zoneId or not oceanGrid.isValidZone(zoneId):
            self.pendingGridZoneId = 0
            return task.again

        # the helmsman's client moves the ship into the next cell itself as it crosses,
        # only follow the ship's position once it has stayed in another cell for a whole
        # check, so we never fight the client over a position that is still in flight...
        if zoneId != self.pendingGridZoneId:
            self.pendingGridZoneId = zoneId
            return task.again

        self.pendingGridZoneId = 0
        self.b_setLocation(oceanGrid.doId, zoneId)
        return task.again

    def d_setClientController(self, clientControllerDoId):
        self.sendUpdate('setClientController', [clientControllerDoId])

    def b_setClientController(self, clientControllerDoId):
        self.setClientController(clientControllerDoId)
        self.d_setClientController(clientControllerDoId)

    def getClientController(self):
        return self.clientControllerDoId

    def setBadge(self, titleId, rank):
        self.badge = [titleId, rank]

    def d_setBadge(self, titleId, rank):
        self.sendUpdate('setBadge', [titleId, rank])

    def b_setBadge(self, titleId, rank):
        self.setBadge(titleId, rank)
        self.d_setBadge(titleId, rank)

    def getBadge(self):
        return self.badge

    def setIsInBoardingPosition(self, isInBoardingPosition):
        self.isInBoardingPosition = isInBoardingPosition

    def d_setIsInBoardingPosition(self, isInBoardingPosition):
        self.sendUpdate('setIsInBoardingPosition', [isInBoardingPosition])

    def b_setIsInBoardingPosition(self, isInBoardingPosition):
        self.setIsInBoardingPosition(isInBoardingPosition)
        self.d_setIsInBoardingPosition(isInBoardingPosition)

    def getIsInBoardingPosition(self):
        return self.isInBoardingPosition

    def setLandedGrapples(self, landedGrapples):
        self.landedGrapples = landedGrapples

    def d_setLandedGrapples(self, landedGrapples):
        self.sendUpdate('setLandedGrapples', [landedGrapples])

    def b_setLandedGrapples(self, landedGrapples):
        self.setLandedGrapples(landedGrapples)
        self.d_setLandedGrapples(landedGrapples)

    def getLandedGrapples(self):
        return self.landedGrapples

    def setWishName(self, wishName):
        self.wishName = wishName

    def d_setWishName(self, wishName):
        self.sendUpdate('setWishName', [wishName])

    def b_setWishName(self, wishName):
        self.setWishName(wishName)
        self.d_setWishName(wishName)

    def getWishName(self):
        return self.wishName

    def setWishNameState(self, wishNameState):
        self.wishNameState = wishNameState

    def d_setWishNameState(self, wishNameState):
        self.sendUpdate('setWishNameState', [wishNameState])

    def b_setWishNameState(self, wishNameState):
        self.setWishNameState(wishNameState)
        self.d_setWishNameState(wishNameState)

    def getWishNameState(self):
        return self.wishNameState

    def setCaptainId(self, captainId):
        self.captainId = captainId

    def d_setCaptainId(self, captainId):
        self.sendUpdate('setCaptainId', [captainId])

    def b_setCaptainId(self, captainId):
        self.setCaptainId(captainId)
        self.d_setCaptainId(captainId)

    def getCaptainId(self):
        return self.captainId

    def setDeploy(self, deployState, timestamp=0):
        self.deployState = deployState

    def d_setDeploy(self, deployState, timestamp):
        self.sendUpdate('setDeploy', [deployState, timestamp])

    def b_setDeploy(self, deployState, timestamp=0):
        if not timestamp:
            timestamp = globalClockDelta.getRealNetworkTime(bits=16)

        self.setDeploy(deployState, timestamp)
        self.d_setDeploy(deployState, timestamp)

    def getDeploy(self):
        return self.deployState

    def shipBoarded(self):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        self.acceptOnce(avatar.getDeleteEvent(), self._playerDeparted, extraArgs=[avatar])

    def d_setMovie(self, mode, avatarId, fromShipId, instant, timestamp=0):
        if not timestamp:
            timestamp = globalClockDelta.getRealNetworkTime(bits=16)

        self.sendUpdate('setMovie', [mode, avatarId, fromShipId, instant, timestamp])

    def getDamageInputModifier(self):
        return 1.0

    def getDamageOutputModifier(self):
        return 1.0

    def getShipSkillRechargeTime(self, avatar, skillId):
        # mirrors BattleManagerBase.getModifiedRechargeTime for ship skills,
        # power recharge speeds up the recharge of the ship's other skills...
        rechargeTime = WeaponGlobals.getAttackRechargeTime(skillId)
        if skillId != InventoryType.SailPowerRecharge and WeaponGlobals.C_RECHARGE in self.getSkillEffects():
            rechargeTime *= WeaponGlobals.POWER_RECHARGE_RATE_REDUCTION

        inventory = avatar.getInventory()
        if inventory and skillId in (InventoryType.SailBroadsideLeft, InventoryType.SailBroadsideRight):
            rechargeTime *= 1.0 - max(0, inventory.getStackQuantity(InventoryType.SailTaskmaster) - 1) * \
                WeaponGlobals.getAttackRechargeTime(InventoryType.SailTaskmaster)

        return rechargeTime

    def isShipSkillRecharging(self, avatar, skillId):
        lastUsed = self.skillRechargeTimes.get(skillId)
        if lastUsed is None:
            return False

        rechargeTime = self.getShipSkillRechargeTime(avatar, skillId)
        return globalClock.getRealTime() - lastUsed < rechargeTime - self.ShipSkillRechargeTolerance

    def canUseShipSkill(self, avatar, skillId):
        if avatar.doId != self.clientControllerDoId:
            self.notify.debug('Avatar %d cannot use ship skill %d, avatar is not steering ship %d!' % (
                avatar.doId, skillId, self.doId))

            return False

        if not self.isSailable():
            return False

        if not WeaponGlobals.getIsShipSkill(skillId) or skillId >= InventoryType.end_SkillSailing:
            self.air.writeServerEvent('suspicious', avId=avatar.doId,
                issue='Tried to use invalid ship skill %d!' % skillId)

            return False

        # passive skills (windcatcher, tacking, treasure sense, taskmaster) are never used:
        if WeaponGlobals.getSkillTrack(skillId) == WeaponGlobals.PASSIVE_SKILL_INDEX:
            return False

        inventory = avatar.getInventory()
        if not inventory or inventory.getStackQuantity(skillId) < 2:
            self.notify.debug('Avatar %d cannot use ship skill %d, skill was never learned!' % (
                avatar.doId, skillId))

            return False

        if not FreebooterAI.canUseSkill(avatar, skillId):
            self.notify.debug('Freebooter %d cannot use paid ship skill %d!' % (avatar.doId, skillId))
            return False

        if self.isShipSkillRecharging(avatar, skillId):
            self.notify.debug('Avatar %d cannot use ship skill %d, skill is still recharging!' % (
                avatar.doId, skillId))

            return False

        return True

    def useShipSkill(self, avatar, skillId, ammoSkillId):
        # called when the helmsman uses one of their sailing skills from the combat tray,
        # see LocalPirate.composeRequestShipSkill...
        if not self.canUseShipSkill(avatar, skillId):
            return False

        self.skillRechargeTimes[skillId] = globalClock.getRealTime()
        if skillId in (InventoryType.SailBroadsideLeft, InventoryType.SailBroadsideRight):
            # the client fires the broadside once the skill has been used
            # (see DistributedShip.useShipSkill), allow the broadside to be requested...
            side = ShipGlobals.BROADSIDE_LEFT if skillId == InventoryType.SailBroadsideLeft else \
                ShipGlobals.BROADSIDE_RIGHT

            self.pendingBroadsides[side] = globalClock.getRealTime()
            return True

        effectId = WeaponGlobals.getSkillEffectFlag(skillId)
        if not effectId:
            return True

        # each rank of the skill extends it's duration, see SkillButton.createHelpFrame...
        rank = max(1, avatar.getInventory().getStackQuantity(skillId) - 1)
        duration = WeaponGlobals.getAttackDuration(skillId)
        duration = int(duration + duration * (rank - 1) / 4.0)
        self.addSkillEffect(effectId, duration, avatar.doId)

        if effectId in (WeaponGlobals.C_OPENFIRE, WeaponGlobals.C_TAKECOVER):
            # the crew buffs are shown on, and used by, the crew's avatars too:
            for avatarId in self.crew:
                crewMember = self.air.doId2do.get(avatarId)
                if crewMember is None or not hasattr(crewMember, 'addSkillEffect'):
                    continue

                if not crewMember.hasSkillEffect(effectId):
                    crewMember.addSkillEffect(effectId, duration, avatar.doId)

            taskMgr.doMethodLater(duration, self._removeCrewSkillEffect,
                self.uniqueName('crew-skill-effect-%d' % effectId),
                extraArgs=[effectId, list(self.crew)])

        return True

    def _removeCrewSkillEffect(self, effectId, avatarIds):
        for avatarId in avatarIds:
            crewMember = self.air.doId2do.get(avatarId)
            if crewMember is not None and hasattr(crewMember, 'removeSkillEffect'):
                crewMember.removeSkillEffect(effectId)

    def consumeBroadside(self, side):
        # broadsides may only be fired once per use of the broadside skill...
        usedTime = self.pendingBroadsides.pop(side, None)
        if usedTime is None:
            return False

        return globalClock.getRealTime() - usedTime < self.BroadsideRequestWindow

    def requestSkillEvent(self, skillId, ammoSkillId):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        if avatar.doId not in self.crew:
            return

        if avatar.doId != self.clientControllerDoId:
            return

        self.sendUpdate('recordSkillEvent', [skillId, ammoSkillId])

    def generateChildWithRequired(self, do, zoneId, optionalFields=[]):
        self.generateChildWithRequiredAndId(do, self.air.allocateChannel(), self.doId, zoneId, optionalFields)

    def generateChildWithRequiredAndId(self, do, doId, parentId, zoneId, optionalFields=[]):
        do.generateWithRequiredAndId(doId, parentId, zoneId, optionalFields)

    def getCurrentGameState(self):
        if hasattr(self, 'gameFSM') and self.gameFSM.getCurrentOrNextState():
            return self.gameFSM.getCurrentOrNextState()

        return self.gameState[0]

    def isSailable(self):
        return self.getCurrentGameState() not in ('Sinking', 'Sunk', 'PutAway')

    def getSinkDuration(self):
        return self.SinkDuration

    def handleShipSunk(self):
        # NPC ships are simply removed from the world once they have finished
        # sinking, player ships override this in order to keep their database object...
        self.requestDelete()

    def handleShipDamage(self, damage, attacker=None, skillId=0):
        if not self.isSailable():
            return

        if self.hasSpawnBuff():
            return

        damage = int(damage)
        if damage >= 0:
            return

        attackerShipId = 0
        if attacker is not None:
            if isinstance(attacker, DistributedShipAI):
                attackerShipId = attacker.doId
            elif hasattr(attacker, 'getCrewShipId'):
                attackerShipId = attacker.getCrewShipId()

        # record the attacker before applying the damage, so we know
        # who landed the final blow if this damage sinks the ship...
        self.recordAttacker(attackerShipId, -damage)
        if attackerShipId and attackerShipId != self.doId:
            # rams are done by the ship itself, otherwise the skill tells
            # us which weapon landed the blow (see QuestManagerAI.getShipPVPWeapon)...
            self.lastAttackSkillId = 0 if isinstance(attacker, DistributedShipAI) else skillId

        questMgr = getattr(self.air, 'questMgr', None)
        if questMgr is not None and self.getSiegeTeam() and attacker is not None:
            questMgr.shipPVPShipDamaged(self, attacker, -damage, skillId)

        self.b_setHp(self.hp + damage)
        self.shipAttacked(attackerShipId, -damage)

    def handleShipSailDamage(self, damage, attacker=None):
        # damage to the sails and masts lowers the ship's sail points (SP)
        # rather than it's hull, a ship with torn sails sails slower
        # (see DistributedShip.calcModifiedStats)...
        if not self.isSailable():
            return

        if self.hasSpawnBuff():
            return

        damage = int(damage)
        if damage >= 0:
            return

        attackerShipId = 0
        if attacker is not None:
            if isinstance(attacker, DistributedShipAI):
                attackerShipId = attacker.doId
            elif hasattr(attacker, 'getCrewShipId'):
                attackerShipId = attacker.getCrewShipId()

        self.b_setSp(max(0, min(self.sp + damage, self.maxSp)))
        self.shipAttacked(attackerShipId, -damage)

    def recordAttacker(self, attackerShipId, damage):
        if not attackerShipId or attackerShipId == self.doId:
            return

        self.lastAttackerShipId = attackerShipId
        self.attackerDamage[attackerShipId] = self.attackerDamage.get(attackerShipId, 0) + damage

    def clearAttackers(self):
        self.lastAttackerShipId = 0
        self.lastAttackSkillId = 0
        self.attackerDamage = {}

    def getSinkAttackers(self):
        # the attacker is the ship which landed the final blow, the assist is
        # the ship which did the most damage out of all the other attackers...
        attackerShip = self.air.doId2do.get(self.lastAttackerShipId)
        assistShip = None
        assistDamage = 0
        for shipId, damage in list(self.attackerDamage.items()):
            if shipId == self.lastAttackerShipId or damage <= assistDamage:
                continue

            ship = self.air.doId2do.get(shipId)
            if ship is None:
                continue

            assistShip = ship
            assistDamage = damage

        return attackerShip, assistShip

    def handleHpDepleted(self):
        self.b_setGameState('Sinking', 0)
        self.handleShipSinking()

    def handleShipSinking(self):
        siegeManager = getattr(self.air, 'siegeManager', None)
        if siegeManager is not None and self.getSiegeTeam():
            attackerShip, assistShip = self.getSinkAttackers()
            siegeManager.handleShipSunk(self, attackerShip, assistShip)

        # the crews that took part in sinking the ship receive quest credit...
        questMgr = getattr(self.air, 'questMgr', None)
        if questMgr is not None:
            questMgr.shipSinking(self)

    def shipAttacked(self, attackerShipId, damage):
        if self.npcShip and attackerShipId and self.hp > 0:
            self.gameFSM.onDamageReceived(attackerShipId, damage)

    def repairShip(self):
        self.b_setHp(self.maxHp)
        self.b_setSp(self.maxSp)

        if self.hull:
            self.hull.b_setArrayHp(list(self.hull.getMaxArrayHp()))

        for mast in self.masts:
            mast.b_setArrayHp(list(mast.getMaxArrayHp()))

        for sail in self.sails:
            sail.b_setHp(sail.getMaxHp())

        if self.cabin:
            self.cabin.b_setHp(self.cabin.getMaxHp())

        if self.broadside:
            self.broadside.b_setLeftBroadsideEnabledState([1] * len(self.broadside.getLeftBroadside()))
            self.broadside.b_setRightBroadsideEnabledState([1] * len(self.broadside.getRightBroadside()))

        self.b_setRepairCount(self.repairCount + 1)
        self.clearAttackers()

    def getRepairCost(self):
        modelClass = ShipGlobals.getModelClass(self.shipClass)
        return ShipGlobals.calcRepairCost(self.maxHp, self.hp, self.maxSp, self.sp, modelClass)

    def fixSail(self):
        # this request is never sent by the client, it was only ever used for debugging...
        avatarId = self.air.getAvatarIdFromSender()
        self.air.writeServerEvent('suspicious', avId=avatarId,
            issue='Sent fixSail for ship %d!' % self.doId)

    def purchaseRepairAll(self):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        if avatar.doId != self.captainId and avatar.doId != self.ownerId:
            self.notify.warning('Avatar %d tried to purchase repairs for ship %d '
                'they are not the captain of!' % (avatar.doId, self.doId))

            return

        if self.getCurrentGameState() == 'Sinking':
            return

        inventory = self.air.inventoryManager.getInventory(avatar.doId)
        if not inventory:
            self.notify.warning('Cannot purchase repairs for avatar %d, '
                'avatar has no inventory!' % avatar.doId)

            return

        cost = self.getRepairCost()
        if not cost:
            return

        currentGold = inventory.getGoldInPocket()
        if currentGold < cost:
            self.notify.debug('Avatar %d cannot afford to repair ship %d!' % (avatar.doId, self.doId))
            return

        inventory.setGoldInPocket(currentGold - cost)
        self.repairShip()
        self.air.writeServerEvent('ship-repair', avId=avatar.doId, shipId=self.doId, cost=cost)

    def clearDockTimer(self):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        if avatar.doId != self.captainId:
            return

        self._clearDockTimer()

    def _clearDockTimer(self):
        pass

    def leave(self, shipId):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        if shipId != self.doId:
            return

        if avatar.doId not in self.crew:
            return

        # the avatar is leaving the ship; if they were steering the ship
        # we need to release the ship's controls so someone else can take the wheel...
        if avatar.doId == self.clientControllerDoId:
            self.releaseWheel(avatar.doId)

    def canTakeWheel(self, avatar):
        return True

    def setPilotOwner(self, channel):
        if channel == self.pilotOwner:
            return

        self.pilotOwner = channel
        self.air.setOwner(self.doId, channel)

    def releaseWheel(self, avatarId):
        if self.steeringWheel is not None and self.steeringWheel.userId == avatarId:
            self.steeringWheel.b_setUserId(0)

        if self.clientControllerDoId != avatarId:
            return

        self.b_setClientController(0)
        if self.PilotOwnsShip:
            self.setPilotOwner(0)

        # only a ship that was being steered drifts once the helmsman lets go,
        # a sinking or grappled ship has to stay in it's current state...
        if self.getCurrentGameState() == 'ClientSteering':
            self.b_setGameState('Adrift', 0)

    def requestBoard(self, avId):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        if avId != avatar.doId:
            self.air.writeServerEvent('suspicious', avId=avatar.doId,
                issue='Tried to request boarding of ship %d for avatar %d!' % (self.doId, avId))

            return

        if avatar.doId in self.crew:
            return

        if not self.isSailable():
            return

        fromShipId = avatar.getCrewShipId()
        fromShip = self.air.doId2do.get(fromShipId)
        if (isinstance(fromShip, DistributedShipAI) and fromShip.getBoardableShipId() == self.doId and
                self.getCurrentGameState() == 'Boarded'):
            # the avatar is swinging over from their own ship onto the grappled ship...
            self.d_setMovie(ShipGlobals.SHIP_MOVIE_BOARD, avatar.doId, fromShipId, 0)
            return

        # NPC ships can only ever be boarded by swinging over from a grappled ship:
        if not self.isBoardable or self.npcShip:
            self.notify.debug('Avatar %d cannot board ship %d, '
                'ship is not boardable!' % (avatar.doId, self.doId))

            return

        self.d_setMovie(ShipGlobals.SHIP_MOVIE_BOARD, avatar.doId, 0, 0)

    def requestBoardFlagship(self, flagshipId):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        if avatar.doId != self.captainId:
            self.notify.debug('Avatar %d cannot board flagship %d, '
                'only the captain may start boarding!' % (avatar.doId, flagshipId))

            return

        if not flagshipId or flagshipId != self.boardableShipId:
            self.notify.debug('Avatar %d cannot board flagship %d, '
                'ship %d is not grappled to it!' % (avatar.doId, flagshipId, self.doId))

            return

        flagship = self.air.doId2do.get(flagshipId)
        if not isinstance(flagship, DistributedShipAI) or not hasattr(flagship, 'requestBoardingStart'):
            return

        flagship.requestBoardingStart(self)

    def requestShipRam(self, targetId, pos, timestamp):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        if avatar.doId != self.clientControllerDoId:
            self.notify.debug('Avatar %d cannot ram with ship %d, '
                'avatar is not steering!' % (avatar.doId, self.doId))

            return

        if not self.hasSkillEffect(WeaponGlobals.C_RAM):
            self.air.writeServerEvent('suspicious', avId=avatar.doId,
                issue='Tried to ram with ship %d without ramming speed!' % self.doId)

            return

        target = self.air.doId2do.get(targetId)
        if not isinstance(target, DistributedShipAI) or target is self:
            return

        if self.getParentObj() is not target.getParentObj():
            return

        if self.getDistance(target) > self.MaxRamDistance:
            self.notify.debug('Avatar %d ram request rejected, ship %d is too far '
                'away from target %d!' % (avatar.doId, self.doId, targetId))

            return

        # the ram buff is consumed by the ram:
        self.removeSkillEffect(WeaponGlobals.C_RAM)

        target.d_useShipRam(pos)
        damage = self.air.battleMgr.getModifiedHullDamage(avatar, target,
            InventoryType.SailRammingSpeed, 0)

        if not damage:
            damage = -int(target.getMaxHp() * ShipGlobals.BREAK_HP_LOSS)

        target.handleShipDamage(damage, self)

    def d_useShipRam(self, pos):
        self.sendUpdate('useShipRam', [pos])

    def requestClientAggro(self):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        if not self.npcShip or not self.isSailable():
            return

        targetShip = self.air.doId2do.get(avatar.getCrewShipId())
        if not isinstance(targetShip, DistributedShipAI):
            return

        self.gameFSM.engageTarget(targetShip)

    def relayTeleportInfo(self):
        parentObj = self.getParentObj()
        if parentObj is None:
            return

        world = parentObj.getParentObj()
        if world is None:
            return

        self.d_sendTeleportInfo(self.air.districtId, world.doId)

    def d_sendTeleportInfo(self, shardId, instanceDoId):
        self.sendUpdate('sendTeleportInfo', [shardId, instanceDoId])

    def clientReachedRespawnLocation(self):
        pass

    def d_setRespawnLocation(self, avatarId, parentId, zoneId):
        self.sendUpdateToAvatarId(avatarId, 'setRespawnLocation', [parentId, zoneId])

    def d_notifyReceivedLoot(self, lootList):
        self.sendUpdate('notifyReceivedLoot', [lootList])

    def setParentingRules(self, rule1, rule2):
        self.parentingRules = [rule1, rule2]

    def d_setParentingRules(self, rule1, rule2):
        self.sendUpdate('setParentingRules', [rule1, rule2])

    def b_setParentingRules(self, rule1, rule2):
        self.setParentingRules(rule1, rule2)
        self.d_setParentingRules(rule1, rule2)

    def getParentingRules(self):
        return self.parentingRules

    def setBandId(self, bandManagerId, bandId):
        self.bandId = [bandManagerId, bandId]

    def d_setBandId(self, bandManagerId, bandId):
        self.sendUpdate('setBandId', [bandManagerId, bandId])

    def b_setBandId(self, bandManagerId, bandId):
        self.setBandId(bandManagerId, bandId)
        self.d_setBandId(bandManagerId, bandId)

    def getBandId(self):
        return self.bandId

    def setGuildId(self, guildId):
        self.guildId = guildId

    def d_setGuildId(self, guildId):
        self.sendUpdate('setGuildId', [guildId])

    def b_setGuildId(self, guildId):
        self.setGuildId(guildId)
        self.d_setGuildId(guildId)

    def getGuildId(self):
        return self.guildId

    def setBoardableShipId(self, boardableShipId):
        self.boardableShipId = boardableShipId

    def d_setBoardableShipId(self, boardableShipId):
        self.sendUpdate('setBoardableShipId', [boardableShipId])

    def b_setBoardableShipId(self, boardableShipId):
        self.setBoardableShipId(boardableShipId)
        self.d_setBoardableShipId(boardableShipId)

    def getBoardableShipId(self):
        return self.boardableShipId

    def d_setBoardingSuccess(self, attackShipId, timestamp=0):
        if not timestamp:
            timestamp = globalClockDelta.getRealNetworkTime(bits=16)

        self.sendUpdate('setBoardingSuccess', [attackShipId, timestamp])

    def setRespectDeployBarriers(self, respect, barrierId):
        self.respectDeployBarriers = [respect, barrierId]

    def d_setRespectDeployBarriers(self, respect, barrierId):
        self.sendUpdate('setRespectDeployBarriers', [respect, barrierId])

    def b_setRespectDeployBarriers(self, respect, barrierId):
        self.setRespectDeployBarriers(respect, barrierId)
        self.d_setRespectDeployBarriers(respect, barrierId)

    def getRespectDeployBarriers(self):
        return self.respectDeployBarriers

    def setSinkTimer(self, duration, timestamp):
        self.sinkTimer = [duration, timestamp]

    def d_setSinkTimer(self, duration, timestamp):
        self.sendUpdate('setSinkTimer', [duration, timestamp])

    def b_setSinkTimer(self, duration, timestamp=0):
        if not timestamp:
            timestamp = globalClockDelta.getRealNetworkTime(bits=16)

        self.setSinkTimer(duration, timestamp)
        self.d_setSinkTimer(duration, timestamp)

    def getSinkTimer(self):
        return self.sinkTimer

    def setFlagDNAString(self, flagDNAString):
        self.flagDNAString = flagDNAString

    def d_setFlagDNAString(self, flagDNAString):
        self.sendUpdate('setFlagDNAString', [flagDNAString])

    def b_setFlagDNAString(self, flagDNAString):
        self.setFlagDNAString(flagDNAString)
        self.d_setFlagDNAString(flagDNAString)

    def getFlagDNAString(self):
        return self.flagDNAString

    def setRepairCount(self, repairCount):
        self.repairCount = min(repairCount, 255)

    def d_setRepairCount(self, repairCount):
        self.sendUpdate('setRepairCount', [repairCount])

    def b_setRepairCount(self, repairCount):
        self.setRepairCount(repairCount)
        self.d_setRepairCount(self.repairCount)

    def getRepairCount(self):
        return self.repairCount
