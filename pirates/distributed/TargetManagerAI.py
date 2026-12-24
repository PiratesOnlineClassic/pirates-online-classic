import random

from direct.distributed.DistributedObjectAI import DistributedObjectAI
from direct.directnotify import DirectNotifyGlobal

from pirates.battle import EnemyGlobals
from pirates.battle import WeaponGlobals
from pirates.distributed.TargetManagerBase import TargetManagerBase


class TargetManagerAI(DistributedObjectAI, TargetManagerBase):
    notify = DirectNotifyGlobal.directNotify.newCategory('TargetManagerAI')

    def __init__(self, air):
        DistributedObjectAI.__init__(self, air)
        TargetManagerBase.__init__(self)

        self.projectiles = {}

        self.activeTargets = {}
        self.attackerTargets = {}
        self._targetOrder = {}
        self._nextTargetSeq = 0
        self._orderedActiveTargets = []
        self._activeTargetsDirty = False

        self.__updateTargetsTask = None

    def __updateTargets(self, task):
        self._ensureIndexes()
        if self._activeTargetsDirty:
            self._orderedActiveTargets = sorted(
                self.activeTargets, key=lambda tid: self._targetOrder.get(tid, 0))
            self._activeTargetsDirty = False

        for targetId in list(self._orderedActiveTargets):
            attackers = self.objectDict.get(targetId)
            if attackers:
                self.air.battleMgr.updateTarget(targetId, attackers)
            else:
                if targetId in self.activeTargets:
                    self.activeTargets.pop(targetId, None)
                    self._activeTargetsDirty = True

        return task.cont

    def _ensureIndexes(self):
        missing = not hasattr(self, 'activeTargets') or not hasattr(self, 'attackerTargets') or \
            not hasattr(self, '_targetOrder') or not hasattr(self, '_nextTargetSeq') or \
            not hasattr(self, '_orderedActiveTargets') or not hasattr(self, '_activeTargetsDirty')
        if not hasattr(self, 'activeTargets'):
            self.activeTargets = {}
        if not hasattr(self, 'attackerTargets'):
            self.attackerTargets = {}
        if not hasattr(self, '_targetOrder'):
            self._targetOrder = {}
        if not hasattr(self, '_nextTargetSeq'):
            self._nextTargetSeq = 0
        if not hasattr(self, '_orderedActiveTargets'):
            self._orderedActiveTargets = []
        if not hasattr(self, '_activeTargetsDirty'):
            self._activeTargetsDirty = False
        if missing:
            for targetId, attackers in self.objectDict.items():
                if targetId not in self._targetOrder:
                    self._targetOrder[targetId] = self._nextTargetSeq
                    self._nextTargetSeq += 1
                if attackers:
                    self.activeTargets[targetId] = self._targetOrder[targetId]
                for attackerId in attackers:
                    self.attackerTargets.setdefault(attackerId, {})[targetId] = True
            self._activeTargetsDirty = True

    def startup(self):
        self.__updateTargetsTask = taskMgr.add(self.__updateTargets, self.uniqueName('update-targets-task'))

    def hasTarget(self, targetId):
        return targetId in self.objectDict

    def _discardAttackerTarget(self, attackerDoId, targetDoId):
        targets = self.attackerTargets.get(attackerDoId)
        if targets is not None:
            targets.pop(targetDoId, None)
            if not targets:
                self.attackerTargets.pop(attackerDoId, None)

    def addTarget(self, target):
        assert(target is not None)
        self._ensureIndexes()
        if target.doId in self.objectDict:
            return

        self.objectDict[target.doId] = []
        self._targetOrder[target.doId] = self._nextTargetSeq
        self._nextTargetSeq += 1

    def removeTarget(self, target):
        assert(target is not None)
        self._ensureIndexes()
        if target.doId not in self.objectDict:
            return

        # clear all of our previously targeted attackers
        attackerDoIds = self.objectDict[target.doId]
        for attackerDoId in list(attackerDoIds):
            attacker = self.air.doId2do.get(attackerDoId)
            if not attacker:
                # the attacker has since left the district
                attackerDoIds.remove(attackerDoId)
                self._discardAttackerTarget(attackerDoId, target.doId)
                continue

            self.removeAttacker(attacker, target)

        del self.objectDict[target.doId]
        self._targetOrder.pop(target.doId, None)
        if self.activeTargets.pop(target.doId, None) is not None:
            self._activeTargetsDirty = True

    def clearTarget(self, target):
        assert(target is not None)
        self._ensureIndexes()
        if target.doId not in self.objectDict:
            return

        attackerDoIds = self.objectDict[target.doId]
        for attackerDoId in list(attackerDoIds):
            attacker = self.air.doId2do.get(attackerDoId)
            if not attacker:
                # the attacker has since left the district
                attackerDoIds.remove(attackerDoId)
                self._discardAttackerTarget(attackerDoId, target.doId)
                continue

            self.removeAttacker(attacker, target)

        if not self.objectDict.get(target.doId) and self.activeTargets.pop(target.doId, None) is not None:
            self._activeTargetsDirty = True

    def hasAttacker(self, attackerId, targetId):
        if targetId not in self.objectDict:
            return False

        return attackerId in self.objectDict[targetId]

    def addAttacker(self, attacker, target):
        assert(attacker is not None)
        assert(target is not None)

        if target.doId not in self.objectDict:
            return

        attackers = self.objectDict[target.doId]
        if attacker.doId in attackers:
            return

        attackers.append(attacker.doId)
        self._ensureIndexes()
        if target.doId not in self.activeTargets:
            self.activeTargets[target.doId] = self._targetOrder.get(target.doId, 0)
            self._activeTargetsDirty = True
        self.attackerTargets.setdefault(attacker.doId, {})[target.doId] = True

        # enemies being attacked join the battle, players being attacked by
        # another player decide for themselves when to draw their weapon...
        if getattr(target, 'isNpc', True) and len(attackers) == 1 and not target.currentTarget and \
                target.gameFSM.state != 'Battle':
            target.b_setGameState('Battle')

        attacker.b_setCurrentTarget(target.doId)

    def removeAttacker(self, attacker, target):
        assert(attacker is not None)
        assert(target is not None)

        if target.doId not in self.objectDict:
            return

        attackers = self.objectDict[target.doId]
        if attacker.doId not in attackers:
            return

        attackers.remove(attacker.doId)
        self._ensureIndexes()
        targets = self.attackerTargets.get(attacker.doId)
        if targets:
            targets.pop(target.doId, None)
            if not targets:
                self.attackerTargets.pop(attacker.doId, None)
        self.air.battleMgr.clearAttacker(target, attacker)
        attacker.b_setCurrentTarget(0)
        if not self.objectDict.get(target.doId) and self.activeTargets.pop(target.doId, None) is not None:
            self._activeTargetsDirty = True

    def clearAttacker(self, attacker):
        assert(attacker is not None)

        # removes attacker from all targets and clears the attacker
        # entirely from the target manager
        self._ensureIndexes()
        targetIds = self.attackerTargets.pop(attacker.doId, {})
        for targetDoId in sorted(targetIds, key=lambda tid: self._targetOrder.get(tid, 0)):
            attackerDoIds = self.objectDict.get(targetDoId)
            if not attackerDoIds or attacker.doId not in attackerDoIds:
                continue

            attackerDoIds.remove(attacker.doId)
            target = self.air.doId2do.get(targetDoId)
            if target:
                self.air.battleMgr.clearAttacker(target, attacker)
            if not attackerDoIds and self.activeTargets.pop(targetDoId, None) is not None:
                self._activeTargetsDirty = True

        attacker.b_setCurrentTarget(0)

    def getAttackers(self, targetDoId):
        return self.objectDict.get(targetDoId)

    def getTargetSwitchType(self):
        targetSwitchTypes = [
            EnemyGlobals.TARGET_SWITCH_TYPE_RANDOM,
            EnemyGlobals.TARGET_SWITCH_TYPE_DAMAGE,
            EnemyGlobals.TARGET_SWITCH_TYPE_LOW_LVL,
            EnemyGlobals.TARGET_SWITCH_TYPE_HIGH_LVL]

        return random.choice(targetSwitchTypes)

    def findTargetableObject(self, targetDoId):
        if targetDoId not in self.objectDict:
            return None

        attackers = self.objectDict.get(targetDoId)
        if not attackers:
            return None

        # if there is a single attacker attacking us, don't bother trying
        # to select an attacker target from switch type...
        if len(attackers) == 1:
            return attackers[0]

        targetSwitchType = self.getTargetSwitchType()
        if targetSwitchType == EnemyGlobals.TARGET_SWITCH_TYPE_RANDOM:
            return random.choice(attackers)
        elif targetSwitchType == EnemyGlobals.TARGET_SWITCH_TYPE_DAMAGE:
            # the target's combo diary records the recent attacks of every attacker...
            target = self.air.doId2do.get(targetDoId)
            comboDiary = getattr(target, 'comboDiary', None)

            weights = {}
            for attackTargetDoId in list(attackers):
                attacker = self.air.doId2do.get(attackTargetDoId)
                if not attacker:
                    continue

                totalDamageDone = 0
                recordedAttacks = comboDiary.getCombos(attacker.doId) if comboDiary else []
                for recordedAttack in list(recordedAttacks):
                    totalDamageDone += recordedAttack[2]

                weights[attackTargetDoId] = totalDamageDone

            # none of our attackers are on this district anymore...
            if not weights:
                return None

            return max(weights, key=weights.get)
        elif targetSwitchType == EnemyGlobals.TARGET_SWITCH_TYPE_LOW_LVL:
            weights = {}
            for attackTargetDoId in list(attackers):
                attacker = self.air.doId2do.get(attackTargetDoId)
                if not attacker:
                    continue

                weights[attackTargetDoId] = attacker.getLevel()

            # none of our attackers are on this district anymore...
            if not weights:
                return None

            return min(weights, key=weights.get)
        elif targetSwitchType == EnemyGlobals.TARGET_SWITCH_TYPE_HIGH_LVL:
            weights = {}
            for attackTargetDoId in list(attackers):
                attacker = self.air.doId2do.get(attackTargetDoId)
                if not attacker:
                    continue

                weights[attackTargetDoId] = attacker.getLevel()

            # none of our attackers are on this district anymore...
            if not weights:
                return None

            return max(weights, key=weights.get)

        return None

    def getAttackers(self, targetId):
        return self.objectDict.get(targetId, [])

    def hasProjectile(self, avatarId, skillId, ammoSkillId):
        #assert(WeaponGlobals.isProjectileSkill(skillId, ammoSkillId))
        projectiles = self.projectiles.get(avatarId)
        if not projectiles:
            return False

        for projectile in projectiles:
            if projectile[0] != skillId or projectile[1] != ammoSkillId:
                continue

            return True

        return False

    def addProjectile(self, avatarId, skillId, ammoSkillId, timestamp):
        #assert(WeaponGlobals.isProjectileSkill(skillId, ammoSkillId))
        if self.hasProjectile(avatarId, skillId, ammoSkillId):
            return

        projectiles = self.projectiles.setdefault(avatarId, [])
        projectiles.append([skillId, ammoSkillId, timestamp])

    def removeProjectile(self, avatarId, skillId, ammoSkillId):
        #assert(WeaponGlobals.isProjectileSkill(skillId, ammoSkillId))
        if not self.hasProjectile(avatarId, skillId, ammoSkillId):
            return

        projectiles = self.projectiles.get(avatarId)
        for index in range(len(projectiles)):
            projectile = projectiles[index]

            if projectile[0] != skillId or projectile[1] != ammoSkillId:
                continue

            del projectiles[index]
            break

    def getProjectile(self, avatarId, skillId, ammoSkillId):
        #assert(WeaponGlobals.isProjectileSkill(skillId, ammoSkillId))
        projectiles = self.projectiles.get(avatarId)
        if not projectiles:
            return None

        for projectile in projectiles:
            if projectile[0] != skillId or projectile[1] != ammoSkillId:
                continue

            return projectile

        return None

    def delete(self):
        if self.__updateTargetsTask:
            taskMgr.remove(self.__updateTargetsTask)
            self.__updateTargetsTask = None

        DistributedObjectAI.delete(self)
        TargetManagerBase.delete(self)
