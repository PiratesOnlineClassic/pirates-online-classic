#!/bin/bash
set -euo pipefail

if [ "$#" -ne 4 ]; then
  echo "Usage: $0 BUILD_WORK_DIRECTORY Python.xcframework CPYTHON_TESTBED_DIR SIMULATOR_UUID" >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
for path in "$1" "$2" "$3"; do
  if [ -z "$path" ] || [ ! -d "$path" ]; then
    echo "Missing input directory: $path" >&2; exit 1
  fi
done
if [[ ! "$4" =~ ^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$ ]]; then
  echo "Missing or invalid simulator UUID: $4" >&2; exit 1
fi
WORK="$(cd "$1" && pwd -P)"
XCFRAMEWORK="$(cd "$2" && pwd -P)"
TEMPLATE="$(cd "$3" && pwd -P)"
SIM="$4"
MODE="${PANDA_IOS_SMOKE_MODE:-main}"
case "$MODE" in main|offmain) ;; *) echo "Invalid PANDA_IOS_SMOKE_MODE" >&2; exit 2;; esac
TARGET="$WORK/smoke-$MODE"
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
if [ ! -f "$TEMPLATE/iOSTestbed.xcodeproj/project.pbxproj" ] ||
   [ ! -f "$TEMPLATE/TestbedTests/TestbedTests.m" ] ||
   [ ! -f "$TEMPLATE/iOSTestbed.xctestplan" ] ||
   [ ! -d "$TEMPLATE/iOSTestbed" ]; then
  echo "Missing CPython testbed files" >&2; exit 1
fi
test -d "$WORK/simulator/direct" || { echo "Missing built Direct package" >&2; exit 1; }
test -f "$WORK/simulator/panda3d/__init__.py" || { echo "Missing built panda3d package" >&2; exit 1; }
for module in core interrogatedb direct physics fx; do
  test -f "$WORK/simulator/panda3d/$module.so" || { echo "Missing built module: $module" >&2; exit 1; }
done
for lib in p3dtool p3prc p3interrogatedb pandaexpress panda p3direct pandaphysics pandafx pandagles2 p3openal_audio; do
  test -f "$WORK/simulator/lib/lib$lib.1.11.dylib" || { echo "Missing built library: $lib" >&2; exit 1; }
done
test -f "$WORK/simulator/lib/libpandagles2.dylib" || { echo "Missing GLES renderer plugin" >&2; exit 1; }
test -f "$WORK/simulator/lib/libp3openal_audio.dylib" || { echo "Missing OpenAL audio plugin" >&2; exit 1; }
if [ -f "$WORK/simulator/lib/libp3ffmpeg.dylib" ]; then
  test -f "$WORK/simulator/lib/libp3ffmpeg.1.11.dylib" || {
    echo "Missing versioned FFmpeg audio plugin" >&2; exit 1;
  }
fi
PYTHON_BINARY="$XCFRAMEWORK/ios-arm64_x86_64-simulator/Python.framework/Python"
test -f "$WORK/python-link/python.sha256" || { echo "Missing build-time Python fingerprint; rebuild the engine" >&2; exit 1; }
test -f "$PYTHON_BINARY" || { echo "Missing simulator Python binary" >&2; exit 1; }
test -f "$XCFRAMEWORK/build/utils.sh" || { echo "Missing Python XCframework build utilities" >&2; exit 1; }
PYTHON_SHA="$(shasum -a 256 "$PYTHON_BINARY" | awk '{print $1}')"
if [ "$PYTHON_SHA" != "$(cat "$WORK/python-link/python.sha256")" ]; then
  echo "The testbed must use the same simulator Python binary as the engine build" >&2; exit 1
fi
test ! -e "$TARGET" || { echo "$TARGET already exists; refusing to overwrite" >&2; exit 1; }

mkdir "$TARGET"
cp -R "$TEMPLATE/." "$TARGET/"
if [ -L "$TARGET/Python.xcframework" ]; then
  rm "$TARGET/Python.xcframework"
elif [ -e "$TARGET/Python.xcframework" ]; then
  echo "Unexpected non-symlink Python.xcframework in testbed" >&2; exit 1
