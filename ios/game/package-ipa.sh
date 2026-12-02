#!/bin/bash
# Signs a built device app with a provisioning profile and packages it as an .ipa.
#
#   package-ipa.sh APP PROFILE.mobileprovision "SIGNING IDENTITY" OUT.ipa
#
# The entitlements come from the profile itself, so an Ad Hoc profile gives a
# distributable build (no get-task-allow) and a development one a debuggable build.
set -euo pipefail

if [ "$#" -ne 4 ]; then
  echo "Usage: $0 APP PROFILE.mobileprovision IDENTITY OUT.ipa" >&2
  exit 2
fi
APP="$(cd "$1" && pwd -P)"
PROFILE="$2"
IDENTITY="$3"
OUT="$4"
if [ -e "$OUT" ]; then
  echo "Output already exists: $OUT" >&2; exit 1
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
security cms -D -i "$PROFILE" > "$STAGE/profile.plist"
/usr/libexec/PlistBuddy -x -c "Print :Entitlements" "$STAGE/profile.plist" > "$STAGE/entitlements.plist"
TEAM="$(/usr/libexec/PlistBuddy -c "Print :TeamIdentifier:0" "$STAGE/profile.plist")"
PROFILE_APP_ID="$(/usr/libexec/PlistBuddy -c "Print :application-identifier" "$STAGE/entitlements.plist")"
BUNDLE_ID="$(/usr/libexec/PlistBuddy -c "Print :CFBundleIdentifier" "$APP/Info.plist")"
if [ "$PROFILE_APP_ID" != "$TEAM.$BUNDLE_ID" ] && [ "$PROFILE_APP_ID" != "$TEAM.*" ]; then
  echo "Profile is for $PROFILE_APP_ID, not $TEAM.$BUNDLE_ID" >&2; exit 1
fi

mkdir "$STAGE/Payload"
ditto "$APP" "$STAGE/Payload/$(basename "$APP")"
TARGET="$STAGE/Payload/$(basename "$APP")"
rm -rf "$TARGET/_CodeSignature"
cp "$PROFILE" "$TARGET/embedded.mobileprovision"

sign() {
  codesign --force --sign "$IDENTITY" --timestamp=none "$@"
}
find "$TARGET/Frameworks" -maxdepth 1 -name '*.dylib' -print0 | while IFS= read -r -d '' lib; do sign "$lib"; done
find "$TARGET/Frameworks" -maxdepth 1 -name '*.framework' -print0 | while IFS= read -r -d '' framework; do
  sign "$framework"
done
sign --entitlements "$STAGE/entitlements.plist" --generate-entitlement-der "$TARGET"
codesign --verify --deep --strict "$TARGET"

mkdir -p "$(dirname "$OUT")"
OUT="$(cd "$(dirname "$OUT")" && pwd -P)/$(basename "$OUT")"
(cd "$STAGE" && zip -qry "$OUT" Payload)
echo "Packaged $OUT for $TEAM.$BUNDLE_ID"
