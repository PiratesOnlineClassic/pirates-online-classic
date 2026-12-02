import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pirates.shader.EnhancedScene import EnhancedScene


class EnhancedSceneTests(unittest.TestCase):
    def setUp(self):
        self.config = Mock()
        self.config.GetBool.side_effect = lambda name, default: {
            'want-enhanced-shaders': True,
            'want-shaders': True,
        }.get(name, default)
        self.gsg = Mock()
        self.gsg.getSupportsGlsl.return_value = True
        self.window = Mock()
        self.window.getGsg.return_value = self.gsg
        self.base = SimpleNamespace(config=self.config, options=None, hdr=None,
                                    win=self.window, cam=object())

    def test_disabled_or_existing_hdr_does_not_change_display_region(self):
        with patch('pirates.shader.EnhancedScene.FilterManager') as manager:
            self.config.GetBool.side_effect = lambda name, default: False
            EnhancedScene(self.base)
            self.config.GetBool.side_effect = lambda name, default: True
            self.base.hdr = object()
            effect = EnhancedScene(self.base)
            effect.cleanup()
        manager.assert_not_called()

    def test_disabled_graphics_option_and_unsupported_glsl_do_not_start_filter(self):
        with patch('pirates.shader.EnhancedScene.FilterManager') as manager:
            self.base.options = SimpleNamespace(shader=False)
            effect = EnhancedScene(self.base)
            effect.cleanup()
            self.base.options.shader = True
            self.gsg.getSupportsGlsl.return_value = False
            effect = EnhancedScene(self.base)
            effect.cleanup()
        manager.assert_not_called()

    def test_success_and_cleanup_restore_the_display(self):
        manager = Mock()
        quad = manager.renderSceneInto.return_value
        with patch('pirates.shader.EnhancedScene.FilterManager', return_value=manager), \
                patch('pirates.shader.EnhancedScene.Shader') as shader:
            shader.make.return_value = object()
            effect = EnhancedScene(self.base)
            self.assertIs(effect.quad, quad)
            quad.setShader.assert_called_once()
            effect.cleanup()
            effect.cleanup()
        manager.cleanup.assert_called_once()
        manager.ignoreAll.assert_called_once()
        quad.removeNode.assert_called_once()

    def test_buffer_failure_restores_the_original_display(self):
        manager = Mock()
        manager.renderSceneInto.return_value = None
        with patch('pirates.shader.EnhancedScene.FilterManager', return_value=manager), \
                patch('pirates.shader.EnhancedScene.Shader') as shader:
            shader.make.return_value = object()
            effect = EnhancedScene(self.base)
        self.assertIsNone(effect.manager)
        manager.cleanup.assert_called_once()
        manager.ignoreAll.assert_called_once()
        effect.cleanup()

    def test_bloom_buffer_failure_restores_scene_and_does_not_leave_quad(self):
        manager = Mock()
        manager.renderQuadInto.return_value = None
        with patch('pirates.shader.EnhancedScene.FilterManager', return_value=manager), \
                patch('pirates.shader.EnhancedScene.Shader') as shader:
            shader.make.return_value = object()
            effect = EnhancedScene(self.base)
        self.assertIsNone(effect.manager)
        manager.cleanup.assert_called_once()
        manager.renderSceneInto.return_value.removeNode.assert_called_once()
        effect.cleanup()

    def test_suspend_and_resume_rebuild_after_window_change(self):
        with patch('pirates.shader.EnhancedScene.FilterManager') as manager, \
                patch('pirates.shader.EnhancedScene.Shader') as shader:
            shader.make.return_value = object()
            effect = EnhancedScene(self.base)
            effect.suspend()
            self.assertIsNone(effect.manager)
            self.assertTrue(effect.resume())
            self.assertEqual(manager.call_count, 2)
            effect.cleanup()


if __name__ == '__main__':
    unittest.main()
