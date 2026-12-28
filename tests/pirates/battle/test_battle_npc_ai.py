import builtins
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from panda3d.core import ClockObject, Filename, NodePath, Point3, VirtualFileSystem, loadPrcFile, loadPrcFileData

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')


def _stubWeaponGlobals():
    # WeaponGlobals reads WeaponGlobals.pkl from the game resources at import
    # time; when the resources are unavailable fall back to a stub module.
    searchPath = '../resources/phase_2/etc'
    if VirtualFileSystem.getGlobalPtr().exists(Filename(searchPath + '/WeaponGlobals.pkl')):
        return

    module = types.ModuleType('pirates.battle.WeaponGlobals')

    def __getattr__(name):
        if name.startswith('__'):
            raise AttributeError(name)

        value = MagicMock(name='WeaponGlobals.%s' % name)
        setattr(module, name, value)
        return value

    module.__getattr__ = __getattr__
    sys.modules['pirates.battle.WeaponGlobals'] = module
    import pirates.battle
    pirates.battle.WeaponGlobals = module


_stubWeaponGlobals()

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

with patch.object(builtins.loader, 'loadFont', Mock()):
    from pirates.battle import BattleManagerAI as battle_manager_module
    from pirates.battle.BattleManagerAI import BattleManagerAI

from pirates.battle import EnemyGlobals, WeaponGlobals
from pirates.battle.EnemySkills import EnemySkills
from pirates.battle.DistributedBattleAvatarAI import DistributedBattleAvatarAI
from pirates.battle.DistributedBattleNPCAI import DistributedBattleNPCAI
from pirates.battle.DistributedEnemySpawnerAI import SpawnNodeBase, DistributedEnemySpawnerAI
from pirates.battle.NPCFactionBattleMgrAI import NPCFactionBattleMgrAI
from pirates.npc.DistributedNPCTownfolkAI import DistributedNPCTownfolkAI
from pirates.pirate import AvatarTypes
from pirates.pirate.BattleNPCGameFSMAI import BattleNPCGameFSMAI
from pirates.pirate.DistributedPlayerPirateAI import DistributedPlayerPirateAI
from pirates.piratesbase import PiratesGlobals
from pirates.uberdog.UberDogGlobals import InventoryType


def makeTarget(doId=42, hp=100, state='LandRoam'):
    target = SimpleNamespace(doId=doId)
    target.isDeleted = lambda: False
    target.getHp = lambda: [hp, False]
    target.gameFSM = SimpleNamespace(getCurrentOrNextState=lambda: state)
    return target


class BattleNPCAITests(unittest.TestCase):
    def makeNPC(self, state='Patrol', sender=None):
        npc = DistributedBattleNPCAI.__new__(DistributedBattleNPCAI)
        npc.doId = 1000
        npc.currentTarget = None
        npc.aggroMode = EnemyGlobals.AGGRO_MODE_DEFAULT
        npc.aggroRadius = 0
        npc.ambush = False
        npc.vehicleDoId = 0
        npc.gameFSM = SimpleNamespace(state=state, getCurrentOrNextState=lambda: state)
        npc.air = SimpleNamespace(doId2do={}, getAvatarIdFromSender=lambda: sender.doId if sender else 0,
            battleMgr=SimpleNamespace(getModifiedExperienceGrade=Mock(return_value=EnemyGlobals.YELLOW)))
        if sender:
            npc.air.doId2do[sender.doId] = sender

        npc.sendUpdate = Mock()
        npc.handleClientAggro = Mock()
        return npc

    def test_set_ambush_is_sent_to_the_client(self):
        npc = self.makeNPC()
        npc.b_setAmbush(True)
        self.assertTrue(npc.getAmbush())
        npc.sendUpdate.assert_called_once_with('setAmbush', [True])

    def test_b_set_spawn_pos_accepts_a_position(self):
        npc = self.makeNPC()
        npc.b_setSpawnPos((1, 2, 3))
        self.assertEqual(npc.getSpawnPos(), [1, 2, 3])
        npc.sendUpdate.assert_called_once_with('setSpawnPos', [1, 2, 3])

    def test_board_vehicle_is_broadcast(self):
        npc = self.makeNPC()
        npc.b_boardVehicle(5000)
        self.assertEqual(npc.getVehicleDoId(), 5000)
        npc.sendUpdate.assert_called_once_with('boardVehicle', [5000])

    def test_ambush_intro_done_springs_the_ambush(self):
        avatar = makeTarget()
        npc = self.makeNPC(state='Ambush', sender=avatar)
        npc.getDistance = Mock(return_value=5)
        npc.ambushIntroDone()
        npc.handleClientAggro.assert_called_once_with(avatar)

    def test_ambush_intro_done_ignores_far_or_non_ambushing(self):
        avatar = makeTarget()
        npc = self.makeNPC(state='Ambush', sender=avatar)
        npc.getDistance = Mock(return_value=EnemyGlobals.INSTANT_AGGRO_RADIUS_DEFAULT + 1)
        npc.ambushIntroDone()

        npc.gameFSM = SimpleNamespace(state='Patrol')
        npc.getDistance = Mock(return_value=1)
        npc.ambushIntroDone()
        npc.handleClientAggro.assert_not_called()

    def test_ambush_aggro_is_only_handled_once(self):
        avatar = makeTarget()
        npc = self.makeNPC(state='Ambush', sender=avatar)
        npc.requestClientAggro()
        npc.handleClientAggro.assert_called_once_with(avatar)
        npc.air.battleMgr.getModifiedExperienceGrade.assert_not_called()

    def test_aggro_ignored_when_already_fighting(self):
        avatar = makeTarget()
        npc = self.makeNPC(state='Battle', sender=avatar)
        npc.currentTarget = makeTarget(doId=43)
        npc.air.doId2do[43] = npc.currentTarget
        npc.requestClientAggro()
        npc.handleClientAggro.assert_not_called()

    def test_aggro_ignores_dead_avatar(self):
        avatar = makeTarget(hp=0)
        npc = self.makeNPC(sender=avatar)
        npc.requestClientAggro()
        npc.handleClientAggro.assert_not_called()

    def test_aggro_on_patrol(self):
        avatar = makeTarget()
        npc = self.makeNPC(sender=avatar)
        npc.requestClientAggro()
        npc.handleClientAggro.assert_called_once_with(avatar)

    def test_handle_client_aggro_ignored_while_breaking_combat(self):
        avatar = makeTarget()
        npc = self.makeNPC(state='BreakCombat')
        del npc.handleClientAggro
        npc.b_setCurrentTarget = Mock()
        npc.b_setGameState = Mock()
        npc.handleClientAggro(avatar)
        npc.b_setCurrentTarget.assert_not_called()
        npc.b_setGameState.assert_not_called()

    def test_refused_game_state_is_not_broadcast(self):
        npc = self.makeNPC(state='BreakCombat')
        npc.gameFSM = SimpleNamespace(request=Mock(), getCurrentOrNextState=lambda: 'BreakCombat')
        npc.b_setGameState('Battle')
        npc.sendUpdate.assert_not_called()

    def test_is_target_valid(self):
        npc = self.makeNPC()
        alive = makeTarget(doId=1)
        dead = makeTarget(doId=2, state='Death')
        gone = makeTarget(doId=3)
        retreating = makeTarget(doId=4, state='BreakCombat')
        npc.air.doId2do = {1: alive, 2: dead, 4: retreating}
        self.assertTrue(npc.isTargetValid(alive))
        self.assertFalse(npc.isTargetValid(dead))
        self.assertFalse(npc.isTargetValid(retreating))
        self.assertFalse(npc.isTargetValid(gone))
        self.assertFalse(npc.isTargetValid(None))


