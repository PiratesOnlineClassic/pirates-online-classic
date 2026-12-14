import unittest
from types import SimpleNamespace

from direct.showbase import MessengerGlobal
from panda3d.core import NodePath

from pirates.piratesgui import SafeArea


class Config:
    def __init__(self, **values):
        self.values = values

    def GetBool(self, name, default):
        return self.values.get(name, default)


def makeBase(aspect=2.1636, **config):
    base = SimpleNamespace(config=Config(**config), a2dLeft=-aspect, a2dRight=aspect,
                           a2dBottom=-1.0, a2dTop=1.0)
    root = NodePath('aspect2d')
    for name, _, _ in SafeArea.ANCHORS:
        setattr(base, name, root.attachNewNode(name))
    return base


def setAspect(base, aspect):
    # Mirrors ShowBase.adjustWindowAspectRatio, which resets the anchors to the raw edges.
    base.a2dLeft, base.a2dRight = -aspect, aspect
    xs = {-1: -aspect, 0: 0, 1: aspect}
    zs = {-1: -1.0, 0: 0, 1: 1.0}
    for name, xSide, zSide in SafeArea.ANCHORS:
        getattr(base, name).setPos(xs[xSide], 0, zs[zSide])
    MessengerGlobal.messenger.send('aspectRatioChanged')


class SafeAreaTests(unittest.TestCase):
    def tearDown(self):
        if getattr(self, 'safeArea', None):
            self.safeArea.destroy()

    def install(self, base, platform='ios', provider=lambda: None):
        self.safeArea = SafeArea.install(base, platform=platform, provider=provider)
        base.safeArea = self.safeArea
        return self.safeArea

    def test_desktop_is_a_no_op(self):
        base = makeBase()
        base.a2dTopLeft.setPos(-2.1636, 0, 1)
        self.assertIsNone(self.install(base, platform='darwin'))
        self.assertEqual(base.a2dTopLeft.getPos(), (-2.1636, 0, 1))
        self.assertEqual(SafeArea.getBounds(base), (-2.1636, 2.1636, -1.0, 1.0))

    def test_config_can_disable_on_ios(self):
        self.assertIsNone(self.install(makeBase(**{'want-safe-area': False})))

    def test_android_uses_host_insets_and_no_ios_fallback(self):
        base = makeBase()
        safeArea = SafeArea.install(base, platform='android')
        base.safeArea = safeArea
        self.assertEqual(SafeArea.getBounds(base), (-2.1636, 2.1636, -1.0, 1.0))
        safeArea.destroy()

        base = makeBase()
        base.androidSafeAreaFractions = lambda: (0.0, 0.05, 0.02, 0.05)
        safeArea = SafeArea.install(base, platform='android')
        base.safeArea = safeArea
        left, right, bottom, top = SafeArea.getBounds(base)
        self.assertAlmostEqual(left, -2.1636 + 0.05 * 4.3272, places=4)
        self.assertAlmostEqual(right, 2.1636 - 0.05 * 4.3272, places=4)
        self.assertAlmostEqual(bottom, -1 + 0.02 * 2, places=4)
        safeArea.destroy()

    def test_fallback_insets_clear_notch_and_home_indicator(self):
        base = makeBase()
        self.install(base)
        left, right, bottom, top = SafeArea.getBounds(base)
        self.assertAlmostEqual(left, -2.1636 + 2 * 47 / 428, places=4)
        self.assertAlmostEqual(right, 2.1636 - 2 * 47 / 428, places=4)
        self.assertAlmostEqual(bottom, -1 + 2 * 21 / 428, places=4)
        self.assertAlmostEqual(top, 1.0)
        self.assertAlmostEqual(base.a2dBottomLeft.getX(), left, places=5)
        self.assertAlmostEqual(base.a2dBottomLeft.getZ(), bottom, places=5)
        self.assertAlmostEqual(base.a2dTopRight.getX(), right, places=5)
        self.assertAlmostEqual(base.a2dLeftCenter.getZ(), (bottom + top) / 2, places=5)
        self.assertAlmostEqual(base.a2dBottomCenter.getX(), 0.0, places=5)

    def test_fallback_is_zero_on_non_notched_aspects(self):
        self.assertEqual(SafeArea.fallbackFractions(16 / 9.0), (0.0, 0.0, 0.0, 0.0))

    def test_host_insets_take_priority(self):
        base = makeBase()
        self.install(base, provider=lambda: (0.0, 0.1, 0.05, 0.0))
        self.assertAlmostEqual(base.a2dTopLeft.getX(), -2.1636 + 0.1 * 4.3272, places=4)
        self.assertAlmostEqual(base.a2dBottomRight.getX(), 2.1636, places=5)
        self.assertAlmostEqual(base.a2dBottomRight.getZ(), -1 + 0.05 * 2, places=5)

    def test_reapplies_after_aspect_change(self):
        base = makeBase()
        self.install(base)
        setAspect(base, 16 / 9.0)
        self.assertEqual(SafeArea.getBounds(base), (-16 / 9.0, 16 / 9.0, -1.0, 1.0))
        setAspect(base, 2.1636)
        self.assertAlmostEqual(base.a2dTopLeft.getX(), -2.1636 + 2 * 47 / 428, places=4)
        self.assertAlmostEqual(base.a2dBottomRight.getZ(), -1 + 2 * 21 / 428, places=4)

    def test_dialog_scale_only_on_ios(self):
        self.assertEqual(SafeArea.dialogScale('darwin'), 1.0)
        self.assertGreater(SafeArea.dialogScale('ios'), 1.0)
        self.assertGreater(SafeArea.dialogScale('android'), 1.0)


if __name__ == '__main__':
    unittest.main()
