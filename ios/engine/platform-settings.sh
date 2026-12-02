#!/bin/bash
# Shared globals are consumed by the sourcing build scripts.
# shellcheck disable=SC2034

IOS_TARGET="${PANDA_IOS_TARGET:-simulator}"
case "$IOS_TARGET" in
  simulator)
    IOS_LABEL=Simulator
    IOS_SYSROOT=iphonesimulator
    IOS_PYTHON_SLICE=ios-arm64_x86_64-simulator
    IOS_MACHO_PLATFORM=IOSSIMULATOR
    IOS_OPENSSL_TARGET=iossimulator-arm64-xcrun
    IOS_MIN_FLAG=-mios-simulator-version-min=15.0
    IOS_TRIPLE=arm64-apple-ios15.0-simulator
    ;;
  device)
    IOS_LABEL=Device
    IOS_SYSROOT=iphoneos
    IOS_PYTHON_SLICE=ios-arm64
    IOS_MACHO_PLATFORM=IOS
    IOS_OPENSSL_TARGET=ios64-xcrun
    IOS_MIN_FLAG=-miphoneos-version-min=15.0
    IOS_TRIPLE=arm64-apple-ios15.0
    ;;
  *)
    echo "PANDA_IOS_TARGET must be simulator or device" >&2
    exit 2
    ;;
esac
