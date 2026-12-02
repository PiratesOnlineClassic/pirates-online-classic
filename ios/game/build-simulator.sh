#!/bin/bash
set -euo pipefail

if [ "$#" -ne 7 ]; then
  echo "Usage: $0 NEW_WORK_DIR Python.xcframework CPYTHON_TESTBED ENGINE_WORK_DIR RESOURCES PYTHON_DEPS SIMULATOR_UUID" >&2
  exit 2
fi
if [[ ! "$7" =~ ^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$ ]]; then
  echo "Invalid simulator UUID" >&2
  exit 2
fi
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
python3 "$SCRIPT_DIR/prepare.py" "$1" "$2" "$3" "$4" "$5" "$6"
WORK="$(cd "$1" && pwd -P)"
xcodebuild -quiet -project "$WORK/iOSTestbed.xcodeproj" -scheme iOSTestbed \
  -configuration Debug -destination "platform=iOS Simulator,id=$7" \
  -derivedDataPath "$WORK/DerivedData" DEVELOPMENT_TEAM= CODE_SIGN_IDENTITY=- build \
  > "$WORK/build.log" 2>&1 || { cat "$WORK/build.log" >&2; exit 1; }
echo "Built simulator development app: $WORK/DerivedData/Build/Products/Debug-iphonesimulator/iOSTestbed.app"
