import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from xmlrpc.server import SimpleXMLRPCRequestHandler, SimpleXMLRPCServer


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
        self.git(self.source, 'add', 'file.txt')
        self.git(self.source, 'commit', '-m', 'Initial')
        self.git(self.source, 'remote', 'add', 'origin', str(self.remote))
        self.git(self.source, 'push', '-u', 'origin', 'master')
        self.deployed = self.root / 'deployed'
        self.git(self.root, 'clone', str(self.remote), str(self.deployed))

        self.reply = {'code': 200, 'message': 'Success'}
        self.rpc = SimpleXMLRPCServer(('127.0.0.1', 0), requestHandler=RPCHandler,
                                      logRequests=False)
        self.rpc.register_function(self.broadcast, 'cluster.systemMessage')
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

    def pushUpdate(self):
        (self.source / 'file.txt').write_text('updated\n')
        self.git(self.source, 'add', 'file.txt')
        self.git(self.source, 'commit', '-m', 'Update')
        self.git(self.source, 'push', 'origin', 'master')

    def runUpdate(self, active=True, syncOnly=False, address=None):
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
            'POC_UPDATE_BIN': str(self.root / 'installed-update'),
            'POC_LOCK_FILE': str(self.root / 'update.lock'),
            'POC_TEST_EVENTS': str(self.events),
            'POC_TEST_SERVER_ACTIVE': '1' if active else '0',
        })
        return subprocess.run(['bash', str(UPDATE_SCRIPT)], env=env,
                              capture_output=True, text=True, check=True)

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


if __name__ == '__main__':
    unittest.main()
