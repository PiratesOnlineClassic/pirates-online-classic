import contextlib
import http.client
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
from pirates.ai import HolidayGlobals
from pirates.ai.NewsManagerUD import NewsManagerUD
from pirates.uberdog.PiratesUberRepository import ClusterService
from pirates.web import AdminRPCServiceUD, admin_broadcast
from pirates.web.PiratesRPCServerUD import PiratesRPCServerUD
from pirates.web.PiratesRPCServiceUD import PiratesRPCServiceUD
from pirates.web.RPCGlobals import ResponseCodes


loadPrcFileData('admin-rpc-test', 'rpc-whitelist-ip 127.0.0.1\nrpc-log-requests #f\n')


class CapturingNetMessenger:
    def __init__(self, air):
        self.air = air
        self.messages = []

    def accept(self, *args):
        pass

    def send(self, name, args):
        if self.air.fail_send:
            raise OSError('Astron send failed')
        self.messages.append([name, args])


class CapturingAir:
    systemMessage = OTPInternalRepository.systemMessage
    kickChannel = OTPInternalRepository.kickChannel

    def __init__(self):
        self.ourChannel = 401000000
        self.packets = []
        self.events = []
        self.connected = True
        self.fail_send = False
        self.netMessenger = CapturingNetMessenger(self)
        self.newsManager = NewsManagerUD(self)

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


def make_server(air, broadcast_secret, kick_secret, require_signatures=False, holiday_secret=''):
    """Use the production handler, dispatcher and automatic service registration."""
    server = PiratesRPCServerUD(air, ('127.0.0.1', 0))
    server.register_introspection_functions()
    server.register_multicall_functions()
    registrar = PiratesRPCServiceUD.__new__(PiratesRPCServiceUD)
    registrar.air = air
    registrar.server = server
    registrar.instances = []
    with patch.object(AdminRPCServiceUD, '_configured_secret',
            side_effect=lambda kind: {'broadcast': broadcast_secret, 'kick': kick_secret,
                                      'holiday': holiday_secret}[kind]), \
            patch.object(AdminRPCServiceUD, 'require_signed_admin', return_value=require_signatures), \
            patch('pirates.uberdog.PiratesUberRepository.require_signed_admin', return_value=require_signatures):
        registrar.registerInstances()
    server.register_function(lambda: json.dumps({
        'code': 200, 'packets': air.packets, 'holidays': air.netMessenger.messages,
        'holiday_ids': sorted(HolidayGlobals.holidayNames),
    }), 'test.snapshot')
    return server


def serve_fixture():
    air = CapturingAir()
    server = make_server(air, os.environ['POC_ADMIN_TEST_SECRET'], os.environ['POC_ADMIN_TEST_KICK_SECRET'],
        os.environ.get('POC_ADMIN_TEST_REQUIRE_SIGNED') == '1', os.environ.get('POC_ADMIN_TEST_HOLIDAY_SECRET', ''))
    print('ADMIN_RPC_TEST_PORT=%d' % server.server_address[1], flush=True)
    server.serve_forever(poll_interval=0.05)


