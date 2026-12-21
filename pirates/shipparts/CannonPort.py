from pirates.piratesbase.PiratesGlobals import *
from direct.interval.IntervalGlobal import *
from pirates.piratesbase import PiratesGlobals
from panda3d.core import *
from direct.actor import Actor
from pirates.ship import ShipGlobals
from pirates.effects.Bonfire import Bonfire
CannonPortDict = {
    InventoryType.CannonL1: 'models/shipparts/cannon_port',
    InventoryType.CannonL2: 'models/shipparts/cannon_port',
    InventoryType.CannonL3: 'models/shipparts/cannon_port',
    InventoryType.CannonL4: 'models/shipparts/cannon_port',
    ShipGlobals.BPCANNON: 'models/shipparts/cannon_bp_port',
    ShipGlobals.SKEL_CANNON_L1: 'models/shipparts/GP_cannonPort',
    ShipGlobals.SKEL_CANNON_L2: 'models/shipparts/GP_cannonPort',
    ShipGlobals.SKEL_CANNON_L3: 'models/shipparts/GP_cannonPort' }
DefaultAnimDict = (('zero', '_zero'), ('Fire', '_fire'), ('Open', '_open'), ('Close', '_close'))

class CannonPort(NodePath):
    notify = directNotify.newCategory('cannonPort')

    def __init__(self, cannonType, parent, locator, side, index):
        NodePath.__init__(self, 'cannonPort')
        self.cannonType = cannonType
        self.side = side
        self.index = index
        self.__parent = parent
        self.locator = locator
        self.bf = None
        self.collSphereNodePath = None
        self.CannonPortAnimDict = {}
        self._loadModel(self.cannonType)
        self.loaded = False
        self._isEnabled = 1
        self._isTargetable = 0
        if cannonType in [
            InventoryType.CannonL4]:
            self._isTargetable = 1
            self._addCollisionSphere(parent, side, index)

    def _loadModel(self, cannonType):
        if config.GetBool('disable-ship-geom', 0):
            return

        filePrefix = CannonPortDict.get(cannonType)
        self.prop = ShipGlobals.getActor(filePrefix)[1]
        # intervals are created lazily on first use (see _getOpenIval etc.):
        # binding three actor intervals per port at ship generation stalled
        # the main thread every time a ship loaded in at sea
        self._openIval = None
        self._closeIval = None
        self._fireIval = None
        self.geom_Low = NodePath('broadsides')
        self.geom_Medium = self.prop.getLOD('med')
        self.geom_High = self.prop.getLOD('hi')
        self.loaded = True

    def _addCollisionSphere(self, parent, side, index):
        radius = 3.0
        collSphere = CollisionSphere(0, 0, 0, radius)
        collSphere.setTangible(1)
        self.cSphereStr = parent.uniqueName('cannonPortSphere') + '-' + str(side) + '-' + str(index)
        self.collSphereEvent = 'enter' + self.cSphereStr
        collSphereNode = CollisionNode(self.cSphereStr)
        collSphereNode.setFromCollideMask(BitMask32.allOff())
        collSphereNode.setIntoCollideMask(PiratesGlobals.TargetBitmask)
        collSphereNode.setTag('objType', str(PiratesGlobals.COLL_CANNON))
        collSphereNode.setTag('broadsideId', str(self.__parent.doId))
        collSphereNode.setTag('sideId', str(side))
        collSphereNode.setTag('portId', str(index))
        collSphereNode.addSolid(collSphere)
        self.collSphereNodePath = parent.ship.root.attachNewNode(collSphereNode)
        self.collSphereNodePath.setPos(self.locator.getPos())
        self.collSphereNodePath.setHpr(self.locator.getHpr())
        self.collSphereNodePath.stash()
        # the unstash/stash Funcs are appended when the lazy intervals are
        # created (see _getOpenIval/_getCloseIval)

    def delete(self):
        # stop any lazily created intervals before the actor goes away,
        # and bar play* from resurrecting them on the removed node...
        self._isEnabled = 0
        for attr in ('_openIval', '_closeIval', '_fireIval'):
            ival = getattr(self, attr, None)
            if ival is not None:
                ival.pause()
                setattr(self, attr, None)

        prop = getattr(self, 'prop', None)
        if prop:
            prop.cleanup()
            self.prop = None
        # The broadside reparents these LODs out of the Actor. Release
        # their actual ship-owned nodes rather than leaving them behind.
        for attr in ('geom_High', 'geom_Medium', 'geom_Low'):
            geom = getattr(self, attr, None)
            if geom:
                geom.removeNode()
            setattr(self, attr, None)

        self.removeNode()
        self.__parent = None
        if self.collSphereNodePath:
            self.collSphereNodePath.removeNode()

        self.collSphereNodePath = None
        self.ship = None

    def _getOpenIval(self):
        if self._openIval is None:
            self._openIval = self._makeAnimSequence('Open')
            if self.collSphereNodePath:
                self._openIval.append(Func(self.collSphereNodePath.unstash))

        return self._openIval

    def _getCloseIval(self):
        if self._closeIval is None:
            self._closeIval = self._makeAnimSequence('Close')
            if self.collSphereNodePath:
                self._closeIval.append(Func(self.collSphereNodePath.stash))

        return self._closeIval

    def _getFireIval(self):
        if self._fireIval is None:
            self._fireIval = self._makeAnimSequence('Fire')

        return self._fireIval

    def _makeAnimSequence(self, name):
        if name in self.prop.getAnimNames():
            return Sequence(self.prop.actorInterval(name))
        # ActorInterval uses a one-second no-op for a missing animation.
        # Preserve that time before the open/close collision callbacks.
        return Sequence(Wait(1.0))

    def playOpen(self, offset = 0):
        if self._isEnabled and hasattr(self, 'prop'):
            self._getOpenIval().start(offset, playRate = 2.0)

    def playClosed(self, offset = 0):
        if self._isEnabled and hasattr(self, 'prop'):
            self._getCloseIval().start(offset)

    def playFire(self, offset = 0):
        if self._isEnabled and hasattr(self, 'prop'):
            self._getFireIval().start(offset)

    def setEnabled(self, state):
        if self._isEnabled != state:
            if state == 0:
                bf = Bonfire()
                bf.reparentTo(self.locator)
                bf.startLoop()
                self.bf = bf
            elif state == 1:
                if self.bf:
                    self.bf.removeNode()
                    self.bf = None

            self._isEnabled = state

    def isEnabled(self):
        return self._isEnabled
