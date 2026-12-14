import builtins
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from panda3d.core import Filename, NodePath, VirtualFileSystem, loadPrcFileData

loadPrcFileData('cutscene-ivals-test', 'window-type none\naudio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

# WeaponGlobals needs game resources (WeaponGlobals.pkl) that may not be available.
if not VirtualFileSystem.getGlobalPtr().exists(Filename('../resources/phase_2/etc/WeaponGlobals.pkl')):
    sys.modules.setdefault('pirates.battle.WeaponGlobals', MagicMock())

from direct.interval.IntervalGlobal import Sequence
from pirates.cutscene import CutsceneIvals


class SetObjectVisibleByUidTests(unittest.TestCase):
    def makeFunc(self, obj, hide):
        cr = SimpleNamespace(uidMgr=SimpleNamespace(getDoId=lambda uid: 1), doId2do={1: obj})
        with patch.object(base, 'cr', cr, create=True):
            return CutsceneIvals.setObjectVisibleByUid('uid', hide=hide)

    def test_unstash_is_skipped_when_object_was_deleted_before_finish(self):
        parent = NodePath('parent')
        self.addCleanup(parent.removeNode)
        obj = parent.attachNewNode('npc')
        obj.stash()
        func = self.makeFunc(obj, hide=False)
        obj.removeNode()
        Sequence(func).finish()

    def test_stash_and_unstash_still_apply_to_live_objects(self):
        parent = NodePath('parent')
        self.addCleanup(parent.removeNode)
        obj = parent.attachNewNode('npc')
        Sequence(self.makeFunc(obj, hide=True)).finish()
        self.assertTrue(obj.isStashed())
        Sequence(self.makeFunc(obj, hide=False)).finish()
        self.assertFalse(obj.isStashed())


if __name__ == '__main__':
    unittest.main()
