"""Authenticated, one-use administrative RPCs for the website and deploy tools."""

import hmac
import re
import secrets
import sys
import threading
import time
import traceback

from panda3d.core import ConfigVariableString
from direct.directnotify.DirectNotifyGlobal import directNotify

from pirates.ai import HolidayGlobals
from pirates.web import admin_broadcast
from pirates.web.RPCGlobals import ResponseCodes, rpcservice
from pirates.web.RPCServiceUD import RPCServiceUD


CHALLENGE_SECONDS = 30
MAX_CHALLENGES = 1024
MAX_HOLIDAY_DURATION = 365 * 24 * 60 * 60
_HEX_TOKEN = re.compile(r'^[0-9a-f]{64}$')
_policy_notify = directNotify.newCategory('AdminRPCPolicy')


def require_signed_admin():
    value = ConfigVariableString('rpc-admin-require-signatures', '#f').getValue().strip().lower()
    if value in ('#f', 'false', '0', 'off'):
        return False
    if value not in ('#t', 'true', '1', 'on'):
        _policy_notify.warning('Invalid rpc-admin-require-signatures value; unsigned actions are disabled.')
    return True


def _configured_secret(kind):
    path = ConfigVariableString('rpc-%s-secret-file' % kind, '').getValue()
    if path:
        try:
            with open(path, encoding='utf-8') as secret_file:
                return secret_file.read(4097).strip()
        except (OSError, UnicodeError):
            return ''
    return ConfigVariableString('rpc-%s-secret' % kind, '').getValue().strip()