class BattleNPCGameFSMAITests(unittest.TestCase):
    def makeFSM(self, attackers=()):
        fsm = BattleNPCGameFSMAI.__new__(BattleNPCGameFSMAI)
        avatar = SimpleNamespace(doId=1000, currentTarget=None, isTargetValid=lambda target: bool(target and target.alive),
            getSkillEffectIds=lambda: [], getHp=lambda: [100, False])
        avatar.currentWeaponId = 0
        avatar.b_setCurrentTarget = Mock()
        avatar.getSpawnNode = Mock(return_value=None)
        avatar.uniqueName = lambda name: '%s-1000' % name
        fsm.avatar = avatar
        fsm.air = SimpleNamespace(doId2do={}, targetMgr=Mock(), battleMgr=Mock())
        fsm.state = 'Battle'
        fsm.getCurrentOrNextState = lambda: fsm.state
        fsm.air.targetMgr.getAttackers.return_value = list(attackers)
        fsm.demand = Mock()
        fsm.ignore = Mock()
        return fsm

    def test_choose_next_attack_breaks_combat_without_targets(self):
        fsm = self.makeFSM()
        fsm.air.targetMgr.findTargetableObject.return_value = None
        task = SimpleNamespace(done='done')
        self.assertEqual(fsm._chooseNextAttack(task), 'done')
        fsm.demand.assert_called_once_with('BreakCombat')

    def test_choose_next_attack_waits_until_in_range(self):
        fsm = self.makeFSM()
        fsm.avatar.currentTarget = SimpleNamespace(doId=42, alive=True)
        fsm.avatar.avatarType = SimpleNamespace()
        fsm.avatar.useTargetedSkill = Mock()
        fsm.air.battleMgr.getTargetInRange.return_value = False
        task = SimpleNamespace(again='again', setDelay=Mock())
        with patch('pirates.pirate.BattleNPCGameFSMAI.EnemyGlobals.getBaseSkills', return_value=([], [1])):
            self.assertEqual(fsm._chooseNextAttack(task), 'again')

        fsm.avatar.useTargetedSkill.assert_not_called()

    def test_find_new_attack_target_prunes_dead_attackers(self):
        fsm = self.makeFSM(attackers=[1, 2])
        dead = SimpleNamespace(doId=1, alive=False)
        alive = SimpleNamespace(doId=2, alive=True)
        fsm.air.doId2do = {1: dead, 2: alive}
        fsm.air.targetMgr.findTargetableObject.return_value = 2
        self.assertIs(fsm.findNewAttackTarget(), alive)
        fsm.air.targetMgr.removeAttacker.assert_called_once_with(dead, fsm.avatar)
        fsm.avatar.b_setCurrentTarget.assert_called_once_with(2)

    def test_stop_movement_pauses_instead_of_finishing(self):
        fsm = self.makeFSM()
        interval = Mock()
        fsm._BattleNPCGameFSMAI__movementInterval = interval
        fsm._BattleNPCGameFSMAI__pausedTask = None
        fsm._BattleNPCGameFSMAI__attackChaseTask = None
        fsm._stopMovement()
        interval.pause.assert_called_once_with()
        interval.finish.assert_not_called()
        fsm.ignore.assert_called_once_with(fsm.getWalkToPointDoneName())

    def test_find_new_attack_target_falls_back_to_rival_npcs(self):
        fsm = self.makeFSM()
        rival = SimpleNamespace(doId=7, alive=True)
        fsm.air.targetMgr.findTargetableObject.return_value = None
        fsm.air.npcFactionBattleMgr = Mock()
        fsm.air.npcFactionBattleMgr.findRivalFor.return_value = rival
        self.assertIs(fsm.findNewAttackTarget(), rival)
        fsm.air.npcFactionBattleMgr.findRivalFor.assert_called_once_with(fsm.avatar)
        fsm.avatar.b_setCurrentTarget.assert_called_once_with(7)

    def makeIdleFSM(self, canWander=True, patrolRadius=1.0):
        fsm = self.makeFSM()
        fsm.getCurrentOrNextState = lambda: 'Idle'
        fsm._BattleNPCGameFSMAI__waypointUid = None
        fsm._BattleNPCGameFSMAI__waypointData = None
        fsm._BattleNPCGameFSMAI__lastWaypointUid = None
        fsm.avatar.canWander = lambda: canWander
        fsm.avatar.spawnNode = SimpleNamespace(objectData={'Patrol Radius': patrolRadius})
        fsm.avatar.getParentObj = lambda: object()
        fsm.avatar.getSpawnPos = lambda: [100, 200, 5]
        return fsm

    def test_idle_enemies_wander_around_their_spawn(self):
        fsm = self.makeIdleFSM()
        with patch.object(builtins, 'taskMgr', Mock()) as taskMgr:
            fsm.enterIdle()

        taskMgr.doMethodLater.assert_called_once()
        walkToPoint = taskMgr.doMethodLater.call_args[0][1]
        point = taskMgr.doMethodLater.call_args[1]['extraArgs'][0]
        self.assertEqual(walkToPoint, fsm.walkToPoint)
        # wanders at least the idle wander radius, even if the node's radius is tiny
        radius = BattleNPCGameFSMAI.IdleWanderRadius.getValue()
        self.assertGreater(radius, 1.0)
        self.assertLessEqual(abs(point[0] - 100), radius)
        self.assertLessEqual(abs(point[1] - 200), radius)
        fsm.demand.assert_not_called()

    def test_idle_enemies_that_cannot_wander_stay_put(self):
        for fsm in (self.makeIdleFSM(canWander=False), self.makeIdleFSM(patrolRadius=0.0)):
            with patch.object(builtins, 'taskMgr', Mock()) as taskMgr:
                fsm.enterIdle()

            taskMgr.doMethodLater.assert_not_called()
            fsm.demand.assert_not_called()

    def test_death_rewards_then_clears_attackers(self):
        fsm = self.makeFSM()
        spawnNode = Mock()
        fsm.avatar.getSpawnNode.return_value = spawnNode
        fsm.enterDeath()
        fsm.air.battleMgr.rewardAttackers.assert_called_once_with(fsm.avatar)
        fsm.air.targetMgr.clearTarget.assert_called_once_with(fsm.avatar)
        spawnNode.processDeath.assert_called_once_with()


class EnemySpawnerAITests(unittest.TestCase):
    def test_non_respawning_node_is_removed(self):
        air = SimpleNamespace(enemySpawner=Mock())
        node = SpawnNodeBase(air, 'Spawn Node', {'Respawns': False}, None, 'objKey')
        npc = Mock()
        npc.uniqueName = lambda name: name
        node._npc = npc
        task = SimpleNamespace(done='done')
        self.assertEqual(node._SpawnNodeBase__respawn(task), 'done')
        npc.requestDelete.assert_called_once_with()
        air.enemySpawner.removeSpawnNode.assert_called_once_with('Spawn Node', node)
        self.assertIsNone(node.npc)

    def test_holiday_despawn_forgets_npc(self):
        node = SpawnNodeBase(SimpleNamespace(), 'Spawn Node', {}, None, 'objKey')
        npc = Mock()
        npc.uniqueName = lambda name: name
        node._npc = npc
        node._SpawnNodeBase__died(npc)
        npc.requestDelete.assert_called_once_with()
        self.assertIsNone(node.npc)

    def test_get_spawn_node_from_type_and_key(self):
        spawner = DistributedEnemySpawnerAI.__new__(DistributedEnemySpawnerAI)
        node = SimpleNamespace(objKey='abc')
        spawner.spawnNodes = {'Spawn Node': [node]}
        self.assertIs(spawner.getSpawnNodeFromTypeAndKey('Spawn Node', 'abc'), node)


class BattleManagerRewardTests(unittest.TestCase):
    def test_reward_sends_reputation_message(self):
        manager = BattleManagerAI.__new__(BattleManagerAI)
        manager.air = SimpleNamespace(questMgr=Mock())
        inventory = Mock()
        inventory.getReputation.return_value = 0
        inventory.getOverallRep.return_value = 0
        # no treasure collections have been started...
        inventory.getStackQuantity.return_value = 0
        attacker = DistributedPlayerPirateAI.__new__(DistributedPlayerPirateAI)
        attacker.doId = 42
        attacker.getInventory = Mock(return_value=inventory)
        attacker.isPaid = Mock(return_value=True)
        attacker.getLevel = Mock(return_value=5)
        attacker.d_sendReputationMessage = Mock()
        attacker.battleSkillDiary = Mock()
        attacker.battleSkillDiary.getSkills.return_value = [100]
        attacker.battleSkillDiary.getSkill.return_value = [0, 0, 25]
        target = SimpleNamespace(doId=1000, getAvatarType=Mock(), getLevel=Mock(return_value=1))

        with patch.object(battle_manager_module.WeaponGlobals, 'getSkillReputationCategoryId', return_value=InventoryType.CutlassRep), \
                patch.object(battle_manager_module.random, 'random', return_value=0.0):
            manager.rewardAttacker(attacker, target)

        inventory.setOverallRep.assert_called_once_with(25)
        attacker.d_sendReputationMessage.assert_called_once_with(1000, [InventoryType.CutlassRep], [25], 0, 0, 0, 0)
        manager.air.questMgr.enemyDefeated.assert_called_once_with(attacker, target)

    def test_reward_skips_missing_and_non_player_attackers(self):
        manager = BattleManagerAI.__new__(BattleManagerAI)
        npcAttacker = SimpleNamespace(doId=7, getInventory=Mock())
        manager.air = SimpleNamespace(doId2do={7: npcAttacker}, targetMgr=Mock())
        manager.air.targetMgr.getAttackers.return_value = [6, 7]
        manager.rewardAttackers(SimpleNamespace(doId=1000))
        npcAttacker.getInventory.assert_not_called()




class EnemySkillSelectionTests(unittest.TestCase):
    def makeFSM(self, fsmClass, avatarType, weaponId):
        fsm = fsmClass.__new__(fsmClass)
        target = SimpleNamespace(doId=42, alive=True)
        avatar = SimpleNamespace(doId=1000, currentTarget=target, avatarType=avatarType, currentWeaponId=weaponId,
            isTargetValid=lambda target: bool(target and target.alive), getSkillEffectIds=lambda: [],
            getHp=lambda: [100, False])
        avatar.useTargetedSkill = Mock()
        avatar.getPos = Mock(return_value=(0, 0, 0))
        fsm.avatar = avatar
        fsm.air = SimpleNamespace(doId2do={}, targetMgr=Mock(), battleMgr=Mock())
        fsm.state = 'Battle'
        fsm.getCurrentOrNextState = lambda: fsm.state
        fsm.air.battleMgr.getTargetInRange.return_value = True
        fsm.demand = Mock()
        return fsm

    def test_enemies_only_use_the_skills_of_the_weapon_they_hold(self):
        from pirates.battle import WeaponGlobals
        from pirates.pirate import AvatarTypes

        # the undead raider knows both cutlass and dagger skills...
        fsm = self.makeFSM(BattleNPCGameFSMAI, AvatarTypes.Zombie, InventoryType.DaggerWeaponL1)
        repId = WeaponGlobals.getRepId(InventoryType.DaggerWeaponL1)
        skills = fsm.getUsableSkills()
        self.assertTrue(skills)
        self.assertTrue(all(WeaponGlobals.isValidSkill(skillId, InventoryType.DaggerWeaponL1, repId) for skillId in skills))
        self.assertLess(len(skills), len(fsm.getAttackSkills()))

        task = SimpleNamespace(again='again', setDelay=Mock())
        for _ in range(10):
            fsm._chooseNextAttack(task)

        usedSkills = set(c[0][2] for c in fsm.avatar.useTargetedSkill.call_args_list)
        self.assertTrue(usedSkills.issubset(set(skills)))

        # enemy attacks never carry any area targets...
        self.assertTrue(all(c[0][4] == [] for c in fsm.avatar.useTargetedSkill.call_args_list))

    def test_enemies_without_skills_never_attack(self):
        fsm = self.makeFSM(BattleNPCGameFSMAI, SimpleNamespace(), 0)
        task = SimpleNamespace(again='again', setDelay=Mock())
        with patch('pirates.pirate.BattleNPCGameFSMAI.EnemyGlobals.getBaseSkills', return_value=([], [])):
            self.assertEqual(fsm._chooseNextAttack(task), 'again')

        fsm.avatar.useTargetedSkill.assert_not_called()

    def test_mobile_enemy_uses_an_in_range_skill_instead_of_waiting(self):
        fsm = self.makeFSM(BattleNPCGameFSMAI, AvatarTypes.Cadet, InventoryType.CutlassWeaponL1)
        longSkill, shortSkill = fsm.getUsableSkills()
        self.assertGreater(WeaponGlobals.getAttackRange(longSkill, 0), 8)
        self.assertLess(WeaponGlobals.getAttackRange(shortSkill, 0), 8)
        fsm.air.battleMgr.getTargetInRange.side_effect = lambda avatar, target, skill, ammo: \
            WeaponGlobals.getAttackRange(skill, ammo) >= 8
        task = SimpleNamespace(again='again', setDelay=Mock())

        # If both skills are offered, pick the short one to expose the old failure.
        with patch('pirates.pirate.BattleNPCGameFSMAI.random.choice', side_effect=lambda skills: skills[-1]):
            self.assertEqual(fsm._chooseNextAttack(task), 'again')

        fsm.avatar.useTargetedSkill.assert_called_once()
        self.assertEqual(fsm.avatar.useTargetedSkill.call_args.args[2], longSkill)
        self.assertEqual(fsm.avatar.useTargetedSkill.call_args.args[4], [])
        delay = task.setDelay.call_args.args[0]
        self.assertTrue(2.0 <= delay <= 4.0, delay)

    def test_stun_blocks_attack_but_hold_does_not(self):
        fsm = self.makeFSM(BattleNPCGameFSMAI, AvatarTypes.Cadet, InventoryType.CutlassWeaponL1)
        effects = [WeaponGlobals.C_STUN]
        fsm.avatar.getSkillEffectIds = lambda: list(effects)
        task = SimpleNamespace(again='again', setDelay=Mock())

        fsm._chooseNextAttack(task)
        fsm.avatar.useTargetedSkill.assert_not_called()
        task.setDelay.assert_called_once_with(fsm.StunnedAttackDelay)
        fsm.air.battleMgr.getTargetInRange.assert_not_called()

        effects[:] = [WeaponGlobals.C_HOLD]
        fsm._chooseNextAttack(task)
        fsm.avatar.useTargetedSkill.assert_called_once()

    def test_bosses_choose_attacks_like_every_other_enemy(self):
        from pirates.npc.BossNPCGameFSMAI import BossNPCGameFSMAI

        fsm = self.makeFSM(BossNPCGameFSMAI, SimpleNamespace(), 0)
        fsm.avatar.getAttackSkills = Mock(return_value=[InventoryType.CutlassHack])
        fsm.air.targetMgr.getAttackers.return_value = [7, 8]
        task = SimpleNamespace(again='again', setDelay=Mock())

        # bosses wait for their target to come within range of their skill...
        fsm.air.battleMgr.getTargetInRange.return_value = False
        fsm._chooseNextAttack(task)
        fsm.avatar.useTargetedSkill.assert_not_called()

        fsm.air.battleMgr.getTargetInRange.return_value = True
        fsm._chooseNextAttack(task)
        args = fsm.avatar.useTargetedSkill.call_args[0]
        self.assertEqual(args[2], InventoryType.CutlassHack)
        self.assertEqual(args[4], [])

        # and look for a new target when their target is gone...
        fsm.avatar.currentTarget.alive = False
        fsm.air.targetMgr.findTargetableObject.return_value = None
        fsm.avatar.b_setCurrentTarget = Mock()
        fsm._chooseNextAttack(SimpleNamespace(done='done'))
        fsm.demand.assert_called_once_with('BreakCombat')


