import builtins
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from panda3d.core import Filename, VirtualFileSystem, loadPrcFile, loadPrcFileData

from tests import REPO_ROOT


loadPrcFile(Filename.fromOsSpecific(str(REPO_ROOT / 'config' / 'general.prc')))
loadPrcFile(Filename.fromOsSpecific(str(REPO_ROOT / 'config' / 'dev.prc')))
loadPrcFileData('ship-visibility-test', 'window-type none\naudio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

# WeaponGlobals needs game resources (WeaponGlobals.pkl) that may not be available.
if not VirtualFileSystem.getGlobalPtr().exists(Filename('../resources/phase_2/etc/WeaponGlobals.pkl')):
    sys.modules.setdefault('pirates.battle.WeaponGlobals', MagicMock())

from direct.showbase.MessengerGlobal import messenger
from direct.showbase.DirectObject import DirectObject

from pirates.piratesbase.PiratesBase import PiratesBase
from pirates.piratesgui import GameOptions as GameOptionsModule


class RestoreShipVisibilityTests(unittest.TestCase):
    def makeSimpleOptions(self, options):
        # Build the facade through its real constructor so that, as in game,
        # neither the NodePath base nor the full GUI's buttons exist.
        with patch.object(base, 'hasEmbedded', False, create=True), \
                patch.object(base, 'cr', MagicMock(), create=True), \
                patch.object(base, 'buttonThrowers', [MagicMock()]), \
                patch.object(GameOptionsModule, 'GameOptionsGui', MagicMock()):
            return GameOptionsModule.GameOptions('Game Options', 0, 0, 1, 1, options)

    def test_leaving_tutorial_after_opening_simple_options(self):
        received = []
        listener = DirectObject()
        listener.accept('ship_vis_change', received.append)
        self.addCleanup(listener.ignoreAll)

        for visibility in (0, 1, 2):
            options = MagicMock(ocean_visibility=visibility)
            gameOptions = self.makeSimpleOptions(options)
            avatar = SimpleNamespace(guiMgr=SimpleNamespace(gameOptions=gameOptions))
            game = SimpleNamespace(options=options)
            del received[:]

            with patch.object(builtins, 'localAvatar', avatar, create=True):
                PiratesBase.setOverrideShipVisibility(game, True)
                self.assertEqual(game.shipsVisibleFromIsland, 2)
                PiratesBase.setOverrideShipVisibility(game, False)

            self.assertFalse(game.overrideShipVisibility)
            self.assertEqual(game.shipsVisibleFromIsland, visibility)
            self.assertEqual(received, [visibility])


if __name__ == '__main__':
    unittest.main()
