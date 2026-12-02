#!/usr/bin/env python3
"""Prepare an isolated, loopback-only developer cluster."""

import argparse
import re
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def loopback_config(config):
    if config.count("bind: 0.0.0.0:6667") != 1:
        raise ValueError("Unexpected Astron client listener configuration")
    config = config.replace("bind: 0.0.0.0:6667", "bind: 127.0.0.1:6667")
    binds = re.findall(r"(?m)^\s*bind:\s*(\S+)\s*$", config)
    if sorted(binds) != sorted(("127.0.0.1:6667", "127.0.0.1:7199", "127.0.0.1:7197")):
        raise ValueError("Unexpected Astron listeners; refusing non-loopback configuration")
    return config


def stage(work, resources):
    if work.exists() or work.is_symlink():
        raise ValueError("Server workspace must be a new path")
    work = work.resolve()
    resources = resources.resolve()
    if work == REPO or REPO in work.parents:
        raise ValueError("Server workspace must be outside the game worktree")
    if not (resources / "phase_2/etc/WeaponGlobals.pkl").is_file():
        raise ValueError("Missing expanded phase_2 game resources")
    if not (REPO / "astron/astrond").is_file():
        raise ValueError("Missing host Astron executable")
    (work / "astron/config").mkdir(parents=True)
    (work / "astron/databases/astrondb").mkdir(parents=True)
    (work / "astron/logs").mkdir()
    (work / "game/config").mkdir(parents=True)
    (work / "game/local").mkdir()
    shutil.copy2(REPO / "astron/astrond", work / "astron/astrond")
    shutil.copytree(REPO / "astron/dclass", work / "astron/dclass",
                    ignore=shutil.ignore_patterns(".DS_Store", "__pycache__", "*.pyc"))
    config = loopback_config((REPO / "astron/config/astrond.yml").read_text())
    (work / "astron/config/astrond.yml").write_text(config)
    for name in ("general.prc", "dev.prc"):
        text = (REPO / "config" / name).read_text()
        text = re.sub(r"(?m)^verify-ssl[ \t]+0[ \t]*$", "verify-ssl 1", text)
        (work / "game/config" / name).write_text(text)
    (work / "game/config/server.prc").write_text(
        "accountdb-type developer\nshard-type 1\neventlog-host 127.0.0.1:7197\n"
        "want-rpc-server #f\ndiscord-log-hackers #f\ndiscord-log-exceptions #f\n"
        "discord-log-holidays #f\nupload-stack-dump #f\n"
    )
    (work / "game/astron").symlink_to("../astron", target_is_directory=True)
    (work / "resources").symlink_to(resources, target_is_directory=True)
    print(f"Prepared loopback-only developer cluster in {work}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=lambda value: Path(value).expanduser().absolute())
    parser.add_argument("resources", type=lambda value: Path(value).expanduser().absolute())
    args = parser.parse_args()
    try:
        stage(args.work, args.resources)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Cannot prepare local server: {error}\n")


if __name__ == "__main__":
    main()
