#!/usr/bin/env bash
# Runs Astron, then UberDOG, then the AI, each only once the previous one is
# accepting connections. If any of them exits or stops answering, everything is
# stopped and this script fails, so systemd restarts the stack in the same order.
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
# Space-separated PRC files; empty uses ServiceStart's defaults (plus config/personal.prc).
read -r -a CONFIG <<< "${POC_CONFIG:-}"

NAMES=()
PIDS=()
STOPPING=0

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

start() {
    local name="$1" dir="$2"
    shift 2
    log "starting $name"
    (cd "$dir" && exec "$@") &
    NAMES+=("$name")
    PIDS+=("$!")
}

check_running() {
    local i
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
    log "$name is ready on $address"
}

start astron "$ROOT/astron" ./astrond --loglevel "$POC_ASTRON_LOGLEVEL" config/astrond.yml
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
    wait $!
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
