import builtins
import unittest
from unittest.mock import Mock, patch

from direct.showbase.ShowBase import ShowBase

if not hasattr(builtins, 'base'):
    ShowBase(windowType='none')

from pirates.piratesbase import LoadingScreen as loadingModule


class LoadingScreenTests(unittest.TestCase):
    def makeScreen(self):
        screen = loadingModule.LoadingScreen.__new__(loadingModule.LoadingScreen)
        screen.currentTime = 0
        screen.wheel = Mock()
        screen.title_art = [Mock()]
        screen.model = None
        screen.snapshot = None
        screen.state = True
        screen.snapshotFrame = None
        screen.locationLabel = None
        screen.hintLabel = None
        screen.locationText = 'place'
        screen.hintText = 'hint'
        return screen

    def test_update_does_not_force_render_frame(self):
        screen = self.makeScreen()
        with patch.object(loadingModule, 'base', Mock(), create=True) as fakeBase:
            screen.update()
        fakeBase.graphicsEngine.renderFrame.assert_not_called()
        self.assertEqual(screen.currentTime, 10)

    def test_hide_releases_title_art_references(self):
        screen = self.makeScreen()
        with patch.object(loadingModule, 'base', Mock(config=Mock()), create=True), \
                patch.object(builtins.taskMgr, 'remove'):
            screen.hide()
        self.assertEqual(screen.title_art, [])


if __name__ == '__main__':
    unittest.main()
