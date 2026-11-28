#!/usr/bin/env python3
"""Build range-addressable GitHub release assets for the launcher."""

import argparse
import bz2
import fnmatch
import hashlib
import json
import os
import shutil
import stat
import tempfile
from pathlib import Path
from urllib.parse import quote

EXCLUDES = ('.DS_Store', '.git', 'Thumbs.db',
            '*.part', '*.new', 'game_options.txt', 'last_working_options.txt',
            'p_working_options.txt', 'logs')
PACK_LIMIT = 1900 * 1024 * 1024


def excluded(path):
    return any(fnmatch.fnmatch(part, pattern) for part in path.parts for pattern in EXCLUDES)


def make_update(release, output, platform, version, base_url, launch, server_version, pack_limit=PACK_LIMIT):
    release = Path(release).resolve()
    output = Path(output)
    if not release.is_dir() or not (release / launch).is_file():
        raise ValueError('Release or launch executable does not exist')
    output.mkdir(parents=True, exist_ok=True)
    entries, links = [], []
    pack = None
    pack_index = -1
    pack_size = 0

    def paths(directory):
        for item in sorted(directory.iterdir(), key=lambda p: p.name):
            relative = item.relative_to(release)
            if excluded(relative):
                continue
            if '\\' in relative.as_posix() or ':' in relative.as_posix():
                raise ValueError('Unsupported release path: %s' % relative)
            if item.is_symlink():
                target = os.readlink(item)
                resolved = (item.parent / target).resolve()
                if (os.path.isabs(target) or '\\' in target or ':' in target or
                        resolved == release or not resolved.is_relative_to(release) or not resolved.exists()):
                    raise ValueError('Unsafe or broken symlink: %s' % relative)
                links.append({'path': relative.as_posix(), 'target': target})
            elif item.is_dir():
                yield from paths(item)
            elif item.is_file():
                yield item
            else:
                raise ValueError('Unsupported release file: %s' % item)

    try:
        for item in paths(release):
            relative = item.relative_to(release).as_posix()
            digest = hashlib.sha256()
            size = 0
            with tempfile.TemporaryFile() as compressed:
                with bz2.BZ2File(compressed, 'w', compresslevel=9) as dest, item.open('rb') as source:
                    for chunk in iter(lambda: source.read(1024 * 1024), b''):
                        digest.update(chunk)
                        size += len(chunk)
                        dest.write(chunk)
                compressed_size = compressed.tell()
                if compressed_size >= pack_limit:
                    raise ValueError('Compressed file exceeds release asset limit: %s' % relative)
                if pack is None or pack_size + compressed_size >= pack_limit:
                    if pack is not None:
                        pack.close()
                    pack_index += 1
                    pack_name = '%s-pack-%03d.bin' % (platform, pack_index)
                    pack = (output / pack_name).open('wb')
                    pack_size = 0
                compressed.seek(0)
                shutil.copyfileobj(compressed, pack, 1024 * 1024)
                entries.append({
                    'path': relative,
                    'size': size,
                    'sha256': digest.hexdigest(),
                    'download': base_url.rstrip('/') + '/' + quote(pack_name),
                    'downloadOffset': pack_size,
                    'downloadSize': compressed_size,
                    'compression': 'bz2',
                    'executable': relative == launch or bool(item.stat().st_mode & stat.S_IXUSR),
                })
                pack_size += compressed_size
    finally:
        if pack is not None:
            pack.close()

    if not any(entry['path'] == launch for entry in entries):
        raise ValueError('Launch executable must be a regular file in the release')
    manifest = {'format': 3, 'version': version, 'serverVersion': server_version,
                'launch': launch, 'files': entries, 'symlinks': links}
    with (output / ('%s-manifest.json' % platform)).open('w', encoding='utf-8') as dest:
        json.dump(manifest, dest, indent=1)
        dest.write('\n')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--platform', required=True, choices=('windows', 'mac', 'linux'))
    parser.add_argument('--version', required=True)
    parser.add_argument('--base-url', required=True)
    parser.add_argument('--launch', required=True)
    parser.add_argument('--server-version', required=True)
    args = parser.parse_args()
    make_update(args.release, args.output, args.platform, args.version, args.base_url,
                args.launch, args.server_version)


if __name__ == '__main__':
    main()