class AdminRPCServiceTests(unittest.TestCase):
    def setUp(self):
        self.secret = secrets.token_hex(32)
        self.kick_secret = secrets.token_hex(32)
        self.holiday_secret = secrets.token_hex(32)
        self.air = CapturingAir()
        self.service = AdminRPCServiceUD.AdminRPCService(
            self.air, self.secret, self.kick_secret, self.holiday_secret)

    def signed(self, action, arguments, service=None, secret=None):
        service = service or self.service
        challenge = json.loads(service.getChallenge())
        self.assertEqual(challenge['code'], 200)
        issued_at, nonce = challenge['issued_at'], challenge['challenge']
        key = (self.kick_secret if action == 'kickChannel' else
               self.holiday_secret if action in ('startHoliday', 'stopHoliday') else self.secret)
        signature = admin_broadcast.sign(secret or key, action, issued_at, nonce, arguments)
        return (*arguments, issued_at, nonce, signature)

    def test_bad_signatures_do_not_send(self):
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

    def test_already_labelled_messages_are_not_double_prefixed(self):
        for message in ('[System] Already labelled', '[System]', '[SYSTEM]\u00a0Already labelled'):
            args = self.signed('broadcastSystemMessage', [message])
            self.assertEqual(json.loads(self.service.broadcastSystemMessage(*args))['code'], 200)
            self.assertEqual(self.air.packets[-1]['message'], '[System]' + message[len('[System]'):])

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

    def test_updater_authorization_check_cannot_be_replayed_as_a_warning(self):
        args = self.signed('checkBroadcastAuthorization', [])
        self.assertEqual(json.loads(self.service.announceUpdate(*args))['code'], ResponseCodes.UNAUTHORIZED)
        self.assertEqual(json.loads(self.service.checkBroadcastAuthorization(*args))['code'], 200)
        self.assertEqual(json.loads(self.service.announceUpdate(*args))['code'], ResponseCodes.UNAUTHORIZED)
        self.assertEqual(self.air.packets, [])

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

    def test_holiday_actions_use_a_separate_one_use_credential(self):
        args = self.signed('startHoliday', [20, 86400])
        wrong_key = admin_broadcast.sign(self.kick_secret, 'startHoliday', args[-3], args[-2], args[:2])
        self.assertEqual(json.loads(self.service.startHoliday(*args[:-1], wrong_key))['code'],
            ResponseCodes.UNAUTHORIZED)
        self.assertEqual(json.loads(self.service.startHoliday(20, 3600, *args[-3:]))['code'],
            ResponseCodes.UNAUTHORIZED)
        self.assertEqual(json.loads(self.service.stopHoliday(20, *args[-3:]))['code'], ResponseCodes.UNAUTHORIZED)
        self.assertEqual(json.loads(self.service.startHoliday(*args))['code'], 200)
        self.assertEqual(self.air.netMessenger.messages, [['startHoliday', [20, 86400, True]]])
        self.assertEqual(json.loads(self.service.startHoliday(*args))['code'], ResponseCodes.UNAUTHORIZED)
        stop = self.signed('stopHoliday', [20])
        self.assertEqual(json.loads(self.service.stopHoliday(*stop))['code'], 200)
        self.assertEqual(self.air.netMessenger.messages[-1], ['stopHoliday', [20]])

    def test_holiday_validation_and_delivery_fail_closed(self):
        for holiday, duration in ((8, 3600), (True, 3600), (1, 0), (1, -1), (1, 31536001),
                                  (1, True), (1, '3600')):
            with self.subTest(holiday=holiday, duration=duration):
                result = self.service.startHoliday(holiday, duration, '', '', '')
                self.assertEqual(json.loads(result)['code'], ResponseCodes.INVALID_ARGUMENT)
        self.assertEqual(json.loads(self.service.stopHoliday(8, '', '', ''))['code'],
            ResponseCodes.INVALID_ARGUMENT)
        self.air.connected = False
        args = self.signed('startHoliday', [1, 3600])
        self.assertEqual(json.loads(self.service.startHoliday(*args))['code'], ResponseCodes.INTERNAL_ERROR)
        self.assertEqual(self.air.netMessenger.messages, [])

    def test_holiday_only_secret_can_issue_challenges_and_start_for_maximum_duration(self):
        service = AdminRPCServiceUD.AdminRPCService(self.air, '', '', self.holiday_secret)
        args = self.signed('startHoliday', [1, 31536000], service=service)
        self.assertEqual(json.loads(service.startHoliday(*args))['code'], 200)
        self.assertEqual(self.air.netMessenger.messages, [['startHoliday', [1, 31536000, True]]])

    def test_holiday_delivery_failure_redacts_the_holiday_secret(self):
        args = self.signed('startHoliday', [1, 3600])
        failure = ValueError('Astron relay failed: ' + self.holiday_secret)
        with patch.object(self.air.netMessenger, 'send', side_effect=failure), \
                patch.object(self.service.notify, 'warning') as log:
            response = json.loads(self.service.startHoliday(*args))
        self.assertEqual(response['code'], ResponseCodes.INTERNAL_ERROR)
        self.assertIn('[REDACTED]', log.call_args.args[0])
        self.assertNotIn(self.holiday_secret, log.call_args.args[0])
        self.assertNotIn(self.holiday_secret, json.dumps(response))

    def test_reused_or_missing_holiday_secret_cannot_authorize_holidays(self):
        for holiday_secret in ('', self.secret, self.kick_secret):
            with self.subTest(holiday_secret=bool(holiday_secret)):
                service = AdminRPCServiceUD.AdminRPCService(self.air, self.secret, self.kick_secret, holiday_secret)
                args = self.signed('startHoliday', [1, 3600], service=service, secret=holiday_secret or self.secret)
                self.assertEqual(json.loads(service.startHoliday(*args))['code'], ResponseCodes.UNAUTHORIZED)
        self.assertEqual(self.air.netMessenger.messages, [])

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

    def test_delivery_exceptions_include_details_but_redact_credentials(self):
        for action, arguments in (('broadcastSystemMessage', ['Hello']), ('kickChannel', [10, 151, 'Bye'])):
            with self.subTest(action=action):
                args = self.signed(action, arguments)
                failure = ValueError('Astron relay failed: %s %s' % (self.secret, self.kick_secret))
                with patch.object(self.air, 'send', side_effect=failure), patch.object(self.service.notify, 'warning') as log:
                    response = json.loads(getattr(self.service, action)(*args))
                self.assertEqual(response['code'], ResponseCodes.INTERNAL_ERROR)
                details = log.call_args.args[0]
                self.assertIn('ValueError', details)
                self.assertIn('Astron relay failed', details)
                self.assertIn('[REDACTED]', details)
                self.assertIn('AdminRPCServiceUD.py', details)
                self.assertNotIn('Traceback (most recent call last)', details)
                self.assertNotIn(self.secret, details)
                self.assertNotIn(self.kick_secret, details)
                self.assertNotIn(self.secret, json.dumps(response))

    def test_signature_policy_defaults_to_legacy_and_invalid_values_fail_closed(self):
        def setting(value):
            return type('Variable', (), {'getValue': lambda self: value})()
        for value, expected in (('#f', False), ('false', False), ('#t', True), ('true', True),
                                ('misspelled', True), ('', True)):
            with self.subTest(value=value), patch.object(AdminRPCServiceUD, 'ConfigVariableString',
                    return_value=setting(value)):
                self.assertEqual(AdminRPCServiceUD.require_signed_admin(), expected)

    def test_signed_only_blocks_legacy_even_when_secrets_are_missing(self):
        with patch('pirates.uberdog.PiratesUberRepository.require_signed_admin', return_value=True):
            legacy = ClusterService(self.air)
        with patch.object(AdminRPCServiceUD, 'require_signed_admin', return_value=True):
            signed = AdminRPCServiceUD.AdminRPCService(self.air, '', '')
        for result in (legacy.systemMessage('Hello'), legacy.systemMessageChannel('Hello', 123),
                       legacy.kickChannel(10)):
            self.assertEqual(json.loads(result)['code'], ResponseCodes.UNAUTHORIZED)
        self.assertTrue(json.loads(signed.getPolicy())['requireSignatures'])
        self.assertEqual(json.loads(signed.getChallenge())['code'], ResponseCodes.UNAUTHORIZED)
        self.assertEqual(self.air.packets, [])

    def test_legacy_controls_report_a_disconnected_game(self):
        with patch('pirates.uberdog.PiratesUberRepository.require_signed_admin', return_value=False):
            legacy = ClusterService(self.air)
        self.air.connected = False
        for result in (legacy.systemMessage('Hello'), legacy.systemMessageChannel('Hello', 123),
                       legacy.kickChannel(10)):
            self.assertEqual(json.loads(result)['code'], ResponseCodes.INTERNAL_ERROR)
        self.assertEqual(self.air.packets, [])

    def test_signed_only_policy_loads_from_real_prc(self):
        page = loadPrcFileData('admin-mode-test', 'rpc-admin-require-signatures #t\n')
        try:
            self.assertTrue(AdminRPCServiceUD.require_signed_admin())
            self.assertEqual(json.loads(ClusterService(self.air).systemMessage('Hello'))['code'],
                ResponseCodes.UNAUTHORIZED)
        finally:
            unloadPrcFile(page)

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
        self.holiday_secret = secrets.token_hex(32)
        self.air = CapturingAir()
        self.server = make_server(self.air, self.secret, self.kick_secret, require_signatures=True,
                                  holiday_secret=self.holiday_secret)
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
            self.assertEqual(json.loads(client.cluster.kickChannel(10))['code'], ResponseCodes.UNAUTHORIZED)
            self.assertEqual(json.loads(client.newsManager.startHoliday(1, 3600))['code'],
                ResponseCodes.UNAUTHORIZED)
            self.assertEqual(json.loads(client.newsManager.stopHoliday(1))['code'], ResponseCodes.UNAUTHORIZED)
            self.assertEqual(json.loads(client.system.multicall([
                {'methodName': 'cluster.systemMessage', 'params': ['Forged']}])[0][0])['code'],
                ResponseCodes.UNAUTHORIZED)
            with self.assertRaises(xmlrpc.client.Fault):
                client.admin.broadcastSystemMessage('Forged')
        self.assertEqual(len(self.air.packets), 1)

    def test_verification_and_update_warning_use_signed_path_and_verbatim_text(self):
        self.assertEqual(admin_broadcast.check_broadcast_authorization(self.url, self.secret)['code'], 200)
        self.assertEqual(self.air.packets, [])
        self.assertEqual(admin_broadcast.announce_update(self.url, self.secret)['code'], 200)
        self.assertEqual(self.air.packets[0]['message'], admin_broadcast.UPDATE_RESTART_MESSAGE)
        with self.assertRaises(RuntimeError):
            admin_broadcast.check_broadcast_authorization(self.url, secrets.token_hex(32))
        self.assertEqual(len(self.air.packets), 1)

    def test_no_secret_default_preserves_legacy_network_methods(self):
        air = CapturingAir()
        server = make_server(air, '', '')
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        thread.start()
        try:
            url = 'http://127.0.0.1:%d/PRPC2' % server.server_address[1]
            with xmlrpc.client.ServerProxy(url) as client:
                self.assertFalse(json.loads(client.admin.getPolicy())['requireSignatures'])
                self.assertEqual(json.loads(client.cluster.systemMessage('verbatim'))['code'], 200)
                self.assertEqual(json.loads(client.cluster.systemMessageChannel('targeted', 123))['code'], 200)
                self.assertEqual(json.loads(client.cluster.kickChannel(10, 151, 'Bye'))['code'], 200)
                self.assertEqual(json.loads(client.newsManager.startHoliday(20, 86400))['code'], 200)
                self.assertEqual(json.loads(client.newsManager.stopHoliday(20))['code'], 200)
            self.assertEqual(air.packets[0]['message'], 'verbatim')
            self.assertEqual(air.packets[1]['message'], 'targeted')
            self.assertEqual(air.packets[1]['channel'], ((123 + 1) << 32) | 2)
            self.assertEqual(air.packets[2]['type'], CLIENTAGENT_EJECT)
            self.assertEqual(air.netMessenger.messages, [
                ['startHoliday', [20, 86400, True]], ['stopHoliday', [20]]])
            air.connected = False
            with xmlrpc.client.ServerProxy(url) as client:
                self.assertEqual(json.loads(client.newsManager.startHoliday(20, 86400))['code'],
                    ResponseCodes.INTERNAL_ERROR)
                self.assertEqual(json.loads(client.newsManager.stopHoliday(20))['code'], ResponseCodes.INTERNAL_ERROR)
            self.assertEqual(len(air.netMessenger.messages), 2)
            with patch('pirates.web.PiratesRPCHandler.ConfigVariableList', return_value=[]):
                with xmlrpc.client.ServerProxy(url) as client:
                    with self.assertRaises((OSError, http.client.HTTPException, xmlrpc.client.Error)):
                        client.cluster.systemMessage('not whitelisted')
            self.assertEqual(len(air.packets), 3)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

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

    def test_cli_check_reports_rejected_credentials_without_sending(self):
        wrong_secret = secrets.token_hex(32)
        error = io.StringIO()
        with patch('builtins.open', mock_open(read_data=wrong_secret)), contextlib.redirect_stderr(error):
            self.assertEqual(admin_broadcast.main(['--rpc-url', self.url, '--secret-file', '/protected/secret',
                '--check']), 2)
        self.assertIn('Authorization check failed', error.getvalue())
        self.assertNotIn(wrong_secret, error.getvalue())
        self.assertEqual(self.air.packets, [])


if __name__ == '__main__':
    if len(sys.argv) == 2 and sys.argv[1] == '--serve':
        serve_fixture()
    else:
        unittest.main()
