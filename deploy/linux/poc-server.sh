#!/usr/bin/env bash
# Runs Astron, then UberDOG, then the AI, each only once the previous one is
# accepting connections. If any of them exits, stops answering or logs an error
# matching POC_ERROR_PATTERN, everything is stopped and this script fails, so
# systemd restarts the stack in the same order.
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 1

POC_PYTHON="${POC_PYTHON:-python3}"
POC_ASTRON_LOGLEVEL="${POC_ASTRON_LOGLEVEL:-info}"
POC_UD_BASE_CHANNEL="${POC_UD_BASE_CHANNEL:-1000000}"
POC_AI_BASE_CHANNEL="${POC_AI_BASE_CHANNEL:-401000000}"
POC_DISTRICT_NAME="${POC_DISTRICT_NAME:-Abassa}"
POC_MAX_CHANNELS="${POC_MAX_CHANNELS:-999999}"
POC_STATESERVER="${POC_STATESERVER:-10000}"
POC_ASTRON_ADDRESS="${POC_ASTRON_ADDRESS:-127.0.0.1:7199}"
POC_EVENTLOGGER_ADDRESS="${POC_EVENTLOGGER_ADDRESS:-127.0.0.1:7197}"
POC_CLIENTAGENT_ADDRESS="${POC_CLIENTAGENT_ADDRESS:-127.0.0.1:6667}"
POC_UBERDOG_READY_ADDRESS="${POC_UBERDOG_READY_ADDRESS:-127.0.0.1:6484}"
POC_START_TIMEOUT="${POC_START_TIMEOUT:-300}"
POC_HEALTH_INTERVAL="${POC_HEALTH_INTERVAL:-15}"
POC_HEALTH_FAILURES="${POC_HEALTH_FAILURES:-3}"
# Extended regex matched against every output line; empty disables log checks.
# The default catches Python tracebacks (which include notify.error), Panda3D
# assertion failures and Astron's fatal errors.
POC_ERROR_PATTERN="${POC_ERROR_PATTERN-Traceback \(most recent call last\)|Assertion failed|FATAL}"
# Seconds to keep logging after an error, so the whole traceback is recorded.
POC_ERROR_GRACE="${POC_ERROR_GRACE:-2}"
export PYTHONUNBUFFERED=1
PERSONAL_CONFIG="$(dirname "$ROOT")/personal.prc"
if [ -f "$PERSONAL_CONFIG" ]; then
    export POC_PERSONAL_CONFIG="$PERSONAL_CONFIG"
fi
# Space-separated PRC files; empty uses ServiceStart's defaults plus
# config/production.prc (ServiceStart also loads config/personal.prc).
read -r -a CONFIG <<< "${POC_CONFIG:-config/general.prc config/dev.prc config/server.prc config/production.prc}"
# Game data and the Astron binary live outside the checkout, so a lost or fresh
# clone keeps every account and avatar.
POC_DATA_DIR="${POC_DATA_DIR:-$(dirname "$ROOT")/data}"
POC_ASTROND="${POC_ASTROND:-$(dirname "$ROOT")/bin/astrond}"

NAMES=()
PIDS=()
STOPPING=0
MAIN_PID=$$
RUN_DIR="${RUNTIME_DIRECTORY:-}"
if [ -z "$RUN_DIR" ]; then
    RUN_DIR="$(mktemp -d)"
    trap 'rm -rf "$RUN_DIR"' EXIT
fi
ERROR_FILE="$RUN_DIR/error"
rm -f "$ERROR_FILE"

log() {
    echo "poc-server: $*"
}

port_open() {
    local host="${1%:*}" port="${1##*:}"
    timeout 2 bash -c "exec 3<>/dev/tcp/$host/$port" 2>/dev/null
}