class HeldEnemyMovementTests(unittest.TestCase):
    def makeFSM(self, effects):
        from pirates.battle import WeaponGlobals

        fsm = BattleNPCGameFSMAI.__new__(BattleNPCGameFSMAI)
        fsm.avatar = SimpleNamespace(doId=1000, getSkillEffectIds=lambda: list(effects),
            uniqueName=lambda name: '%s-1000' % name, isTargetValid=lambda target: bool(target))
        fsm.getCurrentOrNextState = lambda: 'AttackChase'
        fsm.walkToPoint = Mock()
        return fsm, WeaponGlobals

    def test_held_enemies_do_not_chase(self):
        from pirates.battle import WeaponGlobals

        for effectId in (WeaponGlobals.C_STUN, WeaponGlobals.C_HOLD):
            fsm, _ = self.makeFSM([effectId])
            target = Mock()
            fsm.avatar.currentTarget = target
            with patch.object(builtins, 'taskMgr', Mock()) as fakeTaskMgr:
                fsm._walkToPoint(target)

            fsm.walkToPoint.assert_not_called()
            self.assertEqual(fakeTaskMgr.doMethodLater.call_args[0][0], fsm.StunnedAttackDelay)

    def test_free_enemies_chase(self):
        # a chasing enemy walks up to within reach of it's target (getChasePoint),
        # not onto the very spot it is standing on...
        fsm, _ = self.makeFSM([])
        target = Mock()
        fsm.avatar.currentTarget = target
        fsm.getChasePoint = Mock(return_value='chase-point')
        fsm._walkToPoint(target)
        fsm.getChasePoint.assert_called_once_with(target)
        fsm.walkToPoint.assert_called_once_with('chase-point', target.getParent(),
            fsm.RunSpeed.getValue(), fsm.ChaseStepDuration)


class ChaseRecoveryTests(unittest.TestCase):
    def makeFSM(self, effects=None):
        effects = effects if effects is not None else []
        target = Mock(doId=45)
        target.alive = True
        target.getParent.return_value = NodePath('target-parent')
        fsm = BattleNPCGameFSMAI.__new__(BattleNPCGameFSMAI)
        fsm.avatar = SimpleNamespace(doId=987654, currentTarget=target, avatarType=AvatarTypes.Cadet,
            isTargetValid=lambda candidate: bool(candidate and candidate.alive),
            getSkillEffectIds=lambda: list(effects), getDistance=lambda other: 20,
            uniqueName=lambda name: '%s-987654' % name)
        fsm.getCurrentOrNextState = Mock(return_value='AttackChase')
        fsm.getDistFromSpawnNode = Mock(return_value=0)
        fsm.shouldFollowTarget = Mock(return_value=True)
        fsm.getChasePoint = Mock(return_value=Point3(15, 0, 0))
        fsm.walkToPoint = Mock()
        fsm.request = Mock()
        fsm.demand = Mock()
        fsm.ignore = Mock()
        fsm._BattleNPCGameFSMAI__movementInterval = None
        fsm._BattleNPCGameFSMAI__pausedTask = None
        fsm._BattleNPCGameFSMAI__attackChaseTask = None
        return fsm, target

    def test_repeated_updates_leave_only_one_pending_chase_and_cancel_it(self):
        fsm, target = self.makeFSM()
        name = fsm.getWalkToPointChaseName()
        self.addCleanup(builtins.taskMgr.remove, name)
        for _ in range(5):
            fsm.findNextWalkToPoint()

        self.assertEqual(len(builtins.taskMgr.getTasksNamed(name)), 1)
        fsm._stopMovement()
        self.assertEqual(len(builtins.taskMgr.getTasksNamed(name)), 0)

    def test_an_active_chase_interval_is_not_replaced_each_frame(self):
        fsm, target = self.makeFSM()
        fsm._BattleNPCGameFSMAI__movementInterval = Mock()
        with patch.object(builtins, 'taskMgr', Mock()) as manager:
            for _ in range(5):
                fsm.findNextWalkToPoint()

        manager.doMethodLater.assert_not_called()

    def test_chase_still_breaks_combat_only_beyond_the_existing_leash(self):
        fsm, target = self.makeFSM()
        fsm.getDistFromSpawnNode.return_value = EnemyGlobals.AGGRO_RADIUS_TOLERANCE
        with patch.object(builtins, 'taskMgr', Mock()) as manager:
            fsm.findNextWalkToPoint()
            manager.doMethodLater.assert_called_once()
            fsm.getDistFromSpawnNode.return_value += 1
            fsm.findNextWalkToPoint()
        fsm.request.assert_called_once_with('BreakCombat')

    def test_stationary_and_passive_roles_are_not_scheduled_to_chase(self):
        task = SimpleNamespace(cont='cont', done='done')
        for avatarType in (AvatarTypes.FlyTrap, AvatarTypes.Monkey):
            with self.subTest(avatarType=avatarType):
                fsm, target = self.makeFSM()
                fsm.avatar.avatarType = avatarType
                with patch.object(builtins, 'taskMgr', Mock()) as manager:
                    fsm._BattleNPCGameFSMAI__updateBattleState(task)
                manager.doMethodLater.assert_not_called()

    def test_chase_finishes_its_approach_before_entering_battle(self):
        fsm, target = self.makeFSM()
        fsm.shouldFollowTarget.return_value = False
        fsm._BattleNPCGameFSMAI__movementInterval = Mock()
        task = SimpleNamespace(cont='cont', done='done')
        fsm._BattleNPCGameFSMAI__updateBattleState(task)
        fsm.request.assert_not_called()

        fsm._walkToPointDone()
        fsm.request.assert_called_once_with('Battle')

    def test_hold_or_stun_applied_during_chase_stops_and_recovers(self):
        for effectId in (WeaponGlobals.C_HOLD, WeaponGlobals.C_STUN):
            with self.subTest(effectId=effectId):
                effects = [effectId]
                fsm, target = self.makeFSM(effects)
                interval = Mock()
                fsm._BattleNPCGameFSMAI__movementInterval = interval
                task = SimpleNamespace(cont='cont', done='done')
                with patch.object(builtins, 'taskMgr', Mock()) as manager:
                    self.assertEqual(fsm._BattleNPCGameFSMAI__updateBattleState(task), 'cont')
                    interval.pause.assert_called_once_with()
                    self.assertIsNone(fsm._BattleNPCGameFSMAI__movementInterval)
                    self.assertEqual(manager.doMethodLater.call_count, 1)

                    fsm._BattleNPCGameFSMAI__updateBattleState(task)
                    self.assertEqual(manager.doMethodLater.call_count, 1)
                    fsm._walkToPoint(target)
                    fsm.walkToPoint.assert_not_called()
                    self.assertEqual(manager.doMethodLater.call_args.args[0], fsm.StunnedAttackDelay)

                    effects.clear()
                    fsm._walkToPoint(target)
                    fsm.walkToPoint.assert_called_once_with(Point3(15, 0, 0), target.getParent(),
                        fsm.RunSpeed.getValue(), fsm.ChaseStepDuration)

    def test_retargeting_cancels_the_old_chase_before_following_the_new_target(self):
        fsm, oldTarget = self.makeFSM()
        oldTarget.alive = False
        newTarget = Mock(doId=46, alive=True)
        interval = Mock()
        fsm._BattleNPCGameFSMAI__movementInterval = interval
        fsm.findNewAttackTarget = Mock(side_effect=lambda: setattr(fsm.avatar, 'currentTarget', newTarget) or newTarget)
        task = SimpleNamespace(cont='cont', done='done')
        with patch.object(builtins, 'taskMgr', Mock()) as manager:
            self.assertEqual(fsm._BattleNPCGameFSMAI__updateBattleState(task), 'cont')
            interval.pause.assert_called_once_with()
            self.assertEqual(manager.doMethodLater.call_args.kwargs['extraArgs'], [newTarget])

    def test_stale_chase_callback_does_not_move_after_state_or_target_changes(self):
        fsm, oldTarget = self.makeFSM()
        fsm.getCurrentOrNextState.return_value = 'BreakCombat'
        fsm._walkToPoint(oldTarget)
        fsm.walkToPoint.assert_not_called()

        newTarget = Mock(doId=46, alive=True)
        fsm.getCurrentOrNextState.return_value = 'AttackChase'
        fsm.avatar.currentTarget = newTarget
        with patch.object(builtins, 'taskMgr', Mock()) as manager:
            fsm._walkToPoint(oldTarget)
        fsm.walkToPoint.assert_not_called()
        self.assertEqual(manager.doMethodLater.call_args.kwargs['extraArgs'], [newTarget])

    def test_hold_stops_and_resumes_a_real_chase_interval(self):
        area = NodePath('area')
        target = area.attachNewNode('target')
        target.setX(40)
        effects = []

        class NPC(NodePath):
            def __init__(self):
                NodePath.__init__(self, 'npc')
                self.reparentTo(area)
                self.doId = 987656
                self.avatarType = AvatarTypes.Cadet
                self.currentWeaponId = InventoryType.CutlassWeaponL1
                self.currentTarget = target
                for name in ('d_setGameState', 'kickPosHprBroadcast', 'startLookAt',
                             'stopLookAt', 'd_setChat'):
                    setattr(self, name, Mock())

            def getParentObj(self):
                return area

            def getSpawnNode(self):
                return SimpleNamespace(objectData={})

            def getSpawnPos(self):
                return (0, 0, 0)

            def uniqueName(self, name):
                return '%s-%s' % (name, self.doId)

            taskName = uniqueName

            def getSkillEffectIds(self):
                return list(effects)

            def isTargetValid(self, candidate):
                return candidate == target

            def getTauntPhrase(self):
                return ''

        npc = NPC()
        fsm = BattleNPCGameFSMAI(SimpleNamespace(targetMgr=Mock(), battleMgr=Mock(), doId2do={}), npc)
        fsm.getAttackRange = lambda: 6
        fsm.beginAttackingTarget = Mock()
        clock = ClockObject.getGlobalClock()
        oldMode, oldDt = clock.getMode(), clock.getDt()
        clock.setMode(ClockObject.MNonRealTime)
        clock.setDt(0.1)
        try:
            fsm.demand('AttackChase')
            for _ in range(10):
                builtins.taskMgr.step()
                if npc.getX() > 2:
                    break
            self.assertGreater(npc.getX(), 2)

            effects.append(WeaponGlobals.C_HOLD)
            builtins.taskMgr.step()
            heldPos = Point3(npc.getPos())
            for _ in range(8):
                builtins.taskMgr.step()
                self.assertAlmostEqual((npc.getPos() - heldPos).length(), 0)
                self.assertLessEqual(len(builtins.taskMgr.getTasksNamed(fsm.getWalkToPointChaseName())), 1)

            effects.clear()
            for _ in range(12):
                builtins.taskMgr.step()
                if npc.getX() > heldPos.x + 2:
                    break
            self.assertGreater(npc.getX(), heldPos.x + 2)
        finally:
            fsm.destroy()
            npc.removeNode()
            area.removeNode()
            clock.setMode(oldMode)
            clock.setDt(oldDt)


