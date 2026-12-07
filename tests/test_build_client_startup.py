import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from tests import REPO_ROOT


class ClientStartupTests(unittest.TestCase):
    def test_release_layout_includes_the_game_window_icon(self):
        sys.path.insert(0, str(REPO_ROOT / 'build'))
        self.addCleanup(sys.path.remove, str(REPO_ROOT / 'build'))
        import nuitka_build

        with tempfile.TemporaryDirectory() as root:
            nuitka_build.lay_out_game_dir(root, None)
            with open(os.path.join(root, 'PiratesOnlineClassic.ico'), 'rb') as icon:
                self.assertEqual(icon.read(),
                    (REPO_ROOT / 'build/icons/PiratesOnlineClassic.ico').read_bytes())

    def test_resource_multifiles_preserve_paths_without_loose_phase_directories(self):
        script = r'''
import os
import sys
import tempfile
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import client_main
import nuitka_build
from panda3d.core import Filename, VirtualFileSystem

with tempfile.TemporaryDirectory() as root:
    source = os.path.join(root, 'source')
    resources = os.path.join(root, 'release', 'resources')
    game = os.path.join(root, 'release', 'game')
    os.makedirs(game)
    for phase in ('phase_2', 'phase_3', 'phase_4', 'phase_5'):
        folder = os.path.join(source, phase, 'etc')
        os.makedirs(folder)
        with open(os.path.join(folder, 'sample.dat'), 'wb') as handle:
            handle.write(b'resource contents\x00\xff')
        with open(os.path.join(folder, '.DS_Store'), 'wb') as handle:
            handle.write(b'not shipped')
    nuitka_build.lay_out_resources(resources, SimpleNamespace(resources_dir=source))
    assert sorted(os.listdir(resources)) == ['phase_2.mf', 'phase_3.mf', 'phase_4.mf', 'phase_5.mf']
    client_main.mount_resource_archives(game)
    vfs = VirtualFileSystem.getGlobalPtr()
    for phase in ('phase_2', 'phase_3', 'phase_4', 'phase_5'):
        for base in (game, resources):
            path = Filename.fromOsSpecific(os.path.join(base, phase, 'etc', 'sample.dat'))
            assert vfs.readFile(path, True) == b'resource contents\x00\xff'
            assert not vfs.exists(Filename.fromOsSpecific(os.path.join(base, phase, 'etc', '.DS_Store')))
    vfs.unmountAll()
    with open(os.path.join(resources, 'phase_2.mf'), 'wb') as handle:
        handle.write(b'invalid multifile')
    try:
        client_main.mount_resource_archives(game)
    except RuntimeError:
        pass
    else:
        raise AssertionError('Invalid resource archive was accepted')
'''
        result = subprocess.run([sys.executable, '-c', script, str(REPO_ROOT / 'build')],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_resource_multifiles_keep_sgi_images_seekable(self):
        script = r'''
import os
import struct
import sys
import tempfile
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import client_main
import nuitka_build
from panda3d.core import Filename, Multifile, PNMImage

with tempfile.TemporaryDirectory() as root:
    source = os.path.join(root, 'source')
    resources = os.path.join(root, 'release', 'resources')
    game = os.path.join(root, 'release', 'game')
    os.makedirs(game)
    for phase in ('phase_2', 'phase_3', 'phase_4', 'phase_5'):
        os.makedirs(os.path.join(source, phase))

    maps = os.path.join(source, 'phase_4', 'maps')
    os.makedirs(maps)
    header = struct.pack('>HBBHHHHII', 474, 0, 1, 2, 256, 256, 1, 0, 255)
    image_data = header.ljust(512, b'\0') + b'\x7f' * (256 * 256)
    extensions = ('rgb', 'rgba', 'sgi', 'RGB', 'RgBa', 'sGi')
    for index, extension in enumerate(extensions):
        with open(os.path.join(maps, 'image-%d.%s' % (index, extension)), 'wb') as handle:
            handle.write(image_data)
    for extension in ('dat', 'jpg', 'png', 'mp3', 'ogg'):
        with open(os.path.join(maps, 'other.' + extension), 'wb') as handle:
            handle.write(b'A' * 70000)

    nuitka_build.lay_out_resources(resources, SimpleNamespace(resources_dir=source))
    client_main.mount_resource_archives(game)
    for index, extension in enumerate(extensions):
        image = PNMImage()
        path = Filename.fromOsSpecific(os.path.join(game, 'phase_4', 'maps',
                                                    'image-%d.%s' % (index, extension)))
        assert image.read(path), extension
        assert (image.getXSize(), image.getYSize()) == (256, 256), extension
        assert image.getGrayVal(255, 255) == 127, extension

    archive = Multifile()
    assert archive.openRead(Filename.fromOsSpecific(os.path.join(resources, 'phase_4.mf')))
    for number, extension in enumerate(extensions):
        index = archive.findSubfile('phase_4/maps/image-%d.%s' % (number, extension))
        assert index >= 0 and not archive.isSubfileCompressed(index), extension
    for extension in ('dat', 'jpg', 'png', 'mp3', 'ogg'):
        index = archive.findSubfile('phase_4/maps/other.' + extension)
        assert index >= 0 and archive.isSubfileCompressed(index) == (extension == 'dat'), extension
'''
        result = subprocess.run([sys.executable, '-c', script, str(REPO_ROOT / 'build')],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_username_and_token_remain_separate(self):
        sys.path.insert(0, str(REPO_ROOT / 'build'))
        self.addCleanup(sys.path.remove, str(REPO_ROOT / 'build'))
        import client_main

        opts, rest = client_main.parse_args(['--username', 'captain', '--token=website-token', 'game-arg'])
        self.assertEqual(rest, ['game-arg'])
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertTrue(client_main.configure_credentials(opts, False))
            self.assertEqual(os.environ['POC_USERNAME'], 'captain')
            self.assertEqual(os.environ['POC_TOKEN'], 'website-token')

    def test_token_cannot_be_used_as_a_username_and_release_requires_both(self):
        sys.path.insert(0, str(REPO_ROOT / 'build'))
        self.addCleanup(sys.path.remove, str(REPO_ROOT / 'build'))
        import client_main

        with mock.patch.dict(os.environ, {'POC_TOKEN': 'website-token'}, clear=True), \
                mock.patch.object(client_main, 'show_error') as error:
            self.assertFalse(client_main.configure_credentials({}, False))
            error.assert_called_once()
        with mock.patch.dict(os.environ, {'POC_USERNAME': 'captain'}, clear=True), \
                mock.patch.object(client_main, 'is_release', return_value=True), \
                mock.patch.object(client_main, 'show_error') as error:
            self.assertFalse(client_main.configure_credentials({}, False))
            error.assert_called_once()
        with mock.patch.dict(os.environ, {'POC_USERNAME': 'dev'}, clear=True):
            self.assertTrue(client_main.configure_credentials({}, False))

    def test_compiled_client_finds_game_directory_in_each_release_layout(self):
        sys.path.insert(0, str(REPO_ROOT / 'build'))
        self.addCleanup(sys.path.remove, str(REPO_ROOT / 'build'))
        import client_main

        with tempfile.TemporaryDirectory() as root:
            for name in ('standalone', 'macos', 'onefile'):
                release = os.path.join(root, name)
                if name == 'macos':
                    executable_dir = os.path.join(release, 'Pirates Online Classic.app', 'Contents', 'MacOS')
                    game_dir = os.path.join(release, 'Pirates Online Classic.app', 'Contents', 'Resources', 'game')
                    containing_dir = release
                else:
                    executable_dir = game_dir = os.path.join(release, 'game')
                    containing_dir = game_dir if name == 'onefile' else release
                os.makedirs(executable_dir, exist_ok=True)
                os.makedirs(game_dir, exist_ok=True)
                compiled = types.SimpleNamespace(
                    containing_dir=containing_dir,
                    onefile=(name == 'onefile'),
                    process_exe=os.path.join(root, 'unpacked', 'PiratesOnlineClassic')
                    if name == 'onefile' else os.path.join(executable_dir, 'PiratesOnlineClassic'))
                with self.subTest(layout=name), \
                        mock.patch.dict(client_main.__dict__, {'__compiled__': compiled}), \
                        mock.patch.object(client_main, 'embedded_files', return_value=object()), \
                        mock.patch.dict(os.environ, {}, clear=True):
                    self.assertEqual(client_main.find_game_dir(), os.path.realpath(game_dir))
                    self.assertEqual(client_main.find_game_dir(root), os.path.realpath(root))
                    with mock.patch.dict(os.environ, {'POC_GAME_DIR': root}):
                        self.assertEqual(client_main.find_game_dir(), os.path.realpath(root))

    def test_panda_startup_imports_are_not_excluded(self):
        sys.path.insert(0, str(REPO_ROOT / 'build'))
        self.addCleanup(sys.path.remove, str(REPO_ROOT / 'build'))
        import collect_modules

        modules = collect_modules.collect()
        self.assertIn('pirates.piratesbase.ClientCrashReporter', modules['client_closure'])
        flags = collect_modules.nuitka_flags(modules)
        self.assertIn('--include-module=pirates.piratesbase.ClientCrashReporter', flags)
        self.assertNotIn('--nofollow-import-to=direct.directtools', flags)

    def run_startup_check(self, command):
        env = dict(os.environ, POC_USERNAME='startup-check', POC_CRASH_REPORT_URL='')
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
