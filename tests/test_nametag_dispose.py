"""Permanent nametag disposal must free the owner chain that unmanage
leaves alive through the native cull callback."""

import subprocess
import sys
import textwrap
import unittest

from tests import REPO_ROOT

# Runs in a subprocess: it needs real libotp nametag classes but no
# ShowBase/window (MarginManager and NametagGroup are plain objects).
SCRIPT = textwrap.dedent('''
    import gc
    import weakref

    from libotp import MarginManager, NametagGroup
    from panda3d.core import NodePath

    manager = MarginManager()

    class Owner:
        pass

    def make(mode):
        owner = Owner()
        group = NametagGroup()
        group.setAvatar(owner)
        root = NodePath('probe')
        root.attachNewNode(group.getNametag3d().upcastToPandaNode())
        group.manage(manager)
        if mode == 'control':
            group.unmanage(manager)
        elif mode == 'dispose':
            group.unmanage(manager)
            group.dispose()
        elif mode == 'dispose-managed':
            group.dispose()
            group.dispose()
            group.manage(manager)
            assert group.m_manager is None
        for child in root.getChildren():
            child.removeNode()

        root.removeNode()
        return weakref.ref(owner), weakref.ref(group)

    def batch(mode, count=26):
        refs = [make(mode) for _ in range(count)]
        for _ in range(3):
            gc.collect()
        return refs

    def alive(refs, index):
        return sum(ref[index]() is not None for ref in refs)

    control = batch('control')
    assert alive(control, 0) == 26, 'control owners should survive unmanage'
    assert alive(control, 1) == 26, 'control groups should survive unmanage'
    assert len(gc.garbage) == 0

    disposed = batch('dispose')
    assert alive(disposed, 0) == 0, 'disposed owners should be freed'
    assert alive(disposed, 1) == 0, 'disposed groups should be freed'

    managed = batch('dispose-managed')
    assert alive(managed, 0) == 0, 'managed-side disposed owners should be freed'
    assert alive(managed, 1) == 0, 'managed-side disposed groups should be freed'
    assert len(manager.m_popups) == 0 and len(manager.m_code_map) == 0
    print('OK')
''')


class NametagDisposeTests(unittest.TestCase):

    def test_dispose_frees_owner_chain_and_is_idempotent(self):
        result = subprocess.run([sys.executable, '-c', SCRIPT], cwd=str(REPO_ROOT),
                                capture_output=True, text=True, timeout=120)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn('OK', result.stdout, output)


if __name__ == '__main__':
    unittest.main()
