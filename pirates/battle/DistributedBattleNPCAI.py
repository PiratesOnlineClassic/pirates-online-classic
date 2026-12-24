import random

from direct.directnotify import DirectNotifyGlobal
from direct.distributed.ClockDelta import globalClockDelta
from direct.fsm.FSM import FSM

from pirates.battle.DistributedBattleAvatarAI import DistributedBattleAvatarAI
from pirates.movement.PosHprBroadcasterAI import PosHprBroadcasterAI
from pirates.pirate.BattleNPCGameFSMAI import BattleNPCGameFSMAI
from pirates.piratesbase import PLocalizer
from pirates.piratesbase import PiratesGlobals
from pirates.piratesbase import TeamUtils
from pirates.pirate import AvatarTypes
from pirates.battle import EnemyGlobals


class DistributedBattleNPCAI(PosHprBroadcasterAI, DistributedBattleAvatarAI):
    notify = DirectNotifyGlobal.directNotify.newCategory('DistributedBattleNPCAI')

    # any number of players may fight the same enemy at once...
    MULTIUSE = True

    def __init__(self, air):
        DistributedBattleAvatarAI.__init__(self, air)
        PosHprBroadcasterAI.__init__(self)

        self.name = ''
        self.spawnPos = [0, 0, 0]
        self.animSet = ''
        self.collisionMode = 0
        self.initZ = 0
        self.ambush = False
        self.vehicleDoId = 0

        self.spawnNode = None

    def createGameFSM(self):
        return BattleNPCGameFSMAI(self.air, self)

    def generate(self):
        DistributedBattleAvatarAI.generate(self)
        self.air.targetMgr.addTarget(self)

        factionBattleMgr = getattr(self.air, 'npcFactionBattleMgr', None)
        if factionBattleMgr:
            factionBattleMgr.addNPC(self)

    def handleRequestInteraction(self, avatar, interactType, instant):
        # the client targets an enemy with a hostile interaction request and
        # shows the red target disk while it is in use, denying the request
        # drops the enemy out of use and hides the disk mid fight...
        if interactType != PiratesGlobals.INTERACT_TYPE_HOSTILE:
            return self.DENY

        if self.hp <= 0 or not TeamUtils.damageAllowed(self, avatar):
            return self.DENY

        return self.ACCEPT

    def getMonsterDmg(self):
        return EnemyGlobals.getMonsterDmg(self.level)

    def setName(self, name):
        self.name = name

    def d_setName(self, name):
        self.sendUpdate('setName', [name])

    def b_setName(self, name):
        self.setName(name)
        self.d_setName(name)

    def getName(self):
        return self.name

    def setSpawnPos(self, spawnPos):
        (x, y, z) = spawnPos
        self.spawnPos = [x, y, z]

    def d_setSpawnPos(self, spawnPos):
        (x, y, z) = spawnPos
        self.sendUpdate('setSpawnPos', [x, y, z])

    def b_setSpawnPos(self, spawnPos):
        self.setSpawnPos(spawnPos)
        self.d_setSpawnPos(spawnPos)

    def getSpawnPos(self):
        return self.spawnPos

    def d_setSpawnIn(self):
        self.sendUpdate('setSpawnIn', [globalClockDelta.getRealNetworkTime(bits=32)])

    def setAmbush(self, ambush):
        self.ambush = ambush

    def d_setAmbush(self, ambush):
        self.sendUpdate('setAmbush', [ambush])

    def b_setAmbush(self, ambush):
        self.setAmbush(ambush)
        self.d_setAmbush(ambush)

    def getAmbush(self):
        return self.ambush

    def ambushIntroDone(self):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        # the ambush intro has finished playing on the client, spring
        # the ambush if the avatar is still close enough to us...
        if self.gameFSM.state != 'Ambush':
            return

        if not self.isTargetValid(avatar):
            return

        aggroRadius = max(self.getAggroRadius(), EnemyGlobals.INSTANT_AGGRO_RADIUS_DEFAULT)
        if self.getDistance(avatar) > aggroRadius:
            return

        self.handleClientAggro(avatar)

    def boardVehicle(self, vehicleDoId):
        self.vehicleDoId = vehicleDoId

    def d_boardVehicle(self, vehicleDoId):
        self.sendUpdate('boardVehicle', [vehicleDoId])

    def b_boardVehicle(self, vehicleDoId):
        self.boardVehicle(vehicleDoId)
        self.d_boardVehicle(vehicleDoId)

    def getVehicleDoId(self):
        return self.vehicleDoId

    def d_setChat(self, chatString, chatFlags=0):
        # enemies with nothing to say (see wantsToTalk) stay quiet...
        if not chatString:
            return

        self.sendUpdate('setChat', [chatString, chatFlags])

    def setAnimSet(self, animSet):
        self.animSet = animSet

    def d_setAnimSet(self, animSet):
        self.sendUpdate('setAnimSet', [animSet])

    def b_setAnimSet(self, animSet):
        self.setAnimSet(animSet)
        self.d_setAnimSet(animSet)

    def getAnimSet(self):
        return self.animSet

    def setCollisionMode(self, collisionMode):
        self.collisionMode = collisionMode

    def d_setCollisionMode(self, collisionMode):
        self.sendUpdate('setCollisionMode', [collisionMode])

    def b_setCollisionMode(self, collisionMode):
        self.setCollisionMode(collisionMode)
        self.d_setCollisionMode(collisionMode)

    def getCollisionMode(self):
        return self.collisionMode

    def setInitZ(self, initZ):
        self.initZ = initZ

    def d_setInitZ(self, initZ):
        self.sendUpdate('setInitZ', [initZ])

    def b_setInitZ(self, initZ):
        self.setInitZ(initZ)
        self.d_setInitZ(initZ)

    def getInitZ(self):
        return self.initZ

    def canWander(self):
        # enemies that aren't patrolling wander around their spawn point while idle,
        # unless they were placed to sit, stand guard or ride on a ship's deck...
        spawnNode = self.getSpawnNode()
        objectData = getattr(spawnNode, 'objectData', None)
        if objectData is None or self.getAmbush():
            return False

        if objectData.get('AnimSet', 'default') not in ('', 'default'):
            return False

        if objectData.get('Guard Radius'):
            return False

        return not self.getParent().isEmpty()

    def setSpawnNode(self, spawnNode):
        self.spawnNode = spawnNode

    def getSpawnNode(self):
        return self.spawnNode

    def setLocation(self, parentId, zoneId):
        DistributedBattleAvatarAI.setLocation(self, parentId, zoneId)
        air = getattr(self, 'air', None)
        factionBattleMgr = getattr(air, 'npcFactionBattleMgr', None) if air else None
        if factionBattleMgr is not None:
            factionBattleMgr.updateNPCParent(self)

        # changing cells reparents us to the new cell's origin, our position relative
        # to it is what the state server has to hold for anyone seeing us from now on...
        if self.isGenerated():
            self.kickPosHprBroadcast()

    def lookAtTarget(self, task):
        if self.currentTarget:
            self.headsUp(self.currentTarget)
            if not self.posHprBroadcastStarted():
                self.kickPosHprBroadcast()

            return task.cont

        return task.done

    def getUpdateLookAtTaskName(self):
        return self.taskName('lookAtTarget')

    def startLookAt(self):
        taskMgr.add(self.lookAtTarget, self.getUpdateLookAtTaskName())

    def stopLookAt(self):
        taskMgr.remove(self.getUpdateLookAtTaskName())

    def getTalkChance(self):
        if self.avatarType.isA(AvatarTypes.Navy):
            return EnemyGlobals.NAVY_TALK_PROB
        elif self.avatarType.isA(AvatarTypes.TradingCo):
            return EnemyGlobals.EITC_TALK_PROB

        return EnemyGlobals.SKELETON_TALK_PROB

    def wantsToTalk(self):
        # enemies don't speak up every time they get the chance
        return random.random() * 100.0 < self.getTalkChance()

    def getAggroPhrase(self):
        if not self.wantsToTalk():
            return ''

        if self.avatarType.isA(AvatarTypes.Navy):
            return PLocalizer.getNavyAggroPhrase()
        elif self.avatarType.isA(AvatarTypes.Undead):
            return PLocalizer.getUndeadAggroPhrase()
        elif self.avatarType.isA(AvatarTypes.TradingCo):
            return PLocalizer.getEITCAggroPhrase()

        return ''

    def getBreakCombatPhrase(self):
        if not self.wantsToTalk():
            return ''

        if self.avatarType.isA(AvatarTypes.Navy):
            return PLocalizer.getNavyBreakCombatPhrase()
        elif self.avatarType.isA(AvatarTypes.Undead):
            return PLocalizer.getUndeadBreakCombatPhrase()
        elif self.avatarType.isA(AvatarTypes.TradingCo):
            return PLocalizer.getEITCBreakCombatPhrase()

        return ''

    def getTauntPhrase(self):
        if not self.wantsToTalk():
            return ''

        if self.avatarType.isA(AvatarTypes.Navy):
            return PLocalizer.getNavyTauntPhrase()
        elif self.avatarType.isA(AvatarTypes.Undead):
            return PLocalizer.getUndeadTauntPhrase()
        elif self.avatarType.isA(AvatarTypes.TradingCo):
            return PLocalizer.getEITCTauntPhrase()

        return ''

    def getTeamTalkPhrase(self):
        if self.avatarType.isA(AvatarTypes.Navy):
            return PLocalizer.getNavyTeamTalkPhrase()
        elif self.avatarType.isA(AvatarTypes.Undead):
            return PLocalizer.getUndeadTeamTalkPhrase()
        elif self.avatarType.isA(AvatarTypes.TradingCo):
            return PLocalizer.getEITCTeamTalkPhrase()

        return ''

    def isTargetValid(self, target):
        if not target or target.isDeleted() or target.doId not in self.air.doId2do:
            return False

        if target.getHp()[0] <= 0:
            return False

        # an enemy walking back to it's spawn point has left the fight...
        return target.gameFSM.getCurrentOrNextState() not in ('Death', 'BreakCombat')

    def requestClientAggro(self):
        avatar = self.air.doId2do.get(self.air.getAvatarIdFromSender())
        if not avatar:
            return

        # verify we are not in a death state prior to processing
        # any aggro logic
        if self.gameFSM.state == 'Death':
            return

        if self.aggroMode == EnemyGlobals.AGGRO_MODE_NEVER:
            return

        if not self.isTargetValid(avatar):
            return

        # we are already fighting somebody, this avatar will become one of
        # our targets as soon as they start attacking us...
        if self.gameFSM.state in ('Battle', 'AttackChase') and self.isTargetValid(self.currentTarget):
            return

        # if we are in ambush mode and an avatar just entered our aggro
        # sphere, ambush them and try to kill them.
        if self.gameFSM.state == 'Ambush':
            self.handleClientAggro(avatar)
            return

        # check if we should auto aggro to the avatar that entered
        # our aggro sphere
        experienceGrade = self.air.battleMgr.getModifiedExperienceGrade(avatar, self)
        if experienceGrade >= EnemyGlobals.GREEN:
            self.handleClientAggro(avatar)

    def handleClientAggro(self, avatar):
        # we cannot be aggro'd while we are dead or while we are
        # walking back to our spawn point after breaking combat
        if self.gameFSM.getCurrentOrNextState() in ('Death', 'BreakCombat'):
            return

        self.b_setCurrentTarget(avatar.doId)
        self.b_setGameState('Battle')
        self.d_setChat(self.getAggroPhrase())

    def delete(self):
        self.stopLookAt()
        self.stopPosHprBroadcast()
        self.air.targetMgr.removeTarget(self)

        factionBattleMgr = getattr(self.air, 'npcFactionBattleMgr', None)
        if factionBattleMgr:
            factionBattleMgr.removeNPC(self)

        DistributedBattleAvatarAI.delete(self)
