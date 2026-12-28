import subprocess
import sys
import unittest
from textwrap import dedent


class WeaponRemovedCallbackTests(unittest.TestCase):

    def test_skill_sound_callback_handles_live_and_removed_weapon(self):
        script = dedent('''\
            import builtins
            import sys
            import types
            from types import SimpleNamespace
            from unittest.mock import Mock

            from panda3d.core import NodePath

            sys.modules['pirates.battle.WeaponGlobals'] = types.ModuleType('pirates.battle.WeaponGlobals')
            from pirates.battle.Weapon import Weapon

            weapon = Weapon(name='sword')
            weapon.skillSfxs = {1: 'skill-sound'}
            playSfx = Mock()
            callback = weapon.playSkillSfx
            builtins.base = SimpleNamespace(playSfx=playSfx)

            callback(1, NodePath('avatar'))
            assert playSfx.call_count == 1

            weapon.delete()
            try:
                weapon.getName()
            except AssertionError:
                pass
            else:
                raise AssertionError('removed NodePath.getName unexpectedly succeeded')

            callback(1, NodePath('avatar'))
            assert playSfx.call_count == 1
        ''')
        result = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True)

        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
