#!/bin/bash
# shellcheck source-path=SCRIPTDIR
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "Usage: $0 NEW_WORK_DIRECTORY Python.xcframework" >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
# shellcheck source=platform-settings.sh
source "$SCRIPT_DIR/platform-settings.sh"
PANDA_REV=c2a5ace45b6c11f04b25ba25371f9b07fb7f17f5
SOURCE="${PANDA3D_SOURCE:-https://github.com/panda3d/panda3d.git}"
JOBS="${JOBS:-4}"
case "$JOBS" in
  ''|*[!0-9]*) echo "JOBS must be a positive integer" >&2; exit 2;;
  *[1-9]*) ;;
  *) echo "JOBS must be a positive integer" >&2; exit 2;;
esac
if [ -z "$1" ] || [ -e "$1" ] || [ -L "$1" ]; then
  echo "Work directory must be a new path: $1" >&2; exit 1
fi
if [ -z "$2" ] || [ ! -d "$2" ]; then
  echo "Missing Python XCframework directory: $2" >&2; exit 1
fi

export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
XCFRAMEWORK="$(cd "$2" && pwd -P)"
PYFW="$XCFRAMEWORK/$IOS_PYTHON_SLICE/Python.framework"
test -f "$PYFW/Python" && test -f "$PYFW/Headers/patchlevel.h" || {
  echo "Missing iOS $IOS_TARGET Python framework or headers" >&2; exit 1;
}
grep -Eq '^#define PY_VERSION[[:space:]]+"3\.15\.2"' "$PYFW/Headers/patchlevel.h" || {
  echo "Expected CPython 3.15.2 iOS framework" >&2; exit 1;
}
[ "$(uname -m)" = arm64 ] || { echo "An Apple Silicon host is required" >&2; exit 1; }
xcrun lipo -verify_arch arm64 "$PYFW/Python"
xcrun vtool -arch arm64 -show-build "$PYFW/Python" | grep -Eq "^[[:space:]]*platform $IOS_MACHO_PLATFORM$" || {
  echo "Python arm64 slice is not an iOS $IOS_TARGET binary" >&2; exit 1;
}
SDK="$(xcrun --sdk "$IOS_SYSROOT" --show-sdk-path)"
EXTRA_OPTIONS=(-DHAVE_OPENSSL=OFF)
AUDIO_TARGETS=(p3openal_audio)
if [ -n "${PANDA_IOS_AUDIO:-}" ]; then
  if [ ! -d "$PANDA_IOS_AUDIO" ]; then
    echo "Missing audio dependency directory: $PANDA_IOS_AUDIO" >&2; exit 1
  fi
  AUDIO="$(cd "$PANDA_IOS_AUDIO" && pwd -P)/prefix"
  for file in "$AUDIO/include/libavcodec/avcodec.h" "$AUDIO/lib/libavcodec.a" \
    "$AUDIO/lib/libavformat.a" "$AUDIO/lib/libavutil.a" "$AUDIO/lib/libswresample.a"; do
    if [ ! -f "$file" ]; then
      echo "Missing $IOS_TARGET audio dependency: $file" >&2; exit 1
    fi
  done
  AUDIO_TARGETS+=(p3ffmpeg)
fi
if [ -n "${PANDA_IOS_DEPS:-}" ]; then
  if [ ! -d "$PANDA_IOS_DEPS" ]; then
    echo "Missing dependency build directory: $PANDA_IOS_DEPS" >&2; exit 1
  fi
  DEPS="$(cd "$PANDA_IOS_DEPS" && pwd -P)"
  PREFIX="$DEPS/prefix"
  OPENSSL="$DEPS/openssl-stage/usr/local"
  for file in "$OPENSSL/include/openssl/ssl.h" "$OPENSSL/lib/libssl.a" \
    "$OPENSSL/lib/libcrypto.a" "$PREFIX/include/jpeglib.h" "$PREFIX/lib/libjpeg.a" \
    "$PREFIX/include/png.h" "$PREFIX/lib/libpng16.a" \
    "$PREFIX/include/freetype2/ft2build.h" "$PREFIX/lib/libfreetype.a"; do
    if [ ! -f "$file" ]; then
      echo "Missing $IOS_TARGET dependency: $file" >&2; exit 1
    fi
  done
  EXTRA_OPTIONS=(
    -DCMAKE_CXX_FLAGS=-DPANDA_IOS_STRICT_TLS=1
    -DHAVE_OPENSSL=ON -DOPENSSL_USE_STATIC_LIBS=TRUE
    -DOPENSSL_INCLUDE_DIR="$OPENSSL/include"
    -DOPENSSL_SSL_LIBRARY="$OPENSSL/lib/libssl.a"
    -DOPENSSL_CRYPTO_LIBRARY="$OPENSSL/lib/libcrypto.a"
    -DHAVE_JPEG=ON -DJPEG_INCLUDE_DIR="$PREFIX/include"
    -DJPEG_LIBRARY_RELEASE="$PREFIX/lib/libjpeg.a"
    -DHAVE_PNG=ON -DPNG_PNG_INCLUDE_DIR="$PREFIX/include"
    -DPNG_LIBRARY_RELEASE="$PREFIX/lib/libpng16.a"
    -DHAVE_FREETYPE=ON -DFREETYPE_INCLUDE_DIR_ft2build="$PREFIX/include/freetype2"
    -DFREETYPE_INCLUDE_DIR_freetype2="$PREFIX/include/freetype2"
    -DFREETYPE_LIBRARY_RELEASE="$PREFIX/lib/libfreetype.a"
    -DZLIB_INCLUDE_DIR="$SDK/usr/include" -DZLIB_LIBRARY="$SDK/usr/lib/libz.tbd"
  )
