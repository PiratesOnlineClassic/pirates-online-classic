import contextlib
import io
import json
import os
import secrets
import sys
import threading
import unittest
import xmlrpc.client
from unittest.mock import mock_open, patch

from panda3d.core import Datagram, loadPrcFileData, unloadPrcFile
from direct.distributed.PyDatagramIterator import PyDatagramIterator

from otp.distributed.MsgTypes import CLIENTAGENT_EJECT, CLIENTAGENT_SEND_DATAGRAM
from otp.distributed.OTPInternalRepository import OTPInternalRepository
from otp.distributed.OtpDoGlobals import OTP_CHANNEL_ALL_CLIENTS
from pirates.uberdog.PiratesUberRepository import ClusterService
from pirates.web import AdminRPCServiceUD, admin_broadcast
from pirates.web.PiratesRPCServerUD import PiratesRPCServerUD
from pirates.web.PiratesRPCServiceUD import PiratesRPCServiceUD
from pirates.web.RPCGlobals import ResponseCodes


loadPrcFileData('admin-rpc-test', 'rpc-whitelist-ip 127.0.0.1\nrpc-log-requests #f\n')


class CapturingAir:
    systemMessage = OTPInternalRepository.systemMessage
    kickChannel = OTPInternalRepository.kickChannel

    def __init__(self):
        self.ourChannel = 401000000
        self.packets = []
        self.events = []
        self.connected = True
        self.fail_send = False

    def isConnected(self):
        return self.connected

    def writeServerEvent(self, *args, **kwargs):
        self.events.append((args, kwargs))

    def send(self, datagram):
        if self.fail_send:
            raise OSError('Astron send failed')
        reader = PyDatagramIterator(datagram)
        count = reader.getUint8()
        channel = reader.getUint64()
        sender = reader.getUint64()
        msg_type = reader.getUint16()
        packet = {'count': count, 'channel': channel, 'sender': sender, 'type': msg_type}
        if msg_type == CLIENTAGENT_SEND_DATAGRAM:
            nested = Datagram(reader.getBlob())
            inner = PyDatagramIterator(nested)
            packet.update(client_type=inner.getUint16(), message=inner.getString())
        elif msg_type == CLIENTAGENT_EJECT:
            packet.update(reason=reader.getUint16(), message=reader.getString())
        self.packets.append(packet)


def make_server(air, broadcast_secret, kick_secret):
    """Use the production handler, dispatcher and automatic service registration."""
    server = PiratesRPCServerUD(air, ('127.0.0.1', 0))
    server.register_introspection_functions()
    server.register_multicall_functions()
    registrar = PiratesRPCServiceUD.__new__(PiratesRPCServiceUD)
    registrar.air = air
    registrar.server = server
    registrar.instances = []
    with patch.object(AdminRPCServiceUD, '_configured_secret',
            side_effect=lambda kind: {'broadcast': broadcast_secret, 'kick': kick_secret}[kind]):
        registrar.registerInstances()
    server.register_function(lambda: json.dumps({'code': 200, 'packets': air.packets}), 'test.snapshot')
    return server


def serve_fixture():
    air = CapturingAir()
    server = make_server(air, os.environ['POC_ADMIN_TEST_SECRET'], os.environ['POC_ADMIN_TEST_KICK_SECRET'])
    print('ADMIN_RPC_TEST_PORT=%d' % server.server_address[1], flush=True)
    server.serve_forever(poll_interval=0.05)


