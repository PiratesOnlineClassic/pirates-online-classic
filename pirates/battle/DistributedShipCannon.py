from direct.showbase.PythonUtil import quickProfile
from pirates.shipparts import DistributedShippart
from pirates.shipparts import CannonDNA
from direct.task import Task
from panda3d.core import *
from . import DistributedPCCannon
from . import DistributedWeapon
from . import Cannon

class DistributedShipCannon(DistributedPCCannon.DistributedPCCannon, DistributedShippart.DistributedShippart):
    
    def __init__(self, cr):
        DistributedPCCannon.DistributedPCCannon.__init__(self, cr)
        DistributedShippart.DistributedShippart.__init__(self, cr)
        self.ship = None
        self.pendingPlaceCannon = None

    def generate(self):
        self.setDefaultDNA()
        DistributedPCCannon.DistributedPCCannon.generate(self)
        DistributedShippart.DistributedShippart.generate(self)

    def announceGenerate(self):
        DistributedWeapon.DistributedWeapon.announceGenerate(self)
        DistributedShippart.DistributedShippart.announceGenerate(self)
        if self.proximityCollisionNodePath:
            self.proximityCollisionNodePath.reparentTo(self.prop.propCollisions)
        
        self.setAllowInteract(1)
    
    def disable(self):
        if self.pendingPlaceCannon:
            base.cr.relatedObjectMgr.abortRequest(self.pendingPlaceCannon)
            self.pendingPlaceCannon = None
        
        DistributedPCCannon.DistributedPCCannon.disable(self)
        DistributedShippart.DistributedShippart.disable(self)

    def delete(self):
        if self.ship.cannons.get(self.cannonIndex, 0):
            self.ship.cannons[self.cannonIndex][1] = None
        
        del self.dna
        self.ship = None
        DistributedPCCannon.DistributedPCCannon.delete(self)
        DistributedShippart.DistributedShippart.delete(self)

    def createProp(self):
        cannon = self.ship.cannons.get(self.cannonIndex, 0)
        if cannon:
            if cannon[0]:
                self.prop = cannon[0]
                self.ship.cannons[self.cannonIndex][1] = self
                return
        
        self.prop = Cannon.Cannon(self.cr, True)
        self.ship.cannons[self.cannonIndex] = [
            self.prop,
            self]

    def loadModel(self):
        self.prop.cannonPost = self.ship.locators.find('**/cannon_%s;+s' % self.cannonIndex)
        self.prop.shipId = self.shipId
        self.prop.doId = self.doId
        self.prop.reparentTo(self)
        self.prop.loadModel(self.dna)
        self.prop.initializeCollisions()
    
    def setupParent(self, parent):
        DistributedShippart.DistributedShippart.setupParent(self, parent)

    def linkToShip(self, ship):
        ship.cannons.append(self)
        self.ship = ship
        DistributedShippart.DistributedShippart.linkToShip(self, ship)
    
    def setShipId(self, shipId):
        self.shipId = shipId
        
        def putCannonOnShip(ship, self = self):
            self.ship = ship

        self.pendingPlaceCannon = base.cr.relatedObjectMgr.requestObjects([
            self.shipId], eachCallback = putCannonOnShip)
    
    def setGeomParentId(self, geomParentId):
        self.geomParentId = geomParentId
    
    def setCannonIndex(self, cannonIndex):
        self.cannonIndex = cannonIndex
    
    def shipSinking(self):
        if self.localAvatarUsingWeapon:
            self.stopWeapon(base.localAvatar)

    def shipDisable(self):
        if self.localAvatarUsingWeapon:
            self.ignore('escape')
            self.ignore(self.cannonExitEvent)
            self.modeFSM.request('off')
            base.cannon = None
            self.av = None
            self.prop.av = None
            self.setLocalAvatarUsingWeapon(0)

    def enterFireCannon(self):
        DistributedPCCannon.DistributedPCCannon.enterFireCannon(self)
        base.localAvatar.controlManager.collisionsOn()
        if self.ship:
            keel = self.ship.find('**/keel')
            if not keel.isEmpty():
                keel.hide()

    def exitFireCannon(self):
        DistributedPCCannon.DistributedPCCannon.exitFireCannon(self)
        base.localAvatar.controlManager.collisionsOff()
        if self.ship:
            keel = self.ship.find('**/keel')
            if not keel.isEmpty():
                keel.show()

    def loadTargetIndicator(self):
        DistributedPCCannon.DistributedPCCannon.loadTargetIndicator(self)
        if self.isGenerated():
            self.disk.reparentTo(self.ship.highDetail)
            self.disk.setPos(self.prop.cannonPost.getPos(self.ship.root))

    def setDefaultDNA(self):
        newDNA = CannonDNA.CannonDNA()
        self.setDNA(newDNA)

    def setDNA(self, dna):
        if self.dna:
            self.updateDNA(dna)
        else:
            self.dna = dna
    
    def updateDNA(self, newDNA, fForce = 0):
        oldDna = self.dna
        self.dna = newDNA

    def setBaseTeam(self, val):
        self.dna.setBaseTeam(val)

    def setCannonType(self, val):
        self.dna.setCannonType(val)
    
    def addPropToShip(self):
        cannonPost = self.prop.cannonPost
        self.accept(self.ship.uniqueName('shipSinking'), self.shipSinking)
        self.accept(self.ship.uniqueName('disable'), self.shipDisable)
        self.cannonExitEvent = self.ship.uniqueName('stopCannon')
        self.prop.propCollisions.setName('Cannon-%d' % self.doId)
        self.prop.propCollisions.reparentTo(self.ship.modelCollisions)
        self.prop.addToShip()
        self.prop.propCollisions.setPos(self.prop.cannonPost.getPos(self.ship.root))
        self.prop.propCollisions.setHpr(self.prop.cannonPost.getHpr(self.ship.root))
        self.prop.propCollisions.setScale(self.prop.cannonPost.getScale(self.ship.root))
        self.prop.geom_Low.setPos(cannonPost.getPos(self.ship.root))
        self.prop.geom_Medium.setPos(cannonPost.getPos(self.ship.root))
        self.prop.geom_High.setPos(cannonPost.getPos(self.ship.root))
        self.prop.geom_Low.setHpr(cannonPost.getHpr(self.ship.root))
        self.prop.geom_Medium.setHpr(cannonPost.getHpr(self.ship.root))
        self.prop.geom_High.setHpr(cannonPost.getHpr(self.ship.root))
        self.prop.geom_Low.setScale(cannonPost.getScale(self.ship.root))
        self.prop.geom_Medium.setScale(cannonPost.getScale(self.ship.root))
        self.prop.geom_High.setScale(cannonPost.getScale(self.ship.root))
        self.prop.prop.setLODNode(self.ship.lodRoot)
        self.prop.hNode.reparentTo(self.prop.cannonPost)

    def enterFireCannon(self):
        self.ship.avCannonNode.setPos(self.prop.cannonPost.getPos(self.ship.root))
        self.ship.avCannonNode.setHpr(self.prop.cannonPost.getHpr(self.ship.root))
        self.ship.avCannonRotate.setPos(0, 0, 4)
        self.ship.avCannonRotate.setHpr(0, 0, 0)
        self.ship.avCannonPivot.setPos(0, 6, 0)
        DistributedPCCannon.DistributedPCCannon.enterFireCannon(self)
    
    def startWeapon(self, av):
        if av == base.localAvatar:
            if base.localAvatar.cannon:
                return
            
            base.localAvatar.b_setGameState('Cannon')
            self.acceptInteraction()
            self.setLocalAvatarUsingWeapon(1)
            base.localAvatar.cannon = self
            if self.ship:
                self.ship.hideMasts()
                self.ship.hull[0].hideSmoke()
                self.ship.listenForFloorEvents(0)
            
            localAvatar.guiMgr.request('MouseLook')
            self.modeFSM.request('fireCannon')
            base.localAvatar.collisionsOn()
        
        self.prop.hNode.setHpr(0, 0, 0)
        self.prop.pivot.setHpr(0, 0, 0)
        shipH = (self.ship.getH(self.prop) + 360) % 360
        self.prop.shipH = shipH
        self.prop.oldShipH = shipH
        self.prop.currentHpr = (shipH, 0, 0)
        av.stopSmooth()
        av.setPos(self.prop.cannonPost, 0, -2.5, 0)
        av.setHpr(self.prop.cannonPost, 0, 0, 0)
        av.play('kneel_fromidle', toFrame = 16)
        self.av = av
        self.prop.av = av

    def stopWeapon(self, av):
        if av == base.localAvatar and base.localAvatar.cannon == self:
            hull = self.ship.hull if self.ship else None
            if hull and hull[0]:
                hull[0].showSmoke()
                self.ship.showMasts()
                self.ship.listenForFloorEvents(1)
        
        DistributedPCCannon.DistributedPCCannon.stopWeapon(self, av)


