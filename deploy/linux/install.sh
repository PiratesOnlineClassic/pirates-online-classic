#!/usr/bin/env bash
# Installs the systemd units that run the server at boot, restart it after a
# crash, and deploy new commits. Run with sudo from the checkout:
#   sudo deploy/linux/install.sh [--user USER] [--python PATH]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HERE="$ROOT/deploy/linux"
USER_NAME="${SUDO_USER:-}"
PYTHON=""

while [ $# -gt 0 ]; do
    case "$1" in
        --user) USER_NAME="$2"; shift 2 ;;
        --python) PYTHON="$2"; shift 2 ;;
        *) echo "usage: $0 [--user USER] [--python PATH]" >&2; exit 2 ;;
    esac
done

[ "$(id -u)" -eq 0 ] || { echo "install.sh must run as root" >&2; exit 1; }
[ -n "$USER_NAME" ] && [ "$USER_NAME" != root ] || { echo "pass --user for the account that owns the checkout" >&2; exit 1; }
PYTHON="${PYTHON:-$(runuser -u "$USER_NAME" -- bash -lc 'command -v python3')}"
[ -x "$ROOT/astron/astrond" ] || { echo "build Astron and copy it to astron/astrond first (see docs/setup.md)" >&2; exit 1; }

render() {
    sed -e "s|@ROOT@|$ROOT|g" -e "s|@USER@|$USER_NAME|g" -e "s|@PYTHON@|$PYTHON|g" "$1"
}

if [ ! -e /etc/default/poc-server ]; then
    render "$HERE/poc-server.env.example" > /etc/default/poc-server
    echo "wrote /etc/default/poc-server"
fi
for unit in poc-server.service poc-update.service poc-update.timer; do
    render "$HERE/$unit" > "/etc/systemd/system/$unit"
done
chmod +x "$HERE/poc-server.sh" "$HERE/poc-update.sh"

systemctl daemon-reload
systemctl enable poc-server.service poc-update.timer
systemctl restart poc-server.service
systemctl start poc-update.timer
echo "installed; follow the logs with: journalctl -fu poc-server"
