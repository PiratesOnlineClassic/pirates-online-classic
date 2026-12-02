import builtins
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call, patch

from direct.actor.Actor import Actor
from direct.distributed.DistributedObject import DistributedObject
from direct.showbase.Messenger import Messenger
from panda3d.core import Filename, NodePath, TextNode, VirtualFileSystem, loadPrcFile, loadPrcFileData

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')
if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

def _stub_weapon_globals():
    weapon_globals = types.ModuleType('pirates.battle.WeaponGlobals')

    def missing_attribute(name):
        if name.startswith('__'):
            raise AttributeError(name)
        value = MagicMock(name='WeaponGlobals.%s' % name)
        setattr(weapon_globals, name, value)
        return value

    weapon_globals.__getattr__ = missing_attribute
    sys.modules[weapon_globals.__name__] = weapon_globals


if ('pirates.battle.WeaponGlobals' not in sys.modules and not
        VirtualFileSystem.getGlobalPtr().exists(Filename('../resources/phase_2/etc/WeaponGlobals.pkl'))):
    _stub_weapon_globals()

from pirates.battle import WeaponGlobals

with patch.object(builtins.loader, 'loadModel', MagicMock()), \
        patch.object(builtins.loader, 'loadFont', Mock(return_value=TextNode.getDefaultFont())), \
        patch.object(WeaponGlobals, 'getAttackHullHP', Mock(return_value=0)), \
        patch.object(WeaponGlobals, 'getAttackSailHP', Mock(return_value=0)):
    from pirates.distributed.TargetManager import TargetManager
    from pirates.distributed.TargetManagerBase import TargetManagerBase
    from pirates.interact.DistributedInteractiveProp import DistributedInteractiveProp
    from pirates.interact.InteractiveBase import InteractiveBase
    from pirates.npc.DistributedNPCSkeleton import DistributedNPCSkeleton
    from pirates.piratesbase import PiratesGlobals