class BattleRangeCoordinatesTests(unittest.TestCase):
    class Avatar(NodePath):
        def __init__(self, doId, area, cell=None):
            NodePath.__init__(self, 'avatar-%d' % doId)
            self.doId = doId
            self.isNpc = True
            self.area = area
            if cell is not None:
                self.reparentTo(cell)

        def getHp(self):
            return [100, False]

        def getParentObj(self):
            return self.area

    def test_ranges_across_island_cells_use_area_positions(self):
        from pirates.battle.WeaponBaseAI import WeaponBaseAI

        area = NodePath('island')
        area.setPos(1000, 2000, 0)
        area.setH(30)
        firstCell = area.attachNewNode('first-cell')
        secondCell = area.attachNewNode('second-cell')
        secondCell.setX(100)
        attacker = self.Avatar(1, area, firstCell)
        target = self.Avatar(2, area, secondCell)
        manager = BattleManagerAI.__new__(BattleManagerAI)
        attacker.isNpc = False
        attacker.getInventory = lambda: None
        weapon = WeaponBaseAI(SimpleNamespace(battleMgr=manager))

        attacker.setX(49)
        target.setX(-49)
        self.assertAlmostEqual(manager.getRelativePosition(attacker, target), 2, places=3)
        self.assertTrue(manager.getTargetInRange(attacker, target, InventoryType.CutlassHack, 0))
        self.assertTrue(weapon.isTargetInAttackRange(attacker, target, InventoryType.CutlassHack, 0))

        attacker.setX(0)
        target.setX(0)
        self.assertAlmostEqual(manager.getRelativePosition(attacker, target), 100, places=3)
        self.assertFalse(manager.getTargetInRange(attacker, target, InventoryType.CutlassHack, 0))
        self.assertFalse(weapon.isTargetInAttackRange(attacker, target, InventoryType.CutlassHack, 0))

    def test_unparented_ship_deck_positions_keep_their_existing_frame(self):
        ship = NodePath('ship')
        ship.setPos(1000, 2000, 0)
        attacker = self.Avatar(1, ship)
        target = self.Avatar(2, ship)
        attacker.setPos(1, 2, 0)
        target.setPos(4, 6, 0)
        manager = BattleManagerAI.__new__(BattleManagerAI)
        self.assertAlmostEqual(manager.getRelativePosition(attacker, target), 5, places=3)
        attacker.getSpawnPos = lambda: (1, 2, 0)
        fsm = BattleNPCGameFSMAI.__new__(BattleNPCGameFSMAI)
        fsm.avatar = attacker
        fsm._BattleNPCGameFSMAI__routeOrigin = None
        self.assertAlmostEqual(fsm.getDistFromSpawnNode(), 0)

    def test_mobile_enemy_selects_reachable_skill_across_a_cell_boundary(self):
        area = NodePath('island')
        firstCell = area.attachNewNode('first')
        secondCell = area.attachNewNode('second')
        secondCell.setX(100)
        npc = self.Avatar(1, area, firstCell)
        target = self.Avatar(2, area, secondCell)
        npc.setX(49)
        target.setX(-43)
        npc.currentTarget = target
        npc.avatarType = AvatarTypes.Cadet
        npc.currentWeaponId = InventoryType.CutlassWeaponL1
        npc.isTargetValid = lambda candidate: candidate is target
        npc.getSkillEffectIds = lambda: []
        npc.useTargetedSkill = Mock()
        fsm = BattleNPCGameFSMAI.__new__(BattleNPCGameFSMAI)
        fsm.avatar = npc
        fsm.air = SimpleNamespace(battleMgr=BattleManagerAI.__new__(BattleManagerAI))
        fsm.getCurrentOrNextState = lambda: 'Battle'
        longSkill, shortSkill = fsm.getUsableSkills()
        self.assertTrue(fsm.air.battleMgr.getTargetInRange(npc, target, longSkill, 0))
        self.assertFalse(fsm.air.battleMgr.getTargetInRange(npc, target, shortSkill, 0))
        task = SimpleNamespace(again='again', setDelay=Mock())
        with patch('pirates.pirate.BattleNPCGameFSMAI.random.choice', side_effect=lambda skills: skills[-1]):
            fsm._chooseNextAttack(task)
        npc.useTargetedSkill.assert_called_once()
        self.assertEqual(npc.useTargetedSkill.call_args.args[2], longSkill)

    def test_patrol_leash_is_measured_in_the_area_not_the_world_frame(self):
        area = NodePath('translated-area')
        area.setPos(1000, 2000, 0)
        cell = area.attachNewNode('cell')
        cell.setX(100)
        npc = self.Avatar(1, area, cell)
        npc.setX(3)
        npc.getSpawnPos = lambda: (103, 0, 0)
        fsm = BattleNPCGameFSMAI.__new__(BattleNPCGameFSMAI)
        fsm.avatar = npc
        fsm._BattleNPCGameFSMAI__routeOrigin = None

        self.assertAlmostEqual(fsm.getDistFromSpawnNode(), 0)
        npc.setX(3 + EnemyGlobals.AGGRO_RADIUS_TOLERANCE + 1)
        self.assertAlmostEqual(fsm.getDistFromSpawnNode(), EnemyGlobals.AGGRO_RADIUS_TOLERANCE + 1)

    def test_guard_does_not_pursue_an_unreachable_target_and_attacks_on_return(self):
        area = NodePath('deck')
        npc = self.Avatar(1, area, area)
        target = self.Avatar(2, area, area)
        npc.setX(3)
        target.setX(50)
        npc.currentTarget = target
        npc.getSpawnPos = lambda: (0, 0, 0)
        npc.getSpawnNode = lambda: SimpleNamespace(objectData={'Guard Radius': 3})
        npc.isTargetValid = lambda candidate: candidate is target
        npc.getSkillEffectIds = lambda: []
        npc.useTargetedSkill = Mock()
        fsm = BattleNPCGameFSMAI.__new__(BattleNPCGameFSMAI)
        fsm.avatar = npc
        fsm.air = SimpleNamespace(battleMgr=BattleManagerAI.__new__(BattleManagerAI))
        fsm.getAttackRange = lambda: 10
        fsm.getUsableSkills = lambda: [InventoryType.CutlassHack]
        fsm.getCurrentOrNextState = lambda: 'AttackChase'
        fsm.request = Mock()
        fsm._BattleNPCGameFSMAI__routeOrigin = None
        fsm._BattleNPCGameFSMAI__attackChaseTask = None
        fsm._BattleNPCGameFSMAI__movementInterval = None

        with patch.object(builtins, 'taskMgr', Mock()) as manager:
            fsm.findNextWalkToPoint()
        fsm.request.assert_called_once_with('Battle')
        manager.doMethodLater.assert_not_called()
        self.assertEqual(npc.getPos(area), Point3(3, 0, 0))

        task = SimpleNamespace(again='again', setDelay=Mock())
        fsm._chooseNextAttack(task)
        npc.useTargetedSkill.assert_not_called()
        task.setDelay.assert_called_once_with(fsm.AttackRetryDelay)
        target.setX(5)
        fsm._chooseNextAttack(task)
        npc.useTargetedSkill.assert_called_once()


