import math
import random

from direct.directnotify import DirectNotifyGlobal
from direct.task import Task

from pirates.ship.DistributedShipAI import DistributedShipAI
from pirates.piratesbase import FreebooterAI
from pirates.ship import ShipGlobals
from pirates.ship import ShipBalance
from pirates.ship import FlagshipGlobals
from pirates.battle import EnemyGlobals
from pirates.battle import LootGlobals
from pirates.pirate import AvatarTypes
from pirates.piratesbase import PiratesGlobals
from pirates.uberdog.UberDogGlobals import InventoryType


class DeckCrewPost:
    """
    The spot on a boarded flagship's deck one of it's crew stands at, the crew
    member's spawn node as far as it's gameFSM is concerned (see BattleNPCGameFSMAI)...
    """

    # the crew steps no further than this from it's post to fight the boarders,
    # they hold the deck rather than wandering or chasing anyone off of it...
    GuardRadius = 25.0

    def __init__(self, ship, index, pos, hpr):
        self.ship = ship
        self.objKey = 'deckCrewPost-%d' % index
        self.objectData = {
            'Pos': pos,
            'Hpr': hpr,
            'AnimSet': 'default',
            'Start State': 'Idle',
            'Patrol Radius': 1.0,
            'Guard Radius': self.GuardRadius,
        }

    def getSpawnHpr(self):
        return self.objectData['Hpr']

    def processDeath(self):
        self.ship.processDeath()


