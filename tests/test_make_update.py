import bz2
import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlparse

spec = importlib.util.spec_from_file_location('make_update',
    Path(__file__).resolve().parents[1] / 'build' / 'make_update.py')
make_update = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_update)


class MakeUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.release = self.root / 'release'
        self.release.mkdir()
        self.output = self.root / 'output'
        self.write('game/start', b'program')
        self.write('resources/a', b'first')
        self.write('resources/b', b'second')

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name, data):
        path = self.release / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def publish(self, limit=1900 * 1024 * 1024):
        return make_update.make_update(self.release, self.output, 'linux', 'v1.2.3',
            'https://github.com/example/game/releases/download/v1.2.3',
            'game/start', 'pirates-dev', pack_limit=limit)

    def test_packed_files_have_retrievable_ranges_and_split(self):
        manifest = self.publish(limit=90)
        self.assertEqual(json.loads((self.output / 'linux-manifest.json').read_text()), manifest)
        self.assertGreater(len(list(self.output.glob('*.bin'))), 1)
        for entry in manifest['files']:
            asset = Path(urlparse(entry['download']).path).name
            pack = (self.output / asset).read_bytes()
            start = entry['downloadOffset']
            data = bz2.decompress(pack[start:start + entry['downloadSize']])
            self.assertEqual(data, (self.release / entry['path']).read_bytes())
            self.assertEqual(entry['sha256'], hashlib.sha256(data).hexdigest())

    @unittest.skipIf(os.name == 'nt', 'creating symlinks requires Windows privileges')
    def test_preserves_internal_symlinks_and_rejects_escape(self):
        (self.release / 'game' / 'link').symlink_to('start')
        manifest = self.publish()
        self.assertEqual(manifest['symlinks'], [{'path': 'game/link', 'target': 'start'}])
        (self.release / 'game' / 'link').unlink()
        (self.release / 'game' / 'link').symlink_to(self.root)
        with self.assertRaises(ValueError):
            self.publish()

    def test_rejects_missing_launch_and_oversized_file(self):
        with self.assertRaises(ValueError):
            make_update.make_update(self.release, self.output, 'linux', 'v1', 'https://example.test',
                'game/missing', 'pirates-dev')
        with self.assertRaises(ValueError):
            self.publish(limit=10)


if __name__ == '__main__':
    unittest.main()