fi
ln -s "$XCFRAMEWORK" "$TARGET/Python.xcframework"
git -C "$TARGET" apply --check "$SCRIPT_DIR/patches/cpython-testbed.patch"
git -C "$TARGET" apply "$SCRIPT_DIR/patches/cpython-testbed.patch"
if [ "$MODE" = offmain ]; then
  git -C "$TARGET" apply --check "$SCRIPT_DIR/patches/cpython-offmain.patch"
  git -C "$TARGET" apply "$SCRIPT_DIR/patches/cpython-offmain.patch"
fi

mkdir -p "$TARGET/iOSTestbed/app/panda_ios_render_smoke" \
  "$TARGET/iOSTestbed/app_packages/panda3d" "$TARGET/engine-libs"
if [ "$MODE" = main ]; then
  cp "$SCRIPT_DIR/smoke/panda_ios_render_smoke/__main__.py" "$TARGET/iOSTestbed/app/panda_ios_render_smoke/"
else
  cp "$SCRIPT_DIR/smoke/offmain.py" "$TARGET/iOSTestbed/app/panda_ios_render_smoke/__main__.py"
fi
cp -R "$WORK/simulator/direct" "$TARGET/iOSTestbed/app_packages/direct"
cp "$WORK/simulator/panda3d/__init__.py" "$TARGET/iOSTestbed/app_packages/panda3d/"
for module in core interrogatedb direct physics fx; do
  cp -L "$WORK/simulator/panda3d/$module.so" "$TARGET/iOSTestbed/app_packages/panda3d/$module.so"
done
for lib in p3dtool p3prc p3interrogatedb pandaexpress panda p3direct pandaphysics pandafx pandagles2 p3openal_audio; do
  cp -L "$WORK/simulator/lib/lib$lib.1.11.dylib" "$TARGET/engine-libs/lib$lib.1.11.dylib"
done
cp -L "$WORK/simulator/lib/libpandagles2.dylib" "$TARGET/engine-libs/libpandagles2.dylib"
cp -L "$WORK/simulator/lib/libp3openal_audio.dylib" "$TARGET/engine-libs/libp3openal_audio.dylib"
if [ -f "$WORK/simulator/lib/libp3ffmpeg.dylib" ]; then
  for lib in libp3ffmpeg.dylib libp3ffmpeg.1.11.dylib; do
    cp -L "$WORK/simulator/lib/$lib" "$TARGET/engine-libs/$lib"
  done
fi

xcodebuild build-for-testing -project "$TARGET/iOSTestbed.xcodeproj" -scheme iOSTestbed \
  -destination "platform=iOS Simulator,id=$SIM" -derivedDataPath "$TARGET/DerivedData" \
  DEVELOPMENT_TEAM= CODE_SIGN_IDENTITY=- 2>&1 | tee "$TARGET/build.log"
xcodebuild test-without-building -collect-test-diagnostics never \
  -project "$TARGET/iOSTestbed.xcodeproj" -scheme iOSTestbed \
  -destination "platform=iOS Simulator,id=$SIM" -derivedDataPath "$TARGET/DerivedData" \
  -parallel-testing-enabled NO 2>&1 | tee "$TARGET/test.log"

if grep -Eiq 'Modifying properties of a view.s layer off the main thread|Main Thread Checker:|UIKit API called on a background thread' "$TARGET/test.log"; then
  echo "UIKit threading diagnostic detected" >&2; exit 1
fi
if [ "$MODE" = main ]; then
  for marker in PANDA_IOS_MAIN_THREAD_OK PANDA_IOS_WINDOW_OK PANDA_IOS_RENDER_READY PANDA_IOS_RENDER_LOOP_COMPLETE; do
    grep -q "$marker" "$TARGET/test.log" || { echo "Missing $marker" >&2; exit 1; }
  done
else
  grep -q 'EAGL windows must be opened on the UIKit main thread' "$TARGET/test.log"
  grep -q PANDA_IOS_OFFMAIN_REJECTED "$TARGET/test.log"
fi
echo "Simulator smoke test passed; logs: $TARGET"