@rpcservice(serviceName='admin')
class AdminRPCService(RPCServiceUD):
    notify = directNotify.newCategory('AdminRPCService')
    notify.setInfo(True)

    def __init__(self, air, broadcast_secret=None, kick_secret=None, holiday_secret=None):
        super().__init__(air)
        self.require_signatures = require_signed_admin()
        self._broadcast_secret = _configured_secret('broadcast') if broadcast_secret is None else broadcast_secret
        self._kick_secret = _configured_secret('kick') if kick_secret is None else kick_secret
        self._holiday_secret = _configured_secret('holiday') if holiday_secret is None else holiday_secret
        if (admin_broadcast.valid_secret(self._holiday_secret)
                and self._holiday_secret in (self._broadcast_secret, self._kick_secret)):
            self._holiday_secret = ''
            self.notify.warning('Authenticated holiday controls are disabled: holiday secret must be distinct.')
        if admin_broadcast.valid_secret(self._broadcast_secret) and self._kick_secret == self._broadcast_secret:
            self._kick_secret = ''
            self.notify.warning('Authenticated kicks are disabled: kick and broadcast secrets must be different.')
        self._lock = threading.Lock()
        self._challenges = {}
        if not admin_broadcast.valid_secret(self._broadcast_secret):
            self.notify.warning('Authenticated broadcasts are disabled: broadcast secret is missing or too short.')
        if not admin_broadcast.valid_secret(self._kick_secret):
            self.notify.warning('Authenticated kicks are disabled: kick secret is missing or too short.')
        if not admin_broadcast.valid_secret(self._holiday_secret):
            self.notify.warning('Authenticated holiday controls are disabled: holiday secret is missing or too short.')

    def getPolicy(self):
        return self._formatResults(requireSignatures=self.require_signatures)

    def _expire(self, now):
        for nonce, (_, expires) in list(self._challenges.items()):
            if now >= expires:
                del self._challenges[nonce]

    def getChallenge(self):
        if not (admin_broadcast.valid_secret(self._broadcast_secret)
                or admin_broadcast.valid_secret(self._kick_secret)
                or admin_broadcast.valid_secret(self._holiday_secret)):
            return self._formatResults(code=ResponseCodes.UNAUTHORIZED, message='Administrative RPC is not configured.')
        with self._lock:
            now = time.monotonic()
            self._expire(now)
            if len(self._challenges) >= MAX_CHALLENGES:
                return self._formatResults(code=ResponseCodes.INTERNAL_ERROR, message='Too many pending challenges.')
            nonce = secrets.token_hex(32)
            issued_at = str(int(time.time()))
            self._challenges[nonce] = (issued_at, now + CHALLENGE_SECONDS)
        return self._formatResults(challenge=nonce, issued_at=issued_at)

    def _authorized(self, action, arguments, issued_at, nonce, signature):
        secret = {
            'broadcastSystemMessage': self._broadcast_secret,
            'checkBroadcastAuthorization': self._broadcast_secret,
            'announceUpdate': self._broadcast_secret,
            'kickChannel': self._kick_secret,
            'startHoliday': self._holiday_secret,
            'stopHoliday': self._holiday_secret,
        }.get(action)
        if (not admin_broadcast.valid_secret(secret) or not isinstance(issued_at, str)
                or not isinstance(nonce, str) or not _HEX_TOKEN.fullmatch(nonce)
                or not isinstance(signature, str) or not _HEX_TOKEN.fullmatch(signature)):
            return False
        with self._lock:
            self._expire(time.monotonic())
            challenge = self._challenges.get(nonce)
            if challenge is None or challenge[0] != issued_at:
                return False
            try:
                expected = admin_broadcast.sign(secret, action, issued_at, nonce, arguments)
            except (TypeError, ValueError, UnicodeError):
                return False
            if not hmac.compare_digest(expected, signature):
                return False
            del self._challenges[nonce]
        return True

    def _broadcast_authorized(self, action, arguments, issued_at, nonce, signature):
        if not admin_broadcast.valid_secret(self._broadcast_secret):
            return self._formatResults(code=ResponseCodes.UNAUTHORIZED, message='Broadcast signing is not configured.')
        if not self._authorized(action, arguments, issued_at, nonce, signature):
            return self._formatResults(code=ResponseCodes.UNAUTHORIZED, message='Invalid or expired authorization.')
        return None

    def _log_delivery_failure(self, action):
        error_type, error, tb = sys.exc_info()
        frames = traceback.extract_tb(tb)
        locations = ' -> '.join('%s:%d (%s)' % (frame.filename, frame.lineno, frame.name) for frame in frames)
        details = '%s: %s; %s' % (error_type.__name__, error, locations)
        for secret in (self._broadcast_secret, self._kick_secret, self._holiday_secret):
            if isinstance(secret, str) and secret:
                details = details.replace(secret, '[REDACTED]')
        details = details.replace('\r', '\\r').replace('\n', '\\n')[:4096]
        self.notify.warning('Authenticated %s could not be submitted: %s' % (action, details))

    def _submit_system_message(self, message):
        try:
            if callable(getattr(self.air, 'isConnected', None)) and not self.air.isConnected():
                raise ConnectionError('Astron is disconnected.')
            self.air.systemMessage(message)
        except Exception:
            self._log_delivery_failure('system message')
            return self._formatResults(code=ResponseCodes.INTERNAL_ERROR, message='Could not submit the system message.')
        self.notify.info('Authenticated system message submitted: %s' % message)
        return self._formatResults(message='System message submitted.')

    def checkBroadcastAuthorization(self, issued_at, nonce, signature):
        error = self._broadcast_authorized('checkBroadcastAuthorization', [], issued_at, nonce, signature)
        return error if error is not None else self._formatResults(message='Broadcast authorization verified.')

    def announceUpdate(self, issued_at, nonce, signature):
        error = self._broadcast_authorized('announceUpdate', [], issued_at, nonce, signature)
        return error if error is not None else self._submit_system_message(admin_broadcast.UPDATE_RESTART_MESSAGE)

    def broadcastSystemMessage(self, message, issued_at, nonce, signature):
        if not isinstance(message, str) or len(message) > admin_broadcast.MESSAGE_MAX_LENGTH + 2:
            return self._formatResults(code=ResponseCodes.INVALID_ARGUMENT, message='Invalid system message.')
        error = self._broadcast_authorized('broadcastSystemMessage', [message], issued_at, nonce, signature)
        if error is not None:
            return error
        try:
            message = admin_broadcast.validate_message(message)
        except ValueError as error:
            return self._formatResults(code=ResponseCodes.INVALID_ARGUMENT, message=str(error))
        return self._submit_system_message(admin_broadcast.format_system_message(message))

    def kickChannel(self, channel, reason, message, issued_at, nonce, signature):
        if (not isinstance(channel, int) or isinstance(channel, bool) or not 0 < channel < 2 ** 64
                or not isinstance(reason, int) or isinstance(reason, bool) or not 0 <= reason <= 65535
                or not isinstance(message, str) or len(message) > 200):
            return self._formatResults(code=ResponseCodes.INVALID_ARGUMENT, message='Invalid kick arguments.')
        if not admin_broadcast.valid_secret(self._kick_secret):
            return self._formatResults(code=ResponseCodes.UNAUTHORIZED, message='Kick signing is not configured.')
        if not self._authorized('kickChannel', [channel, reason, message], issued_at, nonce, signature):
            return self._formatResults(code=ResponseCodes.UNAUTHORIZED, message='Invalid or expired authorization.')
        try:
            message = admin_broadcast.validate_message(message, max_length=200)
        except ValueError as error:
            return self._formatResults(code=ResponseCodes.INVALID_ARGUMENT, message=str(error))
        try:
            if callable(getattr(self.air, 'isConnected', None)) and not self.air.isConnected():
                raise ConnectionError('Astron is disconnected.')
            self.air.kickChannel(channel, reason, message)
        except Exception:
            self._log_delivery_failure('kick')
            return self._formatResults(code=ResponseCodes.INTERNAL_ERROR, message='Could not submit the kick.')
        self.notify.info('Authenticated kick submitted for channel %s.' % channel)
        return self._formatResults(message='Kick submitted.')

    def _submit_holiday(self, action, holiday_id, duration=None):
        try:
            if callable(getattr(self.air, 'isConnected', None)) and not self.air.isConnected():
                raise ConnectionError('Astron is disconnected.')
            if action == 'startHoliday':
                self.air.newsManager.startHoliday(holiday_id, duration, quietly=True)
            else:
                self.air.newsManager.stopHoliday(holiday_id)
        except Exception:
            self._log_delivery_failure('holiday action')
            return self._formatResults(code=ResponseCodes.INTERNAL_ERROR, message='Could not submit the holiday action.')
        self.notify.info('Authenticated %s submitted for holiday %d.' % (action, holiday_id))
        return self._formatResults(message='Holiday action submitted.')

    def startHoliday(self, holiday_id, duration, issued_at, nonce, signature):
        if (not isinstance(holiday_id, int) or isinstance(holiday_id, bool)
                or holiday_id not in HolidayGlobals.holidayNames
                or not isinstance(duration, int) or isinstance(duration, bool)
                or not 1 <= duration <= MAX_HOLIDAY_DURATION):
            return self._formatResults(code=ResponseCodes.INVALID_ARGUMENT, message='Invalid holiday or duration.')
        if not admin_broadcast.valid_secret(self._holiday_secret):
            return self._formatResults(code=ResponseCodes.UNAUTHORIZED, message='Holiday signing is not configured.')
        if not self._authorized('startHoliday', [holiday_id, duration], issued_at, nonce, signature):
            return self._formatResults(code=ResponseCodes.UNAUTHORIZED, message='Invalid or expired authorization.')
        return self._submit_holiday('startHoliday', holiday_id, duration)

    def stopHoliday(self, holiday_id, issued_at, nonce, signature):
        if (not isinstance(holiday_id, int) or isinstance(holiday_id, bool)
                or holiday_id not in HolidayGlobals.holidayNames):
            return self._formatResults(code=ResponseCodes.INVALID_ARGUMENT, message='Invalid holiday.')
        if not admin_broadcast.valid_secret(self._holiday_secret):
            return self._formatResults(code=ResponseCodes.UNAUTHORIZED, message='Holiday signing is not configured.')
        if not self._authorized('stopHoliday', [holiday_id], issued_at, nonce, signature):
            return self._formatResults(code=ResponseCodes.UNAUTHORIZED, message='Invalid or expired authorization.')
        return self._submit_holiday('stopHoliday', holiday_id)
