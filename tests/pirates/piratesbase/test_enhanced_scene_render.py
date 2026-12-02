import os
import unittest


@unittest.skipUnless(os.environ.get('POC_RENDER_TESTS') == '1',
                     'Set POC_RENDER_TESTS=1 on a machine with an OpenGL display')
class EnhancedSceneRenderTests(unittest.TestCase):
    def test_scene_glow_edge_ui_and_window_recreation(self):
        from panda3d.core import (
            AmbientLight, CardMaker, DirectionalLight, OrthographicLens,
            PNMImage, Vec4, loadPrcFileData,
        )

        loadPrcFileData('enhanced-test', '''
            window-type offscreen
            audio-library-name null
            win-size 64 64
            want-enhanced-shaders #t
            want-shaders #t
        ''')
        from direct.showbase.ShowBase import ShowBase
        from pirates.shader.EnhancedScene import EnhancedScene

        base = ShowBase(windowType='offscreen')
        self.addCleanup(base.destroy)
        self.assertIsNotNone(base.win)
        base.options = None
        base.hdr = None
        base.win.setClearColor((0.1, 0.1, 0.1, 1))
        lens = OrthographicLens()
        lens.setFilmSize(2, 2)
        base.cam.node().setLens(lens)
        base.camLens = lens
        base.cam.setPos(0, -10, 0)
        scene_card = CardMaker('bright-scene')
        scene_card.setFrame(0, 1, -1, 1)
        base.render.attachNewNode(scene_card.generate()).setColor(0.8, 0.8, 0.8, 1)
        ui_card = CardMaker('ui')
        ui_card.setFrame(-0.9, -0.5, 0.5, 0.9)
        base.render2d.attachNewNode(ui_card.generate()).setColor(0.8, 0.8, 0.8, 1)

        def capture():
            for _ in range(5):
                base.graphicsEngine.renderFrame()
            image = PNMImage()
            self.assertTrue(base.win.getScreenshot(image))
            return image

        before = capture()
        effect = EnhancedScene(base)
        self.addCleanup(effect.cleanup)
        self.assertIsNotNone(effect.quad)
        after = capture()
        self.assertGreater(after.getRed(45, 32) - before.getRed(45, 32), 0.04)
        self.assertLessEqual(after.getRed(45, 32) - before.getRed(45, 32), 0.13)
        self.assertGreater(after.getRed(45, 32), after.getBlue(45, 32) + 0.02)
        self.assertGreater(after.getBlue(5, 32), after.getRed(5, 32))
        self.assertGreater(after.getRed(29, 32), before.getRed(29, 32) + 0.02)
        self.assertAlmostEqual(after.getRed(10, 10), before.getRed(10, 10), delta=0.005)

        effect.suspend()
        self.assertTrue(base.openMainWindow(keepCamera=True))
        self.assertTrue(effect.resume())
        reopened = capture()
        self.assertAlmostEqual(reopened.getRed(45, 32), after.getRed(45, 32), delta=0.01)
        effect.cleanup()
        restored = capture()
        self.assertAlmostEqual(restored.getRed(45, 32), before.getRed(45, 32), delta=0.005)

        ambient = AmbientLight('ambient-test')
        sun = DirectionalLight('sun-test')
        ambientPath = base.render.attachNewNode(ambient)
        sunPath = base.render.attachNewNode(sun)
        base.render.setLight(ambientPath)
        base.render.setLight(sunPath)
        ambient.setColor(Vec4(0.4, 0.4, 0.4, 1))
        sun.setColor(Vec4(0.3, 0.3, 0.3, 1))
        originalLit = capture().getRed(45, 32)
        sunPath.setH(180)
        originalShadow = capture().getRed(45, 32)
        ambient.setColor(Vec4(0.34, 0.34, 0.34, 1))
        sun.setColor(Vec4(0.36, 0.36, 0.36, 1))
        enhancedShadow = capture().getRed(45, 32)
        sunPath.setH(0)
        enhancedLit = capture().getRed(45, 32)
        self.assertLess(enhancedShadow, originalShadow - 0.03)
        self.assertAlmostEqual(enhancedLit, originalLit, delta=0.005)


if __name__ == '__main__':
    unittest.main()
