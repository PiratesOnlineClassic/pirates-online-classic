#!/bin/bash
set -euo pipefail

if [ "$#" -ne 6 ]; then
  echo "Usage: $0 NEW_WORK_DIR Python.xcframework CPYTHON_TESTBED DEVICE_ENGINE_WORK_DIR RESOURCES PYTHON_DEPS" >&2
  exit 2
fi
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
# POC_IOS_LIVE=1 stages the release build (live server, website sign in, POC_IOS_VERSION).
if [ "${POC_IOS_LIVE:-}" = 1 ]; then
  PREPARE_ARGS=(--live --version "${POC_IOS_VERSION:-1.0.0}")
  [ -n "${POC_IOS_SERVER:-}" ] && PREPARE_ARGS+=(--server "$POC_IOS_SERVER")
else
  PREPARE_ARGS=(--server "${POC_IOS_SERVER:-127.0.0.1}")
fi
python3 "$SCRIPT_DIR/prepare.py" --target device "${PREPARE_ARGS[@]}" "$1" "$2" "$3" "$4" "$5" "$6"
WORK="$(cd "$1" && pwd -P)"
xcodebuild -quiet -project "$WORK/iOSTestbed.xcodeproj" -scheme iOSTestbed \
  -configuration Release -sdk iphoneos -destination 'generic/platform=iOS' \
  -derivedDataPath "$WORK/DerivedData" ARCHS=arm64 ONLY_ACTIVE_ARCH=NO \
  CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY= DEVELOPMENT_TEAM= build \
  > "$WORK/build.log" 2>&1 || { cat "$WORK/build.log" >&2; exit 1; }
python3 "$SCRIPT_DIR/verify_device_app.py" "$WORK" > "$WORK/verification.log" 2>&1 || {
  cat "$WORK/verification.log" >&2
  exit 1
}
echo "Built and audited unsigned, compile-only device app: $WORK/DerivedData/Build/Products/Release-iphoneos/iOSTestbed.app"
