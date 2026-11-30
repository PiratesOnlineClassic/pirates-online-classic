#!/usr/bin/env bash
# Deploys new commits. poc-update.timer runs this every minute: when the remote
# branch has a new commit, it moves the checkout to that commit, installs
# requirements.txt if it changed and restarts the server (Astron, UberDOG, then
# the AI). Without a new commit it does nothing, except keep the installed
# updater and systemd units in step with the checkout.
#
# Local work never blocks a deploy, and nothing is deleted:
# - changes to tracked files are stashed (see `git stash list`);
# - commits that aren't on the remote branch are kept on a branch named
#   poc-update-backup-<time>;
# - another checked-out branch is left as it is, and the deploy branch is
#   checked out instead;
# - untracked files in the way of new tracked files are renamed to
#   <file>.poc-update-<time>;
# - files in the checkout owned by another user (say, after a `sudo git pull`)
#   are given back to POC_USER, so git can update them.
#
# install.sh copies this script outside the checkout, so a missing or broken
# checkout is cloned again instead of stopping deploys for good.
set -euo pipefail

ROOT="${POC_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
POC_REPO_URL="${POC_REPO_URL:-https://github.com/PiratesOnlineClassic/pirates-online-classic.git}"
POC_REMOTE="${POC_REMOTE:-origin}"
POC_BRANCH="${POC_BRANCH:-master}"
POC_USER="${POC_USER:-}"
POC_PYTHON="${POC_PYTHON:-python3}"
POC_SERVICE="${POC_SERVICE:-poc-server.service}"
POC_UBERDOG_READY_ADDRESS="${POC_UBERDOG_READY_ADDRESS:-127.0.0.1:6484}"
POC_UPDATE_ANNOUNCEMENT_MODE="${POC_UPDATE_ANNOUNCEMENT_MODE:-legacy}"
POC_UPDATE_BROADCAST_SECRET_FILE="${POC_UPDATE_BROADCAST_SECRET_FILE:-}"
POC_UPDATE_BIN="${POC_UPDATE_BIN:-/usr/local/sbin/poc-update}"
POC_UNIT_DIR="${POC_UNIT_DIR:-/etc/systemd/system}"
# Set by bootstrap.sh: only bring the checkout up to date; install.sh does the rest.
POC_SYNC_ONLY="${POC_SYNC_ONLY:-0}"
STAMP="$(date +%Y%m%d%H%M%S)"

log() {
    echo "poc-update: $*"
}

as_user() {
    if [ -n "$POC_USER" ] && [ "$(id -un)" != "$POC_USER" ]; then
        runuser -u "$POC_USER" -- "$@"
    else
        "$@"
    fi
}

# Works whoever owns the checkout, gives up on a stalled connection instead of
# hanging (which would stop every later deploy), and can stash without a
# configured identity.
repo() {
    as_user git -c safe.directory="$ROOT" -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=60 \
        -c user.name=poc-update -c user.email=poc-update@localhost -C "$ROOT" "$@"
}

# Replaces $2 with $1 if they differ. The rename keeps a running copy intact.
replace() {
    local src="$1" dest="$2" mode="$3"
    if cmp -s "$src" "$dest"; then
        rm -f "$src"
        return 1
    fi
    chmod "$mode" "$src"
    mv -f "$src" "$dest"
}

# Installs this checkout's updater and systemd units if they changed, so
# changes to them deploy like everything else, and keeps the timer enabled.
refresh_installed() {
    local here="$ROOT/deploy/linux" unit changed=0
    [ "$POC_SYNC_ONLY" != 1 ] || return 0
    if [ -f "$here/poc-update.sh" ]; then
        cp "$here/poc-update.sh" "$POC_UPDATE_BIN.new"
        if replace "$POC_UPDATE_BIN.new" "$POC_UPDATE_BIN" 755; then
            log "installed the new updater at $POC_UPDATE_BIN"
        fi
    fi
    [ -n "$POC_USER" ] || return 0
    for unit in poc-server.service poc-update.service poc-update.timer; do
        [ -f "$here/$unit" ] || continue
        sed -e "s|@ROOT@|$ROOT|g" -e "s|@USER@|$POC_USER|g" "$here/$unit" > "$POC_UNIT_DIR/$unit.new"
        if replace "$POC_UNIT_DIR/$unit.new" "$POC_UNIT_DIR/$unit" 644; then
            log "installed the new $unit"
            changed=1
        fi
    done
    if [ "$changed" = 1 ]; then
        systemctl daemon-reload
        # Applies a changed schedule; --no-block because this runs from the timer.
        systemctl restart --no-block poc-update.timer
    fi
    systemctl is-enabled --quiet poc-update.timer || systemctl enable --quiet poc-update.timer
    systemctl is-enabled --quiet "$POC_SERVICE" || systemctl enable --quiet "$POC_SERVICE"
}

