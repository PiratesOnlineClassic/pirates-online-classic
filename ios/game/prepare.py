#!/usr/bin/env python3
"""Stage a loopback-only development game app in a new external workspace."""

import argparse
import hashlib
import json
import plistlib
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BUNDLE_ID = "org.piratesonlineclassic.iosdev"
MODULES = ("core", "interrogatedb", "direct", "physics", "fx")
LIBS = ("p3dtool", "p3prc", "p3interrogatedb", "pandaexpress", "panda",
        "p3direct", "pandaphysics", "pandafx", "pandagles2", "p3openal_audio")
DEPS = ("requests", "urllib3", "idna", "certifi", "charset_normalizer", "semidbm")
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", ".git")
USERNAMES = {"simulator": "ios-simulator-smoke", "device": "ios-device-dev"}
LIVE_WEBSITE = "https://www.piratesclassic.online"
APP_NAME = "Pirates Online Classic"
APP_VERSION = "1.0.0"


def panda_modules_shim():
    # Mirrors the engine's generated shim: legacy game code expects
    # pandac.PandaModules to re-export every binding module, not just core.
    imports = "".join(f"from panda3d.{module} import *\n"
                      for module in MODULES if module != "interrogatedb")
    return imports + """from direct.showbase import DConfig


def get_config_showbase():
    return DConfig


def get_config_express():
    return DConfig


getConfigShowbase = get_config_showbase
getConfigExpress = get_config_express
"""


def server_host(value):
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", value):
        raise ValueError(f"Invalid game server host: {value!r}")
    return value


def ignore_game_files(directory, names):
    ignored = set(IGNORE(directory, names))
    ignored.update(name for name in names if (Path(directory) / name).is_symlink())
    return ignored


def release_env_value(name):
    for line in (REPO / "build/release.env").read_text().splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip()
    raise ValueError(f"build/release.env has no {name}")


def live_config(name, text):
    """Release settings (the dev.prc slot holds build/release.prc, as on desktop) on GLES2."""
    if name == "dev.prc":
        text = re.sub(r"(?m)^icon-filename .*\n", "", (REPO / "build/release.prc").read_text())
    text = re.sub(r"(?m)^verify-ssl[ \t]+0[ \t]*$", "verify-ssl 1", text)
    return re.sub(r"(?m)^load-display[ \t]+pandagl[ \t]*$", "load-display pandagles2", text)


def developer_config(text):
    text = re.sub(r"(?m)^want-dev[ \t]+#f[ \t]*$", "want-dev #t", text)
    text = re.sub(r"(?m)^verify-ssl[ \t]+0[ \t]*$", "verify-ssl 1", text)
    return re.sub(r"(?m)^load-display[ \t]+pandagl[ \t]*$", "load-display pandagles2", text)


