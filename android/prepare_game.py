#!/usr/bin/env python3
"""Stage the real game for Panda3D ``bdist_apps`` Android packaging.

Creates a fresh external staging tree (never inside the repo) that
``android/build-game.sh`` feeds to ``setup.py bdist_apps`` from:

- the original game Python packages (symlinked from this checkout),
- transformed prc configuration (GLES2 display, strict TLS, no Discord RPC),
- the legally obtained expanded resource tree (symlink, kept outside git),
- the Android boot entry point and packaged client config naming the
  isolated development server to connect to.

Usage: prepare_game.py WORK_DIR RESOURCES_DIR SERVER_HOST [USERNAME]
"""

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent


def transform_general(text):
    # GLES2 renderer (pandagl does not exist on Android), landscape
    # fullscreen, verified TLS, no Discord rich presence on mobile.
    text = re.sub(r"(?m)^load-display[ \t]+pandagl[ \t]*$",
                  "load-display pandagles2", text)
    text = re.sub(r"(?m)^verify-ssl[ \t]+0[ \t]*$", "verify-ssl 1", text)
    text = re.sub(r"(?m)^want-discord-rich-presence[ \t]+#t[ \t]*$",
                  "want-discord-rich-presence #f", text)
    text = re.sub(r"(?m)^fullscreen[ \t]+#f[ \t]*$", "fullscreen #t", text)
    # Development builds spawn new avatars directly in the world (Port
    # Royal) instead of forcing the tutorial island; the tutorial itself
    # is unchanged and reachable with the stock config.
    text = re.sub(r"(?m)^skip-tutorial[ \t]+#f[ \t]*$",
                  "skip-tutorial #t", text)
    text = re.sub(r"(?m)^force-tutorial[ \t]+#t[ \t]*$",
                  "force-tutorial #f", text)
    # The Android surface supplies the real size; keep a sane hint anyway.
    if not re.search(r"(?m)^win-size[ \t]", text):
        text += "\nwin-size 1280 720\n"
    return text


def transform_dev(text):
    # Developer config for the isolated server: dev access enables magic
    # words on the developer account; production settings stay untouched.
    # dev.prc loads after general.prc, so tutorial skipping must be set
    # here as well or it would be overridden back.
    text = re.sub(r"(?m)^skip-tutorial[ \t]+#f[ \t]*$",
                  "skip-tutorial #t", text)
    text = re.sub(r"(?m)^force-tutorial[ \t]+#t[ \t]*$",
                  "force-tutorial #f", text)
    text = re.sub(r"(?m)^want-dev[ \t]+#f[ \t]*$", "want-dev #t", text)
    text = re.sub(r"(?m)^want-dev-access[ \t]+#f[ \t]*$",
                  "want-dev-access #t", text)
    text = re.sub(r"(?m)^verify-ssl[ \t]+0[ \t]*$", "verify-ssl 1", text)
    return text


def link(src, dst):
    dst.symlink_to(src.resolve(), target_is_directory=src.is_dir())


def dc_modules():
    """Game modules the .dc files import classes from.

    FreezeTool cannot see these (the DC parser imports them by name at
    runtime), so staging emits the list for setup.py's include_modules.
    """
    modules = set()

    def have_module(dotted):
        path = REPO.joinpath(*dotted.split("."))
        return path.with_suffix(".py").exists() or \
            (path / "__init__.py").exists()

    for name in ("pirates.dc", "otp.dc"):
        text = (REPO / "astron/dclass" / name).read_text()
        for match in re.finditer(
                r"(?m)^from\s+([\w.]+)\s+import\s+([^\n]+)", text):
            package, names = match.groups()
            for item in names.split(","):
                item = item.strip()
                if not item:
                    continue
                if item == "*":
                    if have_module(package):
                        modules.add(package)
                    continue
                symbol, _, components = item.partition("/")
                # The DC parser also looks up <symbol>OV / <symbol>AI /
                # <symbol>UD modules for the named components.
                suffixes = [""] + [c for c in components.split("/") if c]
                for suffix in suffixes:
                    candidate = "%s.%s%s" % (package, symbol, suffix)
                    if have_module(candidate):
                        modules.add(candidate)
                if not any(have_module("%s.%s%s" % (package, symbol, s))
                           for s in suffixes) and have_module(package):
                    modules.add(package)
    # World data files are imported by name at runtime
    # (pirates.leveleditor.worldData.<world>), one per island/world.
    world_data = REPO / "pirates/leveleditor/worldData"
    for path in world_data.glob("*.py"):
        if path.name != "__init__.py":
            modules.add("pirates.leveleditor.worldData.%s" % path.stem)
    return sorted(modules)


