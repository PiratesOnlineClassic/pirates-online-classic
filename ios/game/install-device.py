#!/usr/bin/env python3
"""Sign a copy of the audited unsigned device app, install it on a phone and launch it.

Requires an Apple Development signing identity and a development provisioning
profile for the bundle identifier that includes the phone. Signing in to Xcode
with an Apple ID (a free personal team works) and running any app with this
bundle identifier on the phone once creates both.
"""

import argparse
import fnmatch
import json
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from prepare import BUNDLE_ID

PROFILE_DIRS = (Path.home() / "Library/Developer/Xcode/UserData/Provisioning Profiles",
                Path.home() / "Library/MobileDevice/Provisioning Profiles")


def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, capture_output=True, **kwargs).stdout


def identities():
    output = run("security", "find-identity", "-v", "-p", "codesigning")
    return re.findall(r'\)\s+([0-9A-F]{40})\s+"(Apple Development:[^"]+)"', output)


def decode_profile(path):
    return plistlib.loads(subprocess.run(["security", "cms", "-D", "-i", str(path)],
                                         check=True, capture_output=True).stdout)


def profile_matches(profile, device):
    entitlements = profile.get("Entitlements", {})
    app_id = entitlements.get("application-identifier", "")
    team = (profile.get("TeamIdentifier") or [""])[0]
    return (fnmatch.fnmatchcase(f"{team}.{BUNDLE_ID}", app_id) and
            entitlements.get("get-task-allow") is True and
            device in profile.get("ProvisionedDevices", []))


def find_profile(device):
    candidates = []
    for folder in PROFILE_DIRS:
        for path in folder.glob("*.mobileprovision"):
            profile = decode_profile(path)
            if profile_matches(profile, device):
                candidates.append((profile["ExpirationDate"], path, profile))
    if not candidates:
        raise SystemExit(f"No development provisioning profile for {BUNDLE_ID} includes device {device}. "
                         "Sign in to Xcode, then run any app with this bundle identifier on the phone once.")
    return max(candidates, key=lambda item: item[0])[1:]


def connected_device(name):
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / "devices.json"
        run("xcrun", "devicectl", "list", "devices", "--json-output", str(output))
        devices = json.loads(output.read_text())["result"]["devices"]
    for device in devices:
        props = device.get("deviceProperties", {})
        hardware = device.get("hardwareProperties", {})
        if hardware.get("reality") != "physical" or hardware.get("platform") != "iOS":
            continue
        if name in (None, props.get("name"), hardware.get("udid"), device.get("identifier")):
            return hardware["udid"], props.get("name")
    raise SystemExit(f"No connected physical iPhone matching {name!r}")


def sign(work, identity, profile_path, profile):
    source = work / "DerivedData/Build/Products/Release-iphoneos/iOSTestbed.app"
    if "IOS_ARM64_UNSIGNED_DEPENDENCIES_OK" not in (work / "verification.log").read_text():
        raise SystemExit("Build the device app with build-device.sh first (audit log missing)")
    app = work / "Signed/iOSTestbed.app"
    if app.exists():
        shutil.rmtree(app)
    app.parent.mkdir(exist_ok=True)
    run("ditto", str(source), str(app))
    shutil.copyfile(profile_path, app / "embedded.mobileprovision")
    entitlements = app.parent / "entitlements.plist"
    entitlements.write_bytes(plistlib.dumps(profile["Entitlements"]))
    for nested in sorted((app / "Frameworks").iterdir()):
        if nested.suffix in (".framework", ".dylib"):
            run("codesign", "--force", "--sign", identity, "--timestamp=none", str(nested))
    run("codesign", "--force", "--sign", identity, "--timestamp=none",
        "--entitlements", str(entitlements), str(app))
    run("codesign", "--verify", "--deep", "--strict", str(app))
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="workspace built by build-device.sh")
    parser.add_argument("--device", help="device name or UDID (default: first connected iPhone)")
    parser.add_argument("--identity", help="signing identity hash (default: the only Apple Development identity)")
    parser.add_argument("--profile", type=Path, help="provisioning profile (default: newest matching one)")
    parser.add_argument("--no-launch", action="store_true")
    args = parser.parse_args()

    udid, name = connected_device(args.device)
    identity = args.identity
    if not identity:
        found = identities()
        if len(found) != 1:
            raise SystemExit(f"Expected one Apple Development identity, found {len(found)}; "
                             "sign in to Xcode or pass --identity")
        identity = found[0][0]
    if args.profile:
        profile_path, profile = args.profile, decode_profile(args.profile)
        if not profile_matches(profile, udid):
            raise SystemExit(f"{args.profile} does not cover {BUNDLE_ID} on {udid}")
    else:
        profile_path, profile = find_profile(udid)

    app = sign(args.work.resolve(), identity, profile_path, profile)
    print(f"Signed {app} for {name} ({udid})", flush=True)
    subprocess.run(["xcrun", "devicectl", "device", "install", "app", "--device", udid, str(app)], check=True)
    if not args.no_launch:
        subprocess.run(["xcrun", "devicectl", "device", "process", "launch", "--terminate-existing",
                        "--device", udid, BUNDLE_ID], check=True)


if __name__ == "__main__":
    sys.exit(main())