def check_engine(engine, framework, target="simulator"):
    cache = (engine / target / "CMakeCache.txt").read_text()
    sysroot = "iphonesimulator" if target == "simulator" else "iphoneos"
    if f"CMAKE_OSX_SYSROOT:STRING={sysroot}" not in cache:
        raise ValueError(f"Engine is not an {sysroot} build")
    for feature in ("OPENSSL", "JPEG", "PNG", "FREETYPE", "GLES2", "EAGL"):
        if f"HAVE_{feature}:BOOL=ON" not in cache:
            raise ValueError(f"Engine lacks HAVE_{feature}=ON")
    if "PANDA_IOS_STRICT_TLS=1" not in cache:
        raise ValueError("Engine lacks the strict TLS build option")
    renderer = (engine / "source/panda/src/glstuff/glGraphicsStateGuardian_src.cxx").read_text()
    if not re.search(r'_supports_bgr\s*=\s*has_extension\("GL_EXT_texture_format_BGRA8888"\)\s*;',
                     renderer):
        raise ValueError("Engine is missing the verified APPLE BGRA texture upload fix")
    pointer = (engine / "source/panda/src/device/inputDevice.cxx").read_text()
    if not (re.search(r'(?m)^\s*_pointers\[id\]\s*=\s*data\s*;', pointer) and
            re.search(r'(?m)^\s*pointer\.set_pressure\(0\.0\);\s*'
                      r'^\s*pointer\.set_phase\(PointerPhase::ended\);', pointer)):
        raise ValueError("Engine is missing the pointer event fixes")
    pointer_data = (engine / "source/panda/src/putil/pointerData.h").read_text()
    if not (re.search(r"PUBLISHED:(?:(?!public:|protected:).)*?"
                      r"INLINE double get_x\(\) const;\s*"
                      r"INLINE double get_y\(\) const;\s*"
                      r"INLINE bool get_in_window\(\) const;", pointer_data, re.S) and
            "pointer.set_in_window(false);" in pointer):
        raise ValueError("Engine is missing the PointerData getX/getY/getInWindow compatibility fix; rebuild the engine")
    touch = (engine / "source/panda/src/eagldisplay/eaglGraphicsWindow.mm").read_text()
    if not all(marker in touch for marker in (
            '"poc-touch-begin"', '"poc-touch-cancel"',
            "UIApplicationWillResignActiveNotification")):
        raise ValueError("Engine is missing the EAGL multitouch/focus cancellation fixes; rebuild the engine")
    direct = (engine / target / "direct/distributed/DistributedObject.py").read_text()
    if len(re.findall(r"(?m)^[ \t]*len = p\.rawUnpackUint16\(\)[ \t]*//[ \t]*4[ \t]*$", direct)) != 1:
        raise ValueError("Engine Direct package is missing the Python 3 auto-interest fix; rebuild the engine")
    selection = (engine / target / "direct/directtools/DirectSelection.py").read_text()
    if re.search(r"(?m)^[ \t]*(?:el)?if direct:", selection) or "if base.direct:" not in selection:
        raise ValueError("Engine Direct package is missing the DirectSelection base.direct fix; rebuild the engine")
    slice_name = "ios-arm64_x86_64-simulator" if target == "simulator" else "ios-arm64"
    binary = framework / slice_name / "Python.framework/Python"
    expected = (engine / "python-link/python.sha256").read_text().strip()
    if hashlib.sha256(binary.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Engine and testbed use different Python {target} binaries")


def check_dependencies(deps):
    for name in DEPS:
        if not (deps / name / "__init__.py").is_file():
            raise ValueError(f"Missing real Python package: {name}")
    if (deps / "requests.py").exists():
        raise ValueError("A requests.py stub is not a requests package")
    for path in deps.rglob("*"):
        if path.is_symlink() or path.suffix in (".so", ".dylib", ".pyd"):
            raise ValueError(f"Dependencies must be pure Python, without symlinks: {path}")


def stage_audio(build, libs, prc):
    if "HAVE_FFMPEG:BOOL=ON" not in (build / "CMakeCache.txt").read_text():
        return
    for suffix in (".1.11.dylib", ".dylib"):
        name = f"libp3ffmpeg{suffix}"
        shutil.copyfile(build / "lib" / name, libs / name)
    prefix = "plugin-path $THIS_PRC_DIR/../../../../Frameworks\n"
    text = prc.read_text()
    if not text.startswith(prefix):
        raise ValueError("Missing simulator plugin path")
    prc.write_text(prefix + "load-audio-type mp3 p3ffmpeg\n" + text[len(prefix):])


def unsigned_helper(text):
    original = ('    echo "Signing framework as $EXPANDED_CODE_SIGN_IDENTITY_NAME '
                '($EXPANDED_CODE_SIGN_IDENTITY)..."\n'
                '    /usr/bin/codesign --force --sign "$EXPANDED_CODE_SIGN_IDENTITY" '
                '${OTHER_CODE_SIGN_FLAGS:-} -o runtime --timestamp=none '
                '--preserve-metadata=identifier,entitlements,flags '
                '--generate-entitlement-der "$CODESIGNING_FOLDER_PATH/$FRAMEWORK_FOLDER"')
    replacement = ('    if [ "${CODE_SIGNING_ALLOWED:-}" != "NO" ]; then\n'
                   '        echo "Unsigned device packaging requires CODE_SIGNING_ALLOWED=NO" >&2\n'
                   '        exit 1\n'
                   '    fi\n'
                   '    echo "Leaving $FRAMEWORK_FOLDER unsigned (compile-only device artifact)"')
    if text.count(original) != 1 or text.count("codesign") != 1:
        raise ValueError("Unexpected CPython framework signing helper")
    return text.replace(original, replacement)


def project_script(text, target):
    old = r"install_python Python.xcframework app app_packages\n"
    if text.count(old) != 1:
        raise ValueError("Unexpected CPython testbed project format")
    copy = (r'mkdir -p \"$CODESIGNING_FOLDER_PATH/Frameworks\"\n'
            r'for lib in \"$PROJECT_DIR\"/engine-libs/*.dylib; do\n'
            r'  cp \"$lib\" \"$CODESIGNING_FOLDER_PATH/Frameworks/\"\n')
    if target == "simulator":
        copy += r'  codesign --force --sign - --timestamp=none \"$CODESIGNING_FOLDER_PATH/Frameworks/$(basename \"$lib\")\"\n'
    else:
        if "codesign" in text:
            raise ValueError("Unexpected signing command in CPython testbed project")
        original = r"source $PROJECT_DIR/Python.xcframework/build/utils.sh\n"
        replacement = (r'if [ \"$CODE_SIGNING_ALLOWED\" != NO ]; then echo '
                       r"'Unsigned device build requires CODE_SIGNING_ALLOWED=NO' >&2; exit 1; fi\n"
                       r'source \"$PROJECT_DIR/utils-unsigned.sh\"\n')
        if text.count(original) != 1:
            raise ValueError("Unexpected CPython testbed helper reference")
        text = text.replace(original, replacement)
    text = text.replace(old, old + copy + r'done\n')
    setting = "PRODUCT_BUNDLE_IDENTIFIER = org.python.iOSTestbed;"
    if text.count(setting) != 2:
        raise ValueError("Unexpected CPython testbed bundle identifier settings")
    return text.replace(setting, f"PRODUCT_BUNDLE_IDENTIFIER = {BUNDLE_ID};")


def app_version(value):
    if not re.fullmatch(r"\d{1,4}(\.\d{1,4}){0,2}", value):
        raise ValueError(f"Invalid app version: {value!r}")
    return value


def stage_app_icon(app):
    """Fill the template's empty AppIcon set with the opaque 1024px game icon."""
    icons = app / "Assets.xcassets/AppIcon.appiconset"
    contents = icons / "Contents.json"
    data = json.loads(contents.read_text())
    if len(data.get("images", [])) != 1 or data["images"][0].get("size") != "1024x1024":
        raise ValueError("Unexpected CPython testbed AppIcon set")
    shutil.copyfile(HERE / "AppIcon.png", icons / "AppIcon.png")
    data["images"][0]["filename"] = "AppIcon.png"
    contents.write_text(json.dumps(data, indent=2) + "\n")


def stage(work, framework, template, engine, resources, deps, target="simulator", server="127.0.0.1",
          live=False, version=APP_VERSION):
    server = server_host(server)
    version = app_version(version)
    if work.exists() or work.is_symlink():
        raise ValueError("Build workspace must be a new path")
    work = work.resolve()
    framework, template, engine, resources, deps = (
        path.resolve() for path in (framework, template, engine, resources, deps)
    )
    if work == REPO or REPO in work.parents:
        raise ValueError("Build workspace must be outside the game worktree")
    for phase in ("phase_2", "phase_3", "phase_4", "phase_5"):
        if not (resources / phase).is_dir():
            raise ValueError(f"Missing expanded resource directory: {phase}")
    check_engine(engine, framework, target)
    check_dependencies(deps)
    if not (template / "iOSTestbed.xcodeproj/project.pbxproj").is_file():
        raise ValueError("Missing official CPython testbed project")
    if not (framework / "build/utils.sh").is_file():
        raise ValueError("Missing CPython XCframework build utilities")

    shutil.copytree(template, work, ignore=shutil.ignore_patterns(
        "Python.xcframework", "DerivedData", "__pycache__", "*.pyc", ".git", ".DS_Store"))
    (work / "Python.xcframework").symlink_to(framework, target_is_directory=True)
    project = work / "iOSTestbed.xcodeproj/project.pbxproj"
    project.write_text(project_script(project.read_text(), target))
    if target == "device":
        helper = unsigned_helper((framework / "build/utils.sh").read_text())
        (work / "utils-unsigned.sh").write_text(helper)
    app = work / "iOSTestbed"
    shutil.copy2(HERE / "AppDelegate.m", app / "AppDelegate.m")
    shutil.copy2(HERE / "IOSKeyboard.inc", app / "IOSKeyboard.inc")
    shutil.copy2(HERE / "IOSLogin.inc", app / "IOSLogin.inc")
    stage_app_icon(app)
    plist = app / "iOSTestbed-Info.plist"
    with plist.open("rb") as stream:
        data = plistlib.load(stream)
    data["CFBundleIdentifier"] = BUNDLE_ID
    if live:
        data["CFBundleDisplayName"] = APP_NAME
        data["CFBundleShortVersionString"] = version
        data["CFBundleVersion"] = version
    else:
        data["NSLocalNetworkUsageDescription"] = "Connects to your development game server on the local network."
    with plist.open("wb") as stream:
        plistlib.dump(data, stream, sort_keys=False)

    game = app / "app/game"
    (game / "config").mkdir(parents=True)
    for name in ("general.prc", "dev.prc", "performance.prc"):
        text = (REPO / "config" / name).read_text()
        (game / "config" / name).write_text(live_config(name, text) if live else developer_config(text))
    if live:
        shutil.copy2(REPO / "build/release.env", game / "config/release.env")
    (game / "build").mkdir()
    shutil.copy2(REPO / "build/client_main.py", game / "build/client_main.py")
    for name in ("pirates", "otp", "libotp", "libpirates"):
        shutil.copytree(REPO / name, game / name, ignore=ignore_game_files)
    (game / "astron").mkdir()
    shutil.copytree(REPO / "astron/dclass", game / "astron/dclass", ignore=IGNORE)
    for phase in ("phase_2", "phase_3", "phase_4", "phase_5"):
        shutil.copytree(resources / phase, app / "app/resources" / phase, ignore=IGNORE)
    shutil.copy2(HERE / "ios_game_boot.py", app / "app/ios_game_boot.py")
    shutil.copy2(HERE / "ios_game_lifecycle.py", app / "app/ios_game_lifecycle.py")
    shutil.copy2(HERE / "ios_game_keyboard.py", app / "app/ios_game_keyboard.py")
    shutil.copy2(HERE / "ios_game_log.py", app / "app/ios_game_log.py")
    shutil.copy2(HERE / "ios_game_uikit.py", app / "app/ios_game_uikit.py")
    shutil.copy2(HERE / "ios_game_login.py", app / "app/ios_game_login.py")
    if live:
        client = {"server": server, "website": LIVE_WEBSITE, "version": version}
    else:
        client = {"server": server, "username": USERNAMES[target]}
    (game / "ios_client.json").write_text(json.dumps(client))

    package_dir = app / "app_packages"
    for name in DEPS:
        shutil.copytree(deps / name, package_dir / name, ignore=IGNORE)
    for metadata in deps.glob("*.dist-info"):
        distribution = metadata.name.split("-", 1)[0].lower().replace("-", "_")
        if distribution in DEPS:
            shutil.copytree(metadata, package_dir / metadata.name, ignore=IGNORE)
    build = engine / target
    shutil.copytree(build / "direct", package_dir / "direct", ignore=IGNORE)
    panda = package_dir / "panda3d"
    panda.mkdir()
    for name in ("__init__.py", "dtoolconfig.py"):
        shutil.copy2(build / "panda3d" / name, panda / name)
    for module in MODULES:
        shutil.copyfile(build / "panda3d" / f"{module}.so", panda / f"{module}.so")
    shutil.copytree(build / "etc", panda / "etc", ignore=IGNORE)
    prc = panda / "etc/panda3d/20_panda.prc"
    prc.write_text("plugin-path $THIS_PRC_DIR/../../../../Frameworks\n" + prc.read_text())
    pandac = package_dir / "pandac"
    pandac.mkdir()
    (pandac / "__init__.py").write_text("")
    (pandac / "PandaModules.py").write_text(panda_modules_shim())
    libs = work / "engine-libs"
    libs.mkdir()
    for lib in LIBS:
        shutil.copyfile(build / "lib" / f"lib{lib}.1.11.dylib", libs / f"lib{lib}.1.11.dylib")
    for lib in ("pandagles2", "p3openal_audio"):
        shutil.copyfile(build / "lib" / f"lib{lib}.dylib", libs / f"lib{lib}.dylib")
    stage_audio(build, libs, prc)
    print(f"Staged {target}-only {'live' if live else 'development'} app in {work}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("simulator", "device"), default="simulator")
    parser.add_argument("--server", default=None,
                        help="game server host the app connects to (default: 127.0.0.1, or the "
                             "release server with --live)")
    parser.add_argument("--live", action="store_true",
                        help="release settings; players sign in with their website account")
    parser.add_argument("--version", default=APP_VERSION, help="app version, for --live update checks")
    for arg in ("work", "framework", "template", "engine", "resources", "deps"):
        parser.add_argument(arg, type=lambda value: Path(value).expanduser().absolute())
    args = parser.parse_args()
    try:
        stage(args.work, args.framework, args.template, args.engine, args.resources, args.deps,
              args.target, args.server or (release_env_value("POC_GAMESERVER") if args.live else "127.0.0.1"),
              args.live, args.version)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Cannot prepare simulator game: {error}\n")


if __name__ == "__main__":
    main()
