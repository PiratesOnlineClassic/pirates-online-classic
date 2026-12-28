import random

from panda3d.core import *

from direct.distributed.ClockDelta import *
from direct.showbase import PythonUtil
from direct.directnotify.DirectNotifyGlobal import directNotify
from direct.distributed.GridParent import GridParent

from pirates.battle import EnemyGlobals
from pirates.pirate.BattleAvatarGameFSMAI import BattleAvatarGameFSMAI
from pirates.movement import MotionFSM
from pirates.battle import WeaponGlobals
from pirates.battle.EnemySkills import EnemySkills
from pirates.pirate import AvatarTypes
from pirates.uberdog.UberDogGlobals import InventoryType


class BattleNPCGameFSMAI(BattleAvatarGameFSMAI):
    notify = directNotify.newCategory('BattleNPCGameFSMAI')

    # how fast npcs walk between the movement nodes of their patrol route
    WAYPOINT_WALK_SPEED = 8.0

    # how long a stunned enemy waits before trying to attack again
    StunnedAttackDelay = 0.5

    # how long until an enemy that had no attack to make looks for an opening again
    AttackRetryDelay = 0.5

    # the seconds an enemy takes between attacks, plus up to as many again,
    # see EnemyGlobals.getAttackDelay...
    BaseAttackDelay = (2, 2)

    # how fast an npc runs after it's target and back to it's post. players run at
    # PiratesGlobals.ToonForwardSpeed so that they can get away from a fight, the
    # client plays the run animation from MotionFSM.NPC_RUN_CUTOFF upwards...
    RunSpeed = ConfigVariableDouble('enemy-run-speed', 20.0)

    # how long a chasing npc runs before looking where it's target has got to,
    # any longer and it would run well past someone charging at it
    ChaseStepDuration = 0.5

    # the longest an enemy that only knows slow to recharge skills stands about
    # before it uses one of them anyway, some only know a single skill...
    MaxAttackWait = 10.0

    # when we last and may next attack and when each of our skills will have recharged
    _lastAttackTime = 0.0
    _nextAttackTime = 0.0
    _skillReadyTimes = None

    # whether we've had our say to the target we're fighting
    _hasTaunted = False

    # whether this fight has already been called to the attention of those around us
    _calledForHelp = False

    # idle enemies wander around their spawn node (at least this far) as well
    WantIdleWander = ConfigVariableBool('want-idle-enemy-wander', True)
    IdleWanderRadius = ConfigVariableDouble('idle-enemy-wander-radius', 6.0)

    def __init__(self, air, avatar):
        BattleAvatarGameFSMAI.__init__(self, air, avatar)

        self.__movementInterval = None
        self.__pausedTask = None
        self.__updateBattleStateTask = None
        self.__nextAttackTask = None
        self.__chaseTargetTask = None
        self.__attackChaseTask = None
        self.__returnToSpawnTask = None
        self.__mojoRegenTask = None

        # the targets our voodoo weapon has attuned to
        self.attunedTargetIds = []

        # the movement node we are currently at on our patrol route,
        # None when we are at our spawn node...
        self.__waypointUid = None
        self.__waypointData = None
        self.__lastWaypointUid = None
        # A selected waypoint is not reached until its walk completes.
        self.__pendingWaypoint = None
        self.__walkingRoute = False

        # where we left our patrol route to fight, when we were walking one
        self.__routeOrigin = None

        # update our game state as we change it
        self.setBroadcastStateChanges(True)
        self.accept(self.getStateChangeEvent(), self.__updateGameState)

    def __updateGameState(self):
        self.avatar.d_setGameState(self.getCurrentOrNextState())

    def getPatrolRadius(self):
        return float(self.avatar.spawnNode.objectData.get('Patrol Radius', 1.0))

    def canWander(self):
        # whether we wander around our spawn node while idle, see DistributedBattleNPCAI.canWander
        if not self.WantIdleWander.getValue():
            return False

        canWander = getattr(self.avatar, 'canWander', None)
        return bool(canWander and canWander())

    def getPatrolNodeData(self):
        # the pause properties come from the node we're currently standing at,
        # which is either our spawn node or a movement node on our patrol route...
        if self.__waypointData is not None:
            return self.__waypointData

        return self.avatar.spawnNode.objectData

    def getPauseChance(self):
        return float(self.getPatrolNodeData().get('Pause Chance', 100.0))

    def getPauseDuration(self):
        # movement nodes use the level editor's default pause duration
        defaultDuration = 30.0 if self.__waypointData is not None else 15.0
        return float(self.getPatrolNodeData().get('Pause Duration', defaultDuration))

    def getNextPauseDuration(self):
        if random.random() * 100.0 >= self.getPauseChance():
            return 0

        return random.uniform(1.0, max(self.getPauseDuration(), 1.0))

    def resetWaypoint(self):
        self.__waypointUid = None
        self.__waypointData = None
        self.__lastWaypointUid = None
        self.__pendingWaypoint = None

    def getNextWaypoint(self):
        spawnNode = self.avatar.getSpawnNode()
        if not spawnNode or not hasattr(spawnNode, 'getLinkedWaypoints'):
            return None

        if self.__pendingWaypoint is not None:
            return self.__pendingWaypoint[2]

        linkedWaypoints = spawnNode.getLinkedWaypoints(self.__waypointUid)
        if not linkedWaypoints:
            return None

        # don't turn back the way we came unless we've reached a dead end
        choices = [waypoint for waypoint in linkedWaypoints if waypoint[0] != self.__lastWaypointUid]
        waypointUid, waypointData = random.choice(choices or linkedWaypoints)
        waypointPos = spawnNode.getWaypointPos(waypointUid, waypointData)
        self.__pendingWaypoint = (waypointUid, waypointData, Point3(*waypointPos))
        return self.__pendingWaypoint[2]

    def _arriveAtWaypoint(self):
        if self.__pendingWaypoint is None:
            return

        waypointUid, waypointData, _ = self.__pendingWaypoint
        self.__pendingWaypoint = None
        spawnNode = self.avatar.getSpawnNode()
        previousWaypointUid = self.__waypointUid or spawnNode.objKey
        if waypointUid == spawnNode.objKey:
            self.__waypointUid = None
            self.__waypointData = None
        else:
            self.__waypointUid = waypointUid
            self.__waypointData = waypointData

        self.__lastWaypointUid = previousWaypointUid

    # how close an npc walks up to it's target, as a part of it's weapon's reach,
    # so that the npcs fighting someone stand around them rather than on them...
    ChaseReachRatio = 0.75
    MinChaseReach = 2.0

    def getAttackRange(self):
        ranges = [self.air.battleMgr.getModifiedAttackRange(self.avatar, skillId, 0)
            for skillId in self.getUsableSkills()]
        ranges = [attackRange for attackRange in ranges if attackRange and attackRange != WeaponGlobals.INF_RANGE]
        return min(ranges) if ranges else 0

    def getGuardRadius(self):
        # guards (on a ship's deck) hold their post, stepping no further than
        # this from it to fight someone (see TreasureMapBlackPearlAI.NavyGuardPost)...
        spawnNode = self.avatar.getSpawnNode()
        objectData = getattr(spawnNode, 'objectData', None) or {}
        return objectData.get('Guard Radius')

    def getChasePoint(self, attackTarget):
        # the target's position is relative to it's parent, an npc standing on a ship's
        # deck (not on a cartesian grid) is kept relative to the same parent object...
        frame = attackTarget.getParent()
        if frame.isEmpty() or self.avatar.getParent().isEmpty():
            frame = None

        targetPos = attackTarget.getPos()
        ourPos = self.avatar.getPos(frame) if frame is not None else self.avatar.getPos()

        # walk up to within reach along the way we're coming in,
        # not onto the very spot the target is standing on...
        reach = max(self.getAttackRange() * self.ChaseReachRatio, self.MinChaseReach)
        approach = ourPos - targetPos
        approach.setZ(0)
        if approach.length() > reach:
            approach.normalize()
            chasePoint = targetPos + approach * reach
        else:
            chasePoint = Point3(ourPos)

        guardRadius = self.getGuardRadius()
        if guardRadius:
            post = self.getPatrolOrigin()
            fromPost = chasePoint - post
            fromPost.setZ(0)
            if fromPost.length() > guardRadius:
                fromPost.normalize()
                chasePoint = post + fromPost * guardRadius
                chasePoint.setZ(targetPos[2])

        return chasePoint

    def shouldFollowTarget(self, attackTarget):
        if not attackTarget:
            return False

        # close in until the target is within reach of our weapon...
        distance = self.avatar.getDistance(attackTarget)
        if distance <= (self.getAttackRange() or EnemyGlobals.INSTANT_AGGRO_RADIUS_DEFAULT / 2):
            return False

        # ...unless there is no ground left to gain, a guard that has stepped as far
        # from it's post as it may holds it's ground until the target comes closer
        frame = attackTarget.getParent()
        if frame.isEmpty() or self.avatar.getParent().isEmpty():
            ourPos = self.avatar.getPos()
        else:
            ourPos = self.avatar.getPos(frame)

        return (self.getChasePoint(attackTarget) - ourPos).length() > 1.0

    def getPointInRadius(self, cx, cy, cz, radius):
        x = random.uniform(cx - radius, cx + radius)
        y = random.uniform(cy - radius, cy + radius)
        return Point3(x, y, cz)

    def getPatrolPoint(self, minRadius=0.0):
        parentObj = self.avatar.getParentObj()
        if not parentObj:
            return None

        # npcs with a patrol route walk along the movement nodes linked
        # to their spawn node, rather than around their spawn node...
        waypointPos = self.getNextWaypoint()
        self.__walkingRoute = waypointPos is not None
        if self.__walkingRoute:
            return Point3(*waypointPos)

        patrolRadius = self.getPatrolRadius()
        if patrolRadius == 0.0:
            return None

        patrolRadius = max(patrolRadius, minRadius)

        sx, sy, sz = self.avatar.getSpawnPos()
        return self.getPointInRadius(sx, sy, sz, patrolRadius)

    def getWalkToPointDoneName(self):
        return self.avatar.uniqueName('walkToPoint-done')

    def getWalkToPointPausedName(self):
        return self.avatar.uniqueName('walkToPoint-paused')

    def getWalkToPointChaseName(self):
        return self.avatar.uniqueName('walkToPoint-attack-chase')

    def getUpdateBattleStateTaskName(self):
        return self.avatar.taskName('update-battle-state')

    def getNextAttackTaskName(self):
        return self.avatar.taskName('next-attack')

    def getChaseTargetTaskName(self):
        return self.avatar.taskName('chase-target')

    def getReturnToSpawnTaskName(self):
        return self.avatar.taskName('return-to-spawn')

    def getMojoRegenTaskName(self):
        return self.avatar.taskName('mojo-regen')

    def getBattleTime(self):
        return globalClock.getFrameTime()

    def getAttackInterval(self, skillId):
        # grenades are paced by the skill they're thrown with, not by their ammo...
        pacingSkillId = skillId
        if WeaponGlobals.getAttackClass(skillId) == WeaponGlobals.AC_GRENADE:
            pacingSkillId = InventoryType.GrenadeThrow

        delay = EnemyGlobals.getAttackDelay(pacingSkillId, self.BaseAttackDelay)

        # never cut an attack's animation short
        return max(delay, WeaponGlobals.getAnimTime(skillId))

    def getReadySkills(self, skillList):
        now = self.getBattleTime()
        readyTimes = self._skillReadyTimes or {}
        readySkills = [skillId for skillId in skillList if now >= readyTimes.get(skillId, 0.0)]
        if not readySkills and skillList and now - self._lastAttackTime >= self.MaxAttackWait:
            # we've waited long enough, use whichever skill recharges first
            return [min(skillList, key=lambda skillId: readyTimes.get(skillId, 0.0))]

        return readySkills

    def startSkillRecharge(self, skillId):
        if self._skillReadyTimes is None:
            self._skillReadyTimes = {}

        self._skillReadyTimes[skillId] = self.getBattleTime() + WeaponGlobals.getAttackRechargeTime(skillId)

    def resetCombat(self):
        # the next fight starts afresh
        self._lastAttackTime = 0.0
        self._nextAttackTime = 0.0
        self._skillReadyTimes = None
        self._hasTaunted = False
        self._calledForHelp = False

    def getTaunter(self):
        # taunting an enemy pulls it's aggression (see PLocalizer.SkillDescriptions),
        # it goes after whoever taunted it last for as long as the taunt holds...
        if WeaponGlobals.C_TAUNT not in self.avatar.getSkillEffectIds():
            return None

        for attackerDoId in reversed(self.avatar.getSkillEffectAttackers(WeaponGlobals.C_TAUNT)):
            attacker = self.air.doId2do.get(attackerDoId)
            if attacker and self.avatar.isTargetValid(attacker):
                return attacker

        return None

    def switchToTaunter(self):
        taunter = self.getTaunter()
        if taunter is None or taunter is self.avatar.currentTarget:
            return False

        self.avatar.b_setCurrentTarget(taunter.doId)

        # a voodoo doll follows us over to our new target
        if self.attunedTargetIds:
            self.unattuneTargets()
            self.attuneTarget(taunter)

        return True

    def callForHelp(self):
        # as we get into a fight with a pirate, those around us may join in
        target = self.avatar.currentTarget
        manager = getattr(self.air, 'npcFactionBattleMgr', None)
        if not manager or self._calledForHelp or getattr(target, 'isNpc', True):
            return

        self._calledForHelp = True
        manager.callForHelp(self.avatar, target)

    def joinFight(self, target):
        # we're answering another's call, we don't call for help of our own
        self._calledForHelp = True
        self.avatar.handleClientAggro(target)

    def teamTalk(self, target):
        # enemies ganging up on a pirate now and then crow about it
        manager = getattr(self.air, 'npcFactionBattleMgr', None)
        if not manager or getattr(target, 'isNpc', True) or random.random() * 100.0 >= EnemyGlobals.TEAMTALK_PROB:
            return

        if manager.countGang(target) > 1:
            self.avatar.d_setChat(self.avatar.getTeamTalkPhrase())

    def getNewAttackTarget(self):
        attackTargetDoId = self.air.targetMgr.findTargetableObject(self.avatar.doId)
        if not attackTargetDoId:
            return None

        return self.air.doId2do.get(attackTargetDoId)

    def findNewAttackTarget(self):
        # remove any attackers that are no longer valid (dead or logged out)
        # then attempt to switch over to one of our remaining attackers...
        for attackerDoId in list(self.air.targetMgr.getAttackers(self.avatar.doId)):
            attacker = self.air.doId2do.get(attackerDoId)
            if attacker and not self.avatar.isTargetValid(attacker):
                self.air.targetMgr.removeAttacker(attacker, self.avatar)

        attackTarget = self.getTaunter() or self.getNewAttackTarget()
        if not attackTarget or not self.avatar.isTargetValid(attackTarget):
            # nobody is attacking us, set upon any rival enemies around us instead...
            attackTarget = self.findRivalTarget()

        if not attackTarget or not self.avatar.isTargetValid(attackTarget):
            self.avatar.b_setCurrentTarget(0)
            return None

        self.avatar.b_setCurrentTarget(attackTarget.doId)
        return attackTarget

    def findRivalTarget(self):
        factionBattleMgr = getattr(self.air, 'npcFactionBattleMgr', None)
        if not factionBattleMgr:
            return None

        return factionBattleMgr.findRivalFor(self.avatar)

    def getPatrolOrigin(self):
        if self.__routeOrigin is not None:
            return self.__routeOrigin

        return Point3(*self.avatar.getSpawnPos())

    def rememberPatrolOrigin(self):
        # npcs walking a patrol route may be far away from their spawn node when
        # they get into a fight, they fight around and return to where they left
        # their route instead of their spawn node...
        if self.__routeOrigin is not None or not self.__walkingRoute:
            return

        parentObj = self.avatar.getParentObj()
        if parentObj:
            self.__routeOrigin = self.avatar.getPos(parentObj)

    def getDistFromSpawnNode(self):
        parentObj = self.avatar.getParentObj()
        if isinstance(parentObj, NodePath) and isinstance(self.avatar, NodePath) and \
                parentObj.isAncestorOf(self.avatar):
            return (self.avatar.getPos(parentObj) - self.getPatrolOrigin()).length()

        spawnNodeNP = NodePath('spawnNode-%d' % self.avatar.doId)
        spawnNodeNP.setPos(*self.getPatrolOrigin())
        return self.avatar.getDistance(spawnNodeNP)

    def _drawWeapon(self):
        if not self.avatar.isWeaponDrawn:
            self.avatar.b_setCurrentWeapon(self.avatar.currentWeaponId, 1)

    def _putAwayWeapon(self):
        self.avatar.b_setCurrentWeapon(self.avatar.currentWeaponId, 0)

    def __mojoRegen(self, task):
        currentMojo = self.avatar.getMojo()
        maxMojo = self.avatar.getMaxMojo()
        if currentMojo >= maxMojo:
            return task.again

        mojoRegen = 2 #TODO: constant?
        self.avatar.b_setMojo(min(currentMojo + mojoRegen, maxMojo))
        return task.again

    def getAttackSkills(self):
        return EnemyGlobals.getBaseSkills(self.avatar.avatarType)[EnemyGlobals.SKILL_INDEX]

    def getUsableSkills(self):
        # some enemies know the skills of more than one weapon, but they only ever
        # hold one of them. the skills of the other weapons would never land...
        skillList = self.getAttackSkills()
        weaponId = self.avatar.currentWeaponId
        repId = WeaponGlobals.getRepId(weaponId)
        usableSkills = [skillId for skillId in skillList if WeaponGlobals.isValidSkill(skillId, weaponId, repId)]
        return usableSkills or skillList

    def getSkillsInRange(self, attackTarget, skillList):
        return [skillId for skillId in skillList
            if self.air.battleMgr.getTargetInRange(self.avatar, attackTarget, skillId, 0)]

    def _chooseNextAttack(self, task):
        if self.avatar.getHp()[0] <= 0 or self.getCurrentOrNextState() not in ('AttackChase', 'Battle'):
            return task.done

        # our target may have died or left the district since our last
        # attack, find someone else to fight or give up the battle...
        if not self.avatar.isTargetValid(self.avatar.currentTarget):
            if not self.findNewAttackTarget():
                self.demand('BreakCombat')
                return task.done

        self.switchToTaunter()
        return self._attackTarget(task, self.avatar.currentTarget)

    def _attackTarget(self, task, target):
        # stunned enemies cannot attack until the stun wears off...
        if WeaponGlobals.C_STUN in self.avatar.getSkillEffectIds():
            task.setDelay(self.StunnedAttackDelay)
            return task.again

        # Choose only skills that can reach the target; a shorter skill must not
        # prevent another available attack while we wait or chase. Skills that
        # are still recharging have to wait their turn...
        skillList = self.getReadySkills(self.getSkillsInRange(target, self.getUsableSkills()))
        if not skillList:
            task.setDelay(self.AttackRetryDelay)
            return task.again

        skillId = random.choice(skillList)

        # enemy skills only hit our current target, we must not send our list
        # of attackers here otherwise every client will play hit effects on them
        areaIdList = []
        timestamp = globalClockDelta.getRealNetworkTime(bits=16)
        self.avatar.useTargetedSkill(self.avatar, target, skillId, 0, areaIdList, timestamp, self.avatar.getPos(), 0)

        self.teamTalk(target)

        # once the enemy has completed it's attack, select another
        # attack until this loop is broken...
        delay = self.getAttackInterval(skillId)
        self.startSkillRecharge(skillId)
        self._lastAttackTime = self.getBattleTime()
        self._nextAttackTime = self._lastAttackTime + delay

        # update our task delay
        task.setDelay(delay)
        return task.again

    def beginAttackingTarget(self):
        # a fight that carries on (chasing then standing to fight) keeps it's
        # rhythm, rather than winding up all over again every time we move...
        now = self.getBattleTime()
        if not self._nextAttackTime:
            self._nextAttackTime = now + WeaponGlobals.SHORT_DELAY

        delay = max(self._nextAttackTime - now, self.AttackRetryDelay)
        self.__nextAttackTask = taskMgr.doMethodLater(delay, self._chooseNextAttack, self.getNextAttackTaskName())

    def stopAttackingTarget(self):
        if self.__nextAttackTask:
            taskMgr.remove(self.__nextAttackTask)
            self.__nextAttackTask = None

    def _chaseTarget(self, task):
        self.findNextWalkToPoint()
        return task.done

    def beginChasingTarget(self):
        # we setup a task for this because we do not want to block
        # the state call with an infinite recursive loop...
        self.__chaseTargetTask = taskMgr.add(self._chaseTarget, self.getChaseTargetTaskName())

    def _returnToSpawn(self, task):
        self.walkToPoint(self.getPatrolOrigin(), walkSpeed=self.RunSpeed.getValue())
        return task.done

    def doReturnToSpawn(self):
        # we setup a task for this because we do not want to block
        # the state call with an infinite recursive loop...
        self.__returnToSpawnTask = taskMgr.add(self._returnToSpawn, self.getReturnToSpawnTaskName())

    def findNextWalkToPoint(self):
        state = self.getCurrentOrNextState()
        if state == 'Idle' and not self.canWander():
            return

        if state in ('Patrol', 'Walk', 'Idle'):
            # the idle enemies' spawn nodes mostly keep the level editor's tiny default radius...
            minRadius = self.IdleWanderRadius.getValue() if state == 'Idle' else 0.0
            patrolPoint = self.getPatrolPoint(minRadius)
            if not patrolPoint and state == 'Idle':
                # idle enemies stay put when there is nowhere to wander to
                return

            if not patrolPoint:
                self.notify.warning('Could not find patrol point for NPC with doId: %d' % self.avatar.doId)

                # since we couldn't find an attack target, we cannot just do nothing;
                # instead let's just set our current state to our starting state.
                self.demand(self.avatar.getStartState())
                return

            # we may pause at our current node before walking on to the next one
            pauseDuration = self.getNextPauseDuration()

            walkSpeed = self.WAYPOINT_WALK_SPEED if self.__walkingRoute else None
            self.__pausedTask = taskMgr.doMethodLater(pauseDuration, self.walkToPoint, self.getWalkToPointPausedName(),
                extraArgs=[patrolPoint, None, walkSpeed], appendTask=False)
        elif state == 'AttackChase':
            currentTarget = self.avatar.currentTarget
            if not self.avatar.isTargetValid(currentTarget):
                self.demand('BreakCombat')
                return

            spawnNodeDistance = self.getDistFromSpawnNode()
            if spawnNodeDistance > EnemyGlobals.AGGRO_RADIUS_TOLERANCE:
                # we've went too far away from our spawn node, walk us back to our spawn node,
                # then set our default state and wait for a new battle...
                self.request('BreakCombat')
                return

            # One interval or delayed retry owns the chase leg at a time.
            if self.__movementInterval is not None:
                return

            shouldFollowTarget = self.shouldFollowTarget(currentTarget)
            if not shouldFollowTarget:
                # we've arrived at the walk point and the attacker hasn't gone
                # outside our aggro radius, let's begin attacking the avatar...
                self.request('Battle')
                return

            if self.__attackChaseTask is not None:
                return

            # the next step of a chase follows on from the last without stopping
            self.__attackChaseTask = taskMgr.doMethodLater(0, self._walkToPoint,
                                                                self.getWalkToPointChaseName(),
                                                                extraArgs=[currentTarget],
                                                                appendTask=False)

        elif state == 'BreakCombat':
            self.request(self.avatar.getStartState())

    # how much longer a slowed enemy takes to walk anywhere
    SlowedWalkModifier = 2.0

    def isMovementHeld(self):
        # stunned and shackled enemies are rooted in place until the effect wears off...
        skillEffectIds = self.avatar.getSkillEffectIds()
        return WeaponGlobals.C_STUN in skillEffectIds or WeaponGlobals.C_HOLD in skillEffectIds

    def _walkToPoint(self, currentTarget):
        self.__attackChaseTask = None
        if self.getCurrentOrNextState() != 'AttackChase':
            return

        if currentTarget is not self.avatar.currentTarget or not self.avatar.isTargetValid(currentTarget):
            self.findNextWalkToPoint()
            return

        if self.isMovementHeld():
            self.__attackChaseTask = taskMgr.doMethodLater(self.StunnedAttackDelay, self._walkToPoint,
                self.getWalkToPointChaseName(), extraArgs=[currentTarget], appendTask=False)

            return

        self.walkToPoint(self.getChasePoint(currentTarget), currentTarget.getParent(),
            self.RunSpeed.getValue(), self.ChaseStepDuration)

    def _walkToPointDone(self):
        self.__movementInterval = None
        if self.getCurrentOrNextState() in ('Patrol', 'Walk', 'Idle') and self.__walkingRoute:
            self._arriveAtWaypoint()

        self.findNextWalkToPoint()

    def walkToPoint(self, walkPoint, parent=None, walkSpeed=None, maxDuration=None):
        if self.avatar.getParent().isEmpty():
            # an npc that isn't on a cartesian grid (standing on a ship's deck) is kept
            # relative to it's parent object, as is anyone it is fighting there...
            parent = None
        elif not parent or parent.isEmpty():
            parent = self.avatar.getParentObj()

        # a chasing npc only runs part of the way before looking again, the
        # last step up to it's target may be a very short one...
        minDuration = MotionFSM.WALK_CUTOFF * 2
        if maxDuration:
            minDuration = 0.1
            startPos = self.avatar.getPos(parent) if parent is not None else self.avatar.getPos()
            step = Point3(*walkPoint) - startPos
            stepDistance = walkSpeed * maxDuration
            if step.length() > stepDistance:
                step *= stepDistance / step.length()
                walkPoint = startPos + step

        # setup a node applying the walkPoint relative to the parent
        # parameter provided by this function, this allows us to properly
        # face towards the correct location even across the cartesian grid...
        walkPointNode = NodePath('walkPoint-%d' % self.avatar.doId)
        if parent is not None:
            walkPointNode.setPos(parent, walkPoint)
        else:
            walkPointNode.setPos(walkPoint)

        self.avatar.lookAt(walkPointNode)

        self.acceptOnce(self.getWalkToPointDoneName(), self._walkToPointDone)

        # walks with a speed take as long as the distance requires, otherwise
        # we're only walking a short distance around our spawn node...
        walkDuration = minDuration
        if walkSpeed:
            walkDuration = max(self.avatar.getDistance(walkPointNode) / walkSpeed, minDuration)

        if WeaponGlobals.C_SLOW in self.avatar.getSkillEffectIds():
            walkDuration *= self.SlowedWalkModifier

        self.__movementInterval = self.avatar.posInterval(walkDuration, walkPoint, other=parent)
        self.__movementInterval.setDoneEvent(self.getWalkToPointDoneName())
        self.__movementInterval.start()

        # broadcast the walk until we come to rest again:
        self.avatar.kickPosHprBroadcast()

    def _stopMovement(self):
        # stop walking where we currently are; we do not finish the interval
        # since that would warp us to the end point and send the done event
        # while we are in the middle of a state transition...
        self.ignore(self.getWalkToPointDoneName())
        if self.__movementInterval:
            self.__movementInterval.pause()
            self.__movementInterval = None

        if self.__pausedTask:
            taskMgr.remove(self.__pausedTask)
            self.__pausedTask = None

        if self.__attackChaseTask:
            taskMgr.remove(self.__attackChaseTask)
            self.__attackChaseTask = None

    def enterOff(self):
        pass

    def exitOff(self):
        pass

    def enterIdle(self):
        self.findNextWalkToPoint()

    def filterIdle(self, request, args=[]):
        # the monkey cannot attack anyone, as it does not have a weapon or skills;
        # with this in mind we can argue the monkey will never leave Idle state.
        if self.avatar.avatarType == AvatarTypes.Monkey:
            return None

        return self.defaultFilter(request, args)

    def exitIdle(self):
        self._stopMovement()

    def enterPatrol(self, *args, **kwargs):
        self.findNextWalkToPoint()

    def exitPatrol(self):
        self._stopMovement()

    def enterWalk(self):
        self.findNextWalkToPoint()

    def exitWalk(self):
        self._stopMovement()

    def __updateBattleState(self, task):
        currentTarget = self.avatar.currentTarget
        if not self.avatar.isTargetValid(currentTarget):
            currentTarget = self.findNewAttackTarget()
            if currentTarget and self.getCurrentOrNextState() == 'AttackChase':
                self._stopMovement()
        elif self.switchToTaunter():
            currentTarget = self.avatar.currentTarget
            if self.getCurrentOrNextState() == 'AttackChase':
                self._stopMovement()

        if not currentTarget:
            self.demand('BreakCombat')
            return task.done

        state = self.getCurrentOrNextState()
        if state == 'AttackChase':
            if self.isMovementHeld() and self.__movementInterval is not None:
                self._stopMovement()
            if self.avatar.avatarType not in [AvatarTypes.FlyTrap, AvatarTypes.Monkey]:
                self.findNextWalkToPoint()
        elif state == 'Battle' and self.shouldFollowTarget(currentTarget) and \
                self.avatar.avatarType not in [AvatarTypes.FlyTrap, AvatarTypes.Monkey]:
            self.request('AttackChase')
            return task.done

        # check to see if the target goes out of range of us,
        # this is mostly useful for fly traps (which don't move).
        distanceFromTarget = self.avatar.getDistance(currentTarget)
        if distanceFromTarget > EnemyGlobals.AGGRO_RADIUS_TOLERANCE:
            # the player has went too far away, walk us back to our spawn node,
            # then set our default state and wait for a new battle...
            self.request('BreakCombat')
            return task.done

        return task.cont

    def enterAmbush(self):
        pass

    def exitAmbush(self):
        pass

    def enterBattle(self):
        manager = getattr(self.air, 'npcFactionBattleMgr', None)
        if manager is not None:
            manager.addFightingNPC(self.avatar)
        self.rememberPatrolOrigin()
        if not self.avatar.isTargetValid(self.avatar.currentTarget):
            if not self.findNewAttackTarget():
                # there is nobody left for us to fight...
                self.demand('BreakCombat')
                return

        self.avatar.startLookAt()

        # update our anim state
        self.avatar.b_setAnimSet('default')

        # draw our weapon
        self._drawWeapon()

        # attune if we have a voodoo weapon and start our regen task
        if WeaponGlobals.isVoodooWeapon(self.avatar.currentWeaponId):
            self.attuneTarget(self.avatar.currentTarget)
            self.__mojoRegenTask = taskMgr.doMethodLater(2, self.__mojoRegen, self.getMojoRegenTaskName())

        # start attacking our target
        self.beginAttackingTarget()
        self.__updateBattleStateTask = taskMgr.add(self.__updateBattleState, self.getUpdateBattleStateTaskName())
        self.callForHelp()

    def exitBattle(self):
        manager = getattr(self.air, 'npcFactionBattleMgr', None)
        if manager is not None:
            manager.removeFightingNPC(self.avatar)
        if self.__updateBattleStateTask:
            taskMgr.remove(self.__updateBattleStateTask)
            self.__updateBattleStateTask = None

        self.stopAttackingTarget()

        if self.__mojoRegenTask:
            taskMgr.remove(self.__mojoRegenTask)
            self.__mojoRegenTask = None

        # remove the attunes of our voodoo weapon, our current target may
        # no longer be the target we have attuned...
        self.unattuneTargets()

        self.avatar.stopLookAt()

    def attuneTarget(self, target):
        target.addSkillEffect(WeaponGlobals.C_ATTUNE, 0, self.avatar.doId)
        if target.doId not in self.attunedTargetIds:
            self.attunedTargetIds.append(target.doId)

    def unattuneTargets(self):
        for targetDoId in self.attunedTargetIds:
            target = self.air.doId2do.get(targetDoId)
            if target and hasattr(target, 'removeSkillEffect'):
                target.removeSkillEffect(WeaponGlobals.C_ATTUNE, self.avatar.doId)

        self.attunedTargetIds = []

    def enterAttackChase(self, *args, **kwargs):
        manager = getattr(self.air, 'npcFactionBattleMgr', None)
        if manager is not None:
            manager.addFightingNPC(self.avatar)
        self.rememberPatrolOrigin()
        assert(self.avatar.currentTarget is not None)
        self.avatar.startLookAt()
        if not self._hasTaunted:
            self._hasTaunted = True
            self.avatar.d_setChat(self.avatar.getTauntPhrase())

        # start attacking our target
        self.beginAttackingTarget()

        # start our regen task if we have a voodoo weapon
        if WeaponGlobals.isVoodooWeapon(self.avatar.currentWeaponId):
            self.__mojoRegenTask = taskMgr.doMethodLater(2, self.__mojoRegen, self.getMojoRegenTaskName())

        # begin following our target
        self.beginChasingTarget()
        self.__updateBattleStateTask = taskMgr.add(self.__updateBattleState, self.getUpdateBattleStateTaskName())

    def exitAttackChase(self):
        manager = getattr(self.air, 'npcFactionBattleMgr', None)
        if manager is not None:
            manager.removeFightingNPC(self.avatar)
        if self.__chaseTargetTask:
            taskMgr.remove(self.__chaseTargetTask)
            self.__chaseTargetTask = None

        self._stopMovement()

        if self.__updateBattleStateTask:
            taskMgr.remove(self.__updateBattleStateTask)
            self.__updateBattleStateTask = None

        if self.__nextAttackTask:
            taskMgr.remove(self.__nextAttackTask)
            self.__nextAttackTask = None

        if self.__mojoRegenTask:
            taskMgr.remove(self.__mojoRegenTask)
            self.__mojoRegenTask = None

        self.stopAttackingTarget()
        self.avatar.stopLookAt()

    def enterBreakCombat(self):
        self.resetCombat()
        self.avatar.b_setCurrentTarget(0)
        self.avatar.d_setChat(self.avatar.getBreakCombatPhrase())

        # put away our weapon
        self._putAwayWeapon()

        # clear our attackers from the target mgr
        self.air.targetMgr.clearTarget(self.avatar)

        # walk us back to our spawn point then set our default state,
        # or back to our patrol route if we left it to fight...
        if self.__routeOrigin is None:
            self.resetWaypoint()

        self.doReturnToSpawn()

    def filterBreakCombat(self, request, args=[]):
        if request == 'advance':
            return 'LandRoam'

        if request == 'Battle':
            return None

        return self.defaultFilter(request, args)

    def exitBreakCombat(self):
        self.__routeOrigin = None

        if self.__returnToSpawnTask:
            taskMgr.remove(self.__returnToSpawnTask)
            self.__returnToSpawnTask = None

        self._stopMovement()

        # update our anim state
        spawnNode = self.avatar.getSpawnNode()
        if spawnNode:
            self.avatar.b_setAnimSet(spawnNode.objectData.get('AnimSet', 'default'))

            # set the rotation of the avatar to be that of it's initial spawn constants
            if hasattr(spawnNode, 'getSpawnHpr'):
                self.avatar.setHpr(spawnNode.getSpawnHpr())
            else:
                self.avatar.setHpr(spawnNode.objectData.get('Hpr', (0, 0, 0)))

            self.avatar.kickPosHprBroadcast()

        # reset the avatar's mojo and health
        self.avatar.b_setHp(self.avatar.getMaxHp())
        self.avatar.b_setMojo(self.avatar.getMaxMojo())

    def enterDeath(self, *args, **kwargs):
        self.resetCombat()
        self.air.battleMgr.rewardAttackers(self.avatar)

        # now that our attackers have been rewarded, clear them from the
        # target mgr so that their skill diaries cannot be rewarded twice
        self.air.targetMgr.clearTarget(self.avatar)
        self.avatar.b_setCurrentTarget(0)

        spawnNode = self.avatar.getSpawnNode()
        if spawnNode:
            spawnNode.processDeath()

    def exitDeath(self):
        pass
