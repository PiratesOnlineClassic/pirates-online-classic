#!/usr/bin/env bash
# Sets up (or repairs) a game server from nothing. Run as root:
#   curl -fsSL https://raw.githubusercontent.com/PiratesOnlineClassic/pirates-online-classic/master/deploy/linux/bootstrap.sh | bash
# Creates the user (default pirates), clones the game into its home if the
# checkout is missing, then runs install.sh, which sets up the resources,
# virtualenv, Astron, firewall rule and systemd units. Safe to run again.
set -euo pipefail

POC_USER="${POC_USER:-pirates}"
POC_BRANCH="${POC_BRANCH:-master}"
POC_REPO_URL="${POC_REPO_URL:-https://github.com/PiratesOnlineClassic/pirates-online-classic.git}"

[ "$(id -u)" -eq 0 ] || { echo "run bootstrap.sh as root" >&2; exit 1; }

if ! command -v git >/dev/null; then
    DEBIAN_FRONTEND=noninteractive apt-get update -q
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q git
fi
getent passwd "$POC_USER" >/dev/null || useradd --create-home --shell /bin/bash "$POC_USER"

HOME_DIR="$(getent passwd "$POC_USER" | cut -d: -f6)"
ROOT="${POC_ROOT:-$HOME_DIR/pirates-online-classic}"
if [ ! -e "$ROOT/.git" ]; then
    if [ -e "$ROOT" ]; then
        aside="$ROOT.broken-$(date +%Y%m%d%H%M%S)"
        echo "$ROOT is not a git checkout; moving it to $aside"
        mv "$ROOT" "$aside"
    fi
    runuser -u "$POC_USER" -- git clone --branch "$POC_BRANCH" "$POC_REPO_URL" "$ROOT"
fi

exec "$ROOT/deploy/linux/install.sh" --user "$POC_USER"
