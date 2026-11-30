#!/usr/bin/env bash
# Installs the systemd units that run the server at boot, restart it after a
# crash, and deploy new commits. Run with sudo from the checkout:
#   sudo deploy/linux/install.sh [--user USER] [--python PATH]
# Without --python it creates ~USER/venv and installs requirements.txt into it.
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
getent passwd "$USER_NAME" >/dev/null || {
    echo "user '$USER_NAME' does not exist; create it and give it the checkout first, e.g.:" >&2
    echo "  useradd --create-home --shell /bin/bash $USER_NAME && chown -R $USER_NAME: $ROOT" >&2
    exit 1
}
runuser -u "$USER_NAME" -- test -r "$ROOT/deploy/linux/poc-server.sh" -a -w "$ROOT/.git" || {
    echo "user '$USER_NAME' cannot read and update $ROOT; run: chown -R $USER_NAME: $ROOT" >&2
    echo "(a checkout under /root is not reachable by other users; move it, e.g. to /home/$USER_NAME)" >&2
    exit 1
}
BASE="$(dirname "$ROOT")"
ASTROND="$BASE/bin/astrond"
if [ ! -x "$ASTROND" ] && [ -x "$ROOT/astron/astrond" ]; then
    install -o "$USER_NAME" -g "$(id -gn "$USER_NAME")" -m 755 -D "$ROOT/astron/astrond" "$ASTROND"
    echo "copied astron/astrond to $ASTROND"
fi
if [ ! -x "$ASTROND" ]; then
    command -v apt-get >/dev/null || { echo "build Astron (docs/setup.md) and copy astrond to $ASTROND" >&2; exit 1; }
    echo "building Astron into $ASTROND (this takes a few minutes)"
    DEBIAN_FRONTEND=noninteractive apt-get update -q
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q git cmake g++ make libyaml-cpp-dev \
        libboost-filesystem-dev libboost-thread-dev libboost-regex-dev libssl-dev libuv1-dev
    SRC="$BASE/Astron"
    [ -d "$SRC/.git" ] || runuser -u "$USER_NAME" -- git clone --depth 1 \
        "${POC_ASTRON_URL:-https://github.com/PiratesOnlineClassic/Astron.git}" "$SRC"
    runuser -u "$USER_NAME" -- cmake -S "$SRC" -B "$SRC/build-release" -DCMAKE_BUILD_TYPE=Release \
        -DYAMLCPP_USE_STATIC_LIBS=OFF
    runuser -u "$USER_NAME" -- cmake --build "$SRC/build-release" --target astrond -j "$(nproc)"
    install -o "$USER_NAME" -g "$(id -gn "$USER_NAME")" -m 755 -D "$SRC/build-release/astrond" "$ASTROND"
fi
# Accounts, avatars and the other databases; kept outside the checkout.
install -d -o "$USER_NAME" -g "$(id -gn "$USER_NAME")" "$BASE/data"

# The servers load data such as WeaponGlobals.pkl from ../resources.
RESOURCES="$(dirname "$ROOT")/resources"
if [ ! -d "$RESOURCES/phase_2" ]; then
    command -v git >/dev/null || { echo "install git, or clone the resources into $RESOURCES" >&2; exit 1; }
    runuser -u "$USER_NAME" -- test -w "$(dirname "$ROOT")" || {
        echo "user '$USER_NAME' cannot create $RESOURCES; run: chown $USER_NAME: $(dirname "$ROOT")" >&2
        exit 1
    }
    echo "cloning the game resources into $RESOURCES"
    runuser -u "$USER_NAME" -- git clone --depth 1 "${POC_RESOURCES_URL:-https://github.com/PiratesOnlineClassic/poc-resources.git}" "$RESOURCES"
fi

if [ -z "$PYTHON" ]; then
    # No --python: run the servers from a virtualenv in the user's home, creating
    # it (and installing python3 and venv with apt if needed) on the first run.
    if ! command -v python3 >/dev/null || ! python3 -c 'import ensurepip, venv' 2>/dev/null; then
        command -v apt-get >/dev/null || { echo "install python3 with venv support, or pass --python" >&2; exit 1; }
        echo "installing python3 and python3-venv"
        DEBIAN_FRONTEND=noninteractive apt-get update -q
        DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3 python3-venv python3-pip
    fi
    VENV="$(getent passwd "$USER_NAME" | cut -d: -f6)/venv"
    if [ ! -x "$VENV/bin/python" ]; then
        echo "creating $VENV"
        runuser -u "$USER_NAME" -- python3 -m venv "$VENV"
    fi
    PYTHON="$VENV/bin/python"
    echo "installing requirements into $VENV"
    runuser -u "$USER_NAME" -- "$PYTHON" -m pip install --quiet --upgrade pip
    runuser -u "$USER_NAME" -- "$PYTHON" -m pip install --quiet -r "$ROOT/requirements.txt"
fi
runuser -u "$USER_NAME" -- test -x "$PYTHON" || {
    echo "python '$PYTHON' is not executable by '$USER_NAME'" >&2
    exit 1
}
runuser -u "$USER_NAME" -- "$PYTHON" -c 'import panda3d, requests, semidbm' 2>/dev/null || {
    echo "'$PYTHON' is missing the game's requirements; as $USER_NAME, run:" >&2
    echo "  $PYTHON -m pip install -r $ROOT/requirements.txt" >&2
    echo "or rerun install.sh without --python to use a virtualenv set up for you" >&2
    exit 1
}

render() {
    sed -e "s|@ROOT@|$ROOT|g" -e "s|@USER@|$USER_NAME|g" -e "s|@PYTHON@|$PYTHON|g" "$1"
}

if [ ! -e /etc/default/poc-server ]; then
    render "$HERE/poc-server.env.example" > /etc/default/poc-server
    echo "wrote /etc/default/poc-server"
else
    # Keep the other settings, but always use this run's user and python.
    sed -i -e "s|^POC_USER=.*|POC_USER=$USER_NAME|" -e "s|^POC_PYTHON=.*|POC_PYTHON=$PYTHON|" /etc/default/poc-server
    echo "updated POC_USER and POC_PYTHON in /etc/default/poc-server"
fi

# The website polls UberDOG's RPC port for the server status (config/production.prc).
WEBSITE_IP="${POC_WEBSITE_IP:-66.179.208.91}"
if command -v ufw >/dev/null && ufw status | grep -q '^Status: active'; then
    ufw allow proto tcp from "$WEBSITE_IP" to any port 6484 comment 'poc website status' >/dev/null
    echo "ufw: allowed $WEBSITE_IP to port 6484"
else
    echo "ufw is not active; if a provider firewall is in use, allow TCP 6484 from $WEBSITE_IP only"
fi

for unit in poc-server.service poc-update.service poc-update.timer; do
    render "$HERE/$unit" > "/etc/systemd/system/$unit"
done
install -m 755 "$HERE/poc-update.sh" /usr/local/sbin/poc-update
chmod +x "$HERE/poc-server.sh" "$HERE/poc-update.sh"

systemctl daemon-reload
systemctl enable poc-server.service poc-update.timer
systemctl restart poc-server.service
# Restart so a changed schedule applies.
systemctl restart poc-update.timer
echo "installed; follow the logs with: journalctl -fu poc-server"
echo "new commits deploy within a minute; check with: systemctl list-timers poc-update.timer"
