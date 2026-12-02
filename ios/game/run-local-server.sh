#!/bin/bash
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "Usage: $0 NEW_SERVER_WORK_DIR EXPANDED_RESOURCES" >&2
  exit 2
fi
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
REPO="$(cd "$SCRIPT_DIR/../.." && pwd -P)"
export PYTHONPATH="$REPO"
export PYTHONDONTWRITEBYTECODE=1
python3 -c 'import panda3d.core, requests, semidbm' >/dev/null
python3 "$SCRIPT_DIR/prepare_server.py" "$1" "$2"
WORK="$(cd "$1" && pwd -P)"
astron_pid=""
ud_pid=""
ai_pid=""
cleanup() {
  for pid in "$ai_pid" "$ud_pid" "$astron_pid"; do
    if [ -n "$pid" ]; then
      kill "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
    fi
  done
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
wait_for() {
  local pid="$1" log="$2" marker="$3"
  for _ in {1..120}; do
    if grep -Fq "$marker" "$log"; then return 0; fi
    if ! kill -0 "$pid" 2>/dev/null; then cat "$log" >&2; return 1; fi
    sleep 1
  done
  echo "Timed out waiting for $marker; see $log" >&2
  return 1
}
(cd "$WORK/astron" && exec ./astrond --loglevel info config/astrond.yml) > "$WORK/astrond.log" 2>&1 &
astron_pid=$!
wait_for "$astron_pid" "$WORK/astrond.log" "Event Logger: Opened new log."
(
  cd "$WORK/game"
  exec python3 -u -m pirates.uberdog.ServiceStart --base-channel 1000000 \
    --max-channels 999999 --stateserver 10000 --astron-ip 127.0.0.1:7199 \
    --eventlogger-ip 127.0.0.1:7197 config/server.prc config/general.prc config/dev.prc
) > "$WORK/uberdog.log" 2>&1 &
ud_pid=$!
wait_for "$ud_pid" "$WORK/uberdog.log" "UberDOG ready!"
(
  cd "$WORK/game"
  exec python3 -u -m pirates.ai.ServiceStart --base-channel 401000000 \
    --max-channels 999999 --stateserver 10000 --astron-ip 127.0.0.1:7199 \
    --eventlogger-ip 127.0.0.1:7197 --district-name Simulator \
    config/server.prc config/general.prc config/dev.prc
) > "$WORK/district.log" 2>&1 &
ai_pid=$!
wait_for "$ai_pid" "$WORK/district.log" "District (Simulator) is now ready."
echo "Loopback developer server ready at 127.0.0.1:6667; logs in $WORK. Press Ctrl-C to stop."
while kill -0 "$astron_pid" 2>/dev/null && kill -0 "$ud_pid" 2>/dev/null && kill -0 "$ai_pid" 2>/dev/null; do
  sleep 2
done
echo "A development server process exited; see $WORK/*.log" >&2
exit 1
