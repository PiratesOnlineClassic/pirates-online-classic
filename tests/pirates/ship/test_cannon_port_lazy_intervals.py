import builtins
import unittest
from unittest.mock import Mock, patch

from panda3d.core import NodePath, loadPrcFile, loadPrcFileData

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

with patch.object(builtins.loader, 'loadFont', Mock()):
    from pirates.shipparts import CannonPort as cannonPortModule
    from pirates.shipparts.CannonPort import CannonPort
    from pirates.ship import ShipGlobals


class LazyCannonPortIntervalTests(unittest.TestCase):

    def makePort(self):
        port = CannonPort.__new__(CannonPort)
        NodePath.__init__(port, 'cannonPort')
        port._isEnabled = 1
        port.collSphereNodePath = None
        fakeProp = Mock()
        fakeProp.getLOD.return_value = NodePath('lod')
        fakeProp.getAnimNames.return_value = ['Open', 'Close', 'Fire']
        with patch.object(ShipGlobals, 'getActor', return_value=(None, fakeProp)):
            port._loadModel(ShipGlobals.BPCANNON)
        return port, fakeProp

    def test_load_does_not_create_intervals(self):
        port, fakeProp = self.makePort()
        fakeProp.actorInterval.assert_not_called()
        self.assertIsNone(port._openIval)
        self.assertIsNone(port._closeIval)
        self.assertIsNone(port._fireIval)

    def test_play_creates_only_the_used_interval_once(self):
        port, fakeProp = self.makePort()
        with patch('pirates.shipparts.CannonPort.Sequence'):
            port.playOpen()
            port.playOpen()
            port.playFire()
        self.assertEqual(fakeProp.actorInterval.call_count, 2)
        self.assertEqual([c.args[0] for c in fakeProp.actorInterval.call_args_list],
                         ['Open', 'Fire'])
        self.assertIsNone(port._closeIval)

    def test_open_interval_getter_appends_collsphere_func_once(self):
        port, fakeProp = self.makePort()
        fakeProp.actorInterval.side_effect = (
            lambda anim: cannonPortModule.Func(lambda: None))
        sphere = NodePath('sphere')
        port.collSphereNodePath = sphere

        first = port._getOpenIval()
        second = port._getOpenIval()

        self.assertIs(first, second)
        # the actor interval plus exactly one unstash Func...
        self.assertEqual(len(first.ivals), 2)

    def test_play_closed_creates_close_interval(self):
        port, fakeProp = self.makePort()
        fakeProp.actorInterval.side_effect = (
            lambda anim: cannonPortModule.Func(lambda: None))

        port.playClosed()

        self.assertEqual([c.args[0] for c in fakeProp.actorInterval.call_args_list],
                         ['Close'])
        self.assertIsNotNone(port._closeIval)
        self.assertIsNone(port._openIval)
        port.delete()

    def test_missing_anims_keep_interval_and_collision_timing(self):
        port, fakeProp = self.makePort()
        fakeProp.getAnimNames.return_value = []
        root = NodePath('root')
        port.collSphereNodePath = root.attachNewNode('sphere')
        port.collSphereNodePath.stash()

        opening = port._getOpenIval()
        closing = port._getCloseIval()
        firing = port._getFireIval()
        self.assertEqual([ival.getDuration() for ival in (opening, closing, firing)], [1.0] * 3)
        fakeProp.actorInterval.assert_not_called()
        self.assertTrue(port.collSphereNodePath.isStashed())
        opening.finish()
        self.assertFalse(port.collSphereNodePath.isStashed())
        closing.finish()
        self.assertTrue(port.collSphereNodePath.isStashed())

    def test_delete_pauses_lazy_intervals_and_bars_replay(self):
        port, fakeProp = self.makePort()
        fakeProp.actorInterval.side_effect = (
            lambda anim: cannonPortModule.Func(lambda: None))
        port._CannonPort__parent = None
        port.collSphereNodePath = None
        port.playOpen()
        port.playFire()
        self.assertEqual(fakeProp.actorInterval.call_count, 2)

        port.delete()

        self.assertIsNone(port._openIval)
        self.assertIsNone(port._closeIval)
        self.assertIsNone(port._fireIval)
        self.assertFalse(port.isEnabled())
        # a regenerated port binds fresh intervals to its own actor...
        port.playOpen()
        self.assertEqual(fakeProp.actorInterval.call_count, 2)

        fresh, freshProp = self.makePort()
        freshProp.actorInterval.side_effect = (
            lambda anim: cannonPortModule.Func(lambda: None))
        fresh.playFire()
        self.assertEqual(freshProp.actorInterval.call_count, 1)
        fresh._CannonPort__parent = None
        fresh.delete()

    def test_delete_cleans_actor_and_external_lod_nodes(self):
        port, prop = self.makePort()
        detail = NodePath('ship-detail')
        port.geom_High = detail.attachNewNode('high')
        port.geom_Medium = detail.attachNewNode('medium')
        port.delete()
        prop.cleanup.assert_called_once_with()
        prop.removeNode.assert_not_called()
        self.assertEqual(detail.getNumChildren(), 0)
        self.assertIsNone(port.prop)
        self.assertIsNone(port.geom_High)


    def test_delete_without_loaded_model(self):
        # with disable-ship-geom the port never got a prop or intervals;
        # deleting it must still be safe...
        port = CannonPort.__new__(CannonPort)
        NodePath.__init__(port, 'cannonPort')
        port._isEnabled = 1
        port.collSphereNodePath = None
        port._CannonPort__parent = None

        port.delete()
        port.playOpen()

        self.assertTrue(port.isEmpty())

    def test_open_interval_appends_collsphere_unstash(self):
        port, fakeProp = self.makePort()
        sphere = NodePath('sphere')
        port.collSphereNodePath = sphere
        with patch('pirates.shipparts.CannonPort.Sequence') as sequence:
            ival = port._getOpenIval()
        sequence.assert_called()
        appended = sequence.return_value.append.call_args
        self.assertIsNotNone(appended)
        self.assertIs(ival, sequence.return_value)


if __name__ == '__main__':
    unittest.main()
