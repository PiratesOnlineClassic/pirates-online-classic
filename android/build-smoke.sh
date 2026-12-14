#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ANDROID_DIR="$ROOT/android"
SCRIPT_START="$(date +%s)"
ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-}}"
if [[ -z "$ANDROID_SDK_ROOT" || ! -d "$ANDROID_SDK_ROOT/platforms/android-36" ]]; then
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
if [[ ! -d "$ANDROID_NDK_HOME" || ! -d "$ANDROID_SDK_ROOT/build-tools/36.0.0" ]]; then
    echo "Install Android NDK 29.0.14206865 and Build Tools 36.0.0 with sdkmanager." >&2
    exit 2
fi

POC_ANDROID_CACHE="${POC_ANDROID_CACHE:-${HOME:?}/.cache/poc-android-classic}"
ANDROID_OUT="${ANDROID_OUT:-$ROOT/dist/android}"
mkdir -p "$POC_ANDROID_CACHE/wheels" "$ANDROID_OUT"
WHEEL="$POC_ANDROID_CACHE/wheels/panda3d-1.11.0-cp313-cp313-android_arm64.whl"
WHEEL_SHA=7c72074c16224c1a9f3de8bdca10388ef5d573ae9b8bf368588d4bea1319fc03
if [[ ! -f "$WHEEL" ]] || [[ "$(sha256sum "$WHEEL" | cut -d' ' -f1)" != "$WHEEL_SHA" ]]; then
    curl --fail --location --retry 3 \
      https://rdb.name/panda3d-1.11.0-cp313-cp313-android_arm64.whl -o "$WHEEL"
fi
echo "$WHEEL_SHA  $WHEEL" | sha256sum --check --status

REQUIREMENTS="$POC_ANDROID_CACHE/requirements-smoke.txt"
printf '%s\n' "--no-index" "--find-links=$POC_ANDROID_CACHE/wheels" 'panda3d==1.11.0' > "$REQUIREMENTS"
export POC_ANDROID_REQUIREMENTS_PATH="$REQUIREMENTS"

cd "$ANDROID_DIR"
BUILD_START="$(date +%s)"
uv run --python 3.13.15 --with-requirements "$ANDROID_DIR/requirements-host.lock" \
    python setup.py bdist_apps
BUILD_END="$(date +%s)"

AAB="$ANDROID_DIR/dist/pirates_online_classic_android_smoke-0.1.0_android.aab"
if [[ ! -f "$AAB" ]]; then
    AAB="$(find "$ANDROID_DIR/dist" -maxdepth 1 -name '*_android.aab' -print -quit)"
fi
if [[ -z "$AAB" || ! -f "$AAB" ]]; then
    echo "Panda3D did not produce an Android App Bundle." >&2
    exit 1
fi

BUNDLETOOL="$POC_ANDROID_CACHE/bundletool-all-1.18.3.jar"
BUNDLETOOL_SHA=a099cfa1543f55593bc2ed16a70a7c67fe54b1747bb7301f37fdfd6d91028e29
if [[ ! -f "$BUNDLETOOL" ]] || [[ "$(sha256sum "$BUNDLETOOL" | cut -d' ' -f1)" != "$BUNDLETOOL_SHA" ]]; then
    curl --fail --location --retry 3 \
      https://github.com/google/bundletool/releases/download/1.18.3/bundletool-all-1.18.3.jar \
      -o "$BUNDLETOOL"
fi
echo "$BUNDLETOOL_SHA  $BUNDLETOOL" | sha256sum --check --status

KEYSTORE="$POC_ANDROID_CACHE/android-dev.jks"
if [[ ! -f "$KEYSTORE" ]]; then
    "$JAVA_HOME/bin/keytool" -genkeypair -noprompt -keystore "$KEYSTORE" \
      -storepass poc-android-dev -keypass poc-android-dev \
      -alias poc-android-dev -keyalg RSA -keysize 2048 -validity 10000 \
      -dname 'CN=Pirates Online Classic Android Development,O=Local Development,C=US'
    chmod 600 "$KEYSTORE"
fi

APKS="$ANDROID_OUT/pirates-online-classic-smoke.apks"
APK="$ANDROID_OUT/pirates-online-classic-smoke-arm64.apk"
"$JAVA_HOME/bin/java" -jar "$BUNDLETOOL" build-apks \
    --bundle "$AAB" --output "$APKS" --mode universal --overwrite \
    --ks "$KEYSTORE" --ks-key-alias poc-android-dev \
    --ks-pass pass:poc-android-dev --key-pass pass:poc-android-dev
unzip -p "$APKS" universal.apk > "$APK"
"$ANDROID_SDK_ROOT/build-tools/36.0.0/apksigner" verify --verbose "$APK"

printf 'APK=%s\nAPK_SIZE_BYTES=%s\nCLEAN_OR_INCREMENTAL_BUILD_SECONDS=%s\n' \
    "$APK" "$(stat -c '%s' "$APK")" "$((BUILD_END - BUILD_START))"
printf 'END_TO_END_BUILD_SECONDS=%s\n' "$(( $(date +%s) - SCRIPT_START ))"
