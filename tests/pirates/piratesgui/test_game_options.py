import builtins
import sys
import unittest
from unittest.mock import MagicMock

from panda3d.core import Filename, VirtualFileSystem, loadPrcFile, loadPrcFileData

from tests import REPO_ROOT


loadPrcFile(Filename.fromOsSpecific(str(REPO_ROOT / 'config' / 'general.prc')))
loadPrcFile(Filename.fromOsSpecific(str(REPO_ROOT / 'config' / 'dev.prc')))
loadPrcFileData('game-options-test', 'window-type none\naudio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

# WeaponGlobals needs game resources (WeaponGlobals.pkl) that may not be available.
if not VirtualFileSystem.getGlobalPtr().exists(Filename('../resources/phase_2/etc/WeaponGlobals.pkl')):
    sys.modules.setdefault('pirates.battle.WeaponGlobals', MagicMock())

from pirates.piratesgui.GameOptions import GameOptions


class GameOptionsTruthinessTests(unittest.TestCase):
    def test_simple_gui_facade_is_truthy_without_constructed_nodepath(self):
        options = GameOptions.__new__(GameOptions)
        options.gui = object()
        self.assertTrue(options)


if __name__ == '__main__':
    unittest.main()
