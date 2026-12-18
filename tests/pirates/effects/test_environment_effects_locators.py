import builtins
import unittest
from unittest.mock import Mock, patch

from direct.showbase.ShowBase import ShowBase
from panda3d.core import NodePath

if not hasattr(builtins, 'base'):
    ShowBase(windowType='none')

from pirates.effects.EnvironmentEffects import EnvironmentEffects


class EnvironmentEffectLocatorTests(unittest.TestCase):
    def test_scan_finds_all_locator_categories_with_one_tree_walk(self):
        root = NodePath('root')
        for name in ('torch_effect_1', 'waterfall_sound_1', 'chandelier_1', 'ordinary'):
            root.attachNewNode(name)
        effects = EnvironmentEffects.__new__(EnvironmentEffects)
        effects.parent = root
        effects.effectDict = {'torch_effect': []}
        effects.soundDict = {'waterfall_sound': 'sound.wav'}
        effects.animPartsDict = {'chandelier': []}
        matches = effects._scanLocatorTree()
        self.assertEqual(sum(map(len, matches.values())), 3)
        root.removeNode()

    def test_missing_sound_locators_do_not_load_audio(self):
        effects = EnvironmentEffects.__new__(EnvironmentEffects)
        effects.parent = True
        effects.soundDict = {'waterfall_sound': 'sound.wav'}
        effects._locatorMatches = {}
        effects.sounds = []
        with patch.object(builtins.loader, 'loadSfx') as loadSfx:
            effects.loadSounds()
        loadSfx.assert_not_called()


if __name__ == '__main__':
    unittest.main()
