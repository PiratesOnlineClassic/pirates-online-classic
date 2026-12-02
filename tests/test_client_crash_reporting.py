import contextlib
import http.server
import json
import os
import subprocess
import sys
import threading
import time
import unittest

from tests import REPO_ROOT


class CrashReceiver(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        self.server.reports.append((self.path, json.loads(body)))
        self.send_response(self.server.response_code)
        if self.server.redirect_url:
            self.send_header('Location', self.server.redirect_url)
        self.end_headers()

    def do_GET(self):
        self.server.reports.append((self.path, None))
        self.send_response(200)
        self.end_headers()

    def log_message(self, format, *args):
        pass


@contextlib.contextmanager
def crash_receiver(response_code=201):
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), CrashReceiver)
    server.reports = []
    server.response_code = response_code
    server.redirect_url = None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, 'http://127.0.0.1:%d/api/client/crashes' % server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class ClientCrashReportingTests(unittest.TestCase):
    def run_client(self, script, endpoint, **environment):
        env = dict(os.environ, POC_CRASH_REPORT_URL=endpoint, PYTHONPATH=str(REPO_ROOT))
        env.update(environment)
        return subprocess.run([sys.executable, '-c', script], cwd=str(REPO_ROOT),
            env=env, capture_output=True, text=True, timeout=15)

    def test_compiled_entrypoint_reports_startup_failure_and_redacts_credentials(self):
        script = """
import os, runpy, sys, types, urllib.parse
sys.modules['ctypes'] = None
files = types.ModuleType('poc_client_files')
files.CLIENT_VERSION = '1.2.3.4'
sys.modules['poc_client_files'] = files
def fail(path):
    token = os.environ['POC_TOKEN']
    raise RuntimeError('startup crash: ' + token + ' ' + urllib.parse.quote(token, safe='') +
                       ' cli-secret-value ' + os.path.expanduser('~') + '/private-file')
os.chdir = fail
sys.argv = [%r, '--token', 'cli-secret-value', '--check-startup']
runpy.run_path(sys.argv[0], run_name='__main__', init_globals={'__compiled__': object()})
""" % str(REPO_ROOT / 'build' / 'client_main.py')
        with crash_receiver() as (server, endpoint):
            result = self.run_client(script, endpoint, POC_TOKEN='environment secret/value')

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RuntimeError: startup crash', result.stderr)
        self.assertEqual(len(server.reports), 1)
        path, report = server.reports[0]
        self.assertEqual(path, '/api/client/crashes')
        self.assertIn('RuntimeError: startup crash', report['traceback'])
        self.assertIn('[REDACTED]', report['traceback'])
        self.assertNotIn('environment secret/value', report['traceback'])
        self.assertNotIn('environment%20secret%2Fvalue', report['traceback'])
        self.assertNotIn('cli-secret-value', report['traceback'])
        self.assertIn('~/private-file', report['traceback'])
        self.assertEqual(report['platform'], sys.platform)
        self.assertEqual(report['client_version'], '1.2.3.4')

    def test_source_release_entrypoint_does_not_report_startup_failure(self):
        script = """
import os, runpy, sys
def fail(path):
    raise RuntimeError('source startup crash')
os.chdir = fail
sys.argv = [%r, '--check-startup']
runpy.run_path(sys.argv[0], run_name='__main__')
""" % str(REPO_ROOT / 'build' / 'client_main.py')
        with crash_receiver() as (server, endpoint):
            result = self.run_client(script, endpoint)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RuntimeError: source startup crash', result.stderr)
        self.assertEqual(server.reports, [])

    def test_direct_source_entrypoint_does_not_report_early_import_failure(self):
        script = """
import runpy, sys
sys.modules['panda3d.core'] = None
runpy.run_module('pirates.piratesbase.PiratesStart', run_name='__main__')
"""
        with crash_receiver() as (server, endpoint):
            result = self.run_client(script, endpoint)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ModuleNotFoundError', result.stderr)
        self.assertEqual(server.reports, [])

    def test_handled_errors_and_normal_exit_are_not_reported(self):
        script = """
from pirates.piratesbase import ClientCrashReporter
ClientCrashReporter.install('test')
try:
    raise ValueError('handled')
except ValueError:
    pass
raise SystemExit(0)
"""
        with crash_receiver() as (server, endpoint):
            result = self.run_client(script, endpoint)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(server.reports, [])

    def test_panda_task_failure_reaches_the_crash_reporter(self):
        script = """
from direct.task.Task import TaskManager
from pirates.piratesbase import ClientCrashReporter
ClientCrashReporter.install('test')
manager = TaskManager()
def fail(task):
    raise RuntimeError('game task failure')
manager.add(fail, 'crash-test')
manager.run()
"""
        with crash_receiver() as (server, endpoint):
            result = self.run_client(script, endpoint)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(server.reports), 1)
        self.assertIn('RuntimeError: game task failure', server.reports[0][1]['traceback'])
        self.assertIn('in run', server.reports[0][1]['traceback'])

    def test_panda_task_failure_caught_by_the_application_is_not_reported(self):
        script = """
from direct.task.Task import TaskManager
from pirates.piratesbase import ClientCrashReporter
ClientCrashReporter.install('test')
manager = TaskManager()
def fail(task):
    raise RuntimeError('caught game task failure')
manager.add(fail, 'crash-test')
try:
    manager.run()
except RuntimeError:
    pass
"""
        with crash_receiver() as (server, endpoint):
            result = self.run_client(script, endpoint)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(server.reports, [])

    def test_large_traceback_keeps_the_exception_and_is_bounded(self):
        script = """
from pirates.piratesbase import ClientCrashReporter
ClientCrashReporter.install('1.2.3.4')
ClientCrashReporter.install('should not replace the first hook')
raise RuntimeError('x' * 40000 + ' diagnostic end')
"""
        with crash_receiver() as (server, endpoint):
            result = self.run_client(script, endpoint)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(server.reports), 1)
        report = server.reports[0][1]
        self.assertLessEqual(len(report['traceback']), 32000)
        self.assertIn('diagnostic end', report['traceback'])
        self.assertIn('truncated', report['traceback'])
        self.assertEqual(report['client_version'], '1.2.3.4')

    def test_submission_failure_preserves_the_original_traceback(self):
        script = """
from pirates.piratesbase import ClientCrashReporter
ClientCrashReporter.install('test')
raise RuntimeError('original failure')
"""
        with crash_receiver(response_code=503) as (server, endpoint):
            result = self.run_client(script, endpoint)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(server.reports), 1)
        self.assertIn('RuntimeError: original failure', result.stderr)
        self.assertIn('Failed to send crash report', result.stderr)

    def test_reporting_does_not_follow_redirects(self):
        script = """
from pirates.piratesbase import ClientCrashReporter
ClientCrashReporter.install('test')
raise RuntimeError('redirected report')
"""
        with crash_receiver(response_code=302) as (server, endpoint):
            server.redirect_url = endpoint.replace('/api/client/crashes', '/unexpected')
            result = self.run_client(script, endpoint)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual([path for path, _ in server.reports], ['/api/client/crashes'])
        self.assertIn('Failed to send crash report: HTTP 302', result.stderr)

    def test_remote_plain_http_is_rejected_without_a_network_request(self):
        script = """
import sys, urllib.request
from pirates.piratesbase import ClientCrashReporter
def refuse(*args):
    print('network attempted', file=sys.stderr)
    raise AssertionError()
urllib.request.build_opener = refuse
ClientCrashReporter.install('test')
raise RuntimeError('unsafe endpoint')
"""
        result = self.run_client(script, 'http://example.invalid/api/client/crashes')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Failed to send crash report: invalid or insecure crash-report URL', result.stderr)
        self.assertNotIn('network attempted', result.stderr)

    def test_hung_network_does_not_keep_the_crashed_client_running(self):
        script = """
import time, urllib.request
from pirates.piratesbase import ClientCrashReporter
class SlowOpener:
    def open(self, *args, **kwargs):
        time.sleep(6)
urllib.request.build_opener = lambda *args: SlowOpener()
ClientCrashReporter.REPORT_TIMEOUT = 0.1
ClientCrashReporter.install('test')
raise RuntimeError('network hangs')
"""
        started = time.monotonic()
        result = self.run_client(script, 'http://127.0.0.1:12345/api/client/crashes')
        self.assertLess(time.monotonic() - started, 5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RuntimeError: network hangs', result.stderr)
        self.assertIn('Failed to send crash report: request timed out', result.stderr)

    def test_reporting_can_be_disabled(self):
        script = """
from pirates.piratesbase import ClientCrashReporter
ClientCrashReporter.install('test')
raise RuntimeError('reporting disabled')
"""
        result = self.run_client(script, '')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RuntimeError: reporting disabled', result.stderr)
        self.assertNotIn('Failed to send crash report', result.stderr)


if __name__ == '__main__':
    unittest.main()