class NPCPositionBroadcastTests(unittest.TestCase):
    def makeNPC(self):
        npc = DistributedBattleNPCAI.__new__(DistributedBattleNPCAI)
        npc._posHprBroadcastTask = None
        npc.kickPosHprBroadcast = Mock()
        return npc

    def test_looking_at_a_target_broadcasts_the_turn(self):
        npc = self.makeNPC()
        npc.currentTarget = Mock()
        npc.headsUp = Mock()
        task = SimpleNamespace(cont='cont', done='done')

        self.assertEqual(npc.lookAtTarget(task), 'cont')
        npc.kickPosHprBroadcast.assert_called_once_with()

        # a running broadcast already picks up every turn...
        npc._posHprBroadcastTask = object()
        npc.lookAtTarget(task)
        npc.kickPosHprBroadcast.assert_called_once_with()

    def test_changing_cells_broadcasts_the_new_relative_position(self):
        npc = self.makeNPC()
        npc.isGenerated = Mock(return_value=True)
        with patch.object(DistributedBattleAvatarAI, 'setLocation') as setLocation:
            npc.setLocation(1, 2)

        setLocation.assert_called_once_with(npc, 1, 2)
        npc.kickPosHprBroadcast.assert_called_once_with()

    def test_walking_broadcasts_until_at_rest(self):
        fsm = BattleNPCGameFSMAI.__new__(BattleNPCGameFSMAI)
        interval = Mock()
        avatar = Mock(doId=1000)
        avatar.getSkillEffectIds.return_value = []
        avatar.getParentObj.return_value = NodePath('parent')
        avatar.posInterval.return_value = interval
        fsm.avatar = avatar
        fsm.acceptOnce = Mock()

        fsm.walkToPoint((10, 0, 0))

        interval.start.assert_called_once_with()
        avatar.kickPosHprBroadcast.assert_called_once_with()

    def test_slow_still_doubles_the_walk_duration(self):
        fsm = BattleNPCGameFSMAI.__new__(BattleNPCGameFSMAI)
        avatar = Mock(doId=1000)
        avatar.getSkillEffectIds.return_value = []
        avatar.getParentObj.return_value = NodePath('parent')
        fsm.avatar = avatar
        fsm.acceptOnce = Mock()
        fsm.walkToPoint((10, 0, 0))
        normalDuration = avatar.posInterval.call_args.args[0]
        avatar.getSkillEffectIds.return_value = [WeaponGlobals.C_SLOW]
        fsm.walkToPoint((10, 0, 0))
        self.assertEqual(avatar.posInterval.call_args.args[0], normalDuration * fsm.SlowedWalkModifier)


class BattleNPCInteractionTests(unittest.TestCase):
    def requestInteraction(self, interactType, hp=100, team=PiratesGlobals.NAVY_TEAM):
        avatar = SimpleNamespace(doId=2000, getTeam=lambda: PiratesGlobals.PLAYER_TEAM,
            isUndead=lambda: False, uniqueName=lambda name: '%s-2000' % name)
        npc = DistributedBattleNPCAI.__new__(DistributedBattleNPCAI)
        npc.doId = 1000
        npc.hp = hp
        npc.userId = 0
        npc.getTeam = lambda: team
        npc.air = SimpleNamespace(doId2do={avatar.doId: avatar}, getAvatarIdFromSender=lambda: avatar.doId)
        npc.sendUpdateToAvatarId = Mock()
        npc.b_setUserId = Mock()
        npc.requestInteraction(avatar.doId, interactType, 0)
        return [call.args[1] for call in npc.sendUpdateToAvatarId.call_args_list], npc

    def test_hostile_interaction_with_an_enemy_is_accepted(self):
        sent, npc = self.requestInteraction(PiratesGlobals.INTERACT_TYPE_HOSTILE)
        self.assertIn('acceptInteraction', sent)
        self.assertNotIn('rejectInteraction', sent)
        # other players fighting the same enemy are not displaced...
        npc.b_setUserId.assert_not_called()

    def test_dead_friendly_or_non_hostile_interactions_are_rejected(self):
        for kwargs in ({'hp': 0}, {'team': PiratesGlobals.PLAYER_TEAM}):
            sent, _ = self.requestInteraction(PiratesGlobals.INTERACT_TYPE_HOSTILE, **kwargs)
            self.assertEqual(sent, ['rejectInteraction'])

        sent, _ = self.requestInteraction(PiratesGlobals.INTERACT_TYPE_FRIENDLY)
        self.assertEqual(sent, ['rejectInteraction'])


class EnemyCombatFSM(BattleNPCGameFSMAI):
    """An enemy fsm with a clock the test controls."""

    now = 100.0

    def getBattleTime(self):
        return self.now


def makeCombatFSM(skills, effects=None, taunters=None):
    effects = effects if effects is not None else []
    target = SimpleNamespace(doId=42, alive=True)
    avatar = SimpleNamespace(doId=1000, currentTarget=target, avatarType=AvatarTypes.Cadet, currentWeaponId=0,
        isTargetValid=lambda candidate: bool(candidate and candidate.alive),
        getHp=lambda: [100, False],
        getSkillEffectIds=lambda: list(effects),
        getSkillEffectAttackers=lambda effectId: list(taunters or ()),
        getPos=lambda: (0, 0, 0), uniqueName=lambda name: '%s-1000' % name,
        taskName=lambda name: '%s-1000' % name)
    avatar.useTargetedSkill = Mock()
    avatar.b_setCurrentTarget = Mock(side_effect=lambda doId: setattr(avatar, 'currentTarget',
        fsm.air.doId2do.get(doId)))
    fsm = EnemyCombatFSM.__new__(EnemyCombatFSM)
    fsm.avatar = avatar
    fsm.air = SimpleNamespace(doId2do={42: target}, targetMgr=Mock(), battleMgr=Mock())
    fsm.state = 'Battle'
    fsm.getCurrentOrNextState = lambda: fsm.state
    fsm.air.battleMgr.getTargetInRange.return_value = True
    fsm.attunedTargetIds = []
    fsm.getUsableSkills = lambda: list(skills)
    return fsm


def attack(fsm):
    fsm.avatar.useTargetedSkill.reset_mock()
    task = SimpleNamespace(again='again', done='done', setDelay=Mock())
    fsm._chooseNextAttack(task)
    used = fsm.avatar.useTargetedSkill.call_args
    return used.args[2] if used else None, task.setDelay.call_args.args[0]


class EnemyAttackPacingTests(unittest.TestCase):
    def test_a_defeated_or_noncombat_enemy_cannot_begin_an_attack(self):
        for state, hp in (('Death', 0), ('Battle', 0), ('Death', 100)):
            with self.subTest(state=state, hp=hp):
                fsm = makeCombatFSM([InventoryType.CutlassSlash])
                fsm.state = state
                fsm.avatar.getHp = lambda hp=hp: [hp, False]
                task = SimpleNamespace(again='again', done='done', setDelay=Mock())

                self.assertEqual(fsm._chooseNextAttack(task), task.done)
                fsm.avatar.useTargetedSkill.assert_not_called()

    def test_attacks_are_two_to_four_seconds_apart_however_long_their_effect_lasts(self):
        fsm = makeCombatFSM([])
        self.assertGreater(WeaponGlobals.getAttackDuration(InventoryType.DollCurse), 30)
        for skillId in (InventoryType.CutlassSlash, InventoryType.DollCurse, EnemySkills.STUMP_STOMP):
            for roll, expected in ((0.0, 2.0), (1.0, 4.0)):
                with patch('pirates.battle.EnemyGlobals.random.random', return_value=roll):
                    self.assertAlmostEqual(fsm.getAttackInterval(skillId),
                        max(expected, WeaponGlobals.getAnimTime(skillId)))

    def test_grenades_are_slower_than_other_attacks(self):
        fsm = makeCombatFSM([])
        for roll, expected in ((0.0, 6.0), (1.0, 12.0)):
            with patch('pirates.battle.EnemyGlobals.random.random', return_value=roll):
                self.assertAlmostEqual(fsm.getAttackInterval(InventoryType.GrenadeExplosion), expected)

    def test_a_long_attack_animation_is_never_cut_short(self):
        fsm = makeCombatFSM([])
        animTime = WeaponGlobals.getAnimTime(InventoryType.CutlassBladestorm)
        self.assertGreater(animTime, 4.0)
        self.assertAlmostEqual(fsm.getAttackInterval(InventoryType.CutlassBladestorm), animTime)

    def test_a_recharging_skill_is_not_used_again_until_it_is_ready(self):
        fsm = makeCombatFSM([EnemySkills.STUMP_STOMP, EnemySkills.STUMP_SLAP_LEFT])
        recharge = WeaponGlobals.getAttackRechargeTime(EnemySkills.STUMP_STOMP)
        with patch('pirates.pirate.BattleNPCGameFSMAI.random.choice', side_effect=lambda skills: skills[0]):
            self.assertEqual(attack(fsm)[0], EnemySkills.STUMP_STOMP)
            fsm.now += recharge - 0.1
            self.assertEqual(attack(fsm)[0], EnemySkills.STUMP_SLAP_LEFT)
            fsm.now += 0.1
            self.assertEqual(attack(fsm)[0], EnemySkills.STUMP_STOMP)

    def test_an_enemy_with_one_slow_skill_waits_but_not_for_ever(self):
        fsm = makeCombatFSM([InventoryType.DollShackles])
        self.assertGreater(WeaponGlobals.getAttackRechargeTime(InventoryType.DollShackles), fsm.MaxAttackWait)
        self.assertEqual(attack(fsm)[0], InventoryType.DollShackles)

        fsm.now += fsm.MaxAttackWait - 0.1
        self.assertEqual(attack(fsm), (None, fsm.AttackRetryDelay))

        fsm.now += 0.1
        self.assertEqual(attack(fsm)[0], InventoryType.DollShackles)

    def test_moving_about_does_not_restart_the_wait_for_the_next_attack(self):
        fsm = makeCombatFSM([InventoryType.CutlassSlash])
        with patch.object(builtins, 'taskMgr', Mock()) as manager:
            fsm.beginAttackingTarget()
            self.assertEqual(manager.doMethodLater.call_args.args[0], WeaponGlobals.SHORT_DELAY)

            # the target steps away before the first swing, we don't wind up again
            fsm.now += 2.0
            fsm.stopAttackingTarget()
            fsm.beginAttackingTarget()
            self.assertAlmostEqual(manager.doMethodLater.call_args.args[0], 0.5)

            interval = attack(fsm)[1]
            fsm.now += 1.0
            fsm.beginAttackingTarget()
            self.assertAlmostEqual(manager.doMethodLater.call_args.args[0], interval - 1.0)

    def test_the_next_fight_starts_afresh(self):
        fsm = makeCombatFSM([InventoryType.DollShackles])
        attack(fsm)
        fsm._hasTaunted = True
        fsm.resetCombat()
        self.assertEqual(fsm.getReadySkills([InventoryType.DollShackles]), [InventoryType.DollShackles])
        self.assertFalse(fsm._hasTaunted)
        with patch.object(builtins, 'taskMgr', Mock()) as manager:
            fsm.beginAttackingTarget()
            self.assertEqual(manager.doMethodLater.call_args.args[0], WeaponGlobals.SHORT_DELAY)


