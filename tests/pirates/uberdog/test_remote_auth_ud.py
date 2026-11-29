import concurrent.futures
import hashlib
import hmac
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests.test_avatar_lifecycle_ud import csm, makeManager
from tests.pirates.uberdog.test_account_access_ud import withConfig


class RemoteAuthenticationTests(unittest.TestCase):

    def setUp(self):
        self.requests = []
        self.status = 200
        self.response = {'success': True, 'username': 'captain', 'userId': 42, 'accessLevel': 300}
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers['Content-Length']))
                timestamp = self.headers['X-CSM-Timestamp']
                signature = hmac.new(b'test-secret', timestamp.encode() + b'\n' + body,
                                     hashlib.sha256).hexdigest()
                owner.requests.append((self.path, json.loads(body),
                                       hmac.compare_digest(signature, self.headers['X-CSM-Signature'])))
                self.send_response(owner.status)
                if owner.status == 302:
                    self.send_header('Location', '/redirected')
                self.end_headers()
                self.wfile.write(json.dumps(owner.response).encode())

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        self.thread.start()
        self.endpoint = 'http://127.0.0.1:%s/api/csm/' % self.server.server_port
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def verify(self):
        return csm.verifyWebsiteCredentials(self.endpoint, 'test-secret', 'captain', 'website-token', 2)

    def test_sends_separate_username_and_token_in_a_signed_post(self):
        self.assertEqual(self.verify(), self.response)
        self.assertEqual(self.requests, [('/api/csm/auth/verify',
                                         {'username': 'captain', 'token': 'website-token'}, True)])

    def test_refusals_invalid_responses_and_redirects_fail_closed(self):
        for status, response in (
                (401, {'success': False}),
                (200, dict(self.response, username='someoneelse')),
                (200, dict(self.response, success='true')),
                (200, dict(self.response, accessLevel=True)),
                (302, self.response)):
            self.status, self.response = status, response
            with self.subTest(status=status, response=response):
                self.assertFalse(self.verify()['success'])
        self.assertTrue(all(path == '/api/csm/auth/verify' for path, _, _ in self.requests))

    def test_insecure_remote_endpoints_are_rejected_without_a_request(self):
        result = csm.verifyWebsiteCredentials('http://game.example/api/csm/', 'test-secret',
                                             'captain', 'website-token', 2)
        self.assertFalse(result['success'])
        self.assertEqual(self.requests, [])

    def test_network_timeout_rejects_authentication(self):
        opener = Mock()
        opener.open.side_effect = TimeoutError()
        with patch.object(csm.urllib.request, 'build_opener', return_value=opener):
            self.assertFalse(self.verify()['success'])

    def test_missing_credentials_and_a_full_queue_never_contact_the_website(self):
        database = csm.RemoteAccountDB.__new__(csm.RemoteAccountDB)
        database.pending = {}
        callback = Mock()
        database.authenticate('captain', '', callback)
        self.assertFalse(callback.call_args[0][0]['success'])
        database.pending = dict.fromkeys(range(32))
        database.authenticate('captain', 'website-token', callback)
        self.assertFalse(callback.call_args[0][0]['success'])
        self.assertEqual(self.requests, [])

    def test_remote_database_callback_runs_on_the_main_task(self):
        database = csm.RemoteAccountDB.__new__(csm.RemoteAccountDB)
        database.executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.addCleanup(database.executor.shutdown)
        database.pending = {}
        database.dbm = {b'42': b'12345'}
        tasks = []
        callback = Mock()
        with withConfig(**{'account-server-endpoint': self.endpoint,
                           'account-server-secret': 'test-secret'}), \
                patch.object(csm, 'taskMgr', SimpleNamespace(add=lambda function, name: tasks.append(function))):
            database.authenticate('captain', 'website-token', callback)
        callback.assert_not_called()
        future = next(iter(database.pending))
        future.result(timeout=3)
        self.assertEqual(tasks[0](SimpleNamespace(done='done', cont='cont')), 'done')
        callback.assert_called_once()
        self.assertEqual(callback.call_args[0][0]['accountId'], 12345)
        self.assertEqual(callback.call_args[0][0]['userId'], 42)
        self.assertEqual(database.pending, {})

    def test_remote_login_forwards_credentials_to_authentication_fsm(self):
        manager = makeManager()
        manager.killConnection = Mock()
        manager.accountDB = csm.RemoteAccountDB.__new__(csm.RemoteAccountDB)
        manager.air.getMsgSender = Mock(return_value=5000)
        fsm = Mock()
        with patch.object(csm, 'LoginAccountFSM', return_value=fsm):
            manager.login('captain', '', 'website-token')
        fsm.request.assert_called_once_with('Start', 'captain', 'website-token')

    def test_callback_for_a_finished_connection_is_ignored(self):
        manager = makeManager()
        manager.killConnection = Mock()
        fsm = csm.LoginAccountFSM(manager, 5000)
        manager.connection2fsm[5000] = fsm
        callback = Mock()
        manager.accountDB.lookup = lambda username, handler: callback(handler)
        fsm.request('Start', 'captain')
        del manager.connection2fsm[5000]
        handler = callback.call_args[0][0]
        handler({'success': False})
        manager.killConnection.assert_not_called()
