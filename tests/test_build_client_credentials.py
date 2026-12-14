import io
import os
import sys
import types
import unittest
from unittest import mock

from tests import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / 'build'))
import client_main  # noqa: E402
sys.path.remove(str(REPO_ROOT / 'build'))


class Terminal(io.StringIO):
    def isatty(self):
        return True

    def fileno(self):
        return 0


class CredentialPromptTests(unittest.TestCase):
    def configure(self, stdin, release=False, env=None, prompt=None, console=True):
        """Returns (result, show_error mock, input mock)."""
        with mock.patch.dict(os.environ, env or {}, clear=True), \
                mock.patch.object(sys, 'stdin', stdin), \
                mock.patch.object(sys, 'platform', 'linux'), \
                mock.patch.object(client_main, 'is_release', return_value=release), \
                mock.patch.object(client_main, 'show_error') as error, \
                mock.patch('builtins.input', side_effect=prompt) as ask:
            return client_main.configure_credentials({}, console), error, ask

    def test_no_stdin_shows_a_message(self):
        closed = io.StringIO()
        closed.close()
        for stdin in (None, closed, io.StringIO()):
            with self.subTest(stdin=stdin):
                result, error, ask = self.configure(stdin)
                self.assertFalse(result)
                error.assert_called_once()
                ask.assert_not_called()

    def test_failed_prompt_shows_a_message(self):
        for failure in (EOFError('EOF when reading a line'), OSError(),
                        RuntimeError('input(): lost sys.stdin')):
            with self.subTest(failure=failure):
                result, error, _ = self.configure(Terminal(), prompt=failure)
                self.assertFalse(result)
                error.assert_called_once()

    def test_interrupted_prompt_cancels_quietly(self):
        with mock.patch('sys.stdout', new_callable=io.StringIO):
            result, error, _ = self.configure(Terminal(), prompt=KeyboardInterrupt)
        self.assertFalse(result)
        error.assert_not_called()

    def test_typed_username_is_used_by_a_developer_client(self):
        result, error, _ = self.configure(Terminal(), prompt=['  dev  '])
        self.assertTrue(result)
        error.assert_not_called()

    def test_release_without_a_token_points_to_the_launcher_without_prompting(self):
        result, error, ask = self.configure(Terminal(), release=True)
        self.assertFalse(result)
        ask.assert_not_called()
        self.assertIn('launcher', error.call_args[0][0])
        self.assertNotIn('POC_', error.call_args[0][0])

    def test_windows_nul_device_is_not_a_console(self):
        # isatty() is true for NUL on Windows, GetConsoleMode is not
        for console_mode, expected in ((0, False), (1, True)):
            ctypes = types.ModuleType('ctypes')
            ctypes.byref = lambda value: value
            ctypes.wintypes = types.SimpleNamespace(HANDLE=int, DWORD=int)
            ctypes.windll = types.SimpleNamespace(kernel32=types.SimpleNamespace(
                GetConsoleMode=lambda handle, mode, result=console_mode: result))
            msvcrt = types.SimpleNamespace(get_osfhandle=lambda fd: 7)
            with self.subTest(console_mode=console_mode), \
                    mock.patch.dict(sys.modules, {'ctypes': ctypes, 'ctypes.wintypes': ctypes.wintypes,
                                                  'msvcrt': msvcrt}), \
                    mock.patch.object(sys, 'platform', 'win32'):
                self.assertIs(client_main.is_console(Terminal()), expected)


class ErrorDialogTests(unittest.TestCase):
    def test_double_clicked_mac_app_shows_a_native_alert(self):
        for release, console, shown in ((True, False, True), (True, True, False),
                                        (False, False, False)):
            with self.subTest(release=release, console=console), \
                    mock.patch.object(sys, 'platform', 'darwin'), \
                    mock.patch.object(sys, 'stderr', io.StringIO()), \
                    mock.patch.object(client_main, 'is_release', return_value=release), \
                    mock.patch.object(client_main, 'has_console', return_value=console), \
                    mock.patch('subprocess.run') as run:
                client_main.show_error('say "hi"')
                self.assertEqual(run.called, shown)
                if shown:
                    # passed as an argument, not pasted into the script
                    self.assertEqual(run.call_args[0][0][-1], 'say "hi"')


if __name__ == '__main__':
    unittest.main()