fi
if [ -n "${PANDA_IOS_AUDIO:-}" ]; then
  EXTRA_OPTIONS+=(
    -DHAVE_FFMPEG=ON -DFFMPEG_INCLUDE_DIR="$AUDIO/include"
    -DFFMPEG_LIBAVCODEC="$AUDIO/lib/libavcodec.a"
    -DFFMPEG_LIBAVFORMAT="$AUDIO/lib/libavformat.a"
    -DFFMPEG_LIBAVUTIL="$AUDIO/lib/libavutil.a"
    -DHAVE_SWRESAMPLE=ON -DSWRESAMPLE_INCLUDE_DIR="$AUDIO/include"
    -DSWRESAMPLE_LIBRARY="$AUDIO/lib/libswresample.a" -DHAVE_SWSCALE=OFF
  )
fi
mkdir "$1"
WORK="$(cd "$1" && pwd -P)"

git init -q "$WORK/source"
git -C "$WORK/source" fetch --depth 1 "$SOURCE" "$PANDA_REV"
git -C "$WORK/source" checkout --detach FETCH_HEAD
[ "$(git -C "$WORK/source" rev-parse HEAD)" = "$PANDA_REV" ]
git -C "$WORK/source" apply --check "$SCRIPT_DIR/patches/panda3d-ios.patch"
git -C "$WORK/source" apply "$SCRIPT_DIR/patches/panda3d-ios.patch"
git -C "$WORK/source" apply --check "$SCRIPT_DIR/patches/panda3d-ios-bgra.patch"
git -C "$WORK/source" apply "$SCRIPT_DIR/patches/panda3d-ios-bgra.patch"
git -C "$WORK/source" apply --check "$SCRIPT_DIR/patches/panda3d-pointer-events.patch"
git -C "$WORK/source" apply "$SCRIPT_DIR/patches/panda3d-pointer-events.patch"
git -C "$WORK/source" apply --check "$SCRIPT_DIR/patches/panda3d-pointer-data-compat.patch"
git -C "$WORK/source" apply "$SCRIPT_DIR/patches/panda3d-pointer-data-compat.patch"
git -C "$WORK/source" apply --check "$SCRIPT_DIR/patches/panda3d-eagl-cancellation.patch"
git -C "$WORK/source" apply "$SCRIPT_DIR/patches/panda3d-eagl-cancellation.patch"
git -C "$WORK/source" apply --check "$SCRIPT_DIR/patches/panda3d-eagl-multitouch.patch"
git -C "$WORK/source" apply "$SCRIPT_DIR/patches/panda3d-eagl-multitouch.patch"
git -C "$WORK/source" apply --check "$SCRIPT_DIR/patches/panda3d-direct-auto-interests.patch"
git -C "$WORK/source" apply "$SCRIPT_DIR/patches/panda3d-direct-auto-interests.patch"
git -C "$WORK/source" apply --check "$SCRIPT_DIR/patches/panda3d-direct-selection.patch"
git -C "$WORK/source" apply "$SCRIPT_DIR/patches/panda3d-direct-selection.patch"
git -C "$WORK/source" apply --check "$SCRIPT_DIR/patches/panda3d-gles2-default-shader.patch"
git -C "$WORK/source" apply "$SCRIPT_DIR/patches/panda3d-gles2-default-shader.patch"
if [ -n "${PANDA_IOS_AUDIO:-}" ]; then
  git -C "$WORK/source" apply --check "$SCRIPT_DIR/patches/panda3d-ffmpeg6.patch"
  git -C "$WORK/source" apply "$SCRIPT_DIR/patches/panda3d-ffmpeg6.patch"