class AdminRPCServiceTests(unittest.TestCase):
    def setUp(self):
        self.secret = secrets.token_hex(32)
        self.kick_secret = secrets.token_hex(32)
        self.air = CapturingAir()
        self.service = AdminRPCServiceUD.AdminRPCService(self.air, self.secret, self.kick_secret)

    def signed(self, action, arguments, service=None, secret=None):
        service = service or self.service
        challenge = json.loads(service.getChallenge())
        self.assertEqual(challenge['code'], 200)
        issued_at, nonce = challenge['issued_at'], challenge['challenge']
        key = self.secret if action == 'broadcastSystemMessage' else self.kick_secret
        signature = admin_broadcast.sign(secret or key, action, issued_at, nonce, arguments)
        return (*arguments, issued_at, nonce, signature)

    def test_unsigned_legacy_routes_and_bad_signatures_do_not_send(self):
        legacy = ClusterService(self.air)
        self.assertEqual(json.loads(legacy.systemMessage('Hello'))['code'], ResponseCodes.UNAUTHORIZED)
        self.assertEqual(json.loads(legacy.systemMessageChannel('Hello', 123))['code'], ResponseCodes.UNAUTHORIZED)
        self.assertEqual(json.loads(legacy.kickChannel(10))['code'], ResponseCodes.UNAUTHORIZED)
        self.assertEqual(json.loads(self.service.broadcastSystemMessage('Hello', '', '', ''))['code'],
            ResponseCodes.UNAUTHORIZED)
        args = self.signed('broadcastSystemMessage', ['Hello'], secret=secrets.token_hex(32))
        self.assertEqual(json.loads(self.service.broadcastSystemMessage(*args))['code'], ResponseCodes.UNAUTHORIZED)
        self.assertEqual(self.air.packets, [])

    def test_authenticated_message_uses_real_global_system_datagram(self):
        message = 'Avast, café! ⚓'
        args = self.signed('broadcastSystemMessage', [message])
        self.assertEqual(json.loads(self.service.broadcastSystemMessage(*args))['code'], 200)
        self.assertEqual(self.air.packets, [{
            'count': 1, 'channel': OTP_CHANNEL_ALL_CLIENTS, 'sender': self.air.ourChannel,
            'type': CLIENTAGENT_SEND_DATAGRAM, 'client_type': 10, 'message': '[System] ' + message,
        }])
        self.assertEqual(self.air.events[0][0], ('system-message',))
        self.assertEqual(json.loads(self.service.broadcastSystemMessage(*args))['code'], ResponseCodes.UNAUTHORIZED)
        self.assertEqual(len(self.air.packets), 1)

    def test_challenges_expire_and_do_not_survive_server_restart(self):
        with patch.object(AdminRPCServiceUD.time, 'monotonic', return_value=100):
            args = self.signed('broadcastSystemMessage', ['Hello'])
        with patch.object(AdminRPCServiceUD.time, 'monotonic', return_value=131):
            self.assertEqual(json.loads(self.service.broadcastSystemMessage(*args))['code'],
                ResponseCodes.UNAUTHORIZED)
        args = self.signed('broadcastSystemMessage', ['Hello'])
        restarted = AdminRPCServiceUD.AdminRPCService(self.air, self.secret, self.kick_secret)
        self.assertEqual(json.loads(restarted.broadcastSystemMessage(*args))['code'], ResponseCodes.UNAUTHORIZED)
        self.assertEqual(self.air.packets, [])

    def test_concurrent_replays_submit_only_once(self):
        args = self.signed('broadcastSystemMessage', ['Hello'])
        barrier = threading.Barrier(8)
        codes = []

        def send():
            barrier.wait()
            codes.append(json.loads(self.service.broadcastSystemMessage(*args))['code'])

        threads = [threading.Thread(target=send) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(codes.count(200), 1)
        self.assertEqual(codes.count(ResponseCodes.UNAUTHORIZED), 7)
        self.assertEqual(len(self.air.packets), 1)

    def test_signature_binds_the_action_and_all_arguments(self):
        args = self.signed('broadcastSystemMessage', ['Original'])
        self.assertEqual(json.loads(self.service.broadcastSystemMessage('Changed', *args[1:]))['code'],
            ResponseCodes.UNAUTHORIZED)
        self.assertEqual(json.loads(self.service.kickChannel(10, 151, 'Original', *args[1:]))['code'],
            ResponseCodes.UNAUTHORIZED)
        self.assertEqual(json.loads(self.service.broadcastSystemMessage(*args))['code'], 200)
        self.assertEqual(len(self.air.packets), 1)

    def test_invalid_messages_are_rejected_after_authentication(self):
        for message in ('', '   ', 'x' * 401, 'two\nlines', 'null\x00byte', 'bidirectional\u202etext'):
            with self.subTest(message=repr(message)):
                args = self.signed('broadcastSystemMessage', [message])
                self.assertEqual(json.loads(self.service.broadcastSystemMessage(*args))['code'],
                    ResponseCodes.INVALID_ARGUMENT)
        self.assertEqual(self.air.packets, [])

    def test_maximum_length_message_is_accepted(self):
        message = 'x' * admin_broadcast.MESSAGE_MAX_LENGTH
        args = self.signed('broadcastSystemMessage', [message])
        self.assertEqual(json.loads(self.service.broadcastSystemMessage(*args))['code'], 200)
        self.assertEqual(self.air.packets[0]['message'], '[System] ' + message)

    def test_kick_is_authenticated_and_uses_existing_datagram(self):
        channel = (1 << 32) + 123
        args = self.signed('kickChannel', [channel, 151, 'Please reconnect.'])
        incorrect = admin_broadcast.sign(self.secret, 'kickChannel', args[-3], args[-2], args[:3])
        self.assertEqual(json.loads(self.service.kickChannel(*args[:-1], incorrect))['code'],
            ResponseCodes.UNAUTHORIZED)
        self.assertEqual(json.loads(self.service.kickChannel(*args))['code'], 200)
        self.assertEqual(self.air.packets[0]['type'], CLIENTAGENT_EJECT)
        self.assertEqual(self.air.packets[0]['channel'], channel)
        self.assertEqual(self.air.packets[0]['reason'], 151)
        self.assertEqual(json.loads(self.service.kickChannel(*args))['code'], ResponseCodes.UNAUTHORIZED)

    def test_same_secret_cannot_authorize_kicks(self):
        service = AdminRPCServiceUD.AdminRPCService(self.air, self.secret, self.secret)
        args = self.signed('kickChannel', [10, 151, 'Bye'], service=service, secret=self.secret)
        self.assertEqual(json.loads(service.kickChannel(*args))['code'], ResponseCodes.UNAUTHORIZED)
        self.assertEqual(self.air.packets, [])

    def test_challenge_store_is_bounded_and_expires(self):
        with patch.object(AdminRPCServiceUD, 'MAX_CHALLENGES', 1):
            with patch.object(AdminRPCServiceUD.time, 'monotonic', return_value=100):
                self.assertEqual(json.loads(self.service.getChallenge())['code'], 200)
                self.assertEqual(json.loads(self.service.getChallenge())['code'], ResponseCodes.INTERNAL_ERROR)
            with patch.object(AdminRPCServiceUD.time, 'monotonic', return_value=131):
                self.assertEqual(json.loads(self.service.getChallenge())['code'], 200)

    def test_disconnected_and_failing_game_never_report_success(self):
        self.air.connected = False
        args = self.signed('broadcastSystemMessage', ['Hello'])
        self.assertEqual(json.loads(self.service.broadcastSystemMessage(*args))['code'], ResponseCodes.INTERNAL_ERROR)
        self.air.connected = True
        self.air.fail_send = True
        args = self.signed('broadcastSystemMessage', ['Hello'])
        self.assertEqual(json.loads(self.service.broadcastSystemMessage(*args))['code'], ResponseCodes.INTERNAL_ERROR)
        self.assertEqual(self.air.packets, [])

    def test_missing_secret_fails_closed(self):
        for secret in ('', 'too-short', None):
            with patch.object(AdminRPCServiceUD, '_configured_secret', return_value=''):
                service = AdminRPCServiceUD.AdminRPCService(self.air, secret, secret)
            self.assertEqual(json.loads(service.getChallenge())['code'], ResponseCodes.UNAUTHORIZED)

    def test_configured_secret_file_is_preferred_and_failure_is_closed(self):
        def variable(name, default):
            value = '/protected/admin-secret' if name == 'rpc-broadcast-secret-file' else 'ignored'
            return type('Variable', (), {'getValue': lambda self: value})()
        with patch.object(AdminRPCServiceUD, 'ConfigVariableString', side_effect=variable):
            with patch('builtins.open', mock_open(read_data=self.secret + '\n')):
                self.assertEqual(AdminRPCServiceUD._configured_secret('broadcast'), self.secret)
            with patch('builtins.open', side_effect=OSError('unreadable')):
                self.assertEqual(AdminRPCServiceUD._configured_secret('broadcast'), '')

    def test_real_prc_secret_file_setting_is_loaded(self):
        page = loadPrcFileData('admin-secret-test', 'rpc-broadcast-secret-file /protected/secret\n')
        try:
            with patch('builtins.open', mock_open(read_data=self.secret + '\n')) as opened:
                self.assertEqual(AdminRPCServiceUD._configured_secret('broadcast'), self.secret)
                opened.assert_called_once_with('/protected/secret', encoding='utf-8')
        finally:
            unloadPrcFile(page)


class AdminRPCNetworkTests(unittest.TestCase):
    def setUp(self):
        self.secret = secrets.token_hex(32)
        self.kick_secret = secrets.token_hex(32)
        self.air = CapturingAir()
        self.server = make_server(self.air, self.secret, self.kick_secret)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:%d/PRPC2' % self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_reusable_sender_uses_registered_real_broadcast_path(self):
        result = admin_broadcast.send_message(self.url, self.secret, 'The game server is rebooting for an update.')
        self.assertEqual(result['code'], 200)
        self.assertEqual(self.air.packets[0]['channel'], OTP_CHANNEL_ALL_CLIENTS)
        self.assertEqual(self.air.packets[0]['message'], '[System] The game server is rebooting for an update.')
        with xmlrpc.client.ServerProxy(self.url) as client:
            self.assertEqual(json.loads(client.cluster.systemMessage('Forged'))['code'], ResponseCodes.UNAUTHORIZED)
            self.assertEqual(json.loads(client.cluster.systemMessageChannel('Forged', 10))['code'],
                ResponseCodes.UNAUTHORIZED)
            self.assertEqual(json.loads(client.system.multicall([
                {'methodName': 'cluster.systemMessage', 'params': ['Forged']}])[0][0])['code'],
                ResponseCodes.UNAUTHORIZED)
            with self.assertRaises(xmlrpc.client.Fault):
                client.admin.broadcastSystemMessage('Forged')
        self.assertEqual(len(self.air.packets), 1)

    def test_wrong_secret_and_outage_are_reported(self):
        with self.assertRaises(RuntimeError):
            admin_broadcast.send_message(self.url, secrets.token_hex(32), 'Hello')
        self.air.connected = False
        with self.assertRaises(RuntimeError):
            admin_broadcast.send_message(self.url, self.secret, 'Hello')
        self.assertEqual(self.air.packets, [])

    def test_cli_reads_secret_from_file_and_returns_status(self):
        with patch('builtins.open', mock_open(read_data=self.secret + '\n')), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(admin_broadcast.main(['--rpc-url', self.url, '--secret-file', '/protected/secret',
                'Maintenance soon.']), 0)
        with patch('builtins.open', side_effect=OSError('unreadable')), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(admin_broadcast.main(['--rpc-url', self.url, '--secret-file', '/protected/secret',
                'Maintenance soon.']), 1)
        self.assertEqual(len(self.air.packets), 1)


if __name__ == '__main__':
    if len(sys.argv) == 2 and sys.argv[1] == '--serve':
        serve_fixture()
    else:
        unittest.main()