class CollisionTeardownTests(unittest.TestCase):
    def make_empty_owner(self, cls, cr):
        owner = cls.__new__(cls)
        Actor.__init__(owner)
        InteractiveBase.__init__(owner)
        owner.stop = Mock()
        self.addCleanup(Actor.cleanup, owner)
        owner.cr = cr
        owner.doId = 123
        owner.interactAble = 'player'
        owner.request = Mock()
        owner.hideProximityInfo = Mock()
        owner.battleTube = None
        owner.battleTubeNodePaths = []
        owner.aimTubeNodePaths = []
        owner.battleTubeHeight = 5
        owner.battleTubeRadius = 2
        owner.battleCollisionBitmask = PiratesGlobals.TargetBitmask
        return owner

    def make_owner(self, cls, cr):
        owner = self.make_empty_owner(cls, cr)
        owner.battleTube = object()
        owner.battleTubeNodePaths = [owner.attachNewNode('battle')]
        owner.aimTubeNodePaths = [owner.attachNewNode('aim-1'), owner.attachNewNode('aim-2')]
        return owner

    def assert_collisions_removed(self, owner, nodes):
        self.assertIsNone(owner.battleTube)
        self.assertEqual(owner.battleTubeNodePaths, [])
        self.assertEqual(owner.aimTubeNodePaths, [])
        self.assertTrue(all(node.isEmpty() for node in nodes))

    def test_skeleton_cleanup_after_real_manager_deletion(self):
        cr = SimpleNamespace()
        manager = TargetManager.__new__(TargetManager)
        TargetManagerBase.__init__(manager)
        manager.cr = cr
        manager.stopFollowMouse = Mock()
        manager.stopFollowAim = Mock()
        manager.aimRayNodePath = Mock()
        manager.reticle = Mock()
        manager.distanceChecker = Mock()
        cr.targetMgr = manager

        skeleton = self.make_owner(DistributedNPCSkeleton, cr)
        nodes = skeleton.battleTubeNodePaths + skeleton.aimTubeNodePaths
        for node in skeleton.aimTubeNodePaths:
            manager.addTarget(node.get_key(), skeleton)
        with patch.object(DistributedObject, 'delete'):
            manager.delete()
        self.assertIsNone(cr.targetMgr)

        skeleton.deleteBattleCollisions()
        self.assert_collisions_removed(skeleton, nodes)
        skeleton.deleteBattleCollisions()

    def test_collision_cleanup_when_manager_is_missing_or_cleared(self):
        for cls in (DistributedNPCSkeleton, DistributedInteractiveProp):
            for cr in (SimpleNamespace(), SimpleNamespace(targetMgr=None)):
                with self.subTest(owner=cls.__name__, manager=vars(cr)):
                    owner = self.make_owner(cls, cr)
                    nodes = owner.battleTubeNodePaths + owner.aimTubeNodePaths
                    owner.deleteBattleCollisions()
                    self.assert_collisions_removed(owner, nodes)

    def test_live_manager_unregisters_each_collision(self):
        for cls in (DistributedNPCSkeleton, DistributedInteractiveProp):
            with self.subTest(owner=cls.__name__):
                manager = TargetManagerBase()
                owner = self.make_owner(cls, SimpleNamespace(targetMgr=manager))
                nodes = owner.battleTubeNodePaths + owner.aimTubeNodePaths
                keys = [node.get_key() for node in owner.aimTubeNodePaths]
                for key in keys:
                    manager.addTarget(key, owner)

                with patch.object(manager, 'removeTarget', wraps=manager.removeTarget) as remove:
                    owner.deleteBattleCollisions()
                    owner.deleteBattleCollisions()
                self.assertEqual(remove.call_args_list, [call(key) for key in keys])
                self.assertEqual(manager.objectDict, {})
                self.assert_collisions_removed(owner, nodes)

    def test_aim_registration_waits_for_manager(self):
        for cls in (DistributedNPCSkeleton, DistributedInteractiveProp):
            with self.subTest(owner=cls.__name__):
                cr = SimpleNamespace(targetMgr=None)
                owner = self.make_empty_owner(cls, cr)
                bus = Messenger()
                with patch.object(builtins, 'base', SimpleNamespace(cr=cr)), \
                        patch('direct.showbase.DirectObject.messenger', bus):
                    owner.initializeBattleCollisions()
                    aim = owner.aimTubeNodePaths[0]
                    key = aim.get_key()
                    manager = cr.targetMgr = TargetManagerBase()
                    bus.send('targetMgrCreated')
                    self.assertIs(manager.objectDict[key], owner)
                    owner.deleteBattleCollisions()
                    self.assertTrue(aim.isEmpty())
                    self.assertEqual(manager.objectDict, {})

    def test_pending_aim_registration_is_cancelled_on_cleanup(self):
        cr = SimpleNamespace(targetMgr=None)
        owner = self.make_empty_owner(DistributedNPCSkeleton, cr)
        bus = Messenger()
        with patch.object(builtins, 'base', SimpleNamespace(cr=cr)), \
                patch('direct.showbase.DirectObject.messenger', bus):
            owner.initializeBattleCollisions()
            owner.deleteBattleCollisions()
            manager = cr.targetMgr = TargetManagerBase()
            bus.send('targetMgrCreated')
            self.assertEqual(manager.objectDict, {})

    def test_existing_aim_target_is_registered_with_replacement_manager(self):
        cr = SimpleNamespace(targetMgr=TargetManagerBase())
        owner = self.make_empty_owner(DistributedNPCSkeleton, cr)
        bus = Messenger()
        with patch.object(builtins, 'base', SimpleNamespace(cr=cr)), \
                patch('direct.showbase.DirectObject.messenger', bus):
            owner.initializeBattleCollisions()
            key = owner.aimTubeNodePaths[0].get_key()
            self.assertIs(cr.targetMgr.objectDict[key], owner)
            cr.targetMgr.delete()
            cr.targetMgr = None
            replacement = cr.targetMgr = TargetManagerBase()
            bus.send('targetMgrCreated')
            self.assertIs(replacement.objectDict[key], owner)
            owner.deleteBattleCollisions()
            self.assertEqual(replacement.objectDict, {})

    def test_skeleton_registration_with_real_manager_recreation(self):
        cr = SimpleNamespace(targetMgr=None)
        owner = self.make_empty_owner(DistributedNPCSkeleton, cr)
        bus = Messenger()
        base = SimpleNamespace(cr=cr, cam=NodePath('lens'))
        with patch.object(builtins, 'base', base), \
                patch.object(builtins, 'camera', NodePath('camera')), \
                patch.object(builtins, 'messenger', bus), \
                patch.object(builtins, 'localAvatar',
                             SimpleNamespace(isDisabled=lambda: True), create=True), \
                patch.object(builtins.loader, 'loadModel',
                             side_effect=lambda *args: NodePath('reticle')), \
                patch('direct.showbase.DirectObject.messenger', bus), \
                patch.dict(TargetManager.__init__.__globals__, {'SelectionRay': lambda cam: Mock()}), \
                patch.object(DistributedObject, 'delete'):
            owner.initializeBattleCollisions()
            key = owner.aimTubeNodePaths[0].get_key()
            first = TargetManager(cr)
            self.assertIs(first.objectDict[key], owner)
            first.stopFollowMouse = Mock()
            first.stopFollowAim = Mock()
            first.delete()
            self.assertIsNone(cr.targetMgr)

            second = TargetManager(cr)
            self.assertIs(second.objectDict[key], owner)
            owner.deleteBattleCollisions()
            self.assertNotIn(key, second.objectDict)
            second.stopFollowMouse = Mock()
            second.stopFollowAim = Mock()
            second.delete()

    def test_interactive_disable_clears_remaining_aim_registrations(self):
        cr = SimpleNamespace(targetMgr=TargetManagerBase())
        owner = self.make_empty_owner(DistributedNPCSkeleton, cr)
        bus = Messenger()
        with patch.object(builtins, 'base', SimpleNamespace(cr=cr)), \
                patch('direct.showbase.DirectObject.messenger', bus):
            owner.initializeBattleCollisions()
            self.assertTrue(cr.targetMgr.objectDict)
            InteractiveBase.disable(owner)
            self.assertEqual(cr.targetMgr.objectDict, {})
            replacement = cr.targetMgr = TargetManagerBase()
            bus.send('targetMgrCreated')
            self.assertEqual(replacement.objectDict, {})

    def test_interactive_and_aim_targets_survive_manager_replacement(self):
        cr = SimpleNamespace(targetMgr=None)
        owner = self.make_empty_owner(DistributedInteractiveProp, cr)
        proximity = owner.attachNewNode('proximity')
        proximity_key = proximity.get_key()
        bus = Messenger()
        other_listener = Mock(return_value=None)
        with patch.object(builtins, 'base', SimpleNamespace(cr=cr)), \
                patch('direct.showbase.DirectObject.messenger', bus):
            owner.setInteractOptions(
                otherCollision=proximity, otherCollisionName='lifecycle-test',
                isTarget=True, allowInteract=False)
            owner.initializeBattleCollisions()
            aim_key = owner.aimTubeNodePaths[0].get_key()
            owner.acceptOnce('targetMgrCreated', other_listener)

            first = cr.targetMgr = TargetManagerBase()
            bus.send('targetMgrCreated')
            self.assertIs(first.objectDict[proximity_key], owner)
            self.assertIs(first.objectDict[aim_key], owner)
            other_listener.assert_called_once_with()

            first.delete()
            cr.targetMgr = None
            second = cr.targetMgr = TargetManagerBase()
            bus.send('targetMgrCreated')
            self.assertIs(second.objectDict[proximity_key], owner)
            self.assertIs(second.objectDict[aim_key], owner)

            owner.deleteBattleCollisions()
            self.assertNotIn(aim_key, second.objectDict)
            second.delete()
            cr.targetMgr = None
            third = cr.targetMgr = TargetManagerBase()
            bus.send('targetMgrCreated')
            self.assertEqual(set(third.objectDict), {proximity_key})
            InteractiveBase.disable(owner)
            self.assertEqual(third.objectDict, {})
            self.assertTrue(proximity.isEmpty())


