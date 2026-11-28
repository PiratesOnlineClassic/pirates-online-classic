import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests import REPO_ROOT


class ClientStartupTests(unittest.TestCase):
    def test_panda_startup_imports_are_not_excluded(self):
        sys.path.insert(0, str(REPO_ROOT / 'build'))
        self.addCleanup(sys.path.remove, str(REPO_ROOT / 'build'))
        import collect_modules

        flags = collect_modules.nuitka_flags(collect_modules.collect())
        self.assertNotIn('--nofollow-import-to=direct.directtools', flags)

    def run_startup_check(self, command):
        env = dict(os.environ, POC_TOKEN='startup-check')
        if command[0] == sys.executable:
            env['PYTHONPATH'] = str(REPO_ROOT)
        result = subprocess.run(
            command + ['--check-startup'],
            cwd=str(REPO_ROOT), env=env, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn('Panda3D startup imports OK', result.stdout)

    def test_startup_check_exits_without_opening_the_game(self):
        resources = next((path for path in (REPO_ROOT / 'resources', REPO_ROOT.parent / 'resources')
                          if (path / 'phase_2' / 'etc' / 'WeaponGlobals.pkl').is_file()), None)
        if resources is None:
            self.skipTest('game resources are not available')
        with tempfile.TemporaryDirectory(dir=str(resources.parent)) as game_dir:
            os.mkdir(os.path.join(game_dir, 'config'))
            for name in ('general.prc', 'dev.prc', 'performance.prc'):
                shutil.copyfile(str(REPO_ROOT / 'config' / name), os.path.join(game_dir, 'config', name))
            self.run_startup_check(
                [sys.executable, str(REPO_ROOT / 'build' / 'client_main.py'),
                 '--game-dir', game_dir])

    @unittest.skipUnless(os.environ.get('POC_STARTUP_TEST_EXE'), 'no packaged client specified')
    def test_packaged_client_startup(self):
        self.run_startup_check([os.path.abspath(os.environ['POC_STARTUP_TEST_EXE'])])
