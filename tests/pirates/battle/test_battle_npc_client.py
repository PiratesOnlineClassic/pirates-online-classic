import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from panda3d.core import NodePath, loadPrcFile, loadPrcFileData

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

from pirates.battle import DistributedBattleAvatar
from pirates.battle.DistributedBattleNPC import DistributedBattleNPC
from pirates.pirate import BattleAvatarGameFSM
from pirates.pirate.BattleNPCGameFSM import BattleNPCGameFSM
from pirates.distributed import DistributedTargetableObject
from pirates.uberdog.UberDogGlobals import InventoryType


class BattleNPCDeathPresentationTests(unittest.TestCase):

    def makeNpc(self, gameState):
        npc = DistributedBattleNPC.__new__(DistributedBattleNPC)
        NodePath.__init__(npc, 'battle-npc')
        npc.headingNode = npc.attachNewNode('heading')
        npc.canMove = True
        npc.canCheckFloors = False
        npc.floorChecksEnabled = False
        npc.lastSmoothPosUpdateTime = 0
        npc.enableZPrint = False
        npc.trackTerrain = Mock()
        npc.curAttackAnim = None
        npc.ouchAnim = None
        npc.gameFSM = SimpleNamespace(state=gameState, getCurrentOrNextState=lambda: gameState)
        npc.motionFSM = SimpleNamespace(motionAnimFSM=SimpleNamespace(updateNPCAnimState=Mock()))
        return npc

    def test_remote_smoothing_does_not_override_death_animation(self):
        npc = self.makeNpc('Death')
        with patch.object(DistributedBattleAvatar.DistributedBattleAvatar, 'smoothPosition'):
            npc.smoothPosition()

        npc.motionFSM.motionAnimFSM.updateNPCAnimState.assert_not_called()

    def test_remote_smoothing_still_updates_living_npc_animation(self):
        npc = self.makeNpc('Battle')
        with patch.object(DistributedBattleAvatar.DistributedBattleAvatar, 'smoothPosition'):
            npc.smoothPosition()

        npc.motionFSM.motionAnimFSM.updateNPCAnimState.assert_called_once()

    def test_late_skill_update_does_not_restart_attack_animation_after_death(self):
        npc = self.makeNpc('Death')
        npc.currentTarget = None
        with patch.object(DistributedBattleAvatar.DistributedBattleAvatar, 'playSkillMovie') as playSkillMovie:
            npc.playSkillMovie(1, 0, 1, 0)

        playSkillMovie.assert_not_called()

    def test_late_hit_keeps_damage_feedback_without_starting_ouch_animation(self):
        npc = self.makeNpc('Death')
        npc.isDisabled = Mock(return_value=False)
        npc.takeDamage = Mock()
        npc.PlayersInvulnerable = False
        npc.NoPain = False
        npc.avatarType = SimpleNamespace(isA=Mock(return_value=False))
        combatEffect = Mock()
        pos = (0, 0, 0)
        with patch.object(DistributedTargetableObject.CombatEffect, 'CombatEffect', return_value=combatEffect):
            npc.playOuch(InventoryType.CutlassHack, 0, [-10, 0, 0, 0, 0], None, pos)

        npc.takeDamage.assert_called_once_with(10, pos, bonus=0)
        combatEffect.reparentTo.assert_called_once_with(npc)
        combatEffect.setPos.assert_called_once_with(npc, *pos)
        combatEffect.play.assert_called_once_with()
        self.assertFalse(npc.NoPain)

    def test_living_npc_still_plays_skill_and_ouch_reactions(self):
        npc = self.makeNpc('Battle')
        npc.currentTarget = None
        with patch.object(DistributedBattleAvatar.DistributedBattleAvatar, 'playSkillMovie') as playSkillMovie, \
                patch.object(DistributedBattleAvatar.DistributedBattleAvatar, 'playOuch') as playOuch:
            npc.playSkillMovie(1, 0, 1, 0)
            npc.playOuch(1, 0, [-10, 0, 0, 0, 0], None, (0, 0, 0))

        playSkillMovie.assert_called_once()
        playOuch.assert_called_once()

    def test_npc_death_cancels_active_attack_presentation_before_death_entry(self):
        attackAnim = Mock()
        ouchAnim = Mock()
        avatar = SimpleNamespace(curAttackAnim=attackAnim, ouchAnim=ouchAnim,
            uniqueName=lambda name: name, doId=1)
        fsm = BattleNPCGameFSM.__new__(BattleNPCGameFSM)
        fsm.av = avatar

        with patch.object(BattleAvatarGameFSM.BattleAvatarGameFSM, 'enterDeath') as enterDeath:
            fsm.enterDeath()

        attackAnim.pause.assert_called_once_with()
        ouchAnim.pause.assert_called_once_with()
        self.assertIsNone(avatar.curAttackAnim)
        self.assertIsNone(avatar.ouchAnim)
        enterDeath.assert_called_once_with(fsm)

    def test_death_entry_without_attack_animation_is_safe(self):
        avatar = SimpleNamespace(curAttackAnim=None, ouchAnim=None, uniqueName=lambda name: name, doId=1)
        fsm = BattleNPCGameFSM.__new__(BattleNPCGameFSM)
        fsm.av = avatar

        with patch.object(BattleAvatarGameFSM.BattleAvatarGameFSM, 'enterDeath'):
            fsm.enterDeath()

        self.assertIsNone(avatar.curAttackAnim)


if __name__ == '__main__':
    unittest.main()
