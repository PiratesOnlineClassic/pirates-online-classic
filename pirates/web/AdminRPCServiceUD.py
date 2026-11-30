"""Authenticated, one-use administrative RPCs for the website and deploy tools."""

import hmac
import re
import secrets
import threading
import time

from panda3d.core import ConfigVariableString
from direct.directnotify.DirectNotifyGlobal import directNotify

from pirates.web import admin_broadcast
from pirates.web.RPCGlobals import ResponseCodes, rpcservice
from pirates.web.RPCServiceUD import RPCServiceUD


CHALLENGE_SECONDS = 30
MAX_CHALLENGES = 1024
_HEX_TOKEN = re.compile(r'^[0-9a-f]{64}$')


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

    def __init__(self, air, broadcast_secret=None, kick_secret=None):
        super().__init__(air)
        self._broadcast_secret = _configured_secret('broadcast') if broadcast_secret is None else broadcast_secret
        self._kick_secret = _configured_secret('kick') if kick_secret is None else kick_secret
        if admin_broadcast.valid_secret(self._broadcast_secret) and self._kick_secret == self._broadcast_secret:
            self._kick_secret = ''
            self.notify.warning('Authenticated kicks are disabled: kick and broadcast secrets must be different.')
        self._lock = threading.Lock()
        self._challenges = {}
        if not admin_broadcast.valid_secret(self._broadcast_secret):
            self.notify.warning('Authenticated broadcasts are disabled: broadcast secret is missing or too short.')
        if not admin_broadcast.valid_secret(self._kick_secret):
            self.notify.warning('Authenticated kicks are disabled: kick secret is missing or too short.')

    def _expire(self, now):
        for nonce, (_, expires) in list(self._challenges.items()):
            if now >= expires:
                del self._challenges[nonce]

    def getChallenge(self):
        if not (admin_broadcast.valid_secret(self._broadcast_secret)
                or admin_broadcast.valid_secret(self._kick_secret)):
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
        secret = self._broadcast_secret if action == 'broadcastSystemMessage' else self._kick_secret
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

    def broadcastSystemMessage(self, message, issued_at, nonce, signature):
        if not isinstance(message, str) or len(message) > admin_broadcast.MESSAGE_MAX_LENGTH + 2:
            return self._formatResults(code=ResponseCodes.INVALID_ARGUMENT, message='Invalid system message.')
        if not self._authorized('broadcastSystemMessage', [message], issued_at, nonce, signature):
            return self._formatResults(code=ResponseCodes.UNAUTHORIZED, message='Invalid or expired authorization.')
        try:
            message = admin_broadcast.validate_message(message)
        except ValueError as error:
            return self._formatResults(code=ResponseCodes.INVALID_ARGUMENT, message=str(error))
        try:
            if callable(getattr(self.air, 'isConnected', None)) and not self.air.isConnected():
                raise ConnectionError('Astron is disconnected.')
            self.air.systemMessage('[System] ' + message)
        except Exception:
            self.notify.warning('Authenticated system message could not be submitted.')
            return self._formatResults(code=ResponseCodes.INTERNAL_ERROR, message='Could not submit the system message.')
        self.notify.info('Authenticated system message submitted: %s' % message)
        return self._formatResults(message='System message submitted.')

    def kickChannel(self, channel, reason, message, issued_at, nonce, signature):
        if (not isinstance(channel, int) or isinstance(channel, bool) or not 0 < channel < 2 ** 64
                or not isinstance(reason, int) or isinstance(reason, bool) or not 0 <= reason <= 65535
                or not isinstance(message, str) or len(message) > 200):
            return self._formatResults(code=ResponseCodes.INVALID_ARGUMENT, message='Invalid kick arguments.')
        if not self._authorized('kickChannel', [channel, reason, message], issued_at, nonce, signature):
            return self._formatResults(code=ResponseCodes.UNAUTHORIZED, message='Invalid or expired authorization.')
        try:
            message = admin_broadcast.validate_message(message, max_length=200)
            if callable(getattr(self.air, 'isConnected', None)) and not self.air.isConnected():
                raise ConnectionError('Astron is disconnected.')
            self.air.kickChannel(channel, reason, message)
        except ValueError as error:
            return self._formatResults(code=ResponseCodes.INVALID_ARGUMENT, message=str(error))
        except Exception:
            self.notify.warning('Authenticated kick could not be submitted.')
            return self._formatResults(code=ResponseCodes.INTERNAL_ERROR, message='Could not submit the kick.')
        self.notify.info('Authenticated kick submitted for channel %s.' % channel)
        return self._formatResults(message='Kick submitted.')
