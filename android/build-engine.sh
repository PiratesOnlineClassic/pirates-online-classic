#!/usr/bin/env bash
# Build patched Panda3D Android wheels (arm64 + x86_64) from source.
#
# Reproduces the wheels used for the Phase 2 game APKs:
#   panda/src/androiddisplay   multitouch poc-touch-* contract, stable
#                              primary-pointer tracking, cancel semantics,
#                              POC_ANDROID_FILES_DIR before Python starts
#   panda/src/downloader       getaddrinfo flags that bionic accepts
#   panda/src/glstuff          luminance/BGRA textures upload as RGBA on ES
#   pandatool/src/deploy-stub  files-dir env + no detach abort on exit
#
# Inputs (all public, cached under ~/.cache/poc-android-engine):
#   Panda3D source at PANDA_COMMIT, thirdparty-android.tar.gz (rdb.name),
#   OpenSSL 1.1.1m source (openssl.org), patchelf 0.18.0 (GitHub release).
# Host requirements: Python 3.13, JDK 17, Android SDK platform 34 +
# NDK 29 (or edit ANDROID_NDK_ROOT / --target), 12+ cores recommended.
# Outputs: panda3d-1.11.0-cp313-cp313-android_{arm64,x86_64}.whl in
# $POC_ANDROID_CACHE/wheels (feed to build-game.sh --panda-wheel).
set -euo pipefail

PANDA_COMMIT="${PANDA_COMMIT:-ec9ea0a93a7de249efea3f41b4fdf878f5e1650b}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CACHE="${POC_ANDROID_CACHE:-${HOME:?}/.cache/poc-android-classic}"
WORK="${POC_ENGINE_WORK:-$HOME/.cache/poc-android-engine}"
SRC="$WORK/panda3d"
mkdir -p "$WORK" "$CACHE/wheels"

export ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}"
export ANDROID_HOME="$ANDROID_SDK_ROOT"
export ANDROID_NDK_ROOT="${ANDROID_NDK_ROOT:-$ANDROID_SDK_ROOT/ndk/29.0.14206865}"
if [[ -z "${JAVA_HOME:-}" ]] || ! "$JAVA_HOME/bin/java" -version 2>&1 | rg -q 'version "17\.'; then
    echo "Set JAVA_HOME to a JDK 17 installation (javac must not be >17: d8 rejects newer class files)." >&2
    exit 2
fi
PY313="$(uv python find 3.13 || true)"
if [[ -z "$PY313" ]]; then
    echo "Python 3.13 not found via uv (uv python install 3.13)." >&2
    exit 2
fi
# NDK clang must be first (makepanda invokes bare clang++/clang by name)
# and JDK 17 javac must precede any newer JDK on PATH.
export PATH="$JAVA_HOME/bin:$ANDROID_NDK_ROOT/toolchains/llvm/prebuilt/linux-x86_64/bin:$PATH"
export CXXFLAGS="${CXXFLAGS:-} -Wno-error=register"

# --- patchelf (makepanda --wheel requires it) -------------------------------
PATCHELF_DIR="$WORK/patchelf-bin"
if [[ ! -x "$PATCHELF_DIR/bin/patchelf" ]]; then
    curl -fsSL --retry 3 \
        https://github.com/NixOS/patchelf/releases/download/0.18.0/patchelf-0.18.0-x86_64.tar.gz \
        -o "$WORK/patchelf.tar.gz"
    mkdir -p "$PATCHELF_DIR"
    tar xzf "$WORK/patchelf.tar.gz" -C "$PATCHELF_DIR"
fi
export PATH="$PATCHELF_DIR/bin:$PATH"

# --- Panda source + patch ----------------------------------------------------
if [[ ! -d "$SRC/.git" ]]; then
    git clone --filter=blob:none --no-checkout \
        https://github.com/panda3d/panda3d "$SRC"
fi
git -C "$SRC" fetch -q origin "$PANDA_COMMIT" || true
git -C "$SRC" checkout -q "$PANDA_COMMIT"
git -C "$SRC" checkout -- panda/src/android panda/src/androiddisplay \
    panda/src/downloader pandatool/src/deploy-stub panda/src/glstuff || true
git -C "$SRC" apply "$ROOT/android/patches/panda3d-android-multitouch.patch"

# --- thirdparty (fix two upstream packaging bugs) ----------------------------
if [[ ! -d "$SRC/thirdparty" ]]; then
    curl -fsSL --retry 3 https://rdb.name/thirdparty-android.tar.gz \
        -o "$WORK/thirdparty-android.tar.gz"
    mkdir -p "$SRC/thirdparty"
    tar xzf "$WORK/thirdparty-android.tar.gz" -C "$SRC/thirdparty" \
        --strip-components=1
    # AppleDouble files from the macOS-created tarball break makepanda's
    # wheel dependency scan.
    find "$SRC/thirdparty" -name '._*' -delete
    # The tarball ships x86_64 OpenSSL objects in every ABI directory;
    # replace with locally built static libs for the right arch.
    for spec in "arm64 android-arm64" "x86_64 android-x86_64"; do
        set -- $spec
        ANDROID_NDK_HOME="$ANDROID_NDK_ROOT" ANDROID_NDK_ROOT="$ANDROID_NDK_ROOT" \
        "$WORK/build-openssl.sh" "$1" "$2" "$SRC/thirdparty/android-libs-$1/openssl/lib"
    done
fi

# --- build wheels --------------------------------------------------------------
for arch in arm64 x86_64; do
    "$PY313" "$SRC/makepanda/makepanda.py" --everything \
        --outputdir "$SRC/built-droid-$arch" --arch "$arch" \
        --target android-34 --threads "${MAKEPANDA_THREADS:-8}" --wheel
    cp "$SRC/panda3d-1.11.0-cp313-cp313-android_${arch}.whl" "$CACHE/wheels/"
    sha256sum "$CACHE/wheels/panda3d-1.11.0-cp313-cp313-android_${arch}.whl"
done
echo "Patched wheels in $CACHE/wheels"
