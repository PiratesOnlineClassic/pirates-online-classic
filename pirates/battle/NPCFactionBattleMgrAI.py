import random
import traceback

from direct.directnotify import DirectNotifyGlobal

from pirates.battle import EnemyGlobals
from pirates.pirate import AvatarTypes
from pirates.piratesbase import PiratesGlobals
from pirates.piratesbase import TeamUtils


class NPCFactionBattleMgrAI:
    """
    Enemies of rival factions that wander into one another fight to the death,
    a navy soldier that comes across the undead draws it's weapon on them and
    the undead fight back. Rather than every enemy looking for rivals around it,
    the enemies are periodically matched up by the area they are in...

    It also keeps track of the enemies near to one another, which may join in
    when one of them starts fighting a pirate.
    """

    notify = DirectNotifyGlobal.directNotify.newCategory('NPCFactionBattleMgrAI')

    # the factions each faction fights on sight; the navy and the trading company
    # stand together against the undead, the french and spanish undead are at war...
    HostileFactions = {
        PiratesGlobals.NAVY_TEAM: (
            PiratesGlobals.UNDEAD_TEAM,
            PiratesGlobals.FRENCH_UNDEAD_TEAM,
            PiratesGlobals.SPANISH_UNDEAD_TEAM),
        PiratesGlobals.TRADING_CO_TEAM: (
            PiratesGlobals.UNDEAD_TEAM,
            PiratesGlobals.FRENCH_UNDEAD_TEAM,
            PiratesGlobals.SPANISH_UNDEAD_TEAM),
        PiratesGlobals.UNDEAD_TEAM: (
            PiratesGlobals.NAVY_TEAM,
            PiratesGlobals.TRADING_CO_TEAM),
        PiratesGlobals.FRENCH_UNDEAD_TEAM: (
            PiratesGlobals.NAVY_TEAM,
            PiratesGlobals.TRADING_CO_TEAM,
            PiratesGlobals.SPANISH_UNDEAD_TEAM),
        PiratesGlobals.SPANISH_UNDEAD_TEAM: (
            PiratesGlobals.NAVY_TEAM,
            PiratesGlobals.TRADING_CO_TEAM,
            PiratesGlobals.FRENCH_UNDEAD_TEAM)}

    # only the humanoid factions fight one another, creatures share the undead team...
    FactionTypes = (AvatarTypes.Navy, AvatarTypes.TradingCo, AvatarTypes.Undead)

    # the states in which an enemy is free to pick a fight with it's rivals
    SeekingStates = ('Idle', 'Patrol', 'Walk')

    # the states in which an enemy has it's hands full with a fight
    FightingStates = ('Battle', 'AttackChase')

    def __init__(self, air):
        self.air = air
        self.enabled = config.GetBool('want-npc-faction-battles', True)
        self.scanPeriod = config.GetDouble('npc-faction-battle-scan-period', 2.0)
        self.maxEngageRadius = config.GetDouble('npc-faction-battle-max-radius', 40.0)
        # the percent chance of each nearby enemy joining a fight, 0 turns this off
        self.gangUpChance = config.GetDouble('enemy-gangup-chance', EnemyGlobals.BASE_GANGUP_CHANCE)

        self.npcs = {}
        self.npcsByParent = {}
        self.npcParents = {}
        self.fightingNpcs = {}
        self._trackFighting = False
        self.__scanTask = None

    def startup(self):
        if not self.enabled or self.__scanTask:
            return

        self.__scanTask = taskMgr.doMethodLater(self.scanPeriod, self.__scan, 'npc-faction-battle-scan')

    def shutdown(self):
        if self.__scanTask:
            taskMgr.remove(self.__scanTask)
            self.__scanTask = None

        self.npcs = {}
        self.npcsByParent = {}
        self.npcParents = {}
        self.fightingNpcs = {}
        self._trackFighting = False

    def addNPC(self, npc):
        self.npcs[npc.doId] = npc
        self.updateNPCParent(npc)

    def updateNPCParent(self, npc):
        doId = npc.doId
        if doId not in self.npcs:
            return
        oldParent = self.npcParents.get(doId)
        if oldParent is not None:
            bucket = self.npcsByParent.get(oldParent)
            if bucket is not None:
                bucket.pop(doId, None)
                if not bucket:
                    self.npcsByParent.pop(oldParent, None)
        parentId = getattr(npc, 'parentId', None)
        if parentId is not None:
            self.npcsByParent.setdefault(parentId, {})[doId] = npc
            self.npcParents[doId] = parentId
        else:
            self.npcParents.pop(doId, None)

    def addFightingNPC(self, npc):
        self._trackFighting = True
        if npc.doId in self.npcs:
            self.fightingNpcs[npc.doId] = npc

    def removeFightingNPC(self, npc):
        self.fightingNpcs.pop(npc.doId, None)

    def removeNPC(self, npc):
        self.npcs.pop(npc.doId, None)
        self.fightingNpcs.pop(npc.doId, None)
        parentId = self.npcParents.pop(npc.doId, None)
        if parentId in self.npcsByParent:
            self.npcsByParent[parentId].pop(npc.doId, None)
            if not self.npcsByParent[parentId]:
                self.npcsByParent.pop(parentId, None)

    def getFaction(self, npc):
        team = npc.getTeam()
        if team not in self.HostileFactions:
            return None

        avatarType = getattr(npc, 'avatarType', None)
        if not avatarType or not any(avatarType.isA(factionType) for factionType in self.FactionTypes):
            return None

        return team

    def areHostile(self, faction, otherFaction):
        return otherFaction in self.HostileFactions.get(faction, ())

    def getEngageRadius(self, npc):
        return min(max(npc.getAggroRadius() or 0, EnemyGlobals.INSTANT_AGGRO_RADIUS_DEFAULT), self.maxEngageRadius)

    def isLookingForFight(self, npc):
        if npc.isDeleted() or npc.doId not in self.air.doId2do:
            return False

        if npc.gameFSM.getCurrentOrNextState() not in self.SeekingStates:
            return False

        if npc.getHp()[0] <= 0 or not npc.getDamagable():
            return False

        if npc.aggroMode == EnemyGlobals.AGGRO_MODE_NEVER:
            return False

        # npcs standing on a ship's deck aren't on the island's grid...
        if npc.getParent().isEmpty() or not npc.getParentObj():
            return False

        # without any skills (or the weapon to use them) the npc would stand there forever...
        return bool(npc.gameFSM.getUsableSkills())

    def canAttack(self, attacker, target):
        # a fight to the death needs somebody that can die...
        if not target.getDamagable() or target.getImmortal():
            return False

        if not TeamUtils.damageAllowed(attacker, target):
            return False

        # pistols and muskets are not used against the humans, see BattleManagerBase.obeysPirateCode...
        return self.air.battleMgr.obeysPirateCode(attacker, target)

    def canFight(self, npc, other):
        return self.canAttack(npc, other) and self.canAttack(other, npc)

    def getAreaPos(self, npc):
        # npcs are kept relative to the grid cell they are in, compare them
        # relative to the area they are both in instead...
        return npc.getPos(npc.getParentObj())

    def __scan(self, task):
        # a rivalry gone wrong must not take the whole district down with it...
        try:
            self.matchRivals()
        except Exception:
            self.notify.warning('Failed to match rival npcs:\n%s' % traceback.format_exc())

        return task.again

    def matchRivals(self):
        areas = {}
        for npc in list(self.npcs.values()):
            faction = self.getFaction(npc)
            if faction is None or not self.isLookingForFight(npc):
                continue

            areas.setdefault(npc.parentId, {}).setdefault(faction, []).append(npc)

        engagements = []
        for factions in areas.values():
            if len(factions) < 2:
                continue

            engagements.extend(self.matchArea(factions))

        for npc, rival in engagements:
            self.engage(npc, rival)

        return engagements

    def matchArea(self, factions):
        # bucket the npcs of the area into cells as wide as the furthest an npc
        # engages a rival from, so we only compare the npcs of neighbouring cells...
        cellSize = self.maxEngageRadius
        cells = {}
        candidates = []
        for faction, npcs in factions.items():
            if not any(self.areHostile(faction, otherFaction) for otherFaction in factions):
                continue

            for npc in npcs:
                pos = self.getAreaPos(npc)
                cell = (int(pos[0] // cellSize), int(pos[1] // cellSize))
                entry = (npc, faction, pos)
                cells.setdefault(cell, []).append(entry)
                candidates.append((cell, entry))

        engaged = set()
        engagements = []
        for (cx, cy), (npc, faction, pos) in candidates:
            if npc.doId in engaged:
                continue

            nearest = None
            nearestDistance = None
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for other, otherFaction, otherPos in cells.get((cx + dx, cy + dy), ()):
                        if other.doId in engaged or not self.areHostile(faction, otherFaction):
                            continue

                        distance = (otherPos - pos).length()
                        if distance > max(self.getEngageRadius(npc), self.getEngageRadius(other)):
                            continue

                        if nearestDistance is not None and distance >= nearestDistance:
                            continue

                        if not self.canFight(npc, other):
                            continue

                        nearest = other
                        nearestDistance = distance

            if nearest is not None:
                engaged.add(npc.doId)
                engaged.add(nearest.doId)
                engagements.append((npc, nearest))

        return engagements

    def engage(self, npc, rival):
        self.notify.debug('%s (%d) and %s (%d) are fighting!' % (npc.getName(), npc.doId, rival.getName(), rival.doId))
        npc.handleClientAggro(rival)
        rival.handleClientAggro(npc)

    def getHelpPos(self, npc):
        # npcs on a ship's deck aren't on a grid, their position is already in the ship's frame
        if npc.getParent().isEmpty():
            return npc.getPos()

        return self.getAreaPos(npc)

    def getGangLimit(self, target):
        # the most enemies that may set upon a pirate by calling one another over,
        # newcomers are only ever left to take them on one or two at a time...
        level = target.getLevel()
        if level <= EnemyGlobals.NEWBIE_GANGUP_HELP_LEVEL:
            return 1
        elif level <= EnemyGlobals.LOW_LEVEL_GANGUP_HELP_LEVEL:
            return 2

        return EnemyGlobals.GANGUP_LIMIT

    def countGang(self, target):
        source = self.fightingNpcs.values() if self._trackFighting else self.npcs.values()
        return sum(1 for npc in list(source)
            if npc.currentTarget is target and npc.gameFSM.getCurrentOrNextState() in self.FightingStates)

    def isSameKind(self, npc, other):
        # soldiers help soldiers and skeletons help skeletons,
        # a beast only answers to it's own kind...
        if npc.getTeam() != other.getTeam() or npc.avatarType.faction != other.avatarType.faction:
            return False

        if npc.avatarType.isA(AvatarTypes.Creature):
            return npc.avatarType.getNonBossType() == other.avatarType.getNonBossType()

        return True

    def isWithinEarshot(self, other, npc):
        # in the same area (or on the same deck) and no further than TEAM_AGGRO_RADIUS
        onDeck = npc.getParent().isEmpty()
        if other is npc or other.parentId != npc.parentId or other.getParent().isEmpty() != onDeck:
            return False

        if not onDeck and not other.getParentObj():
            return False

        return (self.getHelpPos(other) - self.getHelpPos(npc)).length() <= EnemyGlobals.TEAM_AGGRO_RADIUS

    def canHelp(self, other, npc, target):
        if not self.isSameKind(npc, other):
            return False

        # only those with nothing else to do come, not the ones lying in ambush...
        if other.isDeleted() or other.doId not in self.air.doId2do or other.getHp()[0] <= 0 or \
                other.gameFSM.getCurrentOrNextState() not in self.SeekingStates:
            return False

        # and they must be able to move and fight
        isStationary = getattr(other, 'isStationary', None)
        if other.aggroMode == EnemyGlobals.AGGRO_MODE_NEVER or (isStationary and isStationary()) or \
                not other.gameFSM.getUsableSkills():
            return False

        # those who'd ignore a pirate this far above them stay out of it, see requestClientAggro
        if self.air.battleMgr.getModifiedExperienceGrade(target, other) < EnemyGlobals.GREEN:
            return False

        return self.canAttack(other, target)

    def callForHelp(self, npc, target):
        """
        Some of the enemies standing near to one that has started fighting a
        pirate join in, returns the ones that did...
        """

        if self.gangUpChance <= 0:
            return []

        room = self.getGangLimit(target) - self.countGang(target)
        if room <= 0:
            return []

        allies = [other for other in list(self.npcsByParent.get(npc.parentId, {}).values())
            if self.isWithinEarshot(other, npc) and self.canHelp(other, npc, target)]

        # the nearest hear of it first
        pos = self.getHelpPos(npc)
        allies.sort(key=lambda other: ((self.getHelpPos(other) - pos).length(), other.doId))

        helpers = []
        for other in allies:
            if len(helpers) >= room:
                break

            if random.random() * 100.0 < self.gangUpChance:
                other.gameFSM.joinFight(target)
                helpers.append(other)

        return helpers

    def findRivalFor(self, npc):
        """
        Finds a rival for an npc that has just finished off it's opponent, the
        rival is set upon the npc as well. Returns None when nobody is around...
        """

        if not self.enabled:
            return None

        faction = self.getFaction(npc)
        if faction is None or npc.getParent().isEmpty() or not npc.getParentObj():
            return None

        pos = self.getAreaPos(npc)
        nearest = None
        nearestDistance = None
        for other in list(self.npcsByParent.get(npc.parentId, {}).values()):
            if other is npc or other.parentId != npc.parentId:
                continue

            otherFaction = self.getFaction(other)
            if otherFaction is None or not self.areHostile(faction, otherFaction):
                continue

            if not self.isLookingForFight(other):
                continue

            distance = (self.getAreaPos(other) - pos).length()
            if distance > max(self.getEngageRadius(npc), self.getEngageRadius(other)):
                continue

            if nearestDistance is not None and distance >= nearestDistance:
                continue

            if not self.canFight(npc, other):
                continue

            nearest = other
            nearestDistance = distance

        if nearest is not None:
            nearest.handleClientAggro(npc)

        return nearest