fi
if [ -n "${PANDA_IOS_DEPS:-}" ]; then
  git -C "$WORK/source" apply --check "$SCRIPT_DIR/patches/panda3d-ios-strict-tls.patch"
  git -C "$WORK/source" apply "$SCRIPT_DIR/patches/panda3d-ios-strict-tls.patch"
fi

cmake -S "$WORK/source" -B "$WORK/host" -G Ninja \
  -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_OSX_ARCHITECTURES=arm64 '-DCMAKE_CXX_FLAGS=-DDTOOL_PLATFORM=\"osx_arm64\"' \
  -DHAVE_PYTHON=OFF -DHAVE_OPENSSL=OFF -DHAVE_AUDIO=OFF -DBUILD_PANDA=OFF \
  -DBUILD_DIRECT=OFF -DBUILD_PANDATOOL=OFF -DBUILD_DEPLOYSTUB=OFF \
  -DBUILD_CONTRIB=OFF -DBUILD_MODELS=OFF
cmake --build "$WORK/host" --target interrogate interrogate_module -j "$JOBS"

mkdir "$WORK/host-package" "$WORK/python-link"
cat > "$WORK/host-package/Panda3DConfig.cmake" <<'EOF'
add_executable(Panda3D::Core::interrogate IMPORTED GLOBAL)
set_target_properties(Panda3D::Core::interrogate PROPERTIES
  IMPORTED_LOCATION "${CMAKE_CURRENT_LIST_DIR}/../host/bin/interrogate")
add_executable(Panda3D::Core::interrogate_module IMPORTED GLOBAL)
set_target_properties(Panda3D::Core::interrogate_module PROPERTIES
  IMPORTED_LOCATION "${CMAKE_CURRENT_LIST_DIR}/../host/bin/interrogate_module")
set(Panda3D_Core_FOUND TRUE)
EOF
ln -s "$PYFW/Python" "$WORK/python-link/libpython3.15.dylib"
shasum -a 256 "$PYFW/Python" | awk '{print $1}' > "$WORK/python-link/python.sha256"

cmake -S "$WORK/source" -B "$WORK/$IOS_TARGET" -G Ninja \
  -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_SYSTEM_NAME=iOS \
  -DCMAKE_OSX_SYSROOT="$IOS_SYSROOT" -DCMAKE_OSX_ARCHITECTURES=arm64 \
  -DCMAKE_OSX_DEPLOYMENT_TARGET=15.0 -DCMAKE_BUILD_TYPE=Release \
  '-DCMAKE_INSTALL_RPATH=@loader_path;@loader_path/..' -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON \
  -DHAVE_PYTHON=ON -DINTERROGATE_PYTHON_INTERFACE=ON \
  -DPython_INCLUDE_DIR="$PYFW/Headers" -DPython_LIBRARY="$WORK/python-link/libpython3.15.dylib" \
  -DPYTHON_EXTENSION_SUFFIX=.so -DPanda3D_DIR="$WORK/host-package" \
  -DHAVE_FFMPEG=OFF -DHAVE_SWRESAMPLE=OFF -DHAVE_SWSCALE=OFF \
  "${EXTRA_OPTIONS[@]}" -DHAVE_AUDIO=ON -DHAVE_OPENAL=ON \
  -DHAVE_GLES2=ON -DHAVE_EAGL=ON \
  -DOPENAL_INCLUDE_DIR="$SDK/System/Library/Frameworks/OpenAL.framework/Headers" \
  -DOPENAL_LIBRARY="$SDK/System/Library/Frameworks/OpenAL.framework" \
  -DOPENGLES2_INCLUDE_DIR="$SDK/System/Library/Frameworks/OpenGLES.framework/Headers" \
  -DOPENGLES2_LIBRARY="$SDK/System/Library/Frameworks/OpenGLES.framework" \
  -DFOUNDATION_LIBRARY="$SDK/System/Library/Frameworks/Foundation.framework" \
  -DQUARTZCORE_LIBRARY="$SDK/System/Library/Frameworks/QuartzCore.framework" \
  -DUIKIT_LIBRARY="$SDK/System/Library/Frameworks/UIKit.framework" \
  -DBUILD_PANDATOOL=OFF -DBUILD_DEPLOYSTUB=OFF -DBUILD_MODELS=OFF \
  -DBUILD_CONTRIB=OFF -DBUILD_DIRECT=ON
cmake --build "$WORK/$IOS_TARGET" --target panda3d.core panda3d.interrogatedb \
  panda3d.direct panda3d.physics panda3d.fx direct pandagles2 \
  "${AUDIO_TARGETS[@]}" -j "$JOBS"
echo "$IOS_LABEL engine built in $WORK/$IOS_TARGET"
