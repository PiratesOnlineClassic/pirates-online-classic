#!/bin/bash
# Sets up Ad Hoc signing on a CI runner:
#
#   ci-adhoc-signing.sh OUT_DIR
#
# Imports the Apple Distribution certificate (IOS_DISTRIBUTION_P12, base64, and
# IOS_DISTRIBUTION_P12_PASSWORD) into a temporary keychain, then makes an Ad Hoc
# profile with every registered iPhone through the App Store Connect API
# (ASC_ISSUER_ID, ASC_KEY_ID, ASC_PRIVATE_KEY, see adhoc_profile.py). Without the
# API key it uses a fixed profile from IOS_ADHOC_PROFILE (base64) instead.
#
# Writes OUT_DIR/identity (signing identity hash), OUT_DIR/adhoc.mobileprovision,
# OUT_DIR/profile.json ({"profileUpdated"}, 0 for a fixed profile) and
# OUT_DIR/keychain (delete it with security delete-keychain when done).
set -euo pipefail

if [ "$#" -ne 1 ]; then
  echo "Usage: $0 OUT_DIR" >&2
  exit 2
fi
OUT="$1"
HERE="$(cd "$(dirname "$0")" && pwd -P)"
mkdir -p "$OUT"

if [ -z "${IOS_DISTRIBUTION_P12:-}" ]; then
  echo "::error::Add the IOS_DISTRIBUTION_P12 and IOS_DISTRIBUTION_P12_PASSWORD secrets" >&2
  exit 1
fi
if [ -z "${ASC_PRIVATE_KEY:-}" ] && [ -z "${IOS_ADHOC_PROFILE:-}" ]; then
  echo "::error::Add the ASC_ISSUER_ID, ASC_KEY_ID and ASC_PRIVATE_KEY secrets (or a fixed IOS_ADHOC_PROFILE)" >&2
  exit 1
fi

keychain="$OUT/signing.keychain-db"
keychain_password="$(uuidgen)"
echo "$IOS_DISTRIBUTION_P12" | base64 --decode > "$OUT/distribution.p12"
security create-keychain -p "$keychain_password" "$keychain"
echo "$keychain" > "$OUT/keychain"
security set-keychain-settings -lut 21600 "$keychain"
security unlock-keychain -p "$keychain_password" "$keychain"
security import "$OUT/distribution.p12" -P "${IOS_DISTRIBUTION_P12_PASSWORD:-}" -A -f pkcs12 -k "$keychain"
rm -f "$OUT/distribution.p12"
security set-key-partition-list -S apple-tool:,apple: -k "$keychain_password" "$keychain" > /dev/null
security list-keychains -d user -s "$keychain" $(security list-keychains -d user | tr -d '"')

line="$(security find-identity -v -p codesigning "$keychain" | grep 'Apple Distribution' | head -n 1 || true)"
if [ -z "$line" ]; then
  echo "::error::IOS_DISTRIBUTION_P12 has no Apple Distribution identity" >&2
  exit 1
fi
echo "$line" | awk '{print $2}' > "$OUT/identity"
name="$(echo "$line" | sed -E 's/^[^"]*"(.*)"$/\1/')"

if [ -n "${ASC_PRIVATE_KEY:-}" ]; then
  security find-certificate -c "$name" -p "$keychain" > "$OUT/distribution.pem"
  python3 "$HERE/adhoc_profile.py" --certificate "$OUT/distribution.pem" \
    --output "$OUT/adhoc.mobileprovision" --info "$OUT/profile.json"
else
  echo "$IOS_ADHOC_PROFILE" | base64 --decode > "$OUT/adhoc.mobileprovision"
  echo '{"profileUpdated": 0}' > "$OUT/profile.json"
fi
