import subprocess
import sys
import textwrap
import unittest
from tests import REPO_ROOT


CLIENT_PATH_CHECK = textwrap.dedent("""
    import builtins
    import sys
    import types
    from types import SimpleNamespace
    from unittest.mock import Mock, patch

    from direct.showbase.ShowBase import ShowBase
    from direct.interval.IntervalGlobal import Func, Sequence, Wait
    from panda3d.core import NodePath, PandaNode, TextNode

    base = ShowBase(windowType='none')
    beacon = types.ModuleType('pirates.pvp.Beacon')
    beacon.getBeacon = lambda parent: parent.attachNewNode('beacon')
    sys.modules['pirates.pvp.Beacon'] = beacon
    import pirates.pvp
    pirates.pvp.Beacon = beacon
    chat_manager = types.ModuleType('pirates.chat.PiratesChatManager')
    chat_manager.PiratesChatManager = type('PiratesChatManager', (), {})
    sys.modules['pirates.chat.PiratesChatManager'] = chat_manager

    from otp.otpbase import OTPGlobals
    OTPGlobals.InterfaceFontPath = None
    OTPGlobals.InterfaceFont = TextNode.getDefaultFont()
    OTPGlobals.getInterfaceFont = lambda: TextNode.getDefaultFont()

    from pirates.interact.InteractiveBase import InteractiveBase
    from pirates.pirate.DistributedPlayerPirate import DistributedPlayerPirate
    from pirates.pirate.LocalPirateGameFSM import LocalPirateGameFSM
    from pirates.piratesbase import PiratesGlobals, PLocalizer
    from pirates.world.DistributedGameArea import DistributedGameArea

    class Label(dict):
        def show(self):
            self['shown'] = True

        def hide(self):
            self['shown'] = False

        def setAlphaScale(self, value):
            self['alpha'] = value

    class Disk:
        def hide(self):
            pass

        def show(self):
            pass

        def setColorScale(self, *args):
            pass

    class GameState:
        def __init__(self, value):
            self.value = value

        def getCurrentOrNextState(self):
            return self.value

        def request(self, value, *args):
            self.value = value

    area = DistributedGameArea.__new__(DistributedGameArea)
    NodePath.__init__(area, 'revive-area')
    world = SimpleNamespace(getType=lambda: PiratesGlobals.INSTANCE_MAIN)
    helper = SimpleNamespace(
        doId=101, getTeam=lambda: 99, getGameState=lambda: 'Battle',
        getParentId=lambda: 999, inPVP=lambda: True,
        guiMgr=SimpleNamespace(attuneSelection=SimpleNamespace(update=Mock())))
    base.localAvatar = helper
    builtins.localAvatar = helper
    base.cr = SimpleNamespace(activeWorld=world, interactionMgr=Mock())

    def make_target(do_id):
        target = DistributedPlayerPirate.__new__(DistributedPlayerPirate)
        NodePath.__init__(target, 'revive-target-%s' % do_id)
        InteractiveBase.__init__(target)
        target.doId = do_id
        target.userId = 0
        target.hp = 0
        target.maxHp = 100
        target.gameFSM = GameState('Death')
        target.proximityCollisionNodePath = NodePath(PandaNode('revive-sphere'))
        target._reviveInteractionSphereScale = 1
        target.hasProximityCollision = False
        target.useLabel = Label(text='')
        target.disk = Disk()
        target.isLocal = lambda: False
        target.getTeam = lambda: 1
        target.getParentId = lambda: 10
        target.getParentObj = lambda: area
        target.inPVP = lambda: False
        target.getSiegeTeam = lambda: 0
        target.sendUpdate = Mock()
        target.refreshStatusTray = Mock()
        target.hpChange = lambda quietly=0: None
        return target

    with patch.object(base.config, 'GetBool', return_value=False):
        fsm = LocalPirateGameFSM.__new__(LocalPirateGameFSM)
        fsm.av = SimpleNamespace(
            getSiegeTeam=lambda: 0,
            testTeleportFlag=lambda flag: False,
            getParentObj=lambda: area)
        assert fsm.getReviveDeathWindowWait() == 0
        disabled = make_target(199)
        disabled.updateReviveInteraction()
        assert not disabled.proximityText

    with patch.object(base.config, 'GetBool', return_value=True):
        fsm = LocalPirateGameFSM.__new__(LocalPirateGameFSM)
        fsm.av = SimpleNamespace(
            getSiegeTeam=lambda: 0,
            testTeleportFlag=lambda flag: False,
            getParentObj=lambda: area)
        assert fsm.getReviveDeathWindowWait() == 4.0
        for instance_type in (PiratesGlobals.INSTANCE_PVP, PiratesGlobals.INSTANCE_TM):
            base.cr.activeWorld = SimpleNamespace(getType=lambda: instance_type)
            assert fsm.getReviveDeathWindowWait() == 0
        base.cr.activeWorld = world
        fsm.av.getSiegeTeam = lambda: 1
        assert fsm.getReviveDeathWindowWait() == 0
        fsm.av.getSiegeTeam = lambda: 0
        fsm.av.getParentObj = lambda: NodePath('ship-parent')
        assert fsm.getReviveDeathWindowWait() == 0

        base.cr.activeWorld = world
        target = make_target(200)
        target.updateReviveInteraction()
        assert target.proximityText == PLocalizer.InteractRevive
        assert target.allowInteract
        assert target.proximityCollisionNodePath.getScale()[0] == 6.0

        target.setUserId(helper.doId)
        target.request('Use')
        assert target._reviveInProgress
        assert target.useLabel['text'] == PLocalizer.ReviveInProgress

        target.requestExit()
        assert target.sendUpdate.call_args.args[0] == 'requestExit'
        assert not target._reviveInProgress
        assert target.useLabel['text'] == PLocalizer.InteractRevive
        assert base.cr.interactionMgr.start.called

        completed = make_target(201)
        completed.updateReviveInteraction()
        completed.setUserId(helper.doId)
        completed.request('Use')
        completed.setUserId(0)
        completed.setHp(25, quietly=1)
        completed.setGameState('LandRoam', None, [])
        assert completed.getHp() == 25
        assert completed.getGameState() == 'LandRoam'
        assert completed.proximityText == ''
        assert completed.proximityCollisionNodePath.getScale()[0] == 1.0

    base.cr.activeWorld = None
    base.cr.interactionMgr = Mock()
    base.transitions = SimpleNamespace(letterboxOff=Mock(), fadeIn=Mock())
    base.musicMgr = SimpleNamespace(requestFadeOut=Mock())
    routed = []
    death_fsm = LocalPirateGameFSM.__new__(LocalPirateGameFSM)
    death_fsm.av = SimpleNamespace(
        getHp=lambda: 25, getSiegeTeam=lambda: 0,
        controlManager=SimpleNamespace(collisionsOn=Mock()),
        refreshStatusTray=Mock())
    death_fsm.deathTrack = Sequence(Wait(5), Func(lambda: routed.append(True)))
    death_fsm._reviveDeathRoutePending = True
    death_fsm.exitDeath()
    assert routed == []
""")


class ReviveClientPathTests(unittest.TestCase):
    def test_client_interaction_completion_cancellation_and_death_route(self):
        result = subprocess.run(
            [sys.executable, '-c', CLIENT_PATH_CHECK],
            cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
