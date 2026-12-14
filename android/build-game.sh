#!/usr/bin/env bash
# Build a signed, game-containing Android APK with Panda3D bdist_apps.
#
# Usage:
#   android/build-game.sh --abi arm64-v8a|x86_64
#                         [--server HOST] [--resources DIR]
#                         [--panda-wheel FILE]   (patched wheel; default: stock rdb.name wheel for the ABI)
#
# Defaults: server 10.0.2.2 (Android emulator -> host loopback dev server),
# resources: $POC_RESOURCES or /home/glare/dev/pirates-og/poc-resources.
# Wheels, the bundletool jar and the dev signing key live in
# ~/.cache/poc-android-classic (never in git).  Outputs land in dist/android/.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ABI="arm64-v8a"
SERVER="10.0.2.2"
RESOURCES="${POC_RESOURCES:-/home/glare/dev/pirates-og/poc-resources}"
PANDA_WHEEL=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --abi) ABI="$2"; shift 2 ;;
        --server) SERVER="$2"; shift 2 ;;
        --resources) RESOURCES="$2"; shift 2 ;;
        --panda-wheel) PANDA_WHEEL="$2"; shift 2 ;;
        *) echo "Unknown argument: $1" >&2; exit 2 ;;
    esac
done
case "$ABI" in
    arm64-v8a) WHEEL_NAME="panda3d-1.11.0-cp313-cp313-android_arm64.whl"
               WHEEL_SHA="7c72074c16224c1a9f3de8bdca10388ef5d573ae9b8bf368588d4bea1319fc03" ;;
    x86_64)    WHEEL_NAME="panda3d-1.11.0-cp313-cp313-android_x86_64.whl"
               WHEEL_SHA="98c76ea46bc44284896f4c042f0d1e7fb3b2de1ab2d921629dea3f7b4aa88d0a" ;;
    *) echo "Unsupported ABI: $ABI" >&2; exit 2 ;;
esac

SCRIPT_START="$(date +%s)"
ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-$HOME/Android/Sdk}}"
if [[ ! -d "$ANDROID_SDK_ROOT/platforms/android-36" ]]; then
    echo "Set ANDROID_SDK_ROOT to an SDK with platform android-36 installed." >&2
    exit 2
fi
if [[ -z "${JAVA_HOME:-}" ]] || ! "$JAVA_HOME/bin/java" -version 2>&1 | rg -q 'version "17\.'; then
    echo "Set JAVA_HOME to a JDK 17 installation." >&2
    exit 2
fi
export ANDROID_HOME="$ANDROID_SDK_ROOT"
export ANDROID_NDK_HOME="$ANDROID_SDK_ROOT/ndk/29.0.14206865"
export ANDROID_NDK_ROOT="$ANDROID_NDK_HOME"

CACHE="${POC_ANDROID_CACHE:-${HOME:?}/.cache/poc-android-classic}"
WHEELDIR="$CACHE/wheels"
mkdir -p "$WHEELDIR" "$ROOT/dist/android"
if [[ -n "$PANDA_WHEEL" ]]; then
    cp -f "$PANDA_WHEEL" "$WHEELDIR/$WHEEL_NAME"
    echo "Using patched Panda wheel: $PANDA_WHEEL"
else
    WHEEL="$WHEELDIR/$WHEEL_NAME"
    if [[ ! -f "$WHEEL" ]] || [[ "$(sha256sum "$WHEEL" | cut -d' ' -f1)" != "$WHEEL_SHA" ]]; then
        curl --fail --location --retry 3 "https://rdb.name/$WHEEL_NAME" -o "$WHEEL"
    fi
    echo "$WHEEL_SHA  $WHEEL" | sha256sum --check --status
fi

