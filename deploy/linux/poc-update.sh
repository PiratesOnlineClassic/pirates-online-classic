#!/usr/bin/env bash
# Deploys new commits: fast-forwards the checkout to the remote branch and
# restarts the server (Astron, UberDOG, then the AI). Does nothing when there
# is no new commit, and refuses to deploy over local commits or changes.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
POC_REMOTE="${POC_REMOTE:-origin}"
POC_BRANCH="${POC_BRANCH:-master}"
POC_USER="${POC_USER:-}"
POC_PYTHON="${POC_PYTHON:-python3}"
POC_SERVICE="${POC_SERVICE:-poc-server.service}"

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

repo() {
    as_user git -C "$ROOT" "$@"
}

exec 9>"${POC_LOCK_FILE:-/run/lock/poc-update.lock}"
flock -n 9 || exit 0

branch="$(repo symbolic-ref --quiet --short HEAD || true)"
if [ "$branch" != "$POC_BRANCH" ]; then
    log "checkout is on '${branch:-detached HEAD}', not $POC_BRANCH; not deploying"
    exit 1
fi

repo fetch --quiet "$POC_REMOTE" "$POC_BRANCH"
current="$(repo rev-parse HEAD)"
target="$(repo rev-parse FETCH_HEAD)"
[ "$current" != "$target" ] || exit 0

if ! repo merge-base --is-ancestor HEAD FETCH_HEAD; then
    log "local commits are not on $POC_REMOTE/$POC_BRANCH; not deploying"
    exit 1
fi
if [ -n "$(repo status --porcelain --untracked-files=no)" ]; then
    log "the checkout has local changes; not deploying"
    exit 1
fi

if ! repo diff --quiet HEAD FETCH_HEAD -- requirements.txt; then
    log "installing updated requirements"
    requirements="$(mktemp)"
    trap 'rm -f "$requirements"' EXIT
    repo show FETCH_HEAD:requirements.txt > "$requirements"
    chmod a+r "$requirements"
    as_user "$POC_PYTHON" -m pip install --quiet -r "$requirements"
fi

repo merge --ff-only --quiet FETCH_HEAD
log "deploying $(repo log -1 --format='%h %s')"
systemctl restart "$POC_SERVICE"
