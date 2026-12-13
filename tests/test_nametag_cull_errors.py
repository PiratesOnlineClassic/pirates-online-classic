"""An error in one nametag cull callback must not break the ones after it."""

import subprocess
import sys
import textwrap
import unittest

from tests import REPO_ROOT

# Runs in a subprocess: it needs its own ShowBase, rendering offscreen.
SCRIPT = textwrap.dedent('''
    import traceback
    from panda3d.core import loadPrcFileData
    loadPrcFileData('', 'load-display p3tinydisplay\\nwindow-type offscreen\\n'
                        'audio-library-name null\\n')
    from direct.showbase.ShowBase import ShowBase
    from libotp import MarginManager, NametagFloat2d

    base = ShowBase()

    class BrokenMarginManager(MarginManager):
        def update(self):
            raise ValueError('broken margin popup')

    base.render2d.attachNewNode(BrokenMarginManager(), 1)
    nametag = NametagFloat2d()
    base.render2d.attachNewNode(nametag.upcastToPandaNode(), 2)

    # Empty CPython's method cache for the nametag, so that isGroupManaged is
    # looked up through the class hierarchy during the cull traversal.
    NametagFloat2d.invalidateMethodCache = True

    base.graphicsEngine.renderFrame()
    try:
        base.taskMgr.step()
    except ValueError:
        traceback.print_exc()
    else:
        raise AssertionError('the original error was lost')
    print('OK')
''')


class NametagCullErrorTests(unittest.TestCase):
    def test_original_error_survives_and_later_callbacks_still_run(self):
        result = subprocess.run([sys.executable, '-c', SCRIPT], cwd=str(REPO_ROOT),
                                capture_output=True, text=True, timeout=60)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn('OK', result.stdout, output)
        self.assertIn('ValueError: broken margin popup', output)
        self.assertNotIn('AttributeError', output)


if __name__ == '__main__':
    unittest.main()
