import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from panda3d.core import NodePath, WindowProperties

from pirates.piratesgui import TouchControls


class FakeInputState:
    def __init__(self):
        self.states = {}

    def set(self, name, active, source):
        sources = self.states.setdefault(name, set())
        if active:
            sources.add(source)
        else:
            sources.discard(source)

    def isSet(self, name):
        return bool(self.states.get(name))


class FakeFrame:
    def __init__(self, **options):
        self.options = options
        self.visible = True
        self.destroyed = False

    def show(self):
        self.visible = True

    def setTransparency(self, mode):
        pass

    def hide(self):
        self.visible = False

    def destroy(self):
        self.destroyed = True

    def __setitem__(self, key, value):
        self.options[key] = value

    def setPos(self, *pos):
        self.options['pos'] = pos


class TouchControlsTests(unittest.TestCase):
    def setUp(self):
        self.inputState = FakeInputState()
        self.properties = WindowProperties()
        self.properties.setForeground(True)
        self.window = SimpleNamespace(getXSize=lambda: 1170, getYSize=lambda: 2532,
                                      getProperties=lambda: self.properties)
        self.game = SimpleNamespace(state='LandRoam', isInTransition=lambda: False)
        self.gui = SimpleNamespace(state='Interface', ignoreAllKeys=False)
        self.avatar = SimpleNamespace(gameFSM=self.game, guiMgr=self.gui,
                                      cameraFSM=SimpleNamespace(getCurrentCamera=lambda: None))
        for name, value in (('DirectFrame', FakeFrame),
                            ('base', SimpleNamespace(win=self.window)),
                            ('taskMgr', Mock())):
            p = patch.object(TouchControls, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)
        focus = patch.object(TouchControls, 'PGItem', Mock(), create=True)
        self.focus = focus.start()
        self.focus.getFocusItem.return_value = None
        self.addCleanup(focus.stop)
        self.controls = TouchControls.TouchControls(
            object(), object(), self.avatar, inputState=self.inputState)
        self.addCleanup(self.controls.destroy)
        self.controls._setActive(True)

    def position(self, name, dx=0, dz=0):
        side, x, z, _, _ = self.controls.AREAS[name]
        width, height = self.window.getXSize(), self.window.getYSize()
        return ((x + dx) * height / 2 + (width if side == 'right' else 0),
                (2 - z - dz) * height / 2)

    def test_move_jump_and_action_are_independent_and_balanced(self):
        self.inputState.set('forward', True, 'keyboard')
        with patch.object(TouchControls.messenger, 'send') as send:
            self.controls._begin(1, *self.position('move'))
            self.controls._move(1, *self.position('move', dx=0.1, dz=0.1))
            self.controls._begin(2, *self.position('jump'))
            self.controls._begin(3, *self.position('action'))
            self.assertTrue(self.inputState.isSet('forward'))
            self.assertTrue(self.inputState.isSet('turnRight'))
            self.assertTrue(self.inputState.isSet('jump'))
            self.controls._end(1, 0, 0)
            self.controls._end(2, 0, 0)
            self.controls._end(3, 0, 0)
            self.assertTrue(self.inputState.isSet('forward'))
            self.assertFalse(self.inputState.isSet('turnRight'))
            self.assertFalse(self.inputState.isSet('jump'))
            self.assertEqual(send.call_args_list, [unittest.mock.call('control'),
                                                    unittest.mock.call('control-up')])

    def test_floating_stick_centers_under_finger_and_follows_drag(self):
        _, homeX, homeZ, radius, _ = self.controls.AREAS['move']
        height = self.window.getYSize()
        x, y = 0.15 * height / 2, (2 - 0.75) * height / 2
        self.controls._begin(1, x, y)
        self.assertEqual(self.controls.touches[1][0], 'move')
        self.assertEqual(self.controls.frames['move'].options['pos'], (0.15, 0, 0.75))
        self.assertFalse(self.controls.pressedInputs)
        self.controls._move(1, x, y - 3 * radius * height / 2)
        self.assertTrue(self.inputState.isSet('forward'))
        _, _, baseZ = self.controls.frames['move'].options['pos']
        self.assertAlmostEqual(baseZ, 0.75 + 2 * radius)
        self.controls._end(1, 0, 0)
        self.assertFalse(self.inputState.isSet('forward'))
        self.assertEqual(self.controls.frames['move'].options['pos'], (homeX, 0, homeZ))

    def test_mostly_forward_push_does_not_turn(self):
        self.controls._begin(1, *self.position('move', dx=0.04, dz=0.12))
        self.assertTrue(self.inputState.isSet('forward'))
        self.assertFalse(self.inputState.isSet('turnRight'))

    def test_deadzone_and_direction_changes(self):
        self.controls._begin(1, *self.position('move'))
        self.controls._move(1, *self.position('move', dx=-0.1, dz=-0.1))
        self.assertTrue(self.inputState.isSet('reverse'))
        self.assertTrue(self.inputState.isSet('turnLeft'))
        self.controls._move(1, *self.position('move', dx=0.01, dz=0.01))
        self.assertFalse(self.inputState.isSet('reverse'))
        self.assertFalse(self.inputState.isSet('turnLeft'))
        self.controls._move(1, *self.position('move', dx=0.1, dz=0.1))
        self.assertTrue(self.inputState.isSet('forward'))
        self.assertTrue(self.inputState.isSet('turnRight'))

    def test_cancel_or_hiding_releases_every_input(self):
        with patch.object(TouchControls.messenger, 'send') as send:
            self.controls._begin(1, *self.position('move', dz=0.1))
            self.controls._begin(2, *self.position('action'))
            self.controls._begin(3, *self.position('jump'))
            self.controls._end(3, 0, 0)
            self.game.state = 'Cutscene'
            self.controls._update(SimpleNamespace(cont='continue'))
            self.assertFalse(self.inputState.isSet('forward'))
            self.assertFalse(self.inputState.isSet('jump'))
            self.assertEqual(send.call_args_list[-1], unittest.mock.call('control-up'))
            self.assertTrue(all(not frame.visible for frame in self.controls.frames.values()))
            self.controls._begin(4, *self.position('jump'))
            self.assertFalse(self.inputState.isSet('jump'))

    def test_modal_and_transition_hide_overlay_and_destroy_releases(self):
        self.controls._begin(1, *self.position('jump'))
        frames = list(self.controls.frames.values())
        self.gui.state = 'Hidden'
        self.controls._update(SimpleNamespace(cont='continue'))
        self.assertFalse(self.inputState.isSet('jump'))
        self.gui.state = 'Interface'
        self.game.isInTransition = lambda: True
        self.controls._update(SimpleNamespace(cont='continue'))
        self.assertFalse(self.controls.active)
        self.controls._setActive(True)
        self.controls._begin(2, *self.position('jump'))
        self.controls.destroy()
        self.assertFalse(self.inputState.isSet('jump'))
        self.assertTrue(all(frame.destroyed for frame in frames))

    def test_areas_are_separate_and_reachable_in_portrait_and_landscape(self):
        for width, height in ((1170, 2532), (2532, 1170)):
            self.window = SimpleNamespace(getXSize=lambda: width, getYSize=lambda: height,
                                          getProperties=lambda: self.properties)
            TouchControls.base.win = self.window
            centers = {}
            for name in self.controls.AREAS:
                pos = self.position(name)
                self.assertGreater(pos[0], 0)
                self.assertLess(pos[0], width)
                self.assertGreater(pos[1], 0)
                self.assertLess(pos[1], height)
                self.controls._begin(len(centers), *pos)
                self.assertEqual(self.controls.touches[len(centers)][0], name)
                centers[name] = pos
            self.controls._releaseAll()

    def test_near_miss_uses_nearest_target_without_stealing_held_touch(self):
        with patch.object(TouchControls.messenger, 'send'):
            self.controls._begin(1, *self.position('jump', dx=0.105))
            self.assertTrue(self.inputState.isSet('jump'))
            self.controls._begin(2, *self.position('jump', dz=0.095))
            self.assertNotIn(2, self.controls.touches)
            self.controls._move(1, *self.position('action'))
            self.assertEqual(self.controls.touches[1][0], 'jump')
            self.controls._end(1, 0, 0)
            self.assertFalse(self.inputState.isSet('jump'))
            self.controls._begin(3, *self.position('jump', dx=0.16))
            self.assertEqual(self.controls.touches[3][0], 'swipe')
            self.assertFalse(self.inputState.isSet('jump'))

    def test_overlapping_hit_padding_chooses_nearest_normalized_target(self):
        self.controls._begin(1, *self.position('jump', dz=0.11))
        self.assertEqual(self.controls.touches[1][0], 'look')
        self.assertFalse(self.inputState.isSet('jump'))

    def test_stick_hysteresis_prevents_boundary_chatter(self):
        self.controls._begin(1, *self.position('move', dz=0.04))
        self.assertTrue(self.inputState.isSet('forward'))
        self.controls._move(1, *self.position('move', dz=0.03))
        self.assertTrue(self.inputState.isSet('forward'))
        self.controls._move(1, *self.position('move', dz=0.01))
        self.assertFalse(self.inputState.isSet('forward'))
        self.controls._move(1, *self.position('move', dz=0.03))
        self.assertFalse(self.inputState.isSet('forward'))

    def test_state_change_releases_held_controls_even_between_active_states(self):
        with patch.object(TouchControls.messenger, 'send') as send:
            self.controls._update(SimpleNamespace(cont='continue'))
            self.controls._begin(1, *self.position('action'))
            self.controls._begin(2, *self.position('move', dz=0.1))
            self.game.state = 'Cannon'
            self.controls._update(SimpleNamespace(cont='continue'))
            self.assertTrue(self.controls.active)
            self.assertFalse(self.inputState.isSet('forward'))
            self.assertFalse(self.controls.touches)
            self.assertEqual(send.call_args_list[-1], unittest.mock.call('control-up'))

    def test_focus_loss_and_text_entry_release_and_block_new_touches(self):
        entry = SimpleNamespace(getId=lambda: 'touch-test-entry', getActive=lambda: True)
        widgets = patch.dict(TouchControls.DirectGuiWidget.guiDict, {
            'touch-test-entry': SimpleNamespace(isHidden=lambda: False)})
        widgets.start()
        self.addCleanup(widgets.stop)
        for block, unblock in (
                (lambda: self.focus.getFocusItem.configure_mock(return_value=entry),
                 lambda: self.focus.getFocusItem.configure_mock(return_value=None)),
                (lambda: self.properties.setForeground(False),
                 lambda: self.properties.setForeground(True))):
            self.controls._begin(1, *self.position('jump'))
            self.assertTrue(self.inputState.isSet('jump'))
            block()
            self.controls._update(SimpleNamespace(cont='continue'))
            self.assertFalse(self.controls.active)
            self.assertFalse(self.inputState.isSet('jump'))
            self.controls._begin(2, *self.position('jump'))
            self.assertFalse(self.controls.touches)
            unblock()
            self.controls._update(SimpleNamespace(cont='continue'))

    def test_tutorial_ignore_all_keys_still_allows_movement(self):
        self.gui.ignoreAllKeys = True
        self.controls._update(SimpleNamespace(cont='continue'))
        self.controls._begin(1, *self.position('move', dz=0.1))
        self.assertTrue(self.inputState.isSet('forward'))

    def test_modal_change_blocks_events_before_next_update(self):
        self.controls._begin(1, *self.position('move', dz=0.1))
        self.gui.state = 'Hidden'
        self.controls._move(1, *self.position('move', dx=0.1))
        self.controls._begin(2, *self.position('jump'))
        self.assertFalse(self.inputState.isSet('forward'))
        self.assertFalse(self.inputState.isSet('turnRight'))
        self.assertFalse(self.inputState.isSet('jump'))

    def test_resize_cancels_old_coordinate_gestures(self):
        self.controls._begin(1, *self.position('move', dz=0.1))
        self.window.getXSize = lambda: 2532
        self.window.getYSize = lambda: 1170
        self.controls._move(1, *self.position('move', dx=0.1))
        self.assertFalse(self.controls.touches)
        self.assertFalse(self.inputState.isSet('forward'))
        self.assertFalse(self.inputState.isSet('turnRight'))

    def test_use_and_back_send_existing_game_events_with_balanced_release(self):
        with patch.object(TouchControls.messenger, 'send') as send:
            self.controls._begin(1, *self.position('use'))
            self.controls._end(1, 0, 0)
            self.controls._begin(2, *self.position('back'))
            self.controls._releaseAll()
            self.controls._begin(3, *self.position('chat'))
            self.controls._end(3, 0, 0)
            self.assertEqual(send.call_args_list, [
                unittest.mock.call('shift'), unittest.mock.call('shift-up'),
                unittest.mock.call('escape'), unittest.mock.call('escape-up'),
                unittest.mock.call('enter'), unittest.mock.call('enter-up')])

    def test_button_and_stick_feedback_reset_on_cancel(self):
        idle = self.controls.frames['jump'].options['geom_color']
        self.controls._begin(1, *self.position('jump'))
        self.assertNotEqual(self.controls.frames['jump'].options['geom_color'], idle)
        self.controls._begin(2, *self.position('move'))
        self.controls._move(2, *self.position('move', dx=1))
        x, _, z = self.controls.stick.options['pos']
        self.assertGreater(x, 0)
        self.assertLessEqual(x * x + z * z, self.controls.AREAS['move'][3] ** 2)
        self.controls._releaseAll()
        self.assertEqual(self.controls.frames['jump'].options['geom_color'], idle)
        self.assertEqual(self.controls.stick.options['pos'], (0, 0, 0))

    def test_real_gui_and_input_state_preserve_hardware_input_on_destroy(self):
        from direct.controls import InputState
        from direct.gui.DirectGui import DirectFrame

        root = NodePath('touch-controls-test')
        self.addCleanup(root.removeNode)
        pandaMessenger = patch.object(InputState, 'messenger', TouchControls.messenger,
                                     create=True)
        pandaMessenger.start()
        self.addCleanup(pandaMessenger.stop)
        state = InputState.InputState()
        state.set('forward', True, 'keyboard')
        with patch.object(TouchControls, 'DirectFrame', DirectFrame):
            controls = TouchControls.TouchControls(root, root, self.avatar, state)
        self.addCleanup(controls.destroy)
        controls._begin(1, *self.position('move', dx=0.06, dz=0.06))
        self.assertTrue(state.isSet('turnRight'))
        self.assertGreater(controls.stick.getX(), 0)
        self.assertFalse(controls.frames['move'].isHidden())
        controls.destroy()
        self.assertFalse(state.isSet('turnRight'))
        self.assertTrue(state.isSet('forward'))
        self.assertTrue(controls.stick.isEmpty())

    def test_hidden_or_disabled_entry_focus_does_not_block_gameplay(self):
        from direct.gui.DirectEntry import DirectEntry
        from panda3d.core import PGItem

        root = NodePath('touch-entry-test')
        self.addCleanup(root.removeNode)
        entry = DirectEntry(parent=root, focus=1)
        self.addCleanup(entry.destroy)
        with patch.object(TouchControls, 'PGItem', PGItem):
            self.controls._update(SimpleNamespace(cont='continue'))
            self.assertFalse(self.controls.active)
            entry.hide()
            self.controls._update(SimpleNamespace(cont='continue'))
            self.assertTrue(self.controls.active)
            entry.show()
            entry['state'] = TouchControls.DGG.DISABLED
            self.controls._update(SimpleNamespace(cont='continue'))
            self.assertTrue(self.controls.active)

    def test_destroyed_focused_entry_does_not_block_gameplay(self):
        from direct.gui.DirectEntry import DirectEntry
        from panda3d.core import PGItem

        root = NodePath('touch-destroyed-entry-test')
        self.addCleanup(root.removeNode)
        entry = DirectEntry(parent=root, focus=1)
        leaked = entry.guiItem
        with patch.object(TouchControls, 'PGItem', PGItem):
            self.controls._update(SimpleNamespace(cont='continue'))
            self.assertFalse(self.controls.active)
            entry.destroy()
            # A still-referenced PGEntry stays the active focus item after destroy.
            self.assertEqual(PGItem.getFocusItem(), leaked)
            self.controls._update(SimpleNamespace(cont='continue'))
            self.assertTrue(self.controls.active)
            self.controls._begin(1, *self.position('move', dz=0.1))
            self.assertTrue(self.inputState.isSet('forward'))

    def test_look_drag_turns_fps_camera_without_tilting(self):
        camera = SimpleNamespace(
            getName=lambda: 'FPS', isSubjectMoving=lambda: False,
            isWeaponEquipped=lambda: False, setH=Mock(), getP=lambda: 0,
            setP=Mock(), MinP=-50, MaxP=20, baseH=None)
        self.avatar.cameraFSM.getCurrentCamera = lambda: camera
        self.controls._begin(1, *self.position('look'))
        self.controls._move(1, *self.position('look', dx=0.1, dz=0.1))
        camera.setH.assert_called_once()
        camera.setP.assert_not_called()

    def test_swipe_outside_controls_turns_camera_after_slop_while_moving(self):
        camera = SimpleNamespace(getName=lambda: 'Orbit', getRotation=lambda: 0,
                                 setRotation=Mock(), getEscapement=lambda: 10,
                                 getMinEsc=lambda: 0, getMaxEsc=lambda: 20,
                                 setEscapement=Mock(), applyEscapement=Mock())
        self.avatar.cameraFSM.getCurrentCamera = lambda: camera
        self.controls._begin(1, *self.position('move', dz=0.1))
        x, y = self.window.getXSize() / 2, self.window.getYSize() / 2
        self.controls._begin(2, x, y)
        self.controls._begin(3, x + 300, y)
        self.controls._move(2, x + 10, y)
        camera.setRotation.assert_not_called()
        self.controls._move(2, x + 200, y)
        camera.setRotation.assert_not_called()
        self.controls._move(2, x + 400, y)
        camera.setRotation.assert_called_once()
        self.assertLess(camera.setRotation.call_args.args[0], 0)
        camera.setEscapement.assert_not_called()
        self.assertTrue(self.inputState.isSet('forward'))
        self.controls._end(2, 0, 0)
        self.controls._begin(4, x, y)
        self.assertIn(4, self.controls.touches)
        self.assertTrue(self.inputState.isSet('forward'))

    def test_fps_camera_eases_back_behind_pirate_only_while_moving(self):
        state = {'h': 90.0, 'p': -20.0, 'moving': False}
        camera = SimpleNamespace(
            getName=lambda: 'FPS', baseH=None,
            isSubjectMoving=lambda: state['moving'],
            getH=lambda: state['h'], setH=lambda h: state.update(h=h),
            getP=lambda: state['p'], setP=lambda p: state.update(p=p))
        self.avatar.cameraFSM.getCurrentCamera = lambda: camera
        self.controls._recenterCamera(0.1)
        self.assertEqual((state['h'], state['p']), (90.0, -20.0))
        state['moving'] = True
        self.controls._recenterCamera(0.1)
        self.assertTrue(0 < state['h'] < 90 and -20 < state['p'] < 0)
        for _ in range(30):
            self.controls._recenterCamera(0.1)
        self.assertEqual((state['h'], state['p']), (0, 0))

    def test_cannon_look_reuses_aim_with_window_pixel_deltas(self):
        camera = SimpleNamespace(getName=lambda: 'Cannon', adjustAim=Mock())
        self.avatar.cameraFSM.getCurrentCamera = lambda: camera
        x, y = self.position('look')
        self.controls._begin(1, x, y)
        self.controls._move(1, x + 24, y - 16)
        dx, dy = camera.adjustAim.call_args.args
        self.assertAlmostEqual(dx, 24)
        self.assertAlmostEqual(dy, -16)

    def test_enabled_by_default_only_on_ios_and_can_be_disabled(self):
        config = SimpleNamespace(GetBool=lambda key, default: default)
        self.assertTrue(TouchControls.shouldEnableTouchControls(config, 'ios'))
        self.assertFalse(TouchControls.shouldEnableTouchControls(config, 'darwin'))
        disabled = SimpleNamespace(GetBool=lambda key, default: False)
        self.assertFalse(TouchControls.shouldEnableTouchControls(disabled, 'ios'))


if __name__ == '__main__':
    unittest.main()
