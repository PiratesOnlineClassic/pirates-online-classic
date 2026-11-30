from direct.distributed.DistributedObjectGlobalAI import DistributedObjectGlobalAI
from direct.directnotify import DirectNotifyGlobal
from direct.fsm.FSM import FSM

from pirates.piratesbase import PiratesGlobals
from pirates.ship import ShipGlobals


class ShipLoaderOperationFSM(FSM):
    notify = DirectNotifyGlobal.directNotify.newCategory('ShipLoaderOperationFSM')

    def __init__(self, air, avatar, callback=None):
        FSM.__init__(self, self.__class__.__name__)

        self.air = air
        self.avatar = avatar
        self.callback = callback

    def enterOff(self):
        pass

    def exitOff(self):
        pass

    def enterStart(self):
        pass

    def exitStart(self):
        pass

    def enterFinish(self):
        pass

    def exitFinish(self):
        pass

    def cleanup(self, *args, **kwargs):
        del self.air.shipLoader.avatar2fsm[self.avatar.doId]
        self.ignoreAll()
        self.demand('Off')

        if self.callback:
            self.callback(*args, **kwargs)


class CreateShipFSM(ShipLoaderOperationFSM):

    def enterStart(self, shipClass, shipName=''):
        self.modelClass = ShipGlobals.getModelClass(shipClass)
        if not self.modelClass:
            self.notify.warning('Failed to create ship for avatar %d, '
                'with invalid ship class: %r!' % (self.avatar.doId, shipClass))

            self.cleanup(0)
            return

        self.inventory = self.avatar.getInventory()
        if not self.inventory:
            self.notify.warning('Failed to create ship for avatar %d, '
                'avatar has no inventory!' % self.avatar.doId)

            self.cleanup(0)
            return

        self.air.shipLoader.sendCreateShip(self.avatar.doId, shipClass, shipName)

    def exitStart(self):
        pass

    def enterFinish(self, shipId):
        self.shipId = shipId
        if not self.shipId:
            self.notify.warning('Failed to create ship for avatar %d, '
                'ship database object creation failed!' % self.avatar.doId)

            self.cleanup(0)
            return

        shipDoIdList = self.inventory.getShipDoIdList()
        shipDoIdList.append(self.shipId)
        self.inventory.setShipDoIdList(shipDoIdList)

        self.cleanup(self.shipId)

    def exitFinish(self):
        pass


class ActivateShipFSM(ShipLoaderOperationFSM):

    def enterStart(self, shipId):
        self.shipId = shipId
        if not self.shipId:
            self.notify.warning('Failed to activate unknown ship for avatar %d!' % self.avatar.doId)
            self.cleanup(False)
            return

        self.inventory = self.avatar.getInventory()
        if not self.inventory:
            self.notify.warning('Failed to create ship for avatar %d, '
                'avatar has no inventory!' % self.avatar.doId)

            self.cleanup(False)
            return

        self.air.shipLoader.sendActivateShip(self.avatar.doId, self.shipId)

    def exitStart(self):
        pass

    def enterFinish(self):
        # we're done.
        self.cleanup(True)

    def exitFinish(self):
        pass