def stage(work, resources, server, username):
    if work.exists() or work.is_symlink():
        raise ValueError("Staging workspace must be a new path: %s" % work)
    if not re.fullmatch(r"[A-Za-z0-9.\-]+(:\d+)?", server):
        raise ValueError("Invalid server host: %r" % server)
    work = work.resolve()
    resources = resources.resolve()
    for phase in ("phase_2", "phase_3", "phase_4", "phase_5"):
        if not (resources / phase).is_dir():
            raise ValueError("Missing expanded resource directory: %s"
                             % resources / phase)
    if not (resources / "phase_2/etc/WeaponGlobals.pkl").is_file():
        raise ValueError("Missing expanded phase_2 game resources")

    stage_dir = work / "stage"
    stage_dir.mkdir(parents=True)

    # Game Python packages (frozen from here by bdist_apps) and dc files
    # (shipped as assets for the client repository to load).
    for name in ("pirates", "otp", "libotp", "libpirates"):
        link(REPO / name, stage_dir / name)
    (stage_dir / "astron").mkdir()
    # build_assets walks with followlinks=False, so shipped trees must be
    # real directories, not symlinks.
    shutil.copytree(REPO / "astron/dclass", stage_dir / "astron/dclass",
                    ignore=shutil.ignore_patterns("*.pyc", "__pycache__"))

    # build.client_main is imported by the boot entry; FreezeTool needs a
    # regular package, and the file-keyed merges in client_main must not
    # pick up a stale checkout copy.
    (stage_dir / "build").mkdir()
    shutil.copy2(REPO / "build/client_main.py", stage_dir / "build/client_main.py")
    (stage_dir / "build/__init__.py").write_text("")

    # Configuration shipped as assets, transformed for Android + dev server.
    config = stage_dir / "config"
    config.mkdir()
    (config / "general.prc").write_text(
        transform_general((REPO / "config/general.prc").read_text()))
    (config / "dev.prc").write_text(
        transform_dev((REPO / "config/dev.prc").read_text()))
    (config / "performance.prc").write_text(
        (REPO / "config/performance.prc").read_text())
    (config / "android_client.json").write_text(json.dumps(
        {"server": server, "username": username}, indent=2) + "\n")

    # Expanded resources stay outside git; copy them into staging for
    # bdist_apps (which does not follow symlinked directories).
    shutil.copytree(resources, stage_dir / "resources",
                    ignore=shutil.ignore_patterns("*.pyc", "__pycache__", ".DS_Store"))

    # Extraction manifest: the Android asset VFS cannot list directories,
    # so the boot code extracts by explicit path list.
    def relfiles(root):
        return sorted(str(p.relative_to(root))
                      for p in root.rglob("*") if p.is_file())
    (stage_dir / "extract-manifest.json").write_text(json.dumps({
        "resources": relfiles(stage_dir / "resources"),
        "config": relfiles(stage_dir / "config"),
        "dclass": relfiles(stage_dir / "astron/dclass"),
    }) + "\n")

    (stage_dir / "dc_modules.json").write_text(
        json.dumps(dc_modules()) + "\n")

    # Entry point, manifest and packaging config for this build.
    shutil.copy2(HERE / "android_game_boot.py", stage_dir / "android_game_boot.py")
    shutil.copy2(HERE.parent / "ios/game/AppIcon.png", stage_dir / "AppIcon.png")
    manifest = (HERE / "AndroidManifest.xml").read_text()
    manifest = manifest.replace("poc-android-smoke", "pirates_online_classic")
    manifest = manifest.replace("poc_android_smoke", "pirates_online_classic")
    manifest = manifest.replace(
        'android:name="org.panda3d.android.PythonActivity"',
        'android:name="org.panda3d.android.PythonActivity"')
    (stage_dir / "AndroidManifest.xml").write_text(manifest)
    shutil.copy2(HERE / "setup-game.py", stage_dir / "setup.py")
    print("Staged Android game build in %s (server %s)" % (stage_dir, server))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=lambda v: Path(v).expanduser().absolute())
    parser.add_argument("resources", type=lambda v: Path(v).expanduser().absolute())
    parser.add_argument("server", help="dev server host[:port] baked into the APK")
    parser.add_argument("--username", default="android-dev")
    args = parser.parse_args()
    try:
        stage(args.work, args.resources, args.server, args.username)
    except (OSError, ValueError) as error:
        parser.exit(1, "Cannot stage Android game: %s\n" % error)


if __name__ == "__main__":
    main()
