#!/usr/bin/env python3
"""Compile and execute a synthetic InputDevice regression on iOS Simulator."""

import argparse
import os
import re
import shlex
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path, help="Engine workspace from build-simulator.sh")
    parser.add_argument("python", type=Path, help="The same Python.xcframework used for the build")
    parser.add_argument("simulator", help="Dedicated booted simulator UUID")
    parser.add_argument("work", type=Path,
                        help="New probe directory outside the checkout or inside the engine workspace")
    parser.add_argument("--eagl", action="store_true",
                        help="Test native EAGL multitouch queue, release and lifecycle handling")
    args = parser.parse_args()
    if args.work.expanduser().exists() or args.work.expanduser().is_symlink():
        parser.error("Probe directory must be a new path")
    work = args.work.expanduser().resolve()
    engine = args.engine.expanduser().resolve()
    if (work == REPO or REPO in work.parents) and engine not in work.parents:
        parser.error("Probe directory in the game worktree must be inside the engine workspace")
    build = engine / "simulator"
    frameworks = args.python.expanduser().resolve() / "ios-arm64_x86_64-simulator"
    python_binary = frameworks / "Python.framework/Python"
    fingerprint = engine / "python-link/python.sha256"
    if not python_binary.is_file() or not fingerprint.is_file():
        parser.error("Missing simulator Python binary or engine Python fingerprint")
    os.environ.setdefault("DEVELOPER_DIR", "/Applications/Xcode.app/Contents/Developer")
    digest = subprocess.check_output(
        ["shasum", "-a", "256", str(python_binary)], text=True
    ).split()[0]
    if digest != fingerprint.read_text().strip():
        parser.error("Python binary does not match the engine build fingerprint")
    libs = build / "lib"
    for binary in (python_binary, libs / "libpanda.1.11.dylib"):
        platform = subprocess.check_output(
            ["xcrun", "vtool", "-arch", "arm64", "-show-build", str(binary)], text=True
        )
        if not re.search(r"^\s*platform IOSSIMULATOR$", platform, re.MULTILINE):
            parser.error(f"Not an arm64 iOS Simulator binary: {binary}")
    commands = subprocess.check_output(
        ["ninja", "-t", "commands"], cwd=build, text=True
    )
    component = "p3eagldisplay.dir/eaglGraphicsWindow.mm.o" if args.eagl else "panda/src/device"
    command = next((line for line in commands.splitlines() if component in line), None)
    if command is None:
        parser.error("Could not find Panda's device compile command")
    includes = [part for part in shlex.split(command) if part.startswith("-I")]
    sdk = subprocess.check_output(
        ["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"], text=True
    ).strip()
    work.mkdir(parents=True)
    executable = work / ("eagl-touch-events" if args.eagl else "pointer-events")
    compile_command = [
        "xcrun", "clang++", "-target", "arm64-apple-ios15.0-simulator",
        "-isysroot", sdk, "-std=c++11", "-DNDEBUG", "-fno-rtti", *includes,
        str(HERE / "smoke/pointer_events.cxx"), "-L" + str(libs),
        "-lpanda.1.11", "-lpandaexpress.1.11", "-lp3prc.1.11", "-lp3dtool.1.11",
        "-Wl,-rpath," + str(libs), "-Wl,-rpath," + str(frameworks),
        "-o", str(executable),
    ]
    if args.eagl:
        # EAGL classes are hidden inside the plugin; link its actual engine
        # objects into this probe rather than copying the touch implementation.
        link = next((line for line in commands.splitlines()
                     if " -dynamiclib " in line and " -o lib/libpandagles2.1.11.0.dylib" in line), None)
        if link is None:
            parser.error("Could not find Panda's GLES plugin link command")
        parts = shlex.split(link)
        if parts[:2] != [":", "&&"] or parts[-2:] != ["&&", ":"]:
            parser.error("Unexpected GLES link command wrapper")
        parts = iter(parts[2:-2])
        compile_command = []
        for part in parts:
            if part == "-dynamiclib":
                continue
            if part in ("-compatibility_version", "-current_version", "-install_name", "-o"):
                next(parts)
                continue
            if part.endswith((".o", ".dylib")) and not Path(part).is_absolute():
                part = str(build / part)
            compile_command.append(part)
        compile_command += [
            "-std=c++11", "-fobjc-arc", "-fno-rtti",
            "-I" + str(engine / "source/panda/src/eagldisplay"), *includes,
            str(HERE / "smoke/eagl_touch_events.mm"),
            "-Wl,-rpath," + str(libs), "-Wl,-rpath," + str(frameworks),
            "-o", str(executable),
        ]
    compile_env = os.environ.copy()
    compile_env["TMPDIR"] = str(work)
    (work / "compile-command.txt").write_text(
        f"TMPDIR={shlex.quote(str(work))} {shlex.join(compile_command)}\n"
    )
    subprocess.run(compile_command, check=True, env=compile_env)
    result = subprocess.run(
        ["xcrun", "simctl", "spawn", "--standalone", args.simulator, str(executable)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    (work / "probe.log").write_text(result.stdout)
    print(result.stdout, end="", flush=True)
    result.check_returncode()


if __name__ == "__main__":
    main()