class DistributedShipLoaderAI(DistributedObjectGlobalAI):
    notify = DirectNotifyGlobal.directNotify.newCategory('DistributedShipLoaderAI')

    SHIP_LOAD_TIMEOUT = 15.0

    def __init__(self, air):
        DistributedObjectGlobalAI.__init__(self, air)

        self.avatar2fsm = {}
        self.avatar2pendingShips = {}
        self.shipLoads = {}

    def announceGenerate(self):
        DistributedObjectGlobalAI.announceGenerate(self)

        self.air.netMessenger.accept('createShipResponse', self, self.createShipResponse)
        self.air.netMessenger.accept('activateShipResponse', self, self.activateShipResponse)

    def runShipLoaderFSM(self, fsmtype, avatar, *args, **kwargs):
        fsm = self.avatar2fsm.get(avatar.doId)
        if fsm is not None:
            self.notify.warning('Failed to run ship loader fsm, '
                'an FSM: %s is already running for avatar %d!' % (fsm.__class__.__name__, avatar.doId))

            return

        callback = kwargs.pop('callback', None)

        self.avatar2fsm[avatar.doId] = fsmtype(self.air, avatar, callback)
        self.avatar2fsm[avatar.doId].request('Start', *args, **kwargs)

    def createShip(self, avatar, shipClass, shipName='', callback=None):
        # only one loader operation may run per avatar, a ship purchased while
        # another operation is running (e.g. several ships bought at once, or the
        # avatar's ships still activating) is queued up behind it...
        if avatar.doId in self.avatar2fsm:
            pendingShips = self.avatar2pendingShips.setdefault(avatar.doId, [])
            pendingShips.append((shipClass, shipName, callback))
            return

        def _shipCreatedCallback(shipId):
            if callback:
                callback(shipId)

            if not shipId:
                self._activateNextPendingShip(avatar)
                return

            # we've just created this ship object, the avatar will have expected
            # that we automatically activate their ship. This is only done after creation of
            # a new ship object, the Uberdog will activate the avatar's ships object on login...
            self.activateShip(avatar, shipId)

        self.runShipLoaderFSM(CreateShipFSM, avatar, shipClass, shipName, callback=_shipCreatedCallback)

    def sendCreateShip(self, avatarId, shipClass, shipName=''):
        self.air.netMessenger.send('createShip', [avatarId, shipClass, shipName])

    def createShipResponse(self, avatarId, shipId):
        fsm = self.avatar2fsm.get(avatarId)
        if not fsm:
            return

        if not shipId:
            self.notify.warning('Failed to create ship for avatar %d!' % avatarId)
            fsm.cleanup(0)
            return

        if avatarId not in self.avatar2fsm:
            self.notify.warning('Failed to handle ship response for avatar %d, '
                'no ship creation FSM found!' % avatarId)

            fsm.cleanup(0)
            return

        fsm.demand('Finish', shipId)

    def activateShip(self, avatar, shipId):
        # an avatar may own several ships, all of which are activated on login.
        # Only one loader operation may run per avatar, so queue up the rest...
        if avatar.doId in self.avatar2fsm:
            pendingShips = self.avatar2pendingShips.setdefault(avatar.doId, [])
            if shipId not in pendingShips:
                pendingShips.append(shipId)

            return

        def _shipActivatedCallback(success):
            if not success:
                self.notify.warning('Failed to activate ship %d for avatar %d!' % (shipId, avatar.doId))

            self._activateNextPendingShip(avatar)

        self.runShipLoaderFSM(ActivateShipFSM, avatar, shipId, callback=_shipActivatedCallback)

    def _activateNextPendingShip(self, avatar):
        pendingShips = self.avatar2pendingShips.get(avatar.doId)
        if not pendingShips:
            self.avatar2pendingShips.pop(avatar.doId, None)
            return

        shipId = pendingShips.pop(0)
        if not pendingShips:
            del self.avatar2pendingShips[avatar.doId]

        if avatar.isDeleted():
            # the avatar has gone, let anyone waiting on a ship creation know it failed...
            for pendingShip in [shipId] + self.avatar2pendingShips.pop(avatar.doId, []):
                if isinstance(pendingShip, tuple) and pendingShip[2]:
                    pendingShip[2](0)

            return

        # pending operations are either ship creations (shipClass, shipName, callback)
        # or the doId of a ship to activate...
        if isinstance(shipId, tuple):
            self.createShip(avatar, *shipId)
            return

        self.activateShip(avatar, shipId)

    def loadShip(self, shipId, callback):
        # An activated ship only has an AI once something parents it under one
        # (deploying it does), so a ship that hasn't sailed since its owner logged
        # in isn't here. Bring it and its main parts in, put away in the ocean as
        # a ship whose crew left it is (see DistributedShipAI._playerDeparted).
        # The callback gets the ship, or None if it never arrived.
        ship = self.air.doId2do.get(shipId)
        if ship is not None:
            callback(ship)
            return

        if shipId in self.shipLoads:
            self.shipLoads[shipId]['callbacks'].append(callback)
            return

        world = getattr(self.air.shipManager, 'world', None)
        oceanGrid = getattr(world, 'oceanGrid', None)
        if oceanGrid is None:
            self.notify.warning('Cannot load ship %d, there is no ocean to put it in!' % shipId)
            callback(None)
            return

        self.shipLoads[shipId] = {'callbacks': [callback], 'events': ['generate-%d' % shipId]}
        self.acceptOnce('generate-%d' % shipId, lambda ship: self._loadedShipArrived(shipId, ship))
        taskMgr.doMethodLater(self.SHIP_LOAD_TIMEOUT, self._shipLoadTimedOut,
            'loadShip-%d' % shipId, extraArgs=[shipId])
        self.air.sendSetObjectLocation(shipId, oceanGrid.doId, 0)

    def _loadedShipArrived(self, shipId, ship):
        inventory = self.air.doId2do.get(getattr(ship, 'inventoryId', 0))
        partIds = [doId for doId in (inventory.getShipMainpartsDoIdList() if inventory else [])
                   if doId not in self.air.doId2do]
        if not partIds:
            self._finishShipLoad(shipId)
            return

        pending = set(partIds)
        load = self.shipLoads[shipId]

        def partArrived(doId):
            pending.discard(doId)
            if not pending:
                self._finishShipLoad(shipId)

        for doId in partIds:
            event = 'generate-%d' % doId
            load['events'].append(event)
            self.acceptOnce(event, lambda part, doId=doId: partArrived(doId))
            self.air.sendSetObjectLocation(doId, shipId, PiratesGlobals.ShipZoneSilhouette)

    def _shipLoadTimedOut(self, shipId):
        self.notify.warning('Timed out loading ship %d!' % shipId)
        self._finishShipLoad(shipId)

    def _finishShipLoad(self, shipId):
        load = self.shipLoads.pop(shipId, None)
        if load is None:
            return

        taskMgr.remove('loadShip-%d' % shipId)
        for event in load['events']:
            self.ignore(event)

        ship = self.air.doId2do.get(shipId)
        for callback in load['callbacks']:
            callback(ship)

    def sendActivateShip(self, avatarId, shipId):
        self.air.netMessenger.send('activateShip', [avatarId, shipId])

    def activateShipResponse(self, avatarId, shipId, success):
        fsm = self.avatar2fsm.get(avatarId)
        if not fsm:
            self.notify.warning('Failed to activate ship %d for avatar %d, '
                'avatar has no running FSM!' % (shipId, avatarId))

            return

        if not success:
            self.notify.warning('Failed to activate ship %d for avatar %d, '
                'result was unsuccessful!' % (shipId, avatarId))

            fsm.cleanup(False)
            return

        fsm.demand('Finish')
