"""Panda3D GLES2 screen used to verify the Android runtime and APK."""

from direct.showbase.ShowBase import ShowBase
from panda3d.core import CardMaker, loadPrcFileData

loadPrcFileData('poc-android-smoke', '''
load-display pandagles2
aux-display pandagles
window-title Pirates Online Classic Android Smoke
sync-video true
show-frame-rate-meter true
notify-level-display info
''')


class AndroidSmoke(ShowBase):
    def __init__(self):
        super().__init__()
        self.setBackgroundColor(0.38, 0.025, 0.025, 1)
        card = CardMaker('android-gles-smoke')
        card.setFrame(-0.7, 0.7, -0.7, 0.7)
        self.card = self.aspect2d.attachNewNode(card.generate())
        self.card.setColor(0.15, 0.95, 0.34, 1)
        self.card.setTransparency(1)
        self.accept('escape', self.userExit)
        self.taskMgr.add(self._animate, 'android-smoke-animation')
        print('POC_ANDROID_GLES_SMOKE_READY', flush=True)

    def _animate(self, task):
        self.card.setR(task.time * 18.0)
        return task.cont


AndroidSmoke().run()
