import unittest
from unittest.mock import patch

from pirates.piratesgui import TouchControls


class FakeInputState:
    def __init__(self):
        self.states = {}
        self.changes = []

    def set(self, name, active, source):
        self.changes.append((name, active, source))
        sources = self.states.setdefault(name, set())
        if active:
            sources.add(source)
        else:
            sources.discard(source)
            if not sources:
                self.states.pop(name)

    def isSet(self, name):
        return bool(self.states.get(name))


class FakeButton:
    def __init__(self, **options):
        self.options = options
        self.bindings = {}
        self.destroyed = False

    def bind(self, event, callback, extraArgs=None):
        self.bindings[event] = (callback, extraArgs or [])

    def trigger(self, event):
        callback, extraArgs = self.bindings[event]
        callback(*extraArgs, None)

    def destroy(self):
        self.destroyed = True


class TouchControlsTests(unittest.TestCase):
    def setUp(self):
        self.inputState = FakeInputState()
        self.buttons = []

        def makeButton(**options):
            button = FakeButton(**options)
            self.buttons.append(button)
            return button

        self.buttonFactory = patch.object(
            TouchControls, 'DirectButton', side_effect=makeButton)
        self.buttonFactory.start()
        self.addCleanup(self.buttonFactory.stop)
        self.controls = TouchControls.TouchControls(
            object(), object(), inputState=self.inputState)
        self.addCleanup(self.controls.destroy)

    def test_hold_buttons_drive_existing_input_states_until_release(self):
        forward = self.buttons[0]
        forward.trigger(TouchControls.DGG.B1PRESS)
        forward.trigger(TouchControls.DGG.B1PRESS)
        self.assertTrue(self.inputState.isSet('forward'))
        self.assertEqual(len(self.inputState.changes), 1)

        forward.trigger(TouchControls.DGG.B1RELEASE)
        self.assertFalse(self.inputState.isSet('forward'))
        self.assertEqual(
            self.inputState.changes[-1],
            ('forward', False, TouchControls.TouchControls.INPUT_SOURCE))

    def test_touch_release_preserves_keyboard_input_source(self):
        self.inputState.set('forward', True, 'keyboard')
        self.buttons[0].trigger(TouchControls.DGG.B1PRESS)
        self.buttons[0].trigger(TouchControls.DGG.B1RELEASE)
        self.assertTrue(self.inputState.isSet('forward'))

    def test_destroy_releases_a_button_that_was_still_held(self):
        self.buttons[1].trigger(TouchControls.DGG.B1PRESS)
        self.controls.destroy()
        self.assertFalse(self.inputState.isSet('turnLeft'))
        self.assertTrue(all(button.destroyed for button in self.buttons))

    def test_dragging_off_button_releases_held_input(self):
        self.buttons[0].trigger(TouchControls.DGG.B1PRESS)
        self.buttons[0].trigger(TouchControls.DGG.WITHOUT)
        self.assertFalse(self.inputState.isSet('forward'))

    def test_action_button_emits_existing_mouse_action_event(self):
        with patch.object(TouchControls.messenger, 'send') as send:
            self.buttons[-1].options['command']()
        send.assert_called_once_with('mouse1')

    def test_touch_overlay_requires_ios_and_explicit_configuration(self):
        config = type('Config', (), {
            'GetBool': lambda self, key, default: key == 'want-touch-controls'
        })()
        self.assertTrue(TouchControls.shouldEnableTouchControls(config, 'ios'))
        self.assertFalse(TouchControls.shouldEnableTouchControls(config, 'darwin'))

        disabled = type('Config', (), {
            'GetBool': lambda self, key, default: False
        })()
        self.assertFalse(TouchControls.shouldEnableTouchControls(disabled, 'ios'))


if __name__ == '__main__':
    unittest.main()
