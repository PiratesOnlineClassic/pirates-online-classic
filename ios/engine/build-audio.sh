#!/bin/bash
# shellcheck source-path=SCRIPTDIR
set -euo pipefail

if [ "$#" -ne 1 ]; then
  echo "Usage: $0 NEW_AUDIO_WORK_DIRECTORY" >&2; exit 2
fi
if [ -z "$1" ] || [ -e "$1" ] || [ -L "$1" ]; then
  echo "Audio work directory must be a new path: $1" >&2; exit 1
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
CC="$(xcrun --find clang)"
mkdir "$1"
WORK="$(cd "$1" && pwd -P)"
REV=34277e12e80031c7f89494ba543684bc1dd0be8f
git init -q "$WORK/source"
git -C "$WORK/source" fetch --depth 1 "${PANDA_IOS_FFMPEG_SOURCE:-https://github.com/FFmpeg/FFmpeg.git}" "$REV"
git -C "$WORK/source" checkout --detach FETCH_HEAD
[ "$(git -C "$WORK/source" rev-parse HEAD)" = "$REV" ]
mkdir "$WORK/build"
(
  cd "$WORK/build"
  "$WORK/source/configure" --prefix="$WORK/prefix" --target-os=darwin --arch=aarch64 \
    --enable-cross-compile --cc="$CC" --sysroot="$SDK" \
    --extra-cflags="-target $IOS_TRIPLE" \
    --extra-ldflags="-target $IOS_TRIPLE" \
    --disable-everything --disable-programs --disable-doc --disable-network \
    --disable-autodetect --disable-shared --enable-static --enable-pic --disable-asm \
    --disable-avdevice --disable-avfilter --disable-swscale --enable-swresample \
    --enable-decoder=mp3float --enable-demuxer=mp3 --enable-parser=mpegaudio
  make -j "$JOBS"
  make install
)
mkdir "$WORK/licenses"
cp "$WORK/source/COPYING.LGPLv2.1" "$WORK/licenses/"
cp "$WORK/source/LICENSE.md" "$WORK/licenses/"
echo "$IOS_LABEL MP3 dependencies built in $WORK"