stop_all() {
    STOPPING=1
    local i pid
    for ((i = ${#PIDS[@]} - 1; i >= 0; i--)); do
        pid="${PIDS[i]}"
        if kill -0 "$pid" 2>/dev/null; then
            log "stopping ${NAMES[i]} ($pid)"
            kill -TERM "$pid" 2>/dev/null
            for _ in $(seq 1 20); do
                kill -0 "$pid" 2>/dev/null || break
                sleep 1
            done
            kill -KILL "$pid" 2>/dev/null
            wait "$pid" 2>/dev/null
        fi
    done
}

fail() {
    log "$*; restarting the server"
    stop_all
    exit 1
}

trap 'stop_all; exit 0' TERM INT
# Sent by watch_output; it only interrupts the wait so the error is handled now.
trap ':' USR1

# Copies a server's output to the journal and reports the first error line.
watch_output() {
    local name="$1" line reported=0
    while IFS= read -r line || [ -n "$line" ]; do
        printf '[%s] %s\n' "$name" "$line"
        if ((reported == 0)) && [ -n "$POC_ERROR_PATTERN" ] && [[ $line =~ $POC_ERROR_PATTERN ]]; then
            reported=1
            printf '%s logged an error: %s\n' "$name" "$line" > "$ERROR_FILE"
            kill -USR1 "$MAIN_PID" 2>/dev/null
        fi
    done
}

start() {
    local name="$1" dir="$2"
    shift 2
    log "starting $name"
    (cd "$dir" && exec "$@") > >(watch_output "$name") 2>&1 &
    NAMES+=("$name")
    PIDS+=("$!")
}

check_errors() {
    [ -s "$ERROR_FILE" ] || return 0
    sleep "$POC_ERROR_GRACE"
    fail "$(cat "$ERROR_FILE")"
}

check_running() {
    local i
    check_errors
    for i in "${!PIDS[@]}"; do
        kill -0 "${PIDS[i]}" 2>/dev/null || fail "${NAMES[i]} exited"
    done
}

wait_ready() {
    local name="$1" address="$2" deadline=$((SECONDS + POC_START_TIMEOUT))
    until port_open "$address"; do
        check_running
        ((SECONDS < deadline)) || fail "$name did not open $address within ${POC_START_TIMEOUT}s"
        sleep 1
    done
    check_running
    log "$name is ready on $address"
}

if ! command -v "$POC_PYTHON" >/dev/null && [[ "$POC_PYTHON" == */bin/python ]]; then
    venv="${POC_PYTHON%/bin/python}"
    log "creating the virtualenv $venv"
    if python3 -m venv "$venv" && "$POC_PYTHON" -m pip install --quiet -r "$ROOT/requirements.txt"; then
        log "installed requirements.txt into $venv"
    fi
fi
if ! command -v "$POC_PYTHON" >/dev/null; then
    # Restarting can't fix this, so don't start Astron just to tear it down again.
    log "POC_PYTHON '$POC_PYTHON' not found; run: sudo $ROOT/deploy/linux/install.sh --user $(id -un)"
    exit 1
fi

if [ ! -d "$ROOT/../resources/phase_2" ]; then
    log "game resources not found in $(dirname "$ROOT")/resources; run: sudo $ROOT/deploy/linux/install.sh --user $(id -un)"
    exit 1
fi

OLD_DATA="$ROOT/astron/databases"
if [ ! -e "$POC_DATA_DIR/.migrated" ]; then
    mkdir -p "$POC_DATA_DIR" || { log "cannot create $POC_DATA_DIR"; exit 1; }
    # Copy (never move) the data older deploys kept inside the checkout.
    for item in astrondb account-bridge accessories-bridge code-redemption-bridge guilds player-friends; do
        [ -e "$OLD_DATA/$item" ] || continue
        log "copying $OLD_DATA/$item to $POC_DATA_DIR"
        cp -an "$OLD_DATA/$item" "$POC_DATA_DIR/" || { log "copying $item failed"; exit 1; }
    done
    mkdir -p "$POC_DATA_DIR/astrondb"
    touch "$POC_DATA_DIR/.migrated"
fi
if [ ! -x "$POC_ASTROND" ] && [ -x "$ROOT/astron/astrond" ]; then
    mkdir -p "$(dirname "$POC_ASTROND")" && cp -p "$ROOT/astron/astrond" "$POC_ASTROND"
    log "copied astron/astrond to $POC_ASTROND"
fi
if [ ! -x "$POC_ASTROND" ]; then
    log "astrond not found at $POC_ASTROND; run: sudo $ROOT/deploy/linux/install.sh --user $(id -un)"
    exit 1
fi

# Astron resolves paths relative to its config file, so the copy sits beside it.
sed -e "s|directory: ../databases/astrondb|directory: $POC_DATA_DIR/astrondb|" \
    "$ROOT/astron/config/astrond.yml" > "$ROOT/astron/config/astrond.runtime.yml"
cat > "$RUN_DIR/data.prc" <<EOF
account-bridge-filename $POC_DATA_DIR/account-bridge
accessories-bridge-filename $POC_DATA_DIR/accessories-bridge
code-redemption-bridge-filename $POC_DATA_DIR/code-redemption-bridge
guild-db-filename $POC_DATA_DIR/guilds
player-friends-filename $POC_DATA_DIR/player-friends
EOF
CONFIG+=("$RUN_DIR/data.prc")
# Private settings (such as account-server-secret) outside the checkout.
[ -f "$(dirname "$ROOT")/personal.prc" ] && CONFIG+=("$(dirname "$ROOT")/personal.prc")

start astron "$ROOT/astron" "$POC_ASTROND" --loglevel "$POC_ASTRON_LOGLEVEL" config/astrond.runtime.yml
wait_ready astron "$POC_ASTRON_ADDRESS"

start uberdog "$ROOT" "$POC_PYTHON" -m pirates.uberdog.ServiceStart \
    --base-channel "$POC_UD_BASE_CHANNEL" --max-channels "$POC_MAX_CHANNELS" \
    --stateserver "$POC_STATESERVER" --astron-ip "$POC_ASTRON_ADDRESS" \
    --eventlogger-ip "$POC_EVENTLOGGER_ADDRESS" ${CONFIG[@]+"${CONFIG[@]}"}
# UberDOG opens its RPC port only after its global services are up.
wait_ready uberdog "$POC_UBERDOG_READY_ADDRESS"

start ai "$ROOT" "$POC_PYTHON" -m pirates.ai.ServiceStart \
    --base-channel "$POC_AI_BASE_CHANNEL" --max-channels "$POC_MAX_CHANNELS" \
    --stateserver "$POC_STATESERVER" --astron-ip "$POC_ASTRON_ADDRESS" \
    --eventlogger-ip "$POC_EVENTLOGGER_ADDRESS" --district-name "$POC_DISTRICT_NAME" \
    ${CONFIG[@]+"${CONFIG[@]}"}

log "all servers started"
failures=0
while ((STOPPING == 0)); do
    sleep "$POC_HEALTH_INTERVAL" &
    sleep_pid=$!
    wait "$sleep_pid"
    kill "$sleep_pid" 2>/dev/null
    ((STOPPING == 0)) || break
    check_running
    unhealthy=""
    port_open "$POC_ASTRON_ADDRESS" || unhealthy="astron $POC_ASTRON_ADDRESS"
    port_open "$POC_CLIENTAGENT_ADDRESS" || unhealthy="client agent $POC_CLIENTAGENT_ADDRESS"
    port_open "$POC_UBERDOG_READY_ADDRESS" || unhealthy="uberdog $POC_UBERDOG_READY_ADDRESS"
    if [ -n "$unhealthy" ]; then
        failures=$((failures + 1))
        log "health check failed: $unhealthy ($failures/$POC_HEALTH_FAILURES)"
        ((failures < POC_HEALTH_FAILURES)) || fail "$unhealthy is not answering"
    else
        failures=0
    fi
done