class EnemyTauntTests(unittest.TestCase):
    def makeFSM(self, effects=None, taunters=None):
        fsm = makeCombatFSM([InventoryType.CutlassSlash], effects, taunters)
        self.taunter = SimpleNamespace(doId=43, alive=True)
        fsm.air.doId2do[43] = self.taunter
        return fsm

    def test_a_taunted_enemy_goes_after_whoever_taunted_it(self):
        fsm = self.makeFSM([WeaponGlobals.C_TAUNT], [43])
        attack(fsm)
        self.assertIs(fsm.avatar.currentTarget, self.taunter)
        self.assertIs(fsm.avatar.useTargetedSkill.call_args.args[1], self.taunter)

    def test_the_latest_taunt_wins_and_outlives_its_taunter(self):
        fsm = self.makeFSM([WeaponGlobals.C_TAUNT], [43, 44])
        latest = SimpleNamespace(doId=44, alive=True)
        fsm.air.doId2do[44] = latest
        self.assertIs(fsm.getTaunter(), latest)
        latest.alive = False
        self.assertIs(fsm.getTaunter(), self.taunter)

    def test_an_enemy_is_left_alone_without_a_taunt(self):
        fsm = self.makeFSM([], [43])
        self.assertFalse(fsm.switchToTaunter())
        fsm.avatar.b_setCurrentTarget.assert_not_called()

    def test_a_new_target_is_the_taunter_over_any_other_attacker(self):
        fsm = self.makeFSM([WeaponGlobals.C_TAUNT], [43])
        fsm.avatar.currentTarget = None
        fsm.air.targetMgr.getAttackers.return_value = []
        self.assertIs(fsm.findNewAttackTarget(), self.taunter)
        fsm.air.targetMgr.findTargetableObject.assert_not_called()

    def test_a_chasing_enemy_turns_round_for_its_taunter(self):
        fsm = self.makeFSM([WeaponGlobals.C_TAUNT], [43])
        fsm.getCurrentOrNextState = lambda: 'AttackChase'
        fsm.findNextWalkToPoint = Mock()
        fsm._stopMovement = Mock()
        fsm.avatar.getDistance = lambda other: 10
        fsm._BattleNPCGameFSMAI__movementInterval = None
        fsm._BattleNPCGameFSMAI__updateBattleState(SimpleNamespace(cont='cont', done='done'))
        fsm._stopMovement.assert_called_once_with()
        self.assertIs(fsm.avatar.currentTarget, self.taunter)

    def test_a_voodoo_doll_attunes_the_taunter(self):
        fsm = self.makeFSM([WeaponGlobals.C_TAUNT], [43])
        old = fsm.avatar.currentTarget
        old.removeSkillEffect = Mock()
        self.taunter.addSkillEffect = Mock()
        fsm.attunedTargetIds = [old.doId]
        fsm.switchToTaunter()
        old.removeSkillEffect.assert_called_once_with(WeaponGlobals.C_ATTUNE, 1000)
        self.taunter.addSkillEffect.assert_called_once_with(WeaponGlobals.C_ATTUNE, 0, 1000)
        self.assertEqual(fsm.attunedTargetIds, [43])


class EnemyRunningTests(unittest.TestCase):
    def makeFSM(self, effects=()):
        area = NodePath('area')
        self.addCleanup(area.removeNode)

        class NPC(NodePath):
            doId = 1000

            def getParentObj(self):
                return area

            def getSkillEffectIds(self):
                return list(effects)

            def uniqueName(self, name):
                return '%s-1000' % name

        npc = NPC('npc')
        npc.reparentTo(area)
        npc.posInterval = Mock()
        npc.kickPosHprBroadcast = Mock()
        fsm = BattleNPCGameFSMAI.__new__(BattleNPCGameFSMAI)
        fsm.avatar = npc
        fsm.acceptOnce = Mock()
        return fsm, area

    def walk(self, fsm, *args, **kwargs):
        fsm.walkToPoint(*args, **kwargs)
        duration, point = fsm.avatar.posInterval.call_args.args
        return duration, Point3(*point)

    def test_a_long_chase_is_run_a_second_at_a_time(self):
        fsm, area = self.makeFSM()
        duration, point = self.walk(fsm, Point3(100, 0, 0), area, 20.0, 1.0)
        self.assertAlmostEqual(duration, 1.0)
        self.assertEqual(point, Point3(20, 0, 0))

    def test_the_last_step_of_a_chase_is_run_at_the_same_speed(self):
        fsm, area = self.makeFSM()
        duration, point = self.walk(fsm, Point3(5, 0, 0), area, 20.0, 1.0)
        self.assertAlmostEqual(duration, 0.25)
        self.assertEqual(point, Point3(5, 0, 0))

    def test_a_slowed_enemy_runs_at_half_speed(self):
        fsm, area = self.makeFSM([WeaponGlobals.C_SLOW])
        duration, point = self.walk(fsm, Point3(100, 0, 0), area, 20.0, 1.0)
        self.assertAlmostEqual(duration, 2.0)
        self.assertEqual(point, Point3(20, 0, 0))

    def test_an_enemy_runs_back_to_its_post(self):
        fsm, area = self.makeFSM()
        fsm.getPatrolOrigin = lambda: Point3(100, 0, 0)
        fsm._returnToSpawn(SimpleNamespace(done='done'))
        duration, point = fsm.avatar.posInterval.call_args.args
        self.assertAlmostEqual(duration, 100 / fsm.RunSpeed.getValue())
        self.assertEqual(Point3(*point), Point3(100, 0, 0))


class EnemyFightScenarioTests(unittest.TestCase):
    """A whole fight run on the task manager, from the first swing to the walk home."""

    Step = 0.1

    def setUp(self):
        self.area = NodePath('area')
        self.addCleanup(self.area.removeNode)
        clock = ClockObject.getGlobalClock()
        mode, dt = clock.getMode(), clock.getDt()
        self.addCleanup(lambda: (clock.setMode(mode), clock.setDt(dt)))
        clock.setMode(ClockObject.MNonRealTime)
        clock.setDt(self.Step)
        builtins.taskMgr.step()

    def test_an_enemy_runs_down_its_target_and_gives_up_on_one_that_outruns_it(self):
        area = self.area
        attacks = []
        clock = ClockObject.getGlobalClock()

        class Player(NodePath):
            doId = 42

            def getParentObj(self):
                return area

        player = Player('player')
        player.reparentTo(area)
        player.setX(30)

        class NPC(NodePath):
            doId = 987700
            isNpc = True
            avatarType = AvatarTypes.Cadet
            currentWeaponId = InventoryType.CutlassWeaponL1
            currentTarget = player
            isWeaponDrawn = False

            def getParentObj(self):
                return area

            def getSpawnNode(self):
                return SimpleNamespace(objectData={})

            def getSpawnPos(self):
                return (0, 0, 0)

            def getStartState(self):
                return 'Idle'

            def uniqueName(self, name):
                return '%s-%s' % (name, self.doId)

            taskName = uniqueName

            def getSkillEffectIds(self):
                return []

            def isTargetValid(self, candidate):
                return candidate is player

            def b_setCurrentTarget(self, doId):
                self.currentTarget = player if doId else None

            def useTargetedSkill(self, avatar, target, skillId, *args):
                attacks.append((clock.getFrameTime(), skillId, self.getDistance(target)))

        npc = NPC('npc')
        npc.reparentTo(area)
        for name in ('d_setGameState', 'kickPosHprBroadcast', 'startLookAt', 'stopLookAt', 'd_setChat',
                'b_setCurrentWeapon', 'b_setAnimSet', 'b_setHp', 'b_setMojo'):
            setattr(npc, name, Mock())

        npc.getHp = lambda: [100, False]

        for name in ('getTauntPhrase', 'getBreakCombatPhrase', 'getMaxHp', 'getMaxMojo'):
            setattr(npc, name, Mock(return_value=0))

        targetMgr = Mock()
        targetMgr.getAttackers.return_value = []
        fsm = BattleNPCGameFSMAI(SimpleNamespace(targetMgr=targetMgr,
            battleMgr=BattleManagerAI.__new__(BattleManagerAI), doId2do={}), npc)
        self.addCleanup(npc.removeNode)
        self.addCleanup(fsm.destroy)

        def run(seconds, move=0.0):
            for _ in range(int(round(seconds / self.Step))):
                player.setX(player.getX() + move * self.Step)
                builtins.taskMgr.step()

        fsm.demand('Battle')
        run(3.0)
        self.assertEqual(fsm.state, 'Battle')
        self.assertLessEqual(npc.getDistance(player), 6.0)

        run(20.0)
        gaps = [later[0] - earlier[0] for earlier, later in zip(attacks, attacks[1:])]
        self.assertGreaterEqual(len(gaps), 4)
        self.assertTrue(all(2.0 - 1e-6 <= gap <= 4.0 + 2 * self.Step for gap in gaps), gaps)

        # a player runs faster than the enemy does, which gives up at the end of it's leash
        run(5.0, move=24.0)
        self.assertEqual(fsm.state, 'AttackChase')
        self.assertGreater(npc.getX(), 60.0)
        self.assertGreater(npc.getDistance(player), 10.0)

        run(5.0, move=24.0)
        self.assertIn(fsm.state, ('BreakCombat', 'Idle'))
        leash = EnemyGlobals.AGGRO_RADIUS_TOLERANCE
        farthest = npc.getX()
        self.assertLess(farthest, leash + 20.0)

        # it runs home rather than appearing there
        run(1.0)
        self.assertGreater(npc.getX(), 0.0)
        run(10.0)
        self.assertEqual(fsm.state, 'Idle')
        self.assertAlmostEqual(npc.getX(), 0.0, places=3)
        npc.b_setHp.assert_called()


