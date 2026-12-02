"""Report uncaught client exceptions without changing their normal traceback."""

import ipaddress
import json
import os
import sys
import threading
import traceback
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_REPORT_URL = 'https://www.piratesclassic.online/api/client/crashes'
MAX_TRACEBACK_LENGTH = 32000
REPORT_TIMEOUT = 3


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def _launch_secrets(arguments):
    secrets = []
    for index, argument in enumerate(arguments):
        if argument in ('--token', '--password') and index + 1 < len(arguments):
            secrets.append(arguments[index + 1])
        elif argument.startswith(('--token=', '--password=')):
            secrets.append(argument.split('=', 1)[1])
    return secrets


def _report_url():
    url = os.environ.get('POC_CRASH_REPORT_URL', DEFAULT_REPORT_URL).strip()
    if not url:
        return None

    parts = urllib.parse.urlsplit(url)
    if not parts.hostname or parts.username is not None or parts.password is not None or parts.fragment:
        raise ValueError('invalid crash-report URL')
    _ = parts.port
    if parts.scheme == 'https':
        return url
    if parts.scheme == 'http':
        try:
            loopback = ipaddress.ip_address(parts.hostname).is_loopback
        except ValueError:
            loopback = parts.hostname.lower() == 'localhost'
        if loopback:
            return url
    raise ValueError('crash reports require HTTPS, except on loopback')


def _format_traceback(exc_type, exc_value, exc_traceback, launch_secrets):
    text = ''.join(traceback.format_exception(exc_type, exc_value, exc_traceback))
    secrets = list(launch_secrets)
    secrets.extend(value for key, value in os.environ.items()
                   if any(part in key.upper() for part in ('TOKEN', 'PASSWORD', 'SECRET')))
    for secret in sorted(set(secrets), key=len, reverse=True):
        if secret:
            text = text.replace(secret, '[REDACTED]')
            encoded = urllib.parse.quote(secret, safe='')
            if encoded != secret:
                text = text.replace(encoded, '[REDACTED]')

    home = os.path.expanduser('~')
    if home and home != os.path.abspath(os.sep):
        text = text.replace(home, '~')
    text = text.encode('utf-8', 'replace').decode('utf-8')

    if len(text) > MAX_TRACEBACK_LENGTH:
        marker = '\n... [traceback truncated] ...\n'
        remaining = MAX_TRACEBACK_LENGTH - len(marker)
        first = remaining // 2
        text = text[:first] + marker + text[-(remaining - first):]
    return text


def _failure(reason):
    print('Failed to send crash report: %s.' % reason, file=sys.stderr)


def _send_exception(exc_type, exc_value, exc_traceback, client_version, launch_secrets):
    try:
        url = _report_url()
    except ValueError:
        _failure('invalid or insecure crash-report URL')
        return
    if url is None:
        return

    try:
        report = {
            'traceback': _format_traceback(exc_type, exc_value, exc_traceback, launch_secrets),
            'platform': sys.platform[:64],
            'python_version': sys.version.split()[0][:32],
            'client_version': client_version[:64],
        }
        body = json.dumps(report, ensure_ascii=False).encode('utf-8')
        request = urllib.request.Request(url, data=body, headers={
            'Content-Type': 'application/json',
            'User-Agent': 'PiratesOnlineClassic-CrashReporter/1',
        }, method='POST')
    except Exception as error:
        _failure(type(error).__name__)
        return

    errors = []

    def send():
        try:
            with urllib.request.build_opener(_NoRedirect()).open(request, timeout=REPORT_TIMEOUT) as response:
                if response.status != 201:
                    errors.append('unexpected HTTP status %s' % response.status)
        except urllib.error.HTTPError as error:
            errors.append('HTTP %s' % error.code)
        except urllib.error.URLError as error:
            errors.append('network error (%s)' % type(error.reason).__name__)
        except Exception as error:
            errors.append(type(error).__name__)

    try:
        worker = threading.Thread(target=send, name='client-crash-report', daemon=True)
        worker.start()
        worker.join(REPORT_TIMEOUT + 1)
        if worker.is_alive():
            _failure('request timed out')
        elif errors:
            _failure(errors[0])
    except Exception as error:
        _failure(type(error).__name__)


def install(client_version='development'):
    """Keep the current exception hook and report fatal, uncaught Python errors."""
    previous_hook = sys.excepthook
    if getattr(previous_hook, '_poc_crash_reporter', False):
        return

    launch_secrets = _launch_secrets(sys.argv)

    def handle_exception(exc_type, exc_value, exc_traceback):
        # Panda3D calls this hook while polling tasks and then re-raises; the
        # interpreter calls it again after an uncaught error unwinds.
        try:
            sys._getframe(1)
        except ValueError:
            uncaught = True
        else:
            uncaught = False
        try:
            previous_hook(exc_type, exc_value, exc_traceback)
        finally:
            if uncaught and issubclass(exc_type, Exception):
                _send_exception(exc_type, exc_value, exc_traceback, client_version, launch_secrets)

    handle_exception._poc_crash_reporter = True
    sys.excepthook = handle_exception
