from direct.distributed.DistributedObjectGlobalUD import DistributedObjectGlobalUD
from direct.directnotify import DirectNotifyGlobal
from direct.fsm.FSM import FSM
from otp.distributed.MsgTypes import *
from direct.distributed.PyDatagram import PyDatagram

from pirates.ship import ShipGlobals
from pirates.shipparts.HullDNA import HullDNA
from pirates.shipparts.MastDNA import MastDNA
from pirates.piratesbase import PiratesGlobals
from pirates.uberdog.UberDogGlobals import InventoryCategory


class ShipLoaderOperationFSM(FSM):
    notify = DirectNotifyGlobal.directNotify.newCategory('ShipLoaderOperationFSM')

    def __init__(self, air, avatarId, callback=None):
        FSM.__init__(self, self.__class__.__name__)

        self.air = air
        self.avatarId = avatarId
        self.callback = callback

    def enterOff(self):
        pass

    def exitOff(self):
        pass

    def enterStart(self):
        pass

    def exitStart(self):
        pass

    def cleanup(self, *args, **kwargs):
        del self.air.shipLoader.avatar2fsm[self.avatarId]
        self.ignoreAll()
        self.demand('Off')

        if self.callback:
            self.callback(*args, **kwargs)


class CreateShipFSM(ShipLoaderOperationFSM):

    def enterStart(self, shipClass, shipName=''):
        self.modelClass = ShipGlobals.getModelClass(shipClass)
        if not self.modelClass:
            self.notify.warning('Failed to create ship for avatar %d, '
                'with invalid ship class: %r!' % (self.avatarId, shipClass))

            self.cleanup(0)
            return

        self.shipConfig = ShipGlobals.getShipConfig(self.modelClass)
        self.hullConfig = ShipGlobals.getHullConfig(self.modelClass)

        fields = {
            'setOwnerId': (self.avatarId,),
            'setBaseTeam': (ShipGlobals.PLAYER_TEAM,),
            'setShipClass': (self.shipConfig['setShipClass'][0],),
            'setName': (shipName or 'Unnamed Ship',),
            'setInventoryId': (0,),
            'setIsFlagship': (0,),
            'setMaxHp': (self.shipConfig['setMaxHp'][0],),
            'setHp': (self.shipConfig['setHp'][0],),
            'setMaxSp': (self.hullConfig['setMaxSp'][0],),
            'setSp': (self.hullConfig['setSp'][0],),
            'setHullCondition': (1 << 7,),
            'setMaxCargo': (self.hullConfig['setMaxCargo'][0],),
            'setCargo': ([],),
            'setMaxCrew': (self.shipConfig['setMaxCrew'][0],),
            'setWishName': ('',),
            'setWishNameState': ('',),
        }

        self.air.dbInterface.createObject(self.air.dbId,
            self.air.dclassesByName['PlayerShipUD'],
            fields=fields,
            callback=self._shipCreatedCallback)

    def _shipCreatedCallback(self, shipId):
        self.shipId = shipId
        if not self.shipId:
            self.notify.warning('Failed to create ship for avatar %d, '
                'ship database object creation failed!' % self.avatarId)

            self.cleanup(0)
            return

        self.air.inventoryManager.createShipInventory(self.shipId, self.shipInventoryCreatedCallback)

    def shipInventoryCreatedCallback(self, inventoryId):
        self.inventoryId = inventoryId
        if not self.inventoryId:
            self.notify.warning('Failed to create ship %d for avatar %d, '
                'ship inventory database object creation failed!' % (self.shipId, self.avatarId))

            self.cleanup(0)
            return

        fields = {
            # DistributedShippart:
            'setOwnerId': (self.avatarId,),
            'setShipId': (self.shipId,),
            'setGeomParentId': (0,),

            # DistributedDestructibleArray:
            'setMaxArrayHp': (self.hullConfig['setMaxArrayHp'][0],),
            'setArrayHp': (self.hullConfig['setArrayHp'][0],),
        }

        hullDNA = HullDNA()
        hullDNA.setShipClass(self.modelClass)
        hullDNA.setBaseTeam(PiratesGlobals.PLAYER_TEAM)
        for key, value in list(self.hullConfig.items()):
            if not hasattr(hullDNA, key):
                continue

            if key == 'setShipClass':
                continue

            getattr(hullDNA, key)(value)

        dclass = self.air.dclassesByName['DistributedHullDNA']
        for fieldIndex in range(dclass.getNumFields()):
            field = dclass.getInheritedField(fieldIndex)
            if not field.asAtomicField():
                continue

            fieldValue = getattr(hullDNA, field.getName().replace('set', 'get'))()
            if isinstance(fieldValue, list):
                fields[field.getName()] = fieldValue
            else:
                fields[field.getName()] = (fieldValue,)

        self.air.dbInterface.createObject(self.air.dbId,
            self.air.dclassesByName['DistributedHullUD'],
            fields=fields,
            callback=self._shipHullCreatedCallback)

    def _shipHullCreatedCallback(self, shipHullDoId):
        self.shipHullDoId = shipHullDoId
        if not self.shipHullDoId:
            self.notify.warning('Failed to create ship %d for avatar %d, '
                'ship hull database object creation failed!' % (self.shipId, self.avatarId))

            self.cleanup(0)
            return

        self.mastInfo = ShipGlobals.getMastInfo(self.modelClass)
        self.pendingMasts = [ShipGlobals.SHIP_MAST] * len(self.mastInfo)
        self.mastDoIds = []

        for mastType, x, sailTypes in self.mastInfo:
            mastConfig = ShipGlobals.getMastConfig(self.modelClass, x)

            fields = {
                # DistributedShippart
                'setOwnerId': (self.avatarId,),
                'setShipId': (self.shipId,),
                'setGeomParentId': (0,),

                # DistributedDestructibleArray:
                'setMaxArrayHp': (mastConfig['setMaxArrayHp'][0],),
                'setArrayHp': (mastConfig['setArrayHp'][0],),
            }

            mastDNA = MastDNA()
            mastDNA.setShipClass(self.modelClass)
            mastDNA.setBaseTeam(PiratesGlobals.PLAYER_TEAM)
            mastDNA.setMastType(mastType)
            for key, value in list(mastConfig.items()):
                if not hasattr(mastDNA, key):
                    continue

                if key == 'setShipClass' or key == 'setMastType':
                    continue

                getattr(mastDNA, key)(value)

            dclass = self.air.dclassesByName['DistributedMastDNA']
            for fieldIndex in range(dclass.getNumFields()):
                field = dclass.getInheritedField(fieldIndex)
                if not field.asAtomicField():
                    continue

                fieldValue = getattr(mastDNA, field.getName().replace('set', 'get'))()
                if isinstance(fieldValue, list):
                    fields[field.getName()] = fieldValue
                else:
                    fields[field.getName()] = (fieldValue,)

            self.air.dbInterface.createObject(self.air.dbId,
                self.air.dclassesByName['DistributedMastUD'],
                fields=fields,
                callback=self._shipMastCreatedCallback)

    def _shipMastCreatedCallback(self, shipMastDoId):
        if not shipMastDoId:
            self.notify.warning('Failed to create ship %d for avatar %d, '
                'ship mast database object creation failed!' % (self.shipId, self.avatarId))

            self.cleanup(0)
            return

        self.pendingMasts.remove(ShipGlobals.SHIP_MAST)
        self.mastDoIds.append(shipMastDoId)
        if not self.pendingMasts:
            self._shipMastsCreatedCallback()

    def _shipMastsCreatedCallback(self):
        self.air.dbInterface.queryObject(self.air.dbId,
            self.inventoryId,
            self._shipInventoryQueryCallback,
            dclass=self.air.dclassesByName['DistributedInventoryUD'])

    def _shipInventoryQueryCallback(self, dclass, fields):
        if not dclass and not fields:
            self.notify.warning('Failed to query inventory %d for ship %d!' % (
                self.inventoryId, self.shipId))

            self.cleanup(0)
            return

        # manually update the ship's inventory's doId list containing the shippart doId's...
        doIds, = fields['setDoIds']
        doIds.append([InventoryCategory.SHIP_MAINPARTS, self.shipHullDoId])
        for shipMastDoId in self.mastDoIds:
            doIds.append([InventoryCategory.SHIP_MAINPARTS, shipMastDoId])

        fields = {
            'setDoIds': (doIds,),
        }

        self.air.dbInterface.updateObject(self.air.dbId,
            self.inventoryId,
            self.air.dclassesByName['DistributedInventoryUD'],
            fields,
            callback=self._shipInventorySetCallback)

    def _shipInventorySetCallback(self, fields):
        if fields is not None:
            self.notify.warning('Failed to update inventory %d for ship %d, '
                'invalid database response!' % (self.inventoryId, self.shipId))

            self.cleanup(0)
            return

        self.cleanup(self.shipId)

    def exitStart(self):
        pass