class EnemyGangUpTests(unittest.TestCase):
    def setUp(self):
        self.area = NodePath('area')
        self.addCleanup(self.area.removeNode)
        self.npcs = {}
        self.battleMgr = SimpleNamespace(obeysPirateCode=Mock(return_value=True),
            getModifiedExperienceGrade=Mock(return_value=EnemyGlobals.YELLOW))
        self.air = SimpleNamespace(doId2do=self.npcs, battleMgr=self.battleMgr)
        self.mgr = NPCFactionBattleMgrAI(self.air)
        self.pirate = self.makePirate(10)

    def makePirate(self, level):
        return SimpleNamespace(doId=42, isNpc=False, getLevel=lambda: level,
            getTeam=lambda: PiratesGlobals.PLAYER_TEAM, getDamagable=lambda: True, getImmortal=lambda: False)

    def makeNPC(self, doId, x, avatarType=AvatarTypes.Clod, team=PiratesGlobals.UNDEAD_TEAM,
            state='Idle', parentId=1, **attributes):
        node = self.area.attachNewNode('npc-%d' % doId)
        node.setX(x)
        npc = SimpleNamespace(doId=doId, parentId=parentId, avatarType=avatarType, currentTarget=None,
            aggroMode=EnemyGlobals.AGGRO_MODE_DEFAULT)
        npc.state = state
        npc.getTeam = lambda: team
        npc.getHp = lambda: [100, False]
        npc.isDeleted = lambda: False
        npc.getParent = node.getParent
        npc.getParentObj = lambda: self.area
        npc.getPos = node.getPos
        npc.gameFSM = SimpleNamespace(getCurrentOrNextState=lambda: npc.state, getUsableSkills=lambda: [1],
            joinFight=Mock(side_effect=lambda target: self.engage(npc, target)))
        for name, value in attributes.items():
            setattr(npc, name, value)

        self.npcs[doId] = npc
        self.mgr.addNPC(npc)
        return npc

    def engage(self, npc, target):
        npc.currentTarget = target
        npc.state = 'Battle'

    def makeCaller(self, **kwargs):
        caller = self.makeNPC(1, 0, **kwargs)
        self.engage(caller, self.pirate)
        return caller

    def callForHelp(self, caller, roll=0.0):
        with patch('pirates.battle.NPCFactionBattleMgrAI.random.random', return_value=roll):
            return [npc.doId for npc in self.mgr.callForHelp(caller, self.pirate)]

    def test_idle_enemies_close_by_join_in(self):
        caller = self.makeCaller()
        self.makeNPC(2, EnemyGlobals.TEAM_AGGRO_RADIUS, avatarType=AvatarTypes.Sludge, state='Patrol')
        self.makeNPC(3, -5, state='Walk')
        self.makeNPC(4, EnemyGlobals.TEAM_AGGRO_RADIUS + 1)
        self.assertEqual(self.callForHelp(caller), [3, 2])
        self.npcs[2].gameFSM.joinFight.assert_called_once_with(self.pirate)

    def test_each_of_them_only_sometimes_joins(self):
        caller = self.makeCaller()
        self.makeNPC(2, 5)
        chance = EnemyGlobals.BASE_GANGUP_CHANCE / 100.0
        self.assertEqual(self.callForHelp(caller, chance), [])
        self.assertEqual(self.callForHelp(caller, chance - 0.01), [2])

    def test_ganging_up_can_be_turned_off(self):
        caller = self.makeCaller()
        self.makeNPC(2, 5)
        self.mgr.gangUpChance = 0
        self.assertEqual(self.callForHelp(caller), [])

    def test_the_weaker_the_pirate_the_fewer_come(self):
        for level, expected in ((EnemyGlobals.NEWBIE_GANGUP_HELP_LEVEL, 0),
                (EnemyGlobals.LOW_LEVEL_GANGUP_HELP_LEVEL, 1), (6, EnemyGlobals.GANGUP_LIMIT - 1)):
            with self.subTest(level=level):
                self.setUp()
                self.pirate = self.makePirate(level)
                caller = self.makeCaller()
                for doId in range(2, 10):
                    self.makeNPC(doId, doId)

                self.assertEqual(len(self.callForHelp(caller)), expected)

    def test_those_already_fighting_the_pirate_count_towards_the_limit(self):
        caller = self.makeCaller()
        for doId in range(2, 2 + EnemyGlobals.GANGUP_LIMIT - 1):
            self.engage(self.makeNPC(doId, 40 + doId), self.pirate)

        self.makeNPC(20, 5)
        self.assertEqual(self.callForHelp(caller), [])

    def test_only_free_enemies_of_the_same_kind_come(self):
        caller = self.makeCaller()
        self.makeNPC(2, 1, avatarType=AvatarTypes.Cadet, team=PiratesGlobals.NAVY_TEAM)
        self.makeNPC(3, 1, avatarType=AvatarTypes.Crab)
        self.makeNPC(4, 1, state='Battle')
        self.makeNPC(5, 1, state='Ambush')
        self.makeNPC(6, 1, state='BreakCombat')
        self.makeNPC(7, 1, aggroMode=EnemyGlobals.AGGRO_MODE_NEVER)
        self.makeNPC(8, 1, isStationary=lambda: True)
        self.makeNPC(9, 1, parentId=2)
        self.assertEqual(self.callForHelp(caller), [])

    def test_beasts_only_answer_their_own_kind(self):
        caller = self.makeCaller(avatarType=AvatarTypes.Crab)
        self.makeNPC(2, 1, avatarType=AvatarTypes.Crab)
        self.makeNPC(3, 1, avatarType=AvatarTypes.Alligator)
        self.assertEqual(self.callForHelp(caller), [2])

    def test_those_who_would_ignore_the_pirate_stay_out_of_it(self):
        caller = self.makeCaller()
        self.makeNPC(2, 1)
        self.battleMgr.getModifiedExperienceGrade.return_value = EnemyGlobals.GREY
        self.assertEqual(self.callForHelp(caller), [])

    def makeFSM(self, npc):
        fsm = EnemyCombatFSM.__new__(EnemyCombatFSM)
        fsm.avatar = npc
        fsm.air = SimpleNamespace(npcFactionBattleMgr=Mock())
        return fsm

    def test_a_fight_is_only_called_out_once(self):
        fsm = self.makeFSM(SimpleNamespace(currentTarget=self.pirate))
        manager = fsm.air.npcFactionBattleMgr
        fsm.callForHelp()
        fsm.callForHelp()
        manager.callForHelp.assert_called_once_with(fsm.avatar, self.pirate)

        fsm.resetCombat()
        fsm.callForHelp()
        self.assertEqual(manager.callForHelp.call_count, 2)

    def test_rival_enemies_and_those_answering_a_call_do_not_call(self):
        fsm = self.makeFSM(SimpleNamespace(currentTarget=SimpleNamespace(isNpc=True)))
        fsm.callForHelp()
        fsm.avatar.currentTarget = self.pirate
        fsm.avatar.handleClientAggro = Mock()
        fsm.joinFight(self.pirate)
        fsm.callForHelp()
        fsm.air.npcFactionBattleMgr.callForHelp.assert_not_called()
        fsm.avatar.handleClientAggro.assert_called_once_with(self.pirate)

    def test_enemies_ganging_up_now_and_then_crow_about_it(self):
        fsm = self.makeFSM(SimpleNamespace(d_setChat=Mock(), getTeamTalkPhrase=lambda: 'We outnumber ye!'))
        manager = fsm.air.npcFactionBattleMgr
        roll = 'pirates.pirate.BattleNPCGameFSMAI.random.random'
        manager.countGang.return_value = 1
        with patch(roll, return_value=0.0):
            fsm.teamTalk(self.pirate)

        manager.countGang.return_value = 2
        with patch(roll, return_value=EnemyGlobals.TEAMTALK_PROB / 100.0):
            fsm.teamTalk(self.pirate)

        fsm.avatar.d_setChat.assert_not_called()
        with patch(roll, return_value=0.0):
            fsm.teamTalk(self.pirate)

        fsm.avatar.d_setChat.assert_called_once_with('We outnumber ye!')


