import builtins
import sys
import tempfile
import unittest
from pathlib import Path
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

from pirates.piratesgui.GameOptions import GameOptions, Options


class GameOptionsTruthinessTests(unittest.TestCase):
    def test_simple_gui_facade_is_truthy_without_constructed_nodepath(self):
        options = GameOptions.__new__(GameOptions)
        options.gui = object()
        self.assertTrue(options)


class TextureCompressionTests(unittest.TestCase):
    def test_legacy_saved_compression_is_ignored_and_prc_stays_disabled(self):
        options = Options()
        options.default()

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'game_options.txt'
            self.assertTrue(options.save(str(path), Options.NEW_STATE))
            data = path.read_text()
            data = data.replace('texture_compression\n0\n', 'texture_compression\n1\n')
            path.write_text(data)

            loaded = Options()
            base = builtins.base
            if not hasattr(base, 'windowed_resolution_table'):
                base.windowed_resolution_table = [(800, 600)]
            if not hasattr(base, 'fullscreen_resolution_table'):
                base.fullscreen_resolution_table = [(800, 600)]
            self.assertTrue(loaded.load(str(path)))

        self.assertEqual(loaded.textureCompression, 0)
        self.assertIn('compressed-textures 0\n', loaded.optionsToPrcData())
        self.assertNotIn('compressed-textures 1\n', loaded.optionsToPrcData())

    def test_game_options_updates_do_not_need_compression_widget(self):
        game_options = GameOptions.__new__(GameOptions)
        game_options.gui = MagicMock()
        game_options.options = Options()
        game_options.options.default()

        game_options.set_options(change_display=False)
        game_options.update()

        self.assertFalse(hasattr(game_options, 'texture_compression_button'))


if __name__ == '__main__':
    unittest.main()