# Pure-Python game dependencies, resolved by bdist_apps' pip download
# against the Android wheel.  certifi's cacert.pem is assets-special-cased
# by bdist_apps and installed by the boot code for verified TLS.
REQUIREMENTS="$CACHE/requirements-game.txt"
cat > "$REQUIREMENTS" <<EOF
--find-links=$WHEELDIR
panda3d==1.11.0
requests
urllib3
certifi
charset-normalizer
idna
semidbm
EOF
export POC_ANDROID_REQUIREMENTS_PATH="$REQUIREMENTS"
export POC_ANDROID_ABIS="$ABI"

STAGE_WORK="$CACHE/game-stage-$ABI"
rm -rf "$STAGE_WORK"
python3 "$ROOT/android/prepare_game.py" "$STAGE_WORK" \
    "$RESOURCES" "$SERVER" --username android-dev
STAGE="$STAGE_WORK/stage"
cd "$STAGE"

BUILD_START="$(date +%s)"
uv run --python 3.13.15 --with-requirements "$ROOT/android/requirements-host.lock" \
    python setup.py bdist_apps
BUILD_END="$(date +%s)"

AAB_RAW="$(find "$STAGE/dist" -maxdepth 1 -name '*_android.aab' -print -quit)"
if [[ -z "$AAB_RAW" || ! -f "$AAB_RAW" ]]; then
    echo "Panda3D did not produce an Android App Bundle." >&2
    exit 1
fi
# bdist_apps ships stdlib extension libs with CPython ABI suffixes that
# Android findLibrary cannot resolve; rename them (see fixup_aab.py).
AAB="$STAGE/dist/fixed.aab"
python3 "$ROOT/android/fixup_aab.py" "$AAB_RAW" "$AAB"

BUNDLETOOL="$CACHE/bundletool-all-1.18.3.jar"
BUNDLETOOL_SHA=a099cfa1543f55593bc2ed16a70a7c67fe54b1747bb7301f37fdfd6d91028e29
if [[ ! -f "$BUNDLETOOL" ]] || [[ "$(sha256sum "$BUNDLETOOL" | cut -d' ' -f1)" != "$BUNDLETOOL_SHA" ]]; then
    curl --fail --location --retry 3 \
      https://github.com/google/bundletool/releases/download/1.18.3/bundletool-all-1.18.3.jar \
      -o "$BUNDLETOOL"
fi
echo "$BUNDLETOOL_SHA  $BUNDLETOOL" | sha256sum --check --status

KEYSTORE="$CACHE/android-dev.jks"
if [[ ! -f "$KEYSTORE" ]]; then
    "$JAVA_HOME/bin/keytool" -genkeypair -noprompt -keystore "$KEYSTORE" \
      -storepass poc-android-dev -keypass poc-android-dev \
      -alias poc-android-dev -keyalg RSA -keysize 2048 -validity 10000 \
      -dname 'CN=Pirates Online Classic Android Development,O=Local Development,C=US'
    chmod 600 "$KEYSTORE"
fi

SAFE_ABI="${ABI//-/}"
APKS="$ROOT/dist/android/pirates-online-classic-game-$ABI.apks"
APK="$ROOT/dist/android/pirates-online-classic-game-$ABI.apk"
"$JAVA_HOME/bin/java" -jar "$BUNDLETOOL" build-apks \
    --bundle "$AAB" --output "$APKS" --mode universal --overwrite \
    --ks "$KEYSTORE" --ks-key-alias poc-android-dev \
    --ks-pass pass:poc-android-dev --key-pass pass:poc-android-dev
unzip -p "$APKS" universal.apk > "$APK"
"$ANDROID_SDK_ROOT/build-tools/36.0.0/apksigner" verify --verbose "$APK"

printf 'APK=%s\nAPK_SHA256=%s\nAPK_SIZE_BYTES=%s\nABI=%s\nSERVER=%s\n' \
    "$APK" "$(sha256sum "$APK" | cut -d' ' -f1)" "$(stat -c '%s' "$APK")" "$ABI" "$SERVER"
printf 'BUILD_SECONDS=%s\nEND_TO_END_SECONDS=%s\n' \
    "$((BUILD_END - BUILD_START))" "$(( $(date +%s) - SCRIPT_START ))"
