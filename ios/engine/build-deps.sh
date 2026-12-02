#!/bin/bash
# shellcheck source-path=SCRIPTDIR
set -euo pipefail

if [ "$#" -ne 1 ]; then
  echo "Usage: $0 NEW_DEPENDENCY_WORK_DIRECTORY" >&2; exit 2
fi
if [ -z "$1" ] || [ -e "$1" ] || [ -L "$1" ]; then
  echo "Dependency work directory must be a new path: $1" >&2; exit 1
fi
JOBS="${JOBS:-4}"
case "$JOBS" in
  ''|*[!0-9]*) echo "JOBS must be a positive integer" >&2; exit 2;;
  *[1-9]*) ;;
  *) echo "JOBS must be a positive integer" >&2; exit 2;;
esac
[ "$(uname -m)" = arm64 ] || { echo "An Apple Silicon host is required" >&2; exit 1; }
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
# shellcheck source=platform-settings.sh
source "$SCRIPT_DIR/platform-settings.sh"
SDK="$(xcrun --sdk "$IOS_SYSROOT" --show-sdk-path)"
mkdir "$1"
WORK="$(cd "$1" && pwd -P)"
PREFIX="$WORK/prefix"

fetch_source() {
  local name="$1" url="$2" revision="$3"
  if [ -n "${PANDA_IOS_DEP_MIRROR_DIR:-}" ]; then
    url="$PANDA_IOS_DEP_MIRROR_DIR/$name"
  fi
  git init -q "$WORK/$name"
  git -C "$WORK/$name" fetch --depth 1 "$url" "$revision"
  git -C "$WORK/$name" checkout --detach FETCH_HEAD
  [ "$(git -C "$WORK/$name" rev-parse HEAD)" = "$revision" ]
}

fetch_source openssl https://github.com/openssl/openssl.git 45e844fa2a14ec92d146bd8f5778ac130b6625fb
fetch_source png https://github.com/pnggroup/libpng.git 3061454d980de7d53608f594194cfac722721d2a
fetch_source jpeg https://github.com/libjpeg-turbo/libjpeg-turbo.git c85e6b905bf237038faa936dab160ebfc5da0344
fetch_source freetype https://gitlab.freedesktop.org/freetype/freetype.git 37515cf56ba3349656049edbed89ffc6f6466f2d
git -C "$WORK/jpeg" apply --check "$SCRIPT_DIR/patches/libjpeg-simulator.patch"
git -C "$WORK/jpeg" apply "$SCRIPT_DIR/patches/libjpeg-simulator.patch"

mkdir "$WORK/openssl-build"
(
  cd "$WORK/openssl-build"
  "$WORK/openssl/Configure" "$IOS_OPENSSL_TARGET" no-shared no-tests no-engine no-module \
    --prefix=/usr/local --openssldir=/usr/local/ssl "$IOS_MIN_FLAG"
  make -j "$JOBS" build_libs
  make DESTDIR="$WORK/openssl-stage" install_dev
)

cmake -S "$WORK/png" -B "$WORK/png-build" -G Ninja \
  -DCMAKE_SYSTEM_NAME=iOS -DCMAKE_OSX_SYSROOT="$IOS_SYSROOT" \
  -DCMAKE_OSX_ARCHITECTURES=arm64 -DCMAKE_OSX_DEPLOYMENT_TARGET=15.0 \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX" \
  -DPNG_SHARED=OFF -DPNG_STATIC=ON -DPNG_TESTS=OFF -DPNG_TOOLS=OFF \
  -DZLIB_INCLUDE_DIR="$SDK/usr/include" -DZLIB_LIBRARY="$SDK/usr/lib/libz.tbd"
cmake --build "$WORK/png-build" --target install -j "$JOBS"

cmake -S "$WORK/jpeg" -B "$WORK/jpeg-build" -G Ninja \
  -DCMAKE_SYSTEM_NAME=iOS -DCMAKE_OSX_SYSROOT="$IOS_SYSROOT" \
  -DCMAKE_OSX_ARCHITECTURES=arm64 -DCMAKE_OSX_DEPLOYMENT_TARGET=15.0 \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX" -DCMAKE_INSTALL_LIBDIR=lib \
  -DENABLE_SHARED=OFF -DENABLE_STATIC=ON -DWITH_SIMD=OFF -DWITH_TURBOJPEG=OFF
cmake --build "$WORK/jpeg-build" --target install -j "$JOBS"

cmake -S "$WORK/freetype" -B "$WORK/freetype-build" -G Ninja \
  -DCMAKE_SYSTEM_NAME=iOS -DCMAKE_OSX_SYSROOT="$IOS_SYSROOT" \
  -DCMAKE_OSX_ARCHITECTURES=arm64 -DCMAKE_OSX_DEPLOYMENT_TARGET=15.0 \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX" -DCMAKE_INSTALL_LIBDIR=lib \
  -DBUILD_SHARED_LIBS=OFF -DFT_DISABLE_BZIP2=ON -DFT_DISABLE_HARFBUZZ=ON \
  -DFT_DISABLE_BROTLI=ON -DFT_DISABLE_HVF=ON \
  -DPNG_PNG_INCLUDE_DIR="$PREFIX/include" -DPNG_LIBRARY_RELEASE="$PREFIX/lib/libpng16.a" \
  -DZLIB_INCLUDE_DIR="$SDK/usr/include" -DZLIB_LIBRARY="$SDK/usr/lib/libz.tbd"
cmake --build "$WORK/freetype-build" --target install -j "$JOBS"

mkdir "$WORK/licenses"
cp "$WORK/openssl/LICENSE.txt" "$WORK/licenses/openssl.txt"
cp "$WORK/png/LICENSE" "$WORK/licenses/libpng.txt"
cp "$WORK/jpeg/LICENSE.md" "$WORK/licenses/libjpeg-turbo.md"
cp "$WORK/jpeg/README.ijg" "$WORK/licenses/libjpeg-README.ijg"
cp "$WORK/freetype/LICENSE.TXT" "$WORK/licenses/freetype.txt"
cp "$WORK/freetype/docs/FTL.TXT" "$WORK/licenses/freetype-FTL.txt"
cp "$WORK/freetype/docs/GPLv2.TXT" "$WORK/licenses/freetype-GPLv2.txt"
cp "$WORK/freetype/src/bdf/README" "$WORK/licenses/freetype-bdf.txt"
cp "$WORK/freetype/src/pcf/README" "$WORK/licenses/freetype-pcf.txt"
echo "$IOS_LABEL dependencies built in $WORK"