class NPCShipAI(DistributedShipAI):
    notify = DirectNotifyGlobal.directNotify.newCategory('NPCShipAI')

    # NPC ships are crewed by NPCs, players only ever board them to fight the crew:
    PutAwayWhenEmpty = False

    # flagships that are crippled wait to be grappled and boarded before sinking:
    CrippledTimeout = FlagshipGlobals.FLAGSHIP_CRIPPLED_TIMEOUT
    GrapplePullTime = FlagshipGlobals.FLAGSHIP_GRAPPLE_PULL_TIME
    GrappleMovePeriod = PiratesGlobals.AI_MOVEMENT_PERIOD
    BoardingOffset = 110.0
    DefeatedSinkDelay = 10.0

    # where a boarded flagship's crew stand on it's main deck, by hull model: relative to
    # the ship (the frame the client places the crew and the boarders in, the bow is -Y)
    # at the height of the deck under each of them, clear of the masts, stairs, cannons
    # and walls (measured from the hulls' collision floors), ordered so that however
    # many of the crew come aboard they are spread over the deck...
    DeckCrewPositions = {
        ShipGlobals.INTERCEPTORL3: [
            (-14, -30, 22.0), (14, -30, 22.0), (-14, 14, 22.4), (14, 14, 22.4), (-16, -8, 21.9),
            (16, -8, 21.9), (0, 6, 22.1), (0, 20, 22.7), (-26, -4, 22.0), (26, -4, 22.0)],
        ShipGlobals.MERCHANTL1: [
            (-9, -5, 19.2), (9, -5, 19.2), (-10, 16, 19.9), (10, 16, 19.9), (-10, 5, 19.5),
            (10, 5, 19.5), (0, -13, 19.0), (0, 10, 19.7), (0, -1, 19.3), (0, 18, 19.9)],
        ShipGlobals.MERCHANTL3: [
            (-8, -20, 52.6), (8, -20, 52.6), (-20, 36, 52.6), (20, 36, 52.6), (-14, 4, 52.6),
            (14, 4, 52.6), (-20, 20, 52.6), (20, 20, 52.6), (0, 16, 52.6), (0, 44, 52.6)],
        ShipGlobals.WARSHIPL1: [
            (-12, -1, 14.9), (12, -1, 14.9), (-12, 11, 14.9), (12, 11, 14.9), (-4, 5, 14.9),
            (4, 5, 14.9), (0, 12, 14.9)],
        ShipGlobals.WARSHIPL3: [
            (-24, -14, 26.2), (24, -14, 26.2), (-24, 18, 26.2), (24, 18, 26.2), (-36, 2, 26.2),
            (36, 2, 26.2), (0, -4, 26.2), (0, 14, 26.2), (-12, -10, 26.2), (12, -10, 26.2)],
        ShipGlobals.SKEL_INTERCEPTORL3: [
            (-12, -14, 21.8), (12, -14, 21.8), (-12, 20, 21.9), (12, 20, 21.9), (-14, 4, 21.8),
            (14, 4, 21.8), (0, -6, 21.8), (0, 24, 21.9), (-22, -20, 21.8), (22, -20, 21.8)],
    }

    # every flagship's hull has it's deck above, the crew of any other
    # hull stands where they would on the Barracuda and Kingfisher's...
    DefaultDeckCrewHull = ShipGlobals.INTERCEPTORL3

    # the fleet (DistributedFormationAI) the ship sails in, if any:
    formation = None

    # a treasure fleet's leader is plundered for the same loot as a flagship:
    carriesTreasure = False

    def __init__(self, air):
        DistributedShipAI.__init__(self, air)

        self.isNpc = True
        self.deckCrew = []
        self.cannonAttackerIds = set()
        self.grappleArriveTime = 0.0

    def generate(self):
        self.air.shipManager.addShip(self)
        DistributedShipAI.generate(self)

    def delete(self):
        self.__stopBoardingTasks()
        self.deleteDeckCrew()
        if self.formation:
            self.formation.removeShip(self)

        self.air.shipManager.removeShip(self)
        DistributedShipAI.delete(self)

    def getLevel(self):
        if hasattr(self, 'gameFSM'):
            return self.gameFSM._getShipLevel()

        return ShipGlobals.getShipLevel(self.shipClass)

    def getDamageInputModifier(self):
        return ShipBalance.NPCDamageIn.getValue()

    def getDamageOutputModifier(self):
        return ShipBalance.NPCDamageOut.getValue()

    def getArmorModifier(self):
        return ShipBalance.NPCArmorModifier.getValue()

    def takeDamage(self, damage, attackerDoId=0, applyModifiers=True):
        if self.hasSpawnBuff() or not self.isSailable():
            return self.hp

        if applyModifiers:
            damage = damage * self.getDamageInputModifier()

        # some of the damage is absorbed by the ship's armor:
        damage = int(damage * (1.0 - ShipBalance.ArmorAbsorb.getValue() * self.getArmorModifier()))

        attackerShip = self.air.doId2do.get(attackerDoId)
        if isinstance(attackerShip, DistributedShipAI):
            self.recordAttacker(attackerDoId, damage)

        # sinking is handled by setHp once the ship's hp reaches zero,
        # the crews that sank the ship are rewarded by handleShipSinking...
        self.b_setHp(max(0, self.hp - damage))

        if self.hp > 0:
            self.gameFSM.onDamageReceived(attackerDoId, damage)

        self._alertFleet(attackerDoId)
        return self.hp

    def shipAttacked(self, attackerShipId, damage):
        DistributedShipAI.shipAttacked(self, attackerShipId, damage)
        self._alertFleet(attackerShipId)

    def _alertFleet(self, attackerDoId):
        # an attack on a ship sailing in a fleet turns the whole fleet on the attacker:
        if self.formation and attackerDoId:
            self.formation.handleShipAttacked(self, attackerDoId)

    def handleShipDamage(self, damage, attacker=None, skillId=0):
        # remember which of the attacking crew hit us with their cannons,
        # they are rewarded with cannon reputation once we have been sunk...
        if attacker is not None and hasattr(attacker, 'getCrewShipId') and int(damage) < 0 and \
                self.isSailable() and not self.hasSpawnBuff():
            self.cannonAttackerIds.add(attacker.doId)

        DistributedShipAI.handleShipDamage(self, damage, attacker, skillId)

    def handleShipSinking(self):
        DistributedShipAI.handleShipSinking(self)

        # the ship that landed the final blow plunders our cargo, both it's crew and the
        # crew of the ship that assisted them are rewarded for sinking us. quest credit
        # is given to every crew that damaged us by DistributedShipAI.handleShipSinking...
        attackerShip, assistShip = self.getSinkAttackers()
        attackerShips = [ship for ship in (attackerShip, assistShip)
            if isinstance(ship, DistributedShipAI) and ship.isCrewedByPlayers()]

        if not attackerShips:
            return

        if hasattr(attackerShip, 'addShipKill'):
            attackerShip.addShipKill()

        self.plunderShip(attackerShip)
        for ship in attackerShips:
            self.rewardCrew(ship)

    def getSinkReputation(self):
        return ShipGlobals.getShipExp(self.getLevel()) or 0

    def rewardCrew(self, attackerShip):
        # every pirate aboard the attacking ship earns sailing reputation, the
        # pirates who manned the cannons earn cannon reputation on top of that...
        reputation = int(self.getSinkReputation())
        if not reputation:
            return

        for avatarId in list(attackerShip.getCrew()):
            avatar = self.air.doId2do.get(avatarId)
            if not avatar or not hasattr(avatar, 'getInventory'):
                continue

            inventory = avatar.getInventory()
            if not inventory:
                continue

            if FreebooterAI.isAtOverallLevelCap(avatar):
                continue

            categories = [InventoryType.SailingRep]
            if avatarId in self.cannonAttackerIds:
                categories.append(InventoryType.CannonRep)

            for categoryId in categories:
                inventory.setReputation(categoryId, inventory.getReputation(categoryId) + reputation)

            overallReputation = reputation * len(categories)
            inventory.setOverallRep(inventory.getOverallRep() + overallReputation)
            avatar.d_sendReputationMessage(self.doId, categories,
                [min(reputation, 65535)] * len(categories), 0, 0, 0, 0)

    def plunderShip(self, attackerShip):
        # the ship that sank us plunders our cargo, the containers are
        # loaded into it's hold until they are sold at port...
        if not isinstance(attackerShip, DistributedShipAI) or attackerShip.getNPCship():
            return []

        cargo = list(attackerShip.getCargo())
        space = attackerShip.getMaxCargo() - len(cargo)
        if space <= 0:
            return []

        loot = LootGlobals.getShipLoot(bool(self.isFlagship or self.carriesTreasure),
            self.getTreasureSenseRank(attackerShip))[:space]

        attackerShip.b_setCargo(cargo + loot)
        attackerShip.d_notifyReceivedLoot(loot)
        return loot

    def getTreasureSenseRank(self, attackerShip):
        # the captain's Treasure Sense skill improves the quality of the
        # loot plundered, skill stacks hold the skill's rank plus one...
        owner = self.air.doId2do.get(attackerShip.getOwnerId())
        inventory = owner.getInventory() if owner and hasattr(owner, 'getInventory') else None
        if not inventory:
            return 0

        return max(inventory.getStackQuantity(InventoryType.SailTreasureSense) - 1, 0)

    # Flagship grappling and boarding:

    def canBeBoarded(self):
        return bool(self.isFlagship and self.isBoardable)

    def getBoardingShip(self):
        return self.air.doId2do.get(self.boardableShipId)

    def handleHpDepleted(self):
        attackerShip = self.air.doId2do.get(self.lastAttackerShipId)
        if not self.canBeBoarded() or not isinstance(attackerShip, DistributedShipAI) or attackerShip.getNPCship():
            DistributedShipAI.handleHpDepleted(self)
            return

        self.crippleShip(attackerShip)

    def crippleShip(self, attackerShip):
        # the flagship has been crippled, the attacking crew now have a limited
        # amount of time to grapple the flagship in and board it before it sinks...
        self.b_setBoardableShipId(attackerShip.doId)
        attackerShip.b_setBoardableShipId(self.doId)
        attackerShip.b_setLandedGrapples([])

        self.b_setSinkTimer(int(self.CrippledTimeout))
        self.b_setGameState('WaitingForGrapple', 0)

        self.accept(attackerShip.getDeleteEvent(), self.handleBoardingFailed)
        taskMgr.doMethodLater(self.CrippledTimeout, self.__crippledTimeout,
            self.uniqueName('crippled-timeout'))

    def __crippledTimeout(self, task):
        if self.getCurrentGameState() in ('WaitingForGrapple', 'GrappleLerping', 'InPosition'):
            self.handleBoardingFailed()

        return Task.done

    def handleGrappleHit(self, avatar, targetIndex):
        if self.getCurrentGameState() not in ('WaitingForGrapple', 'GrappleLerping'):
            return

        attackerShip = self.getBoardingShip()
        if not attackerShip or avatar.getCrewShipId() != attackerShip.doId:
            self.notify.debug('Avatar %d cannot grapple flagship %d, '
                'avatar is not crew of the boarding ship!' % (avatar.doId, self.doId))

            return

        landedGrapples = list(attackerShip.getLandedGrapples())
        landedGrapples.append([self.doId, targetIndex])
        attackerShip.b_setLandedGrapples(landedGrapples)

        # every grapple that lands pulls the flagship in faster:
        self.grappleArriveTime = globalClock.getFrameTime() + self.GrapplePullTime / len(landedGrapples)
        if self.getCurrentGameState() == 'WaitingForGrapple':
            self.b_setGameState('GrappleLerping', 0)
            taskMgr.doMethodLater(self.GrappleMovePeriod, self.__grappleLerpTask,
                self.uniqueName('grapple-lerp'))

    def getBoardingPosHpr(self, attackerShip):
        # the flagship is pulled alongside the boarding ship, on whichever side it was already on:
        side = 1.0 if self.getX(attackerShip) >= 0 else -1.0
        pos = self.getParentObj().getRelativePoint(attackerShip, (side * self.BoardingOffset, 0, 0))
        return pos, attackerShip.getH()

    def __grappleLerpTask(self, task):
        attackerShip = self.getBoardingShip()
        if not attackerShip:
            return Task.done

        state = self.getCurrentGameState()
        if state not in ('GrappleLerping', 'InPosition', 'Boarded', 'Defeated'):
            return Task.done

        # the boarding position is on the ocean grid, we are parented to one of it's cells:
        grid = self.getParentObj()
        pos, h = self.getBoardingPosHpr(attackerShip)
        if state == 'GrappleLerping':
            timeLeft = self.grappleArriveTime - globalClock.getFrameTime()
            if timeLeft > self.GrappleMovePeriod:
                t = self.GrappleMovePeriod / timeLeft
                pos = self.getPos(grid) + (pos - self.getPos(grid)) * t
                h = self.getH() + self.gameFSM._normalizeAngle(h - self.getH()) * t
            else:
                self.handleInBoardingPosition(attackerShip)

        # once in position the flagship stays lashed alongside the boarding ship:
        self.setPosHpr(grid, pos[0], pos[1], 0, h, 0, 0)
        return Task.again

    def handleInBoardingPosition(self, attackerShip):
        attackerShip.b_setIsInBoardingPosition(1)
        attackerShip.b_setGameState('InBoardingPosition', 0)
        self.b_setIsInBoardingPosition(1)
        self.b_setGameState('InPosition', 0)

    def requestBoardingStart(self, attackerShip):
        if self.getCurrentGameState() != 'InPosition':
            return False

        if attackerShip.doId != self.boardableShipId:
            return False

        self.b_setGameState('Boarded', 0)
        self.spawnDeckCrew()

        # each of the boarding ship's crew will swing over to the flagship:
        attackerShip.d_setBoardingSuccess(self.doId)
        return True

    def getDeckCrewClass(self, avatarType):
        if avatarType.isA(AvatarTypes.Undead):
            from pirates.npc.DistributedNPCSkeletonAI import DistributedNPCSkeletonAI
            return DistributedNPCSkeletonAI

        from pirates.npc.DistributedNPCNavySailorAI import DistributedNPCNavySailorAI
        return DistributedNPCNavySailorAI

    def getDeckCrewPositions(self):
        modelClass = ShipGlobals.getModelClass(self.shipClass)
        positions = self.DeckCrewPositions.get(modelClass)
        if positions is None:
            self.notify.warning('No deck crew positions for the hull of ship class %d (model class %d)!' % (
                self.shipClass, modelClass))
            positions = self.DeckCrewPositions[self.DefaultDeckCrewHull]

        return positions

    @staticmethod
    def getDeckCrewHpr(pos):
        # the crew on either side of the deck faces out over it's rail, watching for
        # the boarders, those on the middle of it face the bow...
        x = pos[0]
        if x < 0:
            return (90, 0, 0)

        if x > 0:
            return (270, 0, 0)

        return (180, 0, 0)

    def spawnDeckCrew(self):
        minLevel, maxLevel = FlagshipGlobals.getFlagshipEnemyLevels(self.shipClass)
        positions = self.getDeckCrewPositions()
        crewSize = min(FlagshipGlobals.getFlagshipCrewSize(self.shipClass), len(positions))
        for index, pos in enumerate(positions[:crewSize]):
            x, y, z = pos
            avatarType = FlagshipGlobals.pickCrewMember(self.shipClass, self.getBaseTeam())
            if not avatarType:
                continue

            level = random.randint(minLevel, maxLevel)
            npc = self.getDeckCrewClass(avatarType)(self.air)
            npc.setAvatarType(avatarType)
            npc.setTeam(self.getBaseTeam())
            npc.setCollisionMode(PiratesGlobals.COLL_MODE_FLOORS_CL)
            npc.setLevel(level)
            hp, mojo = EnemyGlobals.getEnemyStats(avatarType, level)
            npc.setMaxHp(hp)
            npc.setHp(hp)
            npc.setMaxMojo(mojo)
            npc.setMojo(mojo)
            npc.setName(avatarType.getName())
            npc.setSpawnPos((x, y, z))
            npc.setInitZ(z)
            npc.setAnimSet('default')
            npc.setStartState('Idle')

            # the crew member's post on deck is it's spawn node, the gameFSM returns
            # it there after a fight and reports it's death to us through it...
            hpr = self.getDeckCrewHpr(pos)
            npc.setSpawnNode(DeckCrewPost(self, index, pos, hpr))

            # the crew stands on our deck, their position is relative to us just as the client
            # places them under the ship's root (as the boarders on deck are), not a position
            # out on the ocean grid. It is set before the generate, as it's required fields
            # are what everyone with interest in our deck sees them at...
            npc.setPos(x, y, z)
            npc.setHpr(*hpr)

            self.generateChildWithRequired(npc, PiratesGlobals.ShipZoneOnDeck)
            npc.d_setInitZ(z)

            # ...the crew only broadcasts it's position while it moves, the state
            # server holds it's post for the boarders gaining interest later on:
            npc.sendCurrentPosition()
            npc.d_setSpawnIn()
            npc.b_setGameState('Idle')
            self.deckCrew.append(npc)

    def processDeath(self):
        # called by our deck crew's game fsm when one of them dies, the
        # hp of the npc is set after it's death state has been entered...
        taskMgr.doMethodLater(0, self.__checkDeckCrew, self.uniqueName('check-deck-crew'))

    def __checkDeckCrew(self, task):
        for npc in list(self.deckCrew):
            if npc.isDeleted() or npc.getHp()[0] <= 0:
                self.deckCrew.remove(npc)

        if not self.deckCrew and self.getCurrentGameState() == 'Boarded':
            self.handleCrewDefeated()

        return Task.done

    def deleteDeckCrew(self):
        for npc in self.deckCrew:
            if not npc.isDeleted():
                npc.requestDelete()

        self.deckCrew = []

    def handleCrewDefeated(self):
        self.b_setGameState('Defeated', 0)

        # send the boarders back over to their own ship before the flagship goes down:
        attackerShip = self.getBoardingShip()
        if attackerShip:
            for avatarId in list(self.crew):
                attackerShip.d_setMovie(ShipGlobals.SHIP_MOVIE_BOARD, avatarId, self.doId, 0)

        taskMgr.doMethodLater(self.DefeatedSinkDelay, self.__defeatedSink,
            self.uniqueName('defeated-sink'))

    def __defeatedSink(self, task):
        self.releaseBoardingShip()
        DistributedShipAI.handleHpDepleted(self)
        return Task.done

    def handleBoardingFailed(self, *args):
        if self.getCurrentGameState() in self.gameFSM.SinkingStates:
            return

        self.releaseBoardingShip()
        DistributedShipAI.handleHpDepleted(self)

    def releaseBoardingShip(self):
        attackerShip = self.getBoardingShip()
        if attackerShip:
            self.ignore(attackerShip.getDeleteEvent())
            attackerShip.b_setLandedGrapples([])
            attackerShip.b_setIsInBoardingPosition(0)
            attackerShip.b_setBoardableShipId(0)
            if attackerShip.getCurrentGameState() == 'InBoardingPosition':
                attackerShip.b_setGameState('Adrift', 0)
            if not self.crew and hasattr(attackerShip, '_putAwayIfEmpty'):
                attackerShip._putAwayIfEmpty()

        self.__stopBoardingTasks()
        self.deleteDeckCrew()
        self.b_setIsInBoardingPosition(0)
        self.b_setBoardableShipId(0)

    def __stopBoardingTasks(self):
        taskMgr.remove(self.uniqueName('crippled-timeout'))
        taskMgr.remove(self.uniqueName('grapple-lerp'))
        taskMgr.remove(self.uniqueName('check-deck-crew'))
        taskMgr.remove(self.uniqueName('defeated-sink'))