preflight_update_announcement() {
    [ "$POC_SYNC_ONLY" != 1 ] || return 0
    as_user "$POC_PYTHON" - "$POC_UBERDOG_READY_ADDRESS" "$POC_UPDATE_ANNOUNCEMENT_MODE" \
        "$POC_UPDATE_BROADCAST_SECRET_FILE" <<'PY'
import hashlib
import hmac
import http.client
import json
import socket
import sys
import xmlrpc.client

address, mode, path = sys.argv[1:]

class ConfigurationError(Exception):
    pass

def result(response):
    data = json.loads(response) if isinstance(response, str) else response
    if not isinstance(data, dict) or data.get('code') != 200:
        raise ConfigurationError('game rejected the administrative authorization check')
    return data

try:
    if mode not in ('legacy', 'signed'):
        raise ConfigurationError('POC_UPDATE_ANNOUNCEMENT_MODE must be legacy or signed')
    if mode == 'legacy' and path:
        raise ConfigurationError('a broadcast secret file is set but announcement mode is legacy')
    if mode == 'signed':
        if not path:
            raise ConfigurationError('signed announcements need POC_UPDATE_BROADCAST_SECRET_FILE')
        try:
            with open(path, encoding='utf-8') as secret_file:
                secret = secret_file.read(4097).strip()
            if not 32 <= len(secret.encode('utf-8')) <= 4096:
                raise ValueError('invalid length')
        except (OSError, UnicodeError, ValueError):
            raise ConfigurationError('the broadcast secret file is unreadable or has an invalid secret')
    socket.setdefaulttimeout(3)
    server = xmlrpc.client.ServerProxy('http://%s/PRPC2' % address)
    try:
        policy = result(server.admin.getPolicy())
    except xmlrpc.client.Fault as error:
        if mode == 'legacy' and 'method "admin.getPolicy" is not supported' in error.faultString:
            sys.exit(0)  # Older UberDOGs have no administrative policy RPC.
        if mode == 'legacy':
            raise ConfigurationError('the running game could not report its administrative policy')
        raise ConfigurationError('the running game does not support signed update announcements')
    required = policy.get('requireSignatures')
    if not isinstance(required, bool):
        raise ConfigurationError('the game returned an invalid administrative policy')
    if required and mode != 'signed':
        raise ConfigurationError('the game requires signed announcements; configure the updater for signed mode')
    if mode == 'signed':
        challenge = result(server.admin.getChallenge())
        issued_at, nonce = challenge.get('issued_at'), challenge.get('challenge')
        if not isinstance(issued_at, str) or not isinstance(nonce, str):
            raise ConfigurationError('the game returned an invalid administrative challenge')
        payload = json.dumps(['poc-admin-v1', 'checkBroadcastAuthorization', issued_at, nonce, []],
                             ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
        signature = hmac.new(secret.encode('utf-8'), payload, hashlib.sha256).hexdigest()
        try:
            result(server.admin.checkBroadcastAuthorization(issued_at, nonce, signature))
        except xmlrpc.client.Fault:
            raise ConfigurationError('the running game does not support the signed update authorization check')
except ConfigurationError as error:
    print('poc-update: announcement configuration error: %s' % error, file=sys.stderr)
    sys.exit(1)
except xmlrpc.client.Fault:
    print('poc-update: announcement configuration error: the running game lacks the required signed RPC.',
          file=sys.stderr)
    sys.exit(1)
except (OSError, http.client.HTTPException, xmlrpc.client.Error) as error:
    # Keep the existing policy of restarting if a running game is unreachable.
    print('poc-update: announcement preflight unavailable: %s' % error, file=sys.stderr)
except (ValueError, TypeError) as error:
    print('poc-update: announcement configuration error: invalid game response: %s' % error, file=sys.stderr)
    sys.exit(1)
PY
}

send_update_announcement() {
    if [ "$POC_UPDATE_ANNOUNCEMENT_MODE" = signed ]; then
        (cd "$ROOT" && as_user "$POC_PYTHON" -m pirates.web.admin_broadcast \
            --rpc-url "http://$POC_UBERDOG_READY_ADDRESS/PRPC2" \
            --secret-file "$POC_UPDATE_BROADCAST_SECRET_FILE" --update-warning)
    else
        as_user "$POC_PYTHON" - "$POC_UBERDOG_READY_ADDRESS" <<'PY'
import json
import socket
import sys
import xmlrpc.client

socket.setdefaulttimeout(3)
try:
    server = xmlrpc.client.ServerProxy('http://%s/PRPC2' % sys.argv[1])
    response = json.loads(server.cluster.systemMessage(
        'The game server is rebooting for an update.'))
    if not isinstance(response, dict) or response.get('code') != 200:
        raise ValueError('server rejected the announcement: %r' % response)
except (OSError, ValueError, TypeError, xmlrpc.client.Error) as error:
    print('poc-update: announcement failed: %s' % error, file=sys.stderr)
    sys.exit(1)
PY
    fi
}

restart_server() {
    [ "$POC_SYNC_ONLY" != 1 ] || return 0
    if systemctl is-active --quiet "$POC_SERVICE"; then
        if send_update_announcement
        then
            log "announced the update; restarting in 10 seconds"
            sleep 10
        else
            log "warning: could not announce the update; restarting anyway"
        fi
    fi
    systemctl restart "$POC_SERVICE"
}

exec 9>"${POC_LOCK_FILE:-/run/lock/poc-update.lock}"
if [ "$POC_SYNC_ONLY" = 1 ]; then
    flock -w 900 9
else
    flock -n 9 || exit 0
fi

if [ ! -e "$ROOT/.git" ]; then
    preflight_update_announcement
    if [ -e "$ROOT" ]; then
        aside="$ROOT.broken-$STAMP"
        log "$ROOT is not a git checkout; moving it to $aside"
        mv "$ROOT" "$aside"
    fi
    log "cloning $POC_REPO_URL ($POC_BRANCH) into $ROOT"
    as_user git clone --quiet --branch "$POC_BRANCH" "$POC_REPO_URL" "$ROOT"
    log "deploying $(repo log -1 --format='%h %s')"
    refresh_installed
    restart_server
    exit 0
fi

if [ -n "$POC_USER" ] && [ "$(id -u)" -eq 0 ] &&
    [ -n "$(find "$ROOT" -xdev ! -user "$POC_USER" -print -quit)" ]; then
    log "giving $POC_USER back the files in $ROOT owned by other users"
    chown -R "$POC_USER": "$ROOT"
fi

repo fetch --quiet "$POC_REMOTE" "+refs/heads/$POC_BRANCH:refs/remotes/$POC_REMOTE/$POC_BRANCH"
target="$(repo rev-parse "refs/remotes/$POC_REMOTE/$POC_BRANCH^{commit}")"
current="$(repo rev-parse HEAD)"
if [ "$current" = "$target" ]; then
    refresh_installed
    exit 0
fi
preflight_update_announcement
branch="$(repo symbolic-ref --quiet --short HEAD || true)"
log "new commit $(repo log -1 --format='%h %s' "$target")"

if [ -n "$(repo status --porcelain --untracked-files=no)" ]; then
    repo stash push --quiet --message "poc-update $STAMP: local changes before deploying ${target:0:8}"
    log "stashed local changes to tracked files; see: git -C $ROOT stash list"
fi
if [ "$branch" != "$POC_BRANCH" ]; then
    log "the checkout is on '${branch:-detached HEAD}'; switching it to $POC_BRANCH"
fi
if { [ "$branch" = "$POC_BRANCH" ] || [ -z "$branch" ]; } &&
    ! repo merge-base --is-ancestor HEAD "$target"; then
    repo branch "poc-update-backup-$STAMP" HEAD
    log "HEAD has commits that aren't on $POC_REMOTE/$POC_BRANCH; kept them on branch poc-update-backup-$STAMP"
fi

while IFS= read -r -d '' path; do
    if [ -e "$ROOT/$path" ] || [ -L "$ROOT/$path" ]; then
        log "moving the untracked $path aside to $path.poc-update-$STAMP"
        as_user mv "$ROOT/$path" "$ROOT/$path.poc-update-$STAMP"
    fi
done < <(repo diff -z --name-only --no-renames --diff-filter=A HEAD "$target")

if [ "$POC_SYNC_ONLY" != 1 ] && ! repo diff --quiet HEAD "$target" -- requirements.txt; then
    log "installing updated requirements"
    requirements="$(mktemp)"
    trap 'rm -f "$requirements"' EXIT
    repo show "$target:requirements.txt" > "$requirements"
    chmod a+r "$requirements"
    as_user "$POC_PYTHON" -m pip install --quiet -r "$requirements"
fi

repo checkout --quiet --force -B "$POC_BRANCH" "$target"
repo branch --quiet --set-upstream-to="$POC_REMOTE/$POC_BRANCH" "$POC_BRANCH" 2>/dev/null || true
log "deploying $(repo log -1 --format='%h %s')"
refresh_installed
restart_server
