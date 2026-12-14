import os
import tempfile
import unittest
from unittest import mock

from pirates.piratesgui import GameOptionsPaths
from pirates.piratesgui.GameOptionsPaths import (
    options_file_path,
    prepare_options_file_path,
)


class GameOptionsPathsTests(unittest.TestCase):
    def test_ios_options_use_application_support_under_sandbox_home(self):
        with tempfile.TemporaryDirectory() as home:
            path = prepare_options_file_path(
                'game_options.txt', platform='ios', home=home)

            self.assertEqual(
                path,
                os.path.join(home, 'Library', 'Application Support',
                             'PiratesOnlineClassic', 'game_options.txt'))
            self.assertTrue(os.path.isdir(os.path.dirname(path)))
            with open(path, 'w') as options_file:
                options_file.write('settings')
            with open(path) as options_file:
                self.assertEqual(options_file.read(), 'settings')

    def test_android_options_use_application_private_storage(self):
        with tempfile.TemporaryDirectory() as private_dir:
            path = prepare_options_file_path(
                'game_options.txt', platform='android', home=private_dir)
            self.assertEqual(path, os.path.join(
                private_dir, 'PiratesOnlineClassic', 'game_options.txt'))
            self.assertTrue(os.path.isdir(os.path.dirname(path)))

    def test_android_requires_private_storage_for_game_options(self):
        for private_dir in ('', 'relative-dir'):
            with self.subTest(private_dir=private_dir), self.assertRaises(OSError):
                options_file_path('game_options.txt', platform='android', home=private_dir)

    def test_android_default_uses_private_dir_environment(self):
        with tempfile.TemporaryDirectory() as private_dir, \
                mock.patch.dict(os.environ, {'POC_ANDROID_FILES_DIR': private_dir}):
            self.assertEqual(options_file_path('game_options.txt', platform='android'),
                             os.path.join(private_dir, 'PiratesOnlineClassic',
                                          'game_options.txt'))

    def test_ios_maps_all_recovery_files_out_of_the_bundle(self):
        with tempfile.TemporaryDirectory() as home:
            for filename in ('game_options.txt', 'last_working_options.txt',
                             'p_working_options.txt'):
                with self.subTest(filename=filename):
                    path = options_file_path(
                        os.path.join('read-only-bundle', filename),
                        platform='ios', home=home)
                    self.assertEqual(os.path.dirname(path), os.path.join(
                        home, 'Library', 'Application Support',
                        'PiratesOnlineClassic'))
                    self.assertNotIn('read-only-bundle', path)

    def test_ios_requires_absolute_sandbox_home_for_known_settings_files(self):
        for home in ('', 'relative-home'):
            with self.subTest(home=home):
                with self.assertRaises(OSError):
                    options_file_path('game_options.txt', platform='ios',
                                      home=home)

    def test_platform_defaults_to_sys_platform_and_home_environment(self):
        with tempfile.TemporaryDirectory() as home:
            with mock.patch.object(GameOptionsPaths.MobilePlatform.sys, 'platform', 'ios'), \
                    mock.patch.dict(os.environ, {'HOME': home}):
                self.assertEqual(
                    options_file_path('game_options.txt'),
                    os.path.join(home, 'Library', 'Application Support',
                                 'PiratesOnlineClassic', 'game_options.txt'))

    def test_ios_directory_creation_errors_are_not_hidden(self):
        with tempfile.TemporaryDirectory() as home:
            library = os.path.join(home, 'Library')
            os.mkdir(library)
            with open(os.path.join(library, 'Application Support'), 'w') as blocker:
                blocker.write('not a directory')

            with self.assertRaises(OSError):
                prepare_options_file_path(
                    'game_options.txt', platform='ios', home=home)

    def test_save_path_failure_logs_and_returns_false(self):
        from pirates.piratesgui import GameOptions

        options = object.__new__(GameOptions.Options)
        with mock.patch.object(GameOptions, 'prepare_options_file_path',
                               side_effect=OSError('unavailable')), \
                mock.patch.object(options.notify, 'warning') as warning:
            self.assertFalse(options.save('game_options.txt', 'new'))
        warning.assert_called_once()

    def test_load_invalid_sandbox_logs_and_uses_runtime_defaults(self):
        from pirates.piratesgui import GameOptions

        options = object.__new__(GameOptions.Options)
        with mock.patch.object(GameOptions, 'options_file_path',
                               side_effect=OSError('unavailable')), \
                mock.patch.object(options.notify, 'warning') as warning, \
                mock.patch.object(options, 'runtime') as runtime:
            self.assertFalse(options.load('game_options.txt'))
        warning.assert_called_once()
        runtime.assert_called_once_with()

    def test_non_ios_and_custom_paths_are_unchanged(self):
        with tempfile.TemporaryDirectory() as home:
            relative = 'game_options.txt'
            custom = 'custom-options.txt'
            self.assertEqual(options_file_path(relative, platform='darwin',
                                               home=home), relative)
            self.assertEqual(options_file_path(custom, platform='ios',
                                               home=home), custom)
            self.assertEqual(prepare_options_file_path(
                relative, platform='darwin', home=home), relative)
