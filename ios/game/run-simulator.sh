#!/bin/bash
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "Usage: $0 GAME_WORK_DIR SIMULATOR_UUID" >&2
  exit 2
fi
if [[ ! "$2" =~ ^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$ ]]; then
  echo "Invalid simulator UUID" >&2
  exit 2
fi
WORK="$(cd "$1" && pwd -P)"
APP="$WORK/DerivedData/Build/Products/Debug-iphonesimulator/iOSTestbed.app"
test -d "$APP" || { echo "Missing built app: $APP" >&2; exit 1; }
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
xcrun simctl install "$2" "$APP"
SIMCTL_CHILD_POC_IOS_TRACE_LOGIN=1 xcrun simctl launch --terminate-running-process "$2" org.piratesonlineclassic.iosdev
echo "Development client launched; use simctl log show to inspect IOS_GAME_STAGE markers."
