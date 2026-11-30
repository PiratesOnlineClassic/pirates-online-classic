from direct.directnotify.DirectNotifyGlobal import directNotify

from pirates.pirate.BattleAvatarGameFSMAI import BattleAvatarGameFSMAI
from pirates.uberdog.UberDogGlobals import InventoryType
from pirates.uberdog import InventoryInit
from pirates.piratesbase import PiratesGlobals
from pirates.instance.DistributedInstanceBaseAI import DistributedInstanceBaseAI
from pirates.world.DistributedGameAreaAI import DistributedGameAreaAI
from pirates.world.DistributedGAInteriorAI import DistributedGAInteriorAI


class PlayerPirateGameFSMAI(BattleAvatarGameFSMAI):
    notify = directNotify.newCategory('PlayerPirateGameFSMAI')

    def __init__(self, air, avatar):
        BattleAvatarGameFSMAI.__init__(self, air, avatar)

    def enterLandRoam(self):
        self.avatar.startToonUp()

    def exitLandRoam(self):
        self.avatar.stopToonUp()

    def enterBattle(self):
        # only the avatar's voodoo regenerates while it's weapon is drawn...
        self.avatar.startToonUp()

    def exitBattle(self):
        self.avatar.stopToonUp()

    def enterDeath(self):
        # only the AI may decide when an avatar has been defeated...
        if self.avatar.getHp()[0] > 0:
            self.notify.warning('Avatar %d entered death state with %d hp remaining!' % (
                self.avatar.doId, self.avatar.getHp()[0]))

            return

        # avatars defeated in a pvp instance are not sent to jail,
        # the instance will respawn them when they ask for a spawn point...
        world = self.avatar.getWorld()
        if world and world.getType() == PiratesGlobals.INSTANCE_PVP:
            world.avatarDefeated(self.avatar)
            self.air.targetMgr.clearTarget(self.avatar)
            return

        # nor are avatars defeated in a treasure map, the client asks to leave the
        # treasure map instead (see TreasureMapBlackPearl.localAvEnterDeath)...
        if world and world.getType() == PiratesGlobals.INSTANCE_TM:
            self.air.targetMgr.clearAttacker(self.avatar)
            self.avatar.clearSkillEffects()
            return

        # the avatar is no longer fighting anything, clear it from all of
        # the targets it was attacking so it cannot be rewarded for them...
        self.air.targetMgr.clearAttacker(self.avatar)
        self.avatar.clearSkillEffects()

        # privateers are respawned in place by their client rather than being
        # sent to jail, see LocalPirateGameFSM.enterDeath...
        if self.avatar.getSiegeTeam():
            # enemy privateers that defeated the avatar are credited towards their quests...
            attackers = [self.air.doId2do.get(attackerId) for attackerId in
                         list(self.air.targetMgr.getAttackers(self.avatar.doId) or [])]
            self.air.questMgr.shipPVPPirateDefeated(self.avatar, attackers)

        # the avatar's attackers have been credited, they are no longer fighting it...
        self.air.targetMgr.clearTarget(self.avatar)

        if self.avatar.getSiegeTeam() and self.air.siegeManager.handleAvatarDefeated(self.avatar):
            return

        if self.avatar.beginReviveWindow():
            return

        self.finishDeathAndJail()

    def finishDeathAndJail(self):
        if self.avatar.getHp()[0] > 0:
            return False

        inventory = self.avatar.getInventory()
        if not inventory:
            self.notify.warning('Cannot teleport avatar %d, no inventory was found!' %
                self.avatar.doId)

            return False

        if self.avatar.testTeleportFlag(PiratesGlobals.TFInJail):
            self.notify.debug('Cannot teleport avatar %d to jail, '
                'avatar already in jail!' % self.avatar.doId)

            return False

        parentObj = self.avatar.getParentObj()
        if isinstance(parentObj, DistributedGameAreaAI):
            interior = parentObj.getJailInterior()
            parentWorld = parentObj.getParentObj()
        else:
            # an avatar defeated aboard it's ship at sea is thrown in the jail of
            # it's return island, the client takes it off of the ship on it's way
            # there, see DistributedInstanceBase.sendLocalAvatarToJail...
            interior = None
            parentWorld = self.getShipWorld(parentObj)
            if parentWorld is None:
                self.notify.warning('Cannot teleport avatar %d to jail, '
                    'parent object has invalid type: %r!' % (self.avatar.doId, parentObj))

                return False

        if not interior:
            island = self.air.uidMgr.justGetMeMeObject(self.avatar.getReturnLocation())
            if island:
                interior = island.getJailInterior()

        if not interior:
            self.notify.warning('Cannot teleport avatar %d to jail, '
                'parent object %d has unknown interior object!' % (self.avatar.doId, parentObj.doId))

            return False

        cellDoor = interior.getCellDoor()
        if not cellDoor:
            self.notify.warning('Cannot teleport avatar %d to jail, '
                'no cell were doors found for interior %d!' % (self.avatar.doId, interior.doId))

            return False

        # prepare this jail cell to be occupied by the avatar
        # that has just died and we are now sending to the jail...
        cellDoor.setAvatarId(0)
        cellDoor.b_setHealth(cellDoor.getMaxHealth())
        if getattr(self.avatar, '_reviveDeathTransitionPending', False):
            self.avatar._reviveJailPrepared = True
        self.avatar.b_setJailCellIndex(cellDoor.getCellIndex())

        # update the avatar's inventory values
        vitaeCost = InventoryInit.VitaeCost
        inventory.b_setStackQuantity(InventoryType.Vitae_Level, 1)
        inventory.b_setStackQuantity(InventoryType.Vitae_Cost, vitaeCost)
        inventory.b_setStackQuantity(InventoryType.Vitae_Left, vitaeCost)

        # tell the instance to send the avatar to the jail, and set it's interest
        # properly before we update their game state...
        parentWorld.d_sendLocalAvatarToJail(self.avatar.doId, interior.doId,
            interior.parentId, interior.zoneId)
        return True

    def getShipWorld(self, ship):
        # the world instance of the ship the avatar is aboard, the ship sails
        # on it's world's ocean grid...
        if ship is None or ship.doId != self.avatar.getShipId():
            return None

        oceanGrid = ship.getParentObj()
        world = oceanGrid.getParentObj() if oceanGrid is not None else None
        if not isinstance(world, DistributedInstanceBaseAI):
            return None

        return world

    def exitDeath(self):
        self.avatar.cancelReviveSession()
        self.avatar.cancelReviveWindow()

    def enterThrownInJail(self):
        if not self.avatar.testTeleportFlag(PiratesGlobals.TFInJail):
            self.notify.debug('Cannot finish teleporting avatar %d to jail, '
                'avatar was never teleporting to jail!' % self.avatar.doId)

            return

        parentObj = self.avatar.getParentObj()
        if not parentObj:
            self.notify.warning('Cannot finish teleporting avatar %d to jail, '
                'no parent object found!' % self.avatar.doId)

            return

        if not isinstance(parentObj, DistributedGameAreaAI):
            self.notify.warning('Cannot finish teleporting avatar %d to jail, '
                'parent object has invalid type: %r!' % (self.avatar.doId, parentObj))

            return

        # the avatar has served it's sentence for being defeated, wake it up
        # with as much health and voodoo as it's groggy state allows...
        self.avatar.b_setHp(self.avatar.getAdjMaxHp())
        self.avatar.b_setMojo(self.avatar.getAdjMaxMojo())

        # broadcast the avatar's current cell index to enable interaction with
        # the appropriate cell door...
        self.avatar.d_setJailCellIndex(self.avatar.getJailCellIndex())

        # retrieve the spawn position of the avatar's current cell index,
        # this is where the avatar will spawn in the jail cell...
        parentWorld = parentObj.getParentObj()
        (x, y, z, h) = parentWorld.getSpawnPt(parentObj.getUniqueId(), self.avatar.getJailCellIndex())
        parentWorld.d_setSpawnInfo(self.avatar.doId, x, y, z, h, 0, [parentObj.doId,
            parentObj.parentId, parentObj.zoneId])

    def exitThrownInJail(self):
        pass
