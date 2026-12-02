#!/usr/bin/env python3
"""Host regression for an explicitly selected engine's Direct Python module."""

import argparse
import importlib.util
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
import unittest

import panda3d


class MultipleAutoInterestsError(Exception):
    pass


class AutoInterestTests(unittest.TestCase):
    distributed_object = None

    def decode(self, zones):
        class InterestObject(self.distributed_object):
            pass

        payload = struct.pack("<H", len(zones) * 4)
        payload += b"".join(struct.pack("<I", zone) for zone in zones)
        field = SimpleNamespace(getDefaultValue=lambda: payload)
        dclass = SimpleNamespace(
            getFieldByName=lambda name: field if name == "AutoInterest" else None,
            getName=lambda: "InterestObject",
        )

        def reject(message):
            raise MultipleAutoInterestsError(message)

        # Skip unrelated repository initialization; the selected module's real
        # method uses its native DCPacker to decode the DC field's wire bytes.
        subject = InterestObject.__new__(InterestObject)
        subject.cr = SimpleNamespace(dclassesByName={"InterestObject": dclass})
        subject.dclass = dclass
        subject.notify = SimpleNamespace(error=reject)
        return subject.getAutoInterests()

    def test_empty_auto_interest(self):
        self.assertEqual(self.decode([]), [])

    def test_one_auto_interest(self):
        for zone in (0, 123, 0xFFFFFFFF):
            with self.subTest(zone=zone):
                self.assertEqual(self.decode([zone]), [zone])

    def test_multiple_auto_interests_still_rejected(self):
        with self.assertRaisesRegex(
            MultipleAutoInterestsError, "only one auto-interest allowed"
        ):
            self.decode([123, 456])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("distributed_object", type=Path,
                        help="DistributedObject.py from the engine source or built Direct package")
    args = parser.parse_args()
    path = args.distributed_object.resolve(strict=True)
    spec = importlib.util.spec_from_file_location("panda_ios_direct_regression", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    AutoInterestTests.distributed_object = module.DistributedObject
    print("Direct module:", path, flush=True)
    print("Host Panda3D:", panda3d.__version__, flush=True)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(AutoInterestTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
