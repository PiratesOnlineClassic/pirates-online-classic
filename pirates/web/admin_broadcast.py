"""Authenticated UberDOG administration protocol and local announcement client.

This module uses only the standard library, so deployment tools can run it
without starting the game or importing Panda3D.
"""

import argparse
import hashlib
import hmac
import http.client
import json
import sys
import unicodedata
import urllib.parse
import xmlrpc.client


PROTOCOL = 'poc-admin-v1'
MESSAGE_MAX_LENGTH = 400
SECRET_MIN_BYTES = 32
DEFAULT_RPC_URL = 'http://127.0.0.1:6484/PRPC2'
SYSTEM_PREFIX = '[System]'
UPDATE_RESTART_MESSAGE = 'The game server is rebooting for an update.'


def validate_message(message, max_length=MESSAGE_MAX_LENGTH):
    if not isinstance(message, str):
        raise ValueError('The message must be text.')
    if any(unicodedata.category(char).startswith('C') or unicodedata.category(char) in ('Zl', 'Zp')
            for char in message):
        raise ValueError('The message must be a single line without control characters.')
    message = message.strip()
    if not message or len(message) > max_length:
        raise ValueError('The message must contain 1 to %d characters.' % max_length)
    return message


def format_system_message(message):
    suffix = message[len(SYSTEM_PREFIX):]
    if message[:len(SYSTEM_PREFIX)].lower() == SYSTEM_PREFIX.lower() and (not suffix or suffix[0].isspace()):
        return SYSTEM_PREFIX + suffix
    return SYSTEM_PREFIX + ' ' + message


def valid_secret(secret):
    try:
        return isinstance(secret, str) and SECRET_MIN_BYTES <= len(secret.encode('utf-8')) <= 4096
    except UnicodeError:
        return False


def sign(secret, action, issued_at, challenge, arguments):
    payload = json.dumps([PROTOCOL, action, issued_at, challenge, list(arguments)],
        ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
    return hmac.new(secret.encode('utf-8'), payload, hashlib.sha256).hexdigest()


def result(response):
    try:
        data = json.loads(response) if isinstance(response, str) else response
    except ValueError:
        raise RuntimeError('The game returned invalid JSON.')
    if not isinstance(data, dict):
        raise RuntimeError('The game returned an unexpected response.')
    if data.get('code') != 200:
        raise RuntimeError(str(data.get('message', 'The game refused the request.')))
    return data


class _TimeoutTransport(xmlrpc.client.Transport):
    def __init__(self, timeout):
        super().__init__()
        self.timeout = timeout

    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = self.timeout
        return connection


class _SafeTimeoutTransport(xmlrpc.client.SafeTransport):
    def __init__(self, timeout):
        super().__init__()
        self.timeout = timeout

    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = self.timeout
        return connection


def _call_admin(rpc_url, secret, action, arguments, timeout):
    if not valid_secret(secret):
        raise ValueError('The broadcast secret must contain at least 32 bytes.')
    parts = urllib.parse.urlsplit(rpc_url)
    if parts.scheme not in ('http', 'https') or not parts.netloc:
        raise ValueError('The RPC URL must be an HTTP or HTTPS URL.')
    transport = _SafeTimeoutTransport(timeout) if parts.scheme == 'https' else _TimeoutTransport(timeout)
    with xmlrpc.client.ServerProxy(rpc_url, transport=transport, allow_none=True) as server:
        challenge = result(server.admin.getChallenge())
        nonce, issued_at = challenge.get('challenge'), challenge.get('issued_at')
        if not isinstance(nonce, str) or not isinstance(issued_at, str):
            raise RuntimeError('The game returned an invalid administrative challenge.')
        signature = sign(secret, action, issued_at, nonce, arguments)
        return result(getattr(server.admin, action)(*arguments, issued_at, nonce, signature))


def send_message(rpc_url, secret, message, timeout=3.0):
    """Submit one message; a successful response does not acknowledge individual clients."""
    return _call_admin(rpc_url, secret, 'broadcastSystemMessage', [validate_message(message)], timeout)


def check_broadcast_authorization(rpc_url, secret, timeout=3.0):
    """Verify a broadcast credential without sending a message."""
    return _call_admin(rpc_url, secret, 'checkBroadcastAuthorization', [], timeout)


def announce_update(rpc_url, secret, timeout=3.0):
    """Submit the fixed update warning verbatim, as the legacy updater did."""
    return _call_admin(rpc_url, secret, 'announceUpdate', [], timeout)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Send an authenticated in-game system announcement.')
    parser.add_argument('--rpc-url', default=DEFAULT_RPC_URL, help='UberDOG XML-RPC URL (default: %(default)s)')
    parser.add_argument('--secret-file', required=True, help='Private UTF-8 file containing the shared secret')
    parser.add_argument('--timeout', type=float, default=3.0, help='RPC timeout in seconds (default: %(default)s)')
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument('--check', action='store_true', help='Verify authorization without sending')
    operation.add_argument('--update-warning', action='store_true', help='Send the standard update warning verbatim')
    parser.add_argument('message', nargs='?', help='Single-line message, at most 400 characters')
    args = parser.parse_args(argv)
    if (args.check or args.update_warning) == (args.message is not None):
        parser.error('Supply a message, --check, or --update-warning.')
    try:
        if not 0 < args.timeout <= 60:
            raise ValueError('The timeout must be greater than zero and at most 60 seconds.')
        with open(args.secret_file, encoding='utf-8') as secret_file:
            secret = secret_file.read(4097).strip()
        if args.check:
            check_broadcast_authorization(args.rpc_url, secret, args.timeout)
        elif args.update_warning:
            announce_update(args.rpc_url, secret, args.timeout)
        else:
            send_message(args.rpc_url, secret, args.message, args.timeout)
    except (ValueError, RuntimeError, xmlrpc.client.Fault) as error:
        print('%s: %s' % ('Authorization check failed' if args.check else 'Announcement not confirmed', error),
            file=sys.stderr)
        if not args.check:
            print('It may have been submitted; check before retrying.', file=sys.stderr)
        return 2 if args.check else 1
    except (OSError, http.client.HTTPException, xmlrpc.client.Error) as error:
        print('%s: %s' % ('Authorization check unavailable' if args.check else 'Announcement not confirmed', error),
            file=sys.stderr)
        if not args.check:
            print('It may have been submitted; check before retrying.', file=sys.stderr)
        return 1
    print('Broadcast authorization verified.' if args.check else
        'Announcement submitted to UberDOG; individual client delivery is not acknowledged.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
