#!/usr/bin/env bash
# Sets up (or repairs) a game server from nothing. Run as root:
#   curl -fsSL https://raw.githubusercontent.com/PiratesOnlineClassic/pirates-online-classic/master/deploy/linux/bootstrap.sh | bash
# Creates the user (default pirates), clones the game into its home if the
# checkout is missing or brings an existing one up to date with the latest
# poc-update.sh (stashing local changes rather than refusing), then runs
# install.sh, which sets up the resources, virtualenv, Astron, firewall rule and
# systemd units. Safe to run again.
set -euo pipefail

POC_USER="${POC_USER:-pirates}"
POC_BRANCH="${POC_BRANCH:-master}"
POC_REPO_URL="${POC_REPO_URL:-https://github.com/PiratesOnlineClassic/pirates-online-classic.git}"

[ "$(id -u)" -eq 0 ] || { echo "run bootstrap.sh as root" >&2; exit 1; }

if ! command -v git >/dev/null || ! command -v curl >/dev/null; then
    DEBIAN_FRONTEND=noninteractive apt-get update -q
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q git curl
fi
getent passwd "$POC_USER" >/dev/null || useradd --create-home --shell /bin/bash "$POC_USER"

HOME_DIR="$(getent passwd "$POC_USER" | cut -d: -f6)"
ROOT="${POC_ROOT:-$HOME_DIR/pirates-online-classic}"
# The latest updater, not the checkout's copy, which may be stale or broken.
UPDATE_URL="${POC_UPDATE_URL:-https://raw.githubusercontent.com/PiratesOnlineClassic/pirates-online-classic/$POC_BRANCH/deploy/linux/poc-update.sh}"
updater="$(mktemp)"
trap 'rm -f "$updater"' EXIT
curl -fsSL "$UPDATE_URL" -o "$updater"
POC_ROOT="$ROOT" POC_USER="$POC_USER" POC_BRANCH="$POC_BRANCH" POC_REPO_URL="$POC_REPO_URL" \
    POC_SYNC_ONLY=1 bash "$updater"
rm -f "$updater"

exec "$ROOT/deploy/linux/install.sh" --user "$POC_USER"
