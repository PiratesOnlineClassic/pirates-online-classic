import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from xmlrpc.server import SimpleXMLRPCRequestHandler, SimpleXMLRPCServer

from pirates.web.AdminRPCServiceUD import AdminRPCService
from tests.test_admin_rpc import CapturingAir


UPDATE_SCRIPT = Path(__file__).resolve().parents[1] / 'deploy/linux/poc-update.sh'
MESSAGE = 'The game server is rebooting for an update.'


class RPCHandler(SimpleXMLRPCRequestHandler):
    rpc_paths = ('/PRPC2',)


class UpdateAnnouncementTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.events = self.root / 'events'
        self.events.write_text('')
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.makeExecutable('flock', '#!/bin/sh\nexit 0\n')
        self.makeExecutable('sleep', '#!/bin/sh\nprintf "sleep %s\\n" "$*" >> "$POC_TEST_EVENTS"\n')
        self.makeExecutable('systemctl', '''#!/bin/sh
printf "systemctl %s\\n" "$*" >> "$POC_TEST_EVENTS"
if [ "$1" = is-active ] && [ "$POC_TEST_SERVER_ACTIVE" = 0 ]; then
    exit 3
fi
exit 0
''')

        self.remote = self.root / 'remote.git'
        self.source = self.root / 'source'
        self.source.mkdir()
        self.git(self.root, 'init', '--bare', '--initial-branch=master', str(self.remote))
        self.git(self.source, 'init', '--initial-branch=master')
        self.git(self.source, 'config', 'user.name', 'Test')
        self.git(self.source, 'config', 'user.email', 'test@example.invalid')
        (self.source / 'file.txt').write_text('first\n')
        (self.source / 'pirates/web').mkdir(parents=True)
        (self.source / 'pirates/__init__.py').write_text('')
        (self.source / 'pirates/web/__init__.py').write_text('')
        shutil.copyfile(UPDATE_SCRIPT.parents[2] / 'pirates/web/admin_broadcast.py',
                        self.source / 'pirates/web/admin_broadcast.py')
        self.git(self.source, 'add', 'file.txt', 'pirates')
        self.git(self.source, 'commit', '-m', 'Initial')
        self.git(self.source, 'remote', 'add', 'origin', str(self.remote))
        self.git(self.source, 'push', '-u', 'origin', 'master')
        self.deployed = self.root / 'deployed'
        self.git(self.root, 'clone', str(self.remote), str(self.deployed))

        self.reply = {'code': 200, 'message': 'Success'}
        self.rpc = SimpleXMLRPCServer(('127.0.0.1', 0), requestHandler=RPCHandler,
                                      logRequests=False)
        self.rpc.register_function(self.broadcast, 'cluster.systemMessage')
        self.secret = secrets.token_hex(32)
        self.kick_secret = secrets.token_hex(32)
        self.secret_file = self.root / 'broadcast.secret'
        self.secret_file.write_text(self.secret + '\n')
        self.air = CapturingAir()
        original_send = self.air.send

        def capture(datagram):
            original_send(datagram)
            with self.events.open('a') as events:
                events.write('message %s\n' % self.air.packets[-1]['message'])

        self.air.send = capture
        self.thread = threading.Thread(target=self.rpc.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.rpc.server_close)
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.rpc.shutdown)
        self.address = '127.0.0.1:%d' % self.rpc.server_address[1]

    def makeExecutable(self, name, content):
        path = self.bin / name
        path.write_text(content)
        path.chmod(0o755)

    def git(self, directory, *args):
        return subprocess.run(['git', '-C', str(directory), *args],
                              check=True, capture_output=True, text=True)

    def broadcast(self, message):
        with self.events.open('a') as events:
            events.write('message %s\n' % message)
        return json.dumps(self.reply)

    def enable_signed_rpc(self, required=True):
        service = AdminRPCService(self.air, self.secret, self.kick_secret)
        service.require_signatures = required
        for name in ('getPolicy', 'getChallenge', 'checkBroadcastAuthorization', 'announceUpdate'):
            self.rpc.register_function(getattr(service, name), 'admin.' + name)

    def pushUpdate(self):
        (self.source / 'file.txt').write_text('updated\n')
        self.git(self.source, 'add', 'file.txt')
        self.git(self.source, 'commit', '-m', 'Update')
        self.git(self.source, 'push', 'origin', 'master')

    def runUpdate(self, active=True, syncOnly=False, address=None, mode='legacy', secret_file='', check=True):
        env = os.environ.copy()
        env.update({
            'PATH': str(self.bin) + os.pathsep + env['PATH'],
            'POC_ROOT': str(self.deployed),
            'POC_REMOTE': 'origin',
            'POC_BRANCH': 'master',
            'POC_USER': '',
            'POC_PYTHON': sys.executable,
            'POC_SERVICE': 'poc-server.service',
            'POC_SYNC_ONLY': '1' if syncOnly else '0',
            'POC_UBERDOG_READY_ADDRESS': address or self.address,
            'POC_UPDATE_ANNOUNCEMENT_MODE': mode,
            'POC_UPDATE_BROADCAST_SECRET_FILE': str(secret_file),
            'POC_UPDATE_BIN': str(self.root / 'installed-update'),
            'POC_LOCK_FILE': str(self.root / 'update.lock'),
            'POC_TEST_EVENTS': str(self.events),
            'POC_TEST_SERVER_ACTIVE': '1' if active else '0',
        })
        return subprocess.run(['bash', str(UPDATE_SCRIPT)], env=env,
                              capture_output=True, text=True, check=check)

    def test_running_server_is_warned_before_restart(self):
        self.pushUpdate()
        result = self.runUpdate()
        self.assertEqual(self.events.read_text().splitlines(), [
            'systemctl is-active --quiet poc-server.service',
            'message ' + MESSAGE,
            'sleep 10',
            'systemctl restart poc-server.service',
        ], result.stderr)

    def test_failed_announcement_is_logged_and_does_not_block_restart(self):
        self.pushUpdate()
        self.reply = {'code': 400, 'message': 'Unavailable'}
        result = self.runUpdate()
        self.assertIn('announcement failed', result.stderr)
        self.assertIn('warning: could not announce', result.stdout)
        self.assertEqual(self.events.read_text().splitlines(), [
            'systemctl is-active --quiet poc-server.service',
            'message ' + MESSAGE,
            'systemctl restart poc-server.service',
        ])

    def test_unavailable_rpc_is_logged_and_does_not_block_restart(self):
        self.pushUpdate()
        result = self.runUpdate(address='127.0.0.1:1')
        self.assertIn('announcement failed', result.stderr)
        self.assertIn('warning: could not announce', result.stdout)
        self.assertEqual(self.events.read_text().splitlines(), [
            'systemctl is-active --quiet poc-server.service',
            'systemctl restart poc-server.service',
        ])

    def test_stopped_server_starts_without_an_announcement(self):
        self.pushUpdate()
        self.runUpdate(active=False)
        self.assertEqual(self.events.read_text().splitlines(), [
            'systemctl is-active --quiet poc-server.service',
            'systemctl restart poc-server.service',
        ])

    def test_no_update_or_sync_only_does_not_announce_or_restart(self):
        self.runUpdate()
        self.assertEqual(self.events.read_text(), '')
        self.pushUpdate()
        self.runUpdate(syncOnly=True)
        self.assertEqual(self.events.read_text(), '')

    def test_signed_only_game_is_warned_verbatim_before_restart(self):
        self.enable_signed_rpc()
        self.pushUpdate()
        result = self.runUpdate(mode='signed', secret_file=self.secret_file)
        self.assertEqual(self.events.read_text().splitlines(), [
            'systemctl is-active --quiet poc-server.service',
            'message ' + MESSAGE,
            'sleep 10',
            'systemctl restart poc-server.service',
        ], result.stderr)
        self.assertEqual(self.air.packets[0]['channel'], 10)
        self.assertEqual(self.air.packets[0]['message'], MESSAGE)

    def test_upgraded_game_in_legacy_mode_still_accepts_existing_updater(self):
        self.enable_signed_rpc(required=False)
        self.pushUpdate()
        self.runUpdate()
        self.assertEqual(self.events.read_text().splitlines(), [
            'systemctl is-active --quiet poc-server.service',
            'message ' + MESSAGE,
            'sleep 10',
            'systemctl restart poc-server.service',
        ])

    def test_misconfigured_modes_fail_before_changing_checkout_or_restarting(self):
        self.pushUpdate()
        short_secret = self.root / 'short.secret'
        short_secret.write_text('short')
        for mode, path in (('signed', ''), ('signed', short_secret), ('signed', self.root / 'missing'),
                           ('legacy', self.secret_file), ('invalid', '')):
            with self.subTest(mode=mode, path=str(path)):
                result = self.runUpdate(mode=mode, secret_file=path, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('announcement configuration error', result.stderr)
                self.assertEqual((self.deployed / 'file.txt').read_text(), 'first\n')
                self.assertEqual(self.events.read_text(), '')

    def test_signed_only_game_rejects_legacy_updater_before_checkout(self):
        self.enable_signed_rpc()
        self.pushUpdate()
        result = self.runUpdate(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('requires signed announcements', result.stderr)
        self.assertEqual((self.deployed / 'file.txt').read_text(), 'first\n')
        self.assertEqual(self.events.read_text(), '')

    def test_invalid_game_policy_fails_before_checkout(self):
        self.rpc.register_function(lambda: json.dumps({'code': 200, 'requireSignatures': 'yes'}), 'admin.getPolicy')
        self.pushUpdate()
        result = self.runUpdate(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('invalid administrative policy', result.stderr)
        self.assertEqual((self.deployed / 'file.txt').read_text(), 'first\n')
        self.assertEqual(self.events.read_text(), '')

    def test_wrong_secret_never_downgrades_and_update_can_be_retried(self):
        self.enable_signed_rpc()
        self.pushUpdate()
        wrong_secret = self.root / 'wrong.secret'
        wrong_secret.write_text(secrets.token_hex(32))
        result = self.runUpdate(mode='signed', secret_file=wrong_secret, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('administrative authorization check', result.stderr)
        self.assertEqual((self.deployed / 'file.txt').read_text(), 'first\n')
        self.assertEqual(self.events.read_text(), '')
        self.runUpdate(mode='signed', secret_file=self.secret_file)
        self.assertEqual(self.air.packets[0]['message'], MESSAGE)
        self.assertEqual((self.deployed / 'file.txt').read_text(), 'updated\n')

    def test_signed_mode_requires_an_upgraded_running_game(self):
        self.pushUpdate()
        result = self.runUpdate(mode='signed', secret_file=self.secret_file, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('does not support signed update announcements', result.stderr)
        self.assertEqual((self.deployed / 'file.txt').read_text(), 'first\n')
        self.assertEqual(self.events.read_text(), '')

    def test_signed_delivery_failure_does_not_fall_back_and_still_restarts(self):
        self.enable_signed_rpc()
        self.air.fail_send = True
        self.pushUpdate()
        result = self.runUpdate(mode='signed', secret_file=self.secret_file)
        self.assertIn('Announcement not confirmed', result.stderr)
        self.assertIn('warning: could not announce', result.stdout)
        self.assertEqual(self.events.read_text().splitlines(), [
            'systemctl is-active --quiet poc-server.service',
            'systemctl restart poc-server.service',
        ])


if __name__ == '__main__':
    unittest.main()
