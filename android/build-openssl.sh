#!/usr/bin/env bash
# Build static OpenSSL 1.1.1m for one Android ABI and install libssl.a /
# libcrypto.a into a Panda thirdparty openssl/lib directory.
# Usage: build-openssl.sh NAME OPENSSL_TARGET DEST_LIB_DIR
# e.g. build-openssl.sh arm64 android-arm64 .../android-libs-arm64/openssl/lib
set -euo pipefail

NAME="$1"; TARGET="$2"; DEST="$3"
WORK="${POC_ENGINE_WORK:-$HOME/.cache/poc-android-engine}"
export ANDROID_NDK_HOME="${ANDROID_NDK_ROOT:?set ANDROID_NDK_ROOT}"
export PATH="$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/linux-x86_64/bin:$PATH"

SRC_TARBALL="$WORK/openssl-1.1.1m.tar.gz"
if [[ ! -f "$SRC_TARBALL" ]]; then
    curl -fsSL --retry 3 https://www.openssl.org/source/openssl-1.1.1m.tar.gz \
        -o "$SRC_TARBALL"
fi
BUILD="$WORK/openssl-build-$NAME"
rm -rf "$BUILD" "$WORK/openssl-install-$NAME"
mkdir -p "$WORK/extract-$NAME"
tar xzf "$SRC_TARBALL" -C "$WORK/extract-$NAME"
mv "$WORK/extract-$NAME/openssl-1.1.1m" "$BUILD"

cd "$BUILD"
./Configure "$TARGET" -D__ANDROID_API__=34 \
    --prefix="$WORK/openssl-install-$NAME" -static no-shared no-tests
# Tolerate the final apps link step failing (no libdl on some NDK setups);
# the static libraries are what Panda links.
make -j"${OPENSSL_JOBS:-8}" build_sw || true
make install_sw || true
test -f "$WORK/openssl-install-$NAME/lib/libssl.a"

mkdir -p "$DEST"
cp "$WORK/openssl-install-$NAME/lib/libssl.a" \
   "$WORK/openssl-install-$NAME/lib/libcrypto.a" "$DEST/"
echo "openssl $NAME installed to $DEST"
