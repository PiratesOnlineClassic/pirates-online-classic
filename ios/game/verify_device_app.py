#!/usr/bin/env python3
"""Audit an unsigned compile-only iPhoneOS application and its packaged inputs."""

import argparse
import hashlib
import plistlib
import re
import subprocess
from pathlib import Path

from prepare import MODULES


def require(condition, message):
    if not condition:
        raise ValueError(message)


def command(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.digest()


def verify(work):
    app = work / "DerivedData/Build/Products/Release-iphoneos/iOSTestbed.app"
    sdk = Path(command("xcrun", "--sdk", "iphoneos", "--show-sdk-path").strip())
    info = plistlib.loads((app / "Info.plist").read_bytes())
    require(info.get("CFBundleSupportedPlatforms") == ["iPhoneOS"] and
            info.get("DTPlatformName") == "iphoneos", "Not an iPhoneOS app")
    executable = app / info["CFBundleExecutable"]
    require(executable.is_file(), "Missing application executable")
    require(not list(app.rglob("_CodeSignature")), "App contains a code signature")
    require(not list(app.rglob("embedded.mobileprovision")), "App contains a provisioning profile")

    def rpaths(binary):
        lines = command("otool", "-l", str(binary)).splitlines()
        return [lines[i + 2].strip().removeprefix("path ").split(" (offset")[0]
                for i, line in enumerate(lines) if line.strip() == "cmd LC_RPATH"]

    def expand(path, loader):
        return Path(path.replace("@loader_path", str(loader.parent)).replace(
            "@executable_path", str(app)))

    def resolve_system(path):
        candidate = sdk / path.lstrip("/")
        options = [candidate, candidate.with_suffix(".tbd"), Path(str(candidate) + ".tbd")]
        return next((option for option in options if option.exists()), None)

    magic = {bytes.fromhex(value) for value in (
        "cffaedfe", "feedfacf", "cefaedfe", "feedface",
        "cafebabe", "bebafeca", "cafebabf", "bfbafeca",
    )}
    native = []
    for path in app.rglob("*"):
        if path.is_file():
            with path.open("rb") as stream:
                if stream.read(4) in magic:
                    native.append(path)
    require(executable in native, "Application executable is not Mach-O")
    executable_paths = rpaths(executable)
    for binary in sorted(native):
        arches = command("xcrun", "lipo", "-archs", str(binary)).strip().split()
        platform = command("xcrun", "vtool", "-arch", "arm64", "-show-build", str(binary))
        require(arches == ["arm64"] and re.search(r"^\s*platform IOS$", platform, re.MULTILINE),
                f"Non-iPhoneOS arm64 binary: {binary}")
        signature = subprocess.run(["codesign", "-dv", str(binary)], capture_output=True, text=True)
        require(signature.returncode != 0 and "not signed at all" in signature.stderr,
                f"Binary is not unsigned: {binary}")
        own_ids = command("otool", "-D", str(binary)).splitlines()[1:]
        paths = ([expand(value, binary) for value in rpaths(binary)] +
                 [expand(value, executable) for value in executable_paths])
        for line in command("otool", "-L", str(binary)).splitlines()[1:]:
            dependency = line.strip().split(" (compatibility")[0]
            if dependency in own_ids:
                continue
            if dependency.startswith(("/System/Library/", "/usr/lib/")):
                resolved = resolve_system(dependency)
            elif dependency.startswith("@rpath/"):
                relative = dependency.removeprefix("@rpath/")
                resolved = next((base / relative for base in paths if (base / relative).is_file()), None)
            elif dependency.startswith(("@loader_path/", "@executable_path/")):
                candidate = expand(dependency, binary)
                resolved = candidate if candidate.is_file() else None
            else:
                resolved = None
            require(resolved is not None, f"Unresolved dependency {dependency} in {binary}")
            if not dependency.startswith(("/System/Library/", "/usr/lib/")):
                require(resolved.resolve().is_relative_to(app.resolve()), f"External dependency: {resolved}")
        print("IOS_ARM64_UNSIGNED_DEPENDENCIES_OK", binary.relative_to(app), flush=True)
    markers = list(app.rglob("*.fwork"))
    for marker in markers:
        target = app / marker.read_text().strip()
        require(target in native and target.resolve().is_relative_to(app.resolve()),
                f"Invalid extension marker: {marker}")
        origin = target.with_name(target.name + ".origin")
        require(app / origin.read_text().strip() == marker, f"Invalid extension origin: {origin}")
        framework_info = plistlib.loads((target.parent / "Info.plist").read_bytes())
        require(framework_info["CFBundleExecutable"] == target.name, f"Invalid framework: {target}")
    for name in MODULES:
        original = work / f"iOSTestbed/app_packages/panda3d/{name}.so"
        packaged = app / f"Frameworks/panda3d.{name}.framework/panda3d.{name}"
        require(digest(original) == digest(packaged), f"Panda extension mismatch: {name}")
    require(digest(work / "Python.xcframework/ios-arm64/Python.framework/Python") ==
            digest(app / "Frameworks/Python.framework/Python"), "Python framework mismatch")
    for original in (work / "engine-libs").glob("*.dylib"):
        require(digest(original) == digest(app / "Frameworks" / original.name),
                f"Engine library mismatch: {original.name}")
    for folder in ("app/game", "app/resources"):
        source = work / "iOSTestbed" / folder
        files = [path for path in source.rglob("*") if path.is_file()]
        for path in files:
            target = app / folder / path.relative_to(source)
            require(target.is_file() and digest(path) == digest(target), f"Asset mismatch: {path}")
        print("PACKAGED_CONTENT_BYTE_IDENTICAL", folder, len(files), flush=True)
    require(not list(app.rglob("*.so")), "Unconverted extension modules remain")
    require((app / "app_packages/requests/__init__.py").is_file() and
            not (app / "app_packages/requests.py").exists(), "Missing genuine requests package")
    require((app / "app/ios_game_lifecycle.py").is_file(), "Missing lifecycle module")
    print("UNSIGNED_DEVICE_APP_VERIFIED", len(native), "native binaries", len(markers), "extension markers")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    try:
        verify(args.work.expanduser().resolve())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Device app verification failed: {error}\n")


if __name__ == "__main__":
    main()