class EnemyGangUpScenarioTests(unittest.TestCase):
    def test_setting_upon_one_enemy_brings_its_neighbour_but_not_the_whole_camp(self):
        area = NodePath('area')
        self.addCleanup(area.removeNode)

        class Pirate(NodePath):
            doId = 42
            isNpc = False

            def getParentObj(self):
                return area

            def getTeam(self):
                return PiratesGlobals.PLAYER_TEAM

            def getLevel(self):
                return 10

            def getDamagable(self):
                return True

            def getImmortal(self):
                return False

        pirate = Pirate('pirate')
        pirate.reparentTo(area)
        pirate.setX(-5)
        air = SimpleNamespace(targetMgr=Mock(), doId2do={},
            battleMgr=SimpleNamespace(obeysPirateCode=lambda *args: True,
                getModifiedExperienceGrade=lambda *args: EnemyGlobals.YELLOW))
        air.targetMgr.getAttackers.return_value = []
        air.npcFactionBattleMgr = manager = NPCFactionBattleMgrAI(air)

        class NPC(NodePath):
            isNpc = True
            avatarType = AvatarTypes.Clod
            currentTarget = None
            currentWeaponId = 0
            isWeaponDrawn = False
            parentId = 1
            aggroMode = EnemyGlobals.AGGRO_MODE_DEFAULT

            def __init__(self, doId, x):
                NodePath.__init__(self, 'npc-%d' % doId)
                self.doId = doId
                self.reparentTo(area)
                self.setX(x)
                for name in ('d_setGameState', 'startLookAt', 'stopLookAt', 'd_setChat', 'b_setCurrentWeapon',
                        'b_setAnimSet', 'kickPosHprBroadcast'):
                    setattr(self, name, Mock())

                self.gameFSM = BattleNPCGameFSMAI(air, self)
                self.gameFSM.getUsableSkills = lambda: [InventoryType.CutlassSlash]

            def getParentObj(self):
                return area

            def getTeam(self):
                return PiratesGlobals.UNDEAD_TEAM

            def getHp(self):
                return [100, False]

            def isDeleted(self):
                return False

            def getSkillEffectIds(self):
                return []

            def isTargetValid(self, candidate):
                return candidate is pirate

            def uniqueName(self, name):
                return '%s-%s' % (name, self.doId)

            taskName = uniqueName

            def getSpawnNode(self):
                return None

            def b_setCurrentTarget(self, doId):
                self.currentTarget = pirate if doId else None

            def handleClientAggro(self, avatar):
                self.b_setCurrentTarget(avatar.doId)
                self.gameFSM.demand('Battle')

        # the third stands near the second, out of earshot of the first
        npcs = [NPC(987801, 0), NPC(987802, 12), NPC(987803, 24)]
        for npc in npcs:
            air.doId2do[npc.doId] = npc
            manager.addNPC(npc)
            self.addCleanup(npc.gameFSM.destroy)
            npc.gameFSM.demand('Idle')

        with patch('pirates.battle.NPCFactionBattleMgrAI.random.random', return_value=0.0):
            npcs[0].handleClientAggro(pirate)

        self.assertEqual([npc.gameFSM.state for npc in npcs], ['Battle', 'Battle', 'Idle'])
        self.assertIs(npcs[1].currentTarget, pirate)
        self.assertEqual(manager.countGang(pirate), 2)


class EnemyChatterTests(unittest.TestCase):
    def makeNPC(self, avatarType):
        npc = DistributedBattleNPCAI.__new__(DistributedBattleNPCAI)
        npc.avatarType = avatarType
        npc.sendUpdate = Mock()
        return npc

    def test_each_faction_speaks_up_as_often_as_it_is_given_to(self):
        # the types enemies actually spawn as, not only their bare factions
        for avatarType, chance in ((AvatarTypes.Cadet, EnemyGlobals.NAVY_TALK_PROB),
                (AvatarTypes.Mercenary, EnemyGlobals.EITC_TALK_PROB),
                (AvatarTypes.Clod, EnemyGlobals.SKELETON_TALK_PROB),
                (AvatarTypes.FrenchUndeadA, EnemyGlobals.SKELETON_TALK_PROB)):
            npc = self.makeNPC(avatarType)
            self.assertTrue(npc.getTeamTalkPhrase())
            for getPhrase in (npc.getAggroPhrase, npc.getTauntPhrase, npc.getBreakCombatPhrase):
                with patch('pirates.battle.DistributedBattleNPCAI.random.random', return_value=(chance - 1) / 100.0):
                    self.assertTrue(getPhrase())

                with patch('pirates.battle.DistributedBattleNPCAI.random.random', return_value=chance / 100.0):
                    self.assertEqual(getPhrase(), '')

    def test_saying_nothing_is_not_sent(self):
        npc = self.makeNPC(AvatarTypes.Navy)
        npc.d_setChat('')
        npc.sendUpdate.assert_not_called()
        npc.d_setChat('Halt!')
        npc.sendUpdate.assert_called_once_with('setChat', ['Halt!', 0])


if __name__ == '__main__':
    unittest.main()


class NPCWanderEligibilityTests(unittest.TestCase):
    def makeNPC(self, cls=DistributedBattleNPCAI, objectData=None, ambush=False, parent=None):
        npc = cls.__new__(cls)
        npc.ambush = ambush
        npc.spawnNode = SimpleNamespace(objectData=objectData if objectData is not None else {'AnimSet': 'default'})
        npc.getParent = lambda: parent if parent is not None else NodePath('island')
        return npc

    def test_default_enemies_wander(self):
        self.assertTrue(self.makeNPC().canWander())

    def test_posed_guarding_ambushing_or_ship_enemies_stay_put(self):
        self.assertFalse(self.makeNPC(objectData={'AnimSet': 'sit'}).canWander())
        self.assertFalse(self.makeNPC(objectData={'AnimSet': 'default', 'Guard Radius': 3}).canWander())
        self.assertFalse(self.makeNPC(ambush=True).canWander())
        self.assertFalse(self.makeNPC(parent=NodePath()).canWander())
        self.assertFalse(self.makeNPC(cls=DistributedNPCTownfolkAI).canWander())


class NPCFactionBattleTests(unittest.TestCase):
    def setUp(self):
        self.area = NodePath('area')
        self.npcs = {}
        self.air = SimpleNamespace(doId2do=self.npcs,
            battleMgr=SimpleNamespace(obeysPirateCode=Mock(return_value=True)))
        self.mgr = NPCFactionBattleMgrAI(self.air)

    def makeNPC(self, doId, team, avatarType, pos, state='Patrol', parentId=1, skills=(1,)):
        node = self.area.attachNewNode('npc-%d' % doId)
        node.setPos(*pos)
        npc = SimpleNamespace(doId=doId, parentId=parentId, avatarType=avatarType, currentWeaponId=0,
            aggroMode=EnemyGlobals.AGGRO_MODE_DEFAULT)
        npc.getTeam = lambda: team
        npc.getName = lambda: 'npc'
        npc.getAggroRadius = lambda: EnemyGlobals.INSTANT_AGGRO_RADIUS_DEFAULT
        npc.getHp = lambda: [100, False]
        npc.getDamagable = lambda: True
        npc.getImmortal = lambda: False
        npc.isDeleted = lambda: False
        npc.getParent = node.getParent
        npc.getParentObj = lambda: self.area
        npc.getPos = node.getPos
        npc.gameFSM = SimpleNamespace(getCurrentOrNextState=lambda: state, getUsableSkills=lambda: list(skills))
        npc.handleClientAggro = Mock()
        self.npcs[doId] = npc
        self.mgr.addNPC(npc)
        return npc

    def assertFought(self, npc, rival):
        npc.handleClientAggro.assert_called_once_with(rival)
        rival.handleClientAggro.assert_called_once_with(npc)

    def assertIdle(self, *npcs):
        for npc in npcs:
            npc.handleClientAggro.assert_not_called()

    def test_navy_and_undead_in_range_fight_each_other(self):
        navy = self.makeNPC(1, PiratesGlobals.NAVY_TEAM, AvatarTypes.Cadet, (0, 0, 0))
        undead = self.makeNPC(2, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Clod, (10, 0, 0), state='Idle')
        self.mgr.matchRivals()
        self.assertFought(navy, undead)

    def test_french_and_spanish_undead_fight_each_other(self):
        french = self.makeNPC(1, PiratesGlobals.FRENCH_UNDEAD_TEAM, AvatarTypes.FrenchUndeadA, (0, 0, 0))
        spanish = self.makeNPC(2, PiratesGlobals.SPANISH_UNDEAD_TEAM, AvatarTypes.SpanishUndeadA, (0, 15, 0))
        self.mgr.matchRivals()
        self.assertFought(french, spanish)

    def test_every_npc_only_takes_on_its_nearest_rival(self):
        navy = self.makeNPC(1, PiratesGlobals.NAVY_TEAM, AvatarTypes.Cadet, (0, 0, 0))
        far = self.makeNPC(2, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Clod, (15, 0, 0))
        near = self.makeNPC(3, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Clod, (5, 0, 0))
        self.mgr.matchRivals()
        self.assertFought(navy, near)
        self.assertIdle(far)

    def test_allies_creatures_and_townsfolk_do_not_fight(self):
        self.makeNPC(1, PiratesGlobals.NAVY_TEAM, AvatarTypes.Cadet, (0, 0, 0))
        self.makeNPC(2, PiratesGlobals.TRADING_CO_TEAM, AvatarTypes.TradingCoTracks[0], (1, 0, 0))
        self.makeNPC(3, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Crab, (2, 0, 0))
        self.makeNPC(4, PiratesGlobals.VILLAGER_TEAM, AvatarTypes.Commoner, (3, 0, 0))
        # the undead of another area are nowhere near...
        self.makeNPC(5, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Clod, (4, 0, 0), parentId=2)
        self.assertEqual(self.mgr.matchRivals(), [])
        self.assertIdle(*self.npcs.values())

    def test_out_of_range_busy_or_unable_npcs_do_not_fight(self):
        navy = self.makeNPC(1, PiratesGlobals.NAVY_TEAM, AvatarTypes.Cadet, (0, 0, 0))
        far = self.makeNPC(2, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Clod, (60, 0, 0))
        fighting = self.makeNPC(3, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Clod, (5, 0, 0), state='Battle')
        ambushing = self.makeNPC(4, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Clod, (6, 0, 0), state='Ambush')
        unarmed = self.makeNPC(5, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Clod, (7, 0, 0), skills=())
        self.mgr.matchRivals()
        self.assertIdle(navy, far, fighting, ambushing, unarmed)

    def test_pirate_code_blocked_pairs_do_not_fight(self):
        navy = self.makeNPC(1, PiratesGlobals.NAVY_TEAM, AvatarTypes.Cadet, (0, 0, 0))
        undead = self.makeNPC(2, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Clod, (5, 0, 0))
        # the undead's gun may not be used on the navy, the navy would be fighting alone...
        self.air.battleMgr.obeysPirateCode.side_effect = lambda attacker, target: attacker is not undead
        self.mgr.matchRivals()
        self.assertIdle(navy, undead)

    def test_find_rival_for_sets_the_rival_upon_the_victor(self):
        navy = self.makeNPC(1, PiratesGlobals.NAVY_TEAM, AvatarTypes.Cadet, (0, 0, 0), state='Battle')
        undead = self.makeNPC(2, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Clod, (8, 0, 0))
        self.makeNPC(3, PiratesGlobals.UNDEAD_TEAM, AvatarTypes.Clod, (80, 0, 0))
        self.assertIs(self.mgr.findRivalFor(navy), undead)
        undead.handleClientAggro.assert_called_once_with(navy)

        self.mgr.removeNPC(undead)
        self.assertIsNone(self.mgr.findRivalFor(navy))
