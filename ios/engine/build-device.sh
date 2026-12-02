#!/bin/bash
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "Usage: $0 NEW_WORK_DIRECTORY Python.xcframework" >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
export PANDA_IOS_TARGET=device
exec "$SCRIPT_DIR/build-simulator.sh" "$@"