class InteractiveTargetLifecycleTests(unittest.TestCase):
    def make_interactive(self):
        interactive = InteractiveBase()
        interactive.request = Mock()
        interactive.hideProximityInfo = Mock()
        return interactive

    def set_target_options(self, interactive, node):
        interactive.setInteractOptions(
            otherCollision=node, otherCollisionName='lifecycle-test',
            isTarget=True, allowInteract=False)

    def test_disable_unregisters_or_cleans_up_after_manager_deletion(self):
        for mode in ('live', 'cleared', 'missing'):
            with self.subTest(manager=mode):
                manager = TargetManagerBase()
                cr = SimpleNamespace(targetMgr=manager)
                interactive = self.make_interactive()
                node = NodePath('proximity')
                key = node.get_key()
                with patch.object(builtins, 'base', SimpleNamespace(cr=cr)), \
                        patch('direct.showbase.DirectObject.messenger', Messenger()):
                    self.set_target_options(interactive, node)
                    self.assertIs(manager.objectDict[key], interactive)
                    if mode != 'live':
                        manager.delete()
                        if mode == 'cleared':
                            cr.targetMgr = None
                        else:
                            del cr.targetMgr
                    interactive.disable()
                    self.assertTrue(node.isEmpty())
                    self.assertFalse(interactive._InteractiveBase__isTarget)
                    if mode == 'live':
                        self.assertEqual(manager.objectDict, {})

    def test_registration_waits_for_manager_creation(self):
        cr = SimpleNamespace(targetMgr=None)
        interactive = self.make_interactive()
        node = NodePath('proximity')
        key = node.get_key()
        bus = Messenger()
        with patch.object(builtins, 'base', SimpleNamespace(cr=cr)), \
                patch('direct.showbase.DirectObject.messenger', bus):
            self.set_target_options(interactive, node)
            manager = cr.targetMgr = TargetManagerBase()
            bus.send('targetMgrCreated')
            self.assertIs(manager.objectDict[key], interactive)
            interactive.disable()
            self.assertEqual(manager.objectDict, {})
            self.assertTrue(node.isEmpty())

    def test_disabled_interactive_does_not_register_later(self):
        cr = SimpleNamespace(targetMgr=None)
        interactive = self.make_interactive()
        node = NodePath('proximity')
        bus = Messenger()
        with patch.object(builtins, 'base', SimpleNamespace(cr=cr)), \
                patch('direct.showbase.DirectObject.messenger', bus):
            self.set_target_options(interactive, node)
            interactive.disable()
            manager = cr.targetMgr = TargetManagerBase()
            bus.send('targetMgrCreated')
            self.assertEqual(manager.objectDict, {})
            self.assertTrue(node.isEmpty())


if __name__ == '__main__':
    unittest.main()