class ActivateShipFSM(ShipLoaderOperationFSM):
    cancelled = False

    def cancel(self):
        self.cancelled = True
        self.cleanup(False)

    def enterStart(self, shipId):
        self.shipId = shipId
        if not self.shipId:
            self.notify.warning('Failed to load invalid ship for avatar %d, '
                'invalid shipId specified!' % self.avatarId)

            self.cleanup(False)
            return

        self.air.dbInterface.queryObject(self.air.dbId,
            self.avatarId,
            self._avatarQueryCallback,
            dclass=self.air.dclassesByName['DistributedPlayerPirateUD'])

    def _avatarQueryCallback(self, dclass, fields):
        if self.cancelled:
            return

        if not dclass and not fields:
            self.notify.warning('Failed to activate ship %d for avatar %d, '
                'could not query avatar database object!' % (self.shipId, self.avatarId))

            self.cleanup(False)
            return

        self.accountId, = fields['setDISLid']
        if not self.accountId:
            self.notify.warning('Failed to activate ship %d for avatar %d, '
                'could not retrieve the avatar\'s account id!' % (self.shipId, self.avatarId))

            self.cleanup(False)
            return

        self.air.dbInterface.queryObject(self.air.dbId,
            self.shipId,
            self._shipQueryCallback,
            dclass=self.air.dclassesByName['PlayerShipUD'])

    def _shipQueryCallback(self, dclass, fields):
        if self.cancelled:
            return

        if not dclass and not fields:
            self.notify.warning('Failed to query ship %d for avatar %d!' % (
                self.shipId, self.avatarId))

            self.cleanup(False)
            return

        self.inventoryId, = fields['setInventoryId']
        self.air.inventoryManager.activateShipInventory(self.avatarId, self.shipId, self.inventoryId,
            self._shipInventoryActivatedCallback)

    def _shipInventoryActivatedCallback(self, inventoryId):
        if self.cancelled:
            return

        self.air.getActivated(self.shipId,
            lambda doId, activated: self._shipActivationCheckedCallback(inventoryId, activated))

    def _shipActivationCheckedCallback(self, inventoryId, activated):
        if self.cancelled:
            return

        # the ship's crew permissions are not stored in the database, the client
        # expects crew and friends to be allowed aboard by default. Ships created
        # before the owner was stored have no owner, the ship is always activated
        # for it's owner so set it here (the client checks ship.ownerId)...
        if not activated:
            self.air.sendActivate(self.shipId, 0, 0,
                self.air.dclassesByName['PlayerShipUD'],
                {'setInventoryId': (inventoryId,),
                 'setOwnerId': (self.avatarId,),
                 'setGameState': ('Off', 0, 0),
                 'setAllowCrewState': (1,),
                 'setAllowFriendState': (1,)})

        self._restoreObjectOwner(self.shipId)

        self.air.dbInterface.queryObject(self.air.dbId,
            self.inventoryId,
            self._shipInventoryQueryCallback,
            dclass=self.air.dclassesByName['DistributedInventoryUD'])

    def _restoreObjectOwner(self, doId):
        channel = self.accountId << 32 | self.avatarId
        # A reconnect uses the same puppet channel, which Astron treats as no
        # owner change. Rebind it so an object still in RAM sends a fresh owner view.
        self.air.setOwner(doId, 0)
        self.air.setOwner(doId, channel)

        # The ship leaves the world with its owner. A disconnect runs this
        # post remove; logging out clears post removes, so the CSM unloads
        # the objects tracked here instead (see UnloadAvatarFSM).
        self.air.shipLoader.trackAvatarObject(self.avatarId, doId)

        datagramCleanup = PyDatagram()
        datagramCleanup.addServerHeader(
            doId,
            channel,
            STATESERVER_OBJECT_DELETE_RAM)
        datagramCleanup.addUint32(doId)

        datagram = PyDatagram()
        datagram.addServerHeader(
            channel,
            self.air.ourChannel,
            CLIENTAGENT_ADD_POST_REMOVE)
        # CLIENTAGENT_ADD_POST_REMOVE takes a blob nested datagram. Keep the
        # raw bytes from getMessage(); latin-1/addString corrupts high bytes.
        datagram.addBlob(datagramCleanup.getMessage())
        self.air.send(datagram)

    def _shipInventoryQueryCallback(self, dclass, fields):
        if self.cancelled:
            return

        if not dclass and not fields:
            self.notify.warning('Failed to activate ship %d for avatar %d!' % (
                self.shipId, self.avatarId))

            self.cleanup(False)
            return

        self.pendingShipparts = []
        doIdsInCategory, = fields['setDoIds']
        for category, shippartDoId in doIdsInCategory:
            if category == InventoryCategory.SHIP_MAINPARTS:
                self.pendingShipparts.append(shippartDoId)

        if not self.pendingShipparts:
            self.notify.warning('Activated ship %d for avatar %d, '
                'but the ship has no shipparts!' % (self.shipId, self.avatarId))

            self.cleanup(True)
            return

        for shippartDoId in list(self.pendingShipparts):
            self.loadShippart(shippartDoId)

    def loadShippart(self, shippartDoId):
        self.air.dbInterface.queryObject(self.air.dbId,
            shippartDoId,
            lambda dclass, fields: self._shippartQueryCallback(shippartDoId, dclass, fields))

    def _shippartQueryCallback(self, shippartDoId, dclass, fields):
        if self.cancelled:
            return

        if not dclass or not fields:
            self.notify.warning('Failed to activate ship %d for avatar %d, '
                'failed to query shippart %d!' % (self.shipId, self.avatarId, shippartDoId))

            self.cleanup(False)
            return

        self.air.getActivated(shippartDoId,
            lambda doId, activated: self._shippartActivationCheckedCallback(shippartDoId, dclass, activated))

    def _shippartActivationCheckedCallback(self, shippartDoId, dclass, activated):
        if self.cancelled:
            return

        if not activated:
            self.air.sendActivate(shippartDoId, 0, 0,
                dclass,
                {'setOwnerId': (self.avatarId,), 'setShipId': (self.shipId,)})

        self._restoreObjectOwner(shippartDoId)

        if shippartDoId not in self.pendingShipparts:
            return

        self.pendingShipparts.remove(shippartDoId)
        if not self.pendingShipparts:
            self.cleanup(True)

    def exitStart(self):
        pass


