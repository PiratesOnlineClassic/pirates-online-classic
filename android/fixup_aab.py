#!/usr/bin/env python3
"""Rename CPython extension libraries inside a Panda3D Android AAB.

``bdist_apps`` copies host-"builtin" stdlib extensions from the Panda
wheel without stripping the CPython ABI suffix, producing entries like
``base/lib/x86_64/libpy.math.cpython-313-x86_64-linux-android.so``.
Android's ``findLibrary("py.math")`` looks for exactly ``libpy.math.so``
inside the APK, so those modules fail to import at runtime
(``ModuleNotFoundError: math`` breaks ``random``/``tempfile``/...).

This rewrites the AAB zip renaming ``libpy.<mod>.cpython-313-<abi>.so``
entries to ``libpy.<mod>.so``.  Entry contents are unchanged.

Usage: fixup_aab.py INPUT.aab OUTPUT.aab
"""

import re
import shutil
import sys
import zipfile

SUFFIX = re.compile(r"\.cpython-313-[a-z0-9_\-]+\.so$")


def fixed_name(name):
    if "/libpy." in name:
        return SUFFIX.sub(".so", name)
    return name


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: fixup_aab.py INPUT.aab OUTPUT.aab")
    src, dst = sys.argv[1], sys.argv[2]
    renamed = 0
    with zipfile.ZipFile(src) as zin, \
            zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            name = fixed_name(info.filename)
            if name != info.filename:
                renamed += 1
            data = zin.read(info.filename)
            out = zipfile.ZipInfo(name, date_time=info.date_time)
            out.compress_type = zipfile.ZIP_DEFLATED
            out.external_attr = info.external_attr
            zout.writestr(out, data)
    print("fixup_aab: renamed %d libpy entries -> %s" % (renamed, dst))


if __name__ == "__main__":
    main()
