import math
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
        # iPhone 12 Pro Max in landscape.
        self.window = SimpleNamespace(getXSize=lambda: 2778, getYSize=lambda: 1284,
                                      getProperties=lambda: self.properties)
        self.game = SimpleNamespace(state='LandRoam', isInTransition=lambda: False)
        self.gui = SimpleNamespace(state='Interface', ignoreAllKeys=False,
                                   combatTray=SimpleNamespace(triggerSkillTraySkill=Mock()))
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
        x, z = self.controls.centers[name]
        height = self.window.getYSize()
        return (x + dx) * height / 2, (2 - z - dz) * height / 2

    def setState(self, state):
        self.game.state = state
        self.controls._update(SimpleNamespace(cont='continue'))

    def test_move_jump_and_action_are_independent_and_balanced(self):
        self.inputState.set('forward', True, 'keyboard')
        with patch.object(TouchControls.messenger, 'send') as send:
            self.controls._begin(1, *self.position('move'))
            self.controls._move(1, *self.position('move', dx=0.1, dz=0.1))
            self.controls._begin(2, *self.position('jump'))
            self.controls._begin(3, *self.position('action'))
            self.assertTrue(self.inputState.isSet('forward'))
            self.assertTrue(self.inputState.isSet('slideRight'))
            self.assertTrue(self.inputState.isSet('jump'))
            self.controls._end(1, 0, 0)
            self.controls._end(2, 0, 0)
            self.controls._end(3, 0, 0)
            self.assertTrue(self.inputState.isSet('forward'))
            self.assertFalse(self.inputState.isSet('slideRight'))
            self.assertFalse(self.inputState.isSet('jump'))
            self.assertEqual(send.call_args_list, [unittest.mock.call('control'),
                                                    unittest.mock.call('control-up')])

    def test_floating_stick_centers_under_finger_and_follows_drag(self):
        homeX, homeZ = self.controls.centers['move']
        radius = self.controls.AREAS['move'][3]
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

    def test_tap_far_from_the_stick_does_not_start_movement(self):
        x, y = self.position('move', dx=-0.2, dz=-0.55)
        self.controls._begin(1, x, y)
        self.assertEqual(self.controls.touches[1][0], 'swipe')
        self.assertFalse(any(self.inputState.isSet(name) for name in self.controls.STICK_INPUTS))

    def test_mostly_forward_push_does_not_turn(self):
        self.controls._begin(1, *self.position('move', dx=0.04, dz=0.12))
        self.assertTrue(self.inputState.isSet('forward'))
        self.assertFalse(self.inputState.isSet('slideRight'))

    def test_deadzone_and_direction_changes(self):
        self.controls._begin(1, *self.position('move'))
        self.controls._move(1, *self.position('move', dx=-0.1, dz=-0.1))
        self.assertTrue(self.inputState.isSet('reverse'))
        self.assertTrue(self.inputState.isSet('slideLeft'))
        self.controls._move(1, *self.position('move', dx=0.01, dz=0.01))
        self.assertFalse(self.inputState.isSet('reverse'))
        self.assertFalse(self.inputState.isSet('slideLeft'))
        self.controls._move(1, *self.position('move', dx=0.1, dz=0.1))
        self.assertTrue(self.inputState.isSet('forward'))
        self.assertTrue(self.inputState.isSet('slideRight'))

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

    def test_cannon_controls_stay_active_in_mouse_look(self):
        self.gui.state = 'MouseLook'
        self.controls._update(SimpleNamespace(cont='continue'))
        self.assertFalse(self.controls.active)
        self.game.state = 'Cannon'
        self.controls._update(SimpleNamespace(cont='continue'))
        self.assertTrue(self.controls.active)
        self.assertTrue(self.controls.frames['look'].visible)
        self.assertTrue(self.controls.frames['action'].visible)

    def test_every_control_is_reachable_on_phone_and_tablet_screens(self):
        for width, height in ((2778, 1284), (2400, 1200), (2048, 1536)):
            self.window = SimpleNamespace(getXSize=lambda: width, getYSize=lambda: height,
                                          getProperties=lambda: self.properties)
            TouchControls.base.win = self.window
            self.useSafeArea(width / height)
            self.controls._update(SimpleNamespace(cont='continue'))
            for index, name in enumerate(self.controls.MODES['Battle'][1]):
                pos = self.position(name)
                self.assertTrue(0 < pos[0] < width and 0 < pos[1] < height)
                self.controls._begin(index, *pos)
                self.assertEqual(self.controls.touches[index][0], name)
            self.controls._releaseAll()

    def useSafeArea(self, aspect):
        from pirates.piratesgui import SafeArea
        top, left, bottom, right = SafeArea.fallbackFractions(aspect)
        TouchControls.base.safeArea = SimpleNamespace(
            insets=(top * 2, left * 2 * aspect, bottom * 2, right * 2 * aspect))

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
        self.assertFalse(self.inputState.isSet('slideRight'))
        self.assertFalse(self.inputState.isSet('jump'))

    def test_resize_cancels_old_coordinate_gestures(self):
        self.controls._begin(1, *self.position('move', dz=0.1))
        self.window.getXSize = lambda: 1284
        self.window.getYSize = lambda: 2778
        self.controls._move(1, *self.position('move', dx=0.1))
        self.assertFalse(self.controls.touches)
        self.assertFalse(self.inputState.isSet('forward'))
        self.assertFalse(self.inputState.isSet('slideRight'))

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
        self.assertTrue(state.isSet('slideRight'))
        self.assertGreater(controls.stick.getX(), 0)
        self.assertFalse(controls.frames['move'].isHidden())
        controls.destroy()
        self.assertFalse(state.isSet('slideRight'))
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

    def test_moving_turns_pirate_toward_swiped_camera_without_moving_view(self):
        state = {'h': 90.0, 'p': -20.0, 'avatar': 10.0, 'moving': False}
        camera = SimpleNamespace(
            getName=lambda: 'FPS', baseH=None,
            isSubjectMoving=lambda: state['moving'],
            getH=lambda: state['h'], setH=lambda h: state.update(h=h),
            getP=lambda: state['p'], setP=lambda p: state.update(p=p))
        self.avatar.getH = lambda: state['avatar']
        self.avatar.setH = lambda h: state.update(avatar=h)
        self.avatar.cameraFSM.getCurrentCamera = lambda: camera
        self.controls._recenterCamera(0.1)
        self.assertEqual((state['h'], state['p'], state['avatar']), (90.0, -20.0, 10.0))
        state['moving'] = True
        self.controls._recenterCamera(0.1)
        self.assertTrue(0 < state['h'] < 90 and -20 < state['p'] < 0)
        self.assertAlmostEqual(state['avatar'] + state['h'], 100.0)
        for _ in range(30):
            self.controls._recenterCamera(0.1)
        self.assertEqual((state['h'], state['p']), (0, 0))
        self.assertAlmostEqual(state['avatar'], 100.0)

    def test_cannon_look_reuses_aim_with_window_pixel_deltas(self):
        camera = SimpleNamespace(getName=lambda: 'Cannon', adjustAim=Mock())
        self.avatar.cameraFSM.getCurrentCamera = lambda: camera
        x, y = self.position('look')
        self.controls._begin(1, x, y)
        self.controls._move(1, x + 24, y - 16)
        dx, dy = camera.adjustAim.call_args.args
        self.assertAlmostEqual(dx, 24)
        self.assertAlmostEqual(dy, -16)

    # HUD rects measured in game (aspect2d units) relative to their safe-area
    # anchor: (anchor, x0, x1, z0, z1).
    HUD_RECTS = {
        'chat panel': ('bottomLeft', 0, 0.894, 0, 0.592),
        'chat button': ('bottomLeft', 0, 0.096, 0, 0.092),
        'status': ('topLeft', 0, 0.76, -0.25, 0),
        'gold/options': ('bottomRight', -0.383, 0, 0, 0.172),
        'weapon/tonic': ('bottomRight', -0.70, -0.42, 0, 0.22),
        'journal': ('bottomRight', -0.28, 0, 0.11, 0.43),
        'chest icons': ('bottomRight', -0.193, 0, 0, 1.322),
        'radar': ('topRight', -0.403, 0, -0.40, 0),
        'tracked quest': ('topRight', -0.95, -0.30, -0.35, 0),
        'skill tray': ('bottomCenter', -0.65, 0.65, 0, 0.18),
        'reload': ('bottomCenter', -0.13, -0.01, 0.24, 0.36),
        'charge meter': ('bottomCenter', 0.42, 0.48, 0.2, 0.8),
    }

    def layoutAt(self, width, height, uiScale=1.0):
        self.window.getXSize = lambda: width
        self.window.getYSize = lambda: height
        self.useSafeArea(width / height)
        TouchControls.base.a2dBottomRight = SimpleNamespace(getSx=lambda: uiScale)
        self.controls._update(SimpleNamespace(cont='continue'))
        top, left, bottom, right = TouchControls.base.safeArea.insets
        return (left, 2.0 * width / height - right, bottom, 2 - top)

    def test_layout_stays_inside_safe_area_and_clear_of_hud(self):
        for width, height, uiScale, margin in (
                (2778, 1284, 1.0, 0.06), (2400, 1200, 1.0, 0.06),
                (2048, 1536, 1.0, 0.06), (2778, 1284, 1.3, 0.0)):
            left, right, bottom, top = self.layoutAt(width, height, uiScale)
            anchors = {'bottomLeft': (left, bottom), 'bottomRight': (right, bottom),
                       'topLeft': (left, top), 'topRight': (right, top),
                       'bottomCenter': ((left + right) / 2, bottom)}
            discs = {name: self.controls.centers[name] + (area[3],)
                     for name, area in self.controls.AREAS.items()}
            for name, (x, z, radius) in discs.items():
                where = (name, width, height, uiScale)
                self.assertGreaterEqual(2 * radius, 0.18, where)
                self.assertGreaterEqual(min(x - left, right - x, z - bottom, top - z) - radius,
                                        0.06, where)
                for hud, (anchor, x0, x1, z0, z1) in self.HUD_RECTS.items():
                    ax, az = anchors[anchor]
                    x0, x1, z0, z1 = (ax + x0 * uiScale, ax + x1 * uiScale,
                                      az + z0 * uiScale, az + z1 * uiScale)
                    gap = math.hypot(max(x0 - x, 0, x - x1), max(z0 - z, 0, z - z1)) - radius
                    self.assertGreaterEqual(gap, margin, where + (hud,))
                for other, (ox, oz, oradius) in discs.items():
                    if other < name:
                        self.assertGreaterEqual(
                            math.hypot(x - ox, z - oz) - radius - oradius, 0.04,
                            where + (other,))

    def test_side_stick_strafes_on_foot_and_in_water_but_turns_ship_and_cannon(self):
        for state, side in (('LandRoam', 'slide'), ('Battle', 'slide'), ('Emote', 'slide'),
                            ('WaterRoam', 'slide'), ('ShipPilot', 'turn'),
                            ('Cannon', 'turn')):
            self.setState(state)
            other = 'turn' if side == 'slide' else 'slide'
            with patch.object(TouchControls.messenger, 'send'):
                self.controls._begin(1, *self.position('move', dx=-0.1))
                self.assertTrue(self.inputState.isSet(side + 'Left'), state)
                self.assertFalse(self.inputState.isSet('forward'), state)
                self.controls._move(1, *self.position('move', dx=-0.1, dz=0.1))
                self.assertTrue(self.inputState.isSet('forward'), state)
                self.assertTrue(self.inputState.isSet(side + 'Left'), state)
                self.assertFalse(self.inputState.isSet(other + 'Left'), state)
                self.assertFalse(self.inputState.isSet(other + 'Right'), state)
                self.controls._end(1, 0, 0)
            self.assertFalse(any(self.inputState.isSet(name)
                                 for name in self.controls.STICK_INPUTS), state)

    def test_leaving_the_helm_mid_turn_leaves_no_stale_turn(self):
        self.setState('ShipPilot')
        with patch.object(TouchControls.messenger, 'send'):
            self.controls._begin(1, *self.position('move', dx=0.1))
        self.assertTrue(self.inputState.isSet('turnRight'))
        self.setState('LandRoam')
        self.assertFalse(self.inputState.isSet('turnRight'))
        self.controls._begin(2, *self.position('move', dx=0.1))
        self.assertTrue(self.inputState.isSet('slideRight'))
        self.assertFalse(self.inputState.isSet('turnRight'))

    def test_strafing_counts_as_moving_for_camera_recenter(self):
        import builtins
        from unittest.mock import MagicMock
        with patch.object(builtins, 'base', MagicMock(), create=True):
            from pirates.pirate import FPSCamera
        subject = SimpleNamespace(controlManager=SimpleNamespace(isEnabled=True))
        with patch.object(FPSCamera, 'inputState', self.inputState):
            self.controls._begin(1, *self.position('move', dx=-0.1))
            self.assertTrue(FPSCamera.FPSCamera.isSubjectMoving(SimpleNamespace(subject=subject)))
            self.controls._end(1, 0, 0)
            self.assertFalse(FPSCamera.FPSCamera.isSubjectMoving(SimpleNamespace(subject=subject)))

    def test_buttons_and_labels_follow_the_play_mode(self):
        expected = {
            'LandRoam': ({'move', 'look', 'action', 'jump', 'use', 'back', 'chat'}, 'DRAW'),
            'Battle': ({'move', 'look', 'action', 'jump', 'use', 'back', 'chat'}, 'ATTACK'),
            'LandTreasureRoam': ({'move', 'look', 'jump', 'use', 'back', 'chat'}, None),
            'Emote': ({'move', 'look', 'jump', 'chat'}, None),
            'WaterRoam': ({'move', 'look', 'use', 'chat'}, None),
            'WaterTreasureRoam': ({'move', 'look', 'use', 'chat'}, None),
            'ShipPilot': ({'move', 'look', 'jump', 'use', 'back', 'chat'}, None),
            'Cannon': ({'move', 'look', 'action', 'back', 'chat'}, 'FIRE'),
        }
        self.assertEqual(set(expected), set(self.controls.ACTIVE_STATES))
        for state, (names, label) in expected.items():
            self.setState(state)
            self.assertTrue(self.controls.active, state)
            shown = {name for name, frame in self.controls.frames.items() if frame.visible}
            self.assertEqual(shown, names, state)
            if label:
                self.assertEqual(self.controls.frames['action'].options['text'], label)
        self.assertEqual(self.controls.frames['look'].options['text'], 'AIM')

    def test_ship_helm_has_separate_port_and_starboard_broadside_buttons(self):
        from pirates.uberdog.UberDogGlobals import InventoryType

        self.setState('ShipPilot')
        with patch.object(TouchControls.messenger, 'send'):
            self.controls._begin(1, *self.position('jump'))
            self.controls._begin(2, *self.position('use'))
        self.assertEqual(self.controls.frames['jump'].options['text'], 'PORT')
        self.assertEqual(self.controls.frames['use'].options['text'], 'STBD')
        self.gui.combatTray.triggerSkillTraySkill.assert_has_calls([
            unittest.mock.call(InventoryType.SailBroadsideLeft),
            unittest.mock.call(InventoryType.SailBroadsideRight)])

    def test_hidden_button_is_not_pressed_and_tap_becomes_swipe(self):
        self.setState('WaterRoam')
        with patch.object(TouchControls.messenger, 'send') as send:
            self.controls._begin(1, *self.position('action'))
            self.controls._end(1, 0, 0)
        send.assert_not_called()

    def test_open_sea_chest_hides_right_buttons_but_keeps_stick(self):
        self.controls._update(SimpleNamespace(cont='continue'))
        self.controls._begin(1, *self.position('move', dz=0.1))
        self.controls._begin(2, *self.position('jump'))
        self.gui.seaChestActive = True
        self.controls._update(SimpleNamespace(cont='continue'))
        shown = {name for name, frame in self.controls.frames.items() if frame.visible}
        self.assertEqual(shown, {'move'})
        self.assertTrue(self.inputState.isSet('forward'))
        self.assertFalse(self.inputState.isSet('jump'))
        self.gui.seaChestActive = False
        self.gui.socialPanel = SimpleNamespace(isHidden=lambda: False)
        self.controls._update(SimpleNamespace(cont='continue'))
        self.assertEqual({n for n, f in self.controls.frames.items() if f.visible}, {'move'})
        self.gui.socialPanel = SimpleNamespace(isHidden=lambda: True)
        self.controls._update(SimpleNamespace(cont='continue'))
        self.assertTrue(self.controls.frames['jump'].visible)

    def test_drawing_weapon_keeps_stick_and_swipe_held(self):
        self.controls._update(SimpleNamespace(cont='continue'))
        with patch.object(TouchControls.messenger, 'send') as send:
            self.controls._begin(1, *self.position('move', dz=0.1))
            self.controls._begin(2, *self.position('action'))
            self.controls._begin(3, *self.position('look'))
            self.setState('Battle')
            self.assertTrue(self.inputState.isSet('forward'))
            self.assertEqual(set(self.controls.touches), {1, 2, 3})
            self.setState('LandTreasureRoam')
            self.assertEqual(set(self.controls.touches), {1, 3})
            self.assertEqual(send.call_args_list, [unittest.mock.call('control'),
                                                    unittest.mock.call('control-up')])

    def test_stick_look_and_buttons_work_together(self):
        camera = SimpleNamespace(getName=lambda: 'Orbit', getRotation=lambda: 0,
                                 setRotation=Mock())
        self.avatar.cameraFSM.getCurrentCamera = lambda: camera
        self.setState('Battle')
        with patch.object(TouchControls.messenger, 'send') as send:
            self.controls._begin(1, *self.position('move', dx=0.1, dz=0.1))
            x, y = self.window.getXSize() / 2, self.window.getYSize() / 2
            self.controls._begin(2, x, y)
            self.controls._begin(3, *self.position('action'))
            self.controls._begin(4, *self.position('jump'))
            self.controls._move(2, x + 100, y)
            self.controls._move(2, x + 150, y)
            self.controls._move(1, *self.position('move', dz=0.1))
            camera.setRotation.assert_called()
            self.assertTrue(self.inputState.isSet('forward'))
            self.assertFalse(self.inputState.isSet('slideRight'))
            self.assertTrue(self.inputState.isSet('jump'))
            for pointer in (3, 2, 1, 4):
                self.controls._end(pointer, 0, 0)
        self.assertFalse(self.controls.pressedInputs)
        self.assertEqual(send.call_args_list, [unittest.mock.call('control'),
                                                unittest.mock.call('control-up')])

    def test_ship_stick_raises_and_lowers_sails_like_w_and_s(self):
        self.setState('ShipPilot')
        with patch.object(TouchControls.messenger, 'send') as send:
            self.controls._begin(1, *self.position('move', dz=0.1))
            self.controls._move(1, *self.position('move', dx=0.02, dz=0.12))
            self.controls._move(1, *self.position('move', dz=-0.1))
            self.controls._end(1, 0, 0)
        self.assertEqual(send.call_args_list, [
            unittest.mock.call('arrow_up'), unittest.mock.call('arrow_up-up'),
            unittest.mock.call('arrow_down'), unittest.mock.call('arrow_down-up')])

    def test_ship_look_stops_camera_snapping_back_until_sailing_resumes(self):
        camera = SimpleNamespace(getName=lambda: 'Orbit', getRotation=lambda: 0,
                                 setRotation=Mock(), _lockAtRear=True,
                                 _disableRotateToRear=Mock(), _enableRotateToRear=Mock())
        self.avatar.cameraFSM.getCurrentCamera = lambda: camera
        self.setState('ShipPilot')
        x, y = self.position('look')
        self.controls._begin(1, x, y)
        self.controls._move(1, x + 40, y)
        self.assertFalse(camera._lockAtRear)
        camera._disableRotateToRear.assert_called()
        self.controls._end(1, 0, 0)
        camera._enableRotateToRear.assert_not_called()
        self.inputState.set('forward', True, 'keyboard')
        self.controls._begin(2, x, y)
        self.controls._end(2, 0, 0)
        camera._enableRotateToRear.assert_called_once()

    def test_world_click_catcher_only_in_battle_and_cannon(self):
        TouchControls.base.aspect2d = object()
        controls = TouchControls.TouchControls(object(), object(), self.avatar,
                                               inputState=self.inputState)
        self.addCleanup(controls.destroy)
        catcher = controls.worldCatcher
        self.assertEqual(catcher.options['sortOrder'], -1000)
        self.assertEqual(catcher.options['suppressMouse'], 1)
        for state, shown in (('LandRoam', False), ('Battle', True), ('Cannon', True),
                             ('ShipPilot', False), ('Cutscene', False), ('Battle', True)):
            self.game.state = state
            controls._update(SimpleNamespace(cont='continue'))
            self.assertEqual(catcher.visible, shown, state)
        controls.destroy()
        self.assertTrue(catcher.destroyed)

    def test_enabled_by_default_on_mobile_and_can_be_disabled(self):
        config = SimpleNamespace(GetBool=lambda key, default: default)
        self.assertTrue(TouchControls.shouldEnableTouchControls(config, 'ios'))
        self.assertTrue(TouchControls.shouldEnableTouchControls(config, 'android'))
        self.assertFalse(TouchControls.shouldEnableTouchControls(config, 'darwin'))
        disabled = SimpleNamespace(GetBool=lambda key, default: False)
        self.assertFalse(TouchControls.shouldEnableTouchControls(disabled, 'ios'))
        self.assertFalse(TouchControls.shouldEnableTouchControls(disabled, 'android'))


if __name__ == '__main__':
    unittest.main()