class DistributedShipLoaderUD(DistributedObjectGlobalUD):
    notify = DirectNotifyGlobal.directNotify.newCategory('DistributedShipLoaderUD')

    def __init__(self, air):
        DistributedObjectGlobalUD.__init__(self, air)

        self.avatar2fsm = {}
        self.avatar2objects = {}

    def announceGenerate(self):
        DistributedObjectGlobalUD.announceGenerate(self)

        self.air.netMessenger.accept('createShip', self, self.createShip)
        self.air.netMessenger.accept('activateShip', self, self.activateShip)

    def trackAvatarObject(self, avatarId, doId):
        self.avatar2objects.setdefault(avatarId, set()).add(doId)

    def forgetAvatarObjects(self, avatarId):
        self._cancelAvatarActivation(avatarId)
        # the avatar disconnected, the Client Agent's post removes unloaded them.
        self.avatar2objects.pop(avatarId, None)

    def unloadAvatarObjects(self, avatarId):
        self._cancelAvatarActivation(avatarId)
        # the avatar logged out, which cleared its post removes. Unload its
        # ships and shipparts so the next login activates them afresh.
        for doId in sorted(self.avatar2objects.pop(avatarId, ())):
            datagram = PyDatagram()
            datagram.addServerHeader(doId, self.air.ourChannel, STATESERVER_OBJECT_DELETE_RAM)
            datagram.addUint32(doId)
            self.air.send(datagram)

    def _cancelAvatarActivation(self, avatarId):
        fsm = self.avatar2fsm.get(avatarId)
        if isinstance(fsm, ActivateShipFSM):
            self.notify.info('Cancelling ship activation for exiting avatar %d.' % avatarId)
            fsm.cancel()

    def runShipLoaderFSM(self, fsmtype, avatarId, *args, **kwargs):
        fsm = self.avatar2fsm.get(avatarId)
        if fsm is not None:
            self.notify.warning('Failed to run ship loader fsm, '
                'an FSM: %s is already running for avatar %d!' % (fsm.__class__.__name__, avatarId))

            return

        callback = kwargs.pop('callback', None)

        self.avatar2fsm[avatarId] = fsmtype(self.air, avatarId, callback)
        self.avatar2fsm[avatarId].request('Start', *args, **kwargs)

    def createShip(self, avatarId, shipClass, shipName=''):

        def _shipCreatedCallback(shipId):
            self.air.netMessenger.send('createShipResponse', [avatarId, shipId])

        if avatarId in self.avatar2fsm:
            # we can only run one operation per avatar at once, let the AI know
            # this ship could not be created so the purchase can be refunded...
            _shipCreatedCallback(0)
            return

        self.runShipLoaderFSM(CreateShipFSM, avatarId, shipClass, shipName, callback=_shipCreatedCallback)

    def activateShip(self, avatarId, shipId):

        def _shipActivatedCallback(success):
            self.air.netMessenger.send('activateShipResponse', [avatarId, shipId, success])

        if not self.air.csm.isAvatarActive(avatarId):
            self.notify.warning('Cannot activate ship %d for offline avatar %d!' % (shipId, avatarId))
            _shipActivatedCallback(False)
            return

        if avatarId in self.avatar2fsm:
            # we can only run one operation per avatar at once, let the AI know
            # this ship could not be activated so it can try again...
            _shipActivatedCallback(False)
            return

        self.runShipLoaderFSM(ActivateShipFSM, avatarId, shipId, callback=_shipActivatedCallback)

    def requestCreateShip(self, context, shipClass, name, flagDNA, flagId):
        # ships are only ever purchased through a shipwright on the AI...
        avatarId = self.air.getAvatarIdFromSender()
        self.air.writeServerEvent('suspicious', avId=avatarId,
            issue='Sent requestCreateShip to the ship loader!')

        self.sendUpdateToAvatarId(avatarId, 'rejectCreateShip', [context])

    def requestCreateShippart(self, context, shippartType, shippartClass, team, shipId):
        avatarId = self.air.getAvatarIdFromSender()
        self.air.writeServerEvent('suspicious', avId=avatarId,
            issue='Sent requestCreateShippart to the ship loader!')

        self.sendUpdateToAvatarId(avatarId, 'rejectCreateShippart', [context])

    def requestLoadOwnerview(self, context, avatarId, shipId):
        # player ships are loaded for their owners by the AI when their inventory is populated...
        senderId = self.air.getAvatarIdFromSender()
        self.sendUpdateToAvatarId(senderId, 'rejectLoadOwnerview', [context])

    def requestDeleteOwnerview(self, context, avatarId, shipId):
        senderId = self.air.getAvatarIdFromSender()
        self.sendUpdateToAvatarId(senderId, 'rejectDeleteOwnerview', [context])
