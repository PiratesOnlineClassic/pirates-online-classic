import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from panda3d.core import (DataGraphTraverser, EventQueue, MouseButton, MouseWatcher,
                          MouseWatcherRegion, NodePath, PGButton, PGEntry, PGItem,
                          VirtualMouse)

from pirates.piratesgui import TouchTapAssist

WIDTH, HEIGHT = 2778, 1284
ASPECT = float(WIDTH) / HEIGHT


class Widget(NodePath):
    pass


class Window:
    def __init__(self):
        self.pointer = SimpleNamespace(getX=lambda: 0.0, getY=lambda: 0.0, pressure=0.0)

    def getXSize(self):
        return WIDTH

    def getYSize(self):
        return HEIGHT

    def getPointer(self, device):
        return self.pointer


class TouchTapAssistTests(unittest.TestCase):
    def setUp(self):
        self.window = Window()
        self.mouse = VirtualMouse('mouse')
        self.mouse.setWindowSize(WIDTH, HEIGHT)
        self.mouse.setMouseOn(True)
        self.graph = NodePath(self.mouse)
        self.watcher = MouseWatcher('watcher')
        self.graph.attachNewNode(self.watcher)
        self.watcher.setEnterPattern('%r-enter')
        self.watcher.setLeavePattern('%r-leave')
        self.watcher.setButtonDownPattern('%r-down')
        self.watcher.setButtonUpPattern('%r-up')
        self.traverser = DataGraphTraverser()
        self.render2d = NodePath('render2d')
        self.aspect2d = self.render2d.attachNewNode('aspect2d')
        self.aspect2d.setScale(1.0 / ASPECT, 1, 1)
        self.widgets = {}
        self.controls = None
        self.assist = TouchTapAssist.TouchTapAssist(
            lambda: self.watcher, lambda: self.window, widgets=self.widgets,
            touchControls=lambda: self.controls)
        self.queue = EventQueue.getGlobalEventQueue()
        self.drain()

    def drain(self):
        events = []
        while not self.queue.isQueueEmpty():
            events.append(self.queue.dequeueEvent().getName())
        return events

    def add(self, name, frame, sort, item=PGButton, parent=None, pos=(0, 0),
            drawn=True, region=None):
        node = item(name)
        node.setFrame(*frame)
        node.setActive(True)
        widget = Widget((parent or self.aspect2d).attachNewNode(node))
        widget.guiItem = node
        widget.setPos(pos[0], 0, pos[1])
        self.widgets[name] = widget
        if drawn:
            # Stand-in for the region PGTop culls for this item.
            watcherRegion = MouseWatcherRegion(name, *(region or self.assist._rect(widget)))
            watcherRegion.setSort(sort)
            self.watcher.addRegion(watcherRegion)
        return widget

    def frame(self, x, z, down, press=False, release=False):
        # VirtualMouse only takes whole pixels.
        px = int(round((x / ASPECT + 1.0) * 0.5 * WIDTH))
        py = int(round((1.0 - z) * 0.5 * HEIGHT))
        self.window.pointer = SimpleNamespace(getX=lambda: px, getY=lambda: py,
                                              pressure=1.0 if down else 0.0)
        self.mouse.setMousePos(px, py)
        if press:
            self.mouse.pressButton(MouseButton.one())
        if release:
            self.mouse.releaseButton(MouseButton.one())
        self.assist.preDataLoop()
        self.traverser.traverse(self.graph.node())
        self.assist.postDataLoop()

    def tap(self, *points):
        """Press at the first aspect2d point, drag through the rest, release
        at the last; returns the MouseWatcher events."""
        self.frame(*points[0], down=True, press=True)
        for point in points[1:]:
            self.frame(*point, down=True)
        self.frame(*points[-1], down=False, release=True)
        return self.drain()

    def assertClicked(self, name, events):
        self.assertIn(name + '-down', events)
        self.assertIn(name + '-up', events)
        down, up = events.index(name + '-down'), events.index(name + '-up')
        self.assertNotIn(name + '-leave', events[down:up], events)

    def assertNotPressed(self, name, events):
        self.assertNotIn(name + '-down', events)

    def test_near_miss_activates_nearest_button(self):
        self.add('ok', (-0.05, 0.05, -0.03, 0.03), 1)
        self.assertIsNone(self.watcher.getOverRegion(0.09 / ASPECT, 0))
        self.assertClicked('ok', self.tap((0.09, 0)))
        self.assertEqual(self.watcher.getFrame(), (-1, 1, -1, 1))

    def test_tap_far_away_passes_through(self):
        self.add('ok', (-0.05, 0.05, -0.03, 0.03), 1)
        self.assertEqual(self.tap((0.3, 0)), [])

    def test_direct_hit_wins_over_nearer_edge_neighbour(self):
        self.add('a', (0, 0.1, -0.05, 0.05), 1)
        self.add('b', (0.105, 0.3, -0.05, 0.05), 2)
        events = self.tap((0.098, 0))
        self.assertClicked('a', events)
        self.assertNotPressed('b', events)

    def test_closest_of_two_neighbours_wins(self):
        self.add('a', (-0.2, 0, -0.05, 0.05), 1)
        self.add('b', (0.05, 0.2, -0.05, 0.05), 2)
        events = self.tap((0.03, 0))
        self.assertClicked('b', events)
        self.assertNotPressed('a', events)

    def test_finger_drift_before_release_still_clicks(self):
        self.add('ok', (-0.05, 0.05, -0.03, 0.03), 1)
        self.assertClicked('ok', self.tap((0.045, 0), (0.06, 0.01), (0.07, 0.02)))

    def test_drag_far_from_pressed_button_does_not_click(self):
        self.add('ok', (-0.05, 0.05, -0.03, 0.03), 1)
        events = self.tap((0.04, 0), (0.3, 0))
        self.assertIn('ok-down', events)
        self.assertIn('ok-leave', events[events.index('ok-down'):])

    def test_tap_on_panel_reaches_its_button(self):
        panel = self.add('panel', (-0.5, 0.5, -0.4, 0.4), 1, item=PGItem)
        self.add('ok', (-0.05, 0.05, -0.03, 0.03), 2, parent=panel)
        events = self.tap((0.09, 0))
        self.assertClicked('ok', events)
        self.assertNotPressed('panel', events)

    def test_overlay_never_passes_tap_to_button_behind(self):
        self.add('ok', (-0.05, 0.05, -0.03, 0.03), 1)
        self.add('dialog', (0.06, 0.8, -0.4, 0.4), 2, item=PGItem)
        events = self.tap((0.09, 0))
        self.assertIn('dialog-down', events)
        self.assertNotPressed('ok', events)

    def test_button_hidden_behind_overlay_is_skipped(self):
        self.add('ok', (-0.05, 0.05, -0.03, 0.03), 1)
        self.add('cover', (-0.1, 0.06, -0.2, 0.2), 2, item=PGItem)
        self.assertNotPressed('ok', self.tap((0.09, 0)))

    def test_clipped_part_of_scrolled_button_is_not_a_target(self):
        # Only the left half is visible inside its scrolled frame.
        self.add('row', (-0.05, 0.05, -0.03, 0.03), 1, region=(-0.05 / ASPECT, 0, -0.03, 0.03))
        self.assertNotPressed('row', self.tap((0.09, 0)))
        self.assertClicked('row', self.tap((-0.09, 0)))

    def test_undrawn_button_is_not_a_target(self):
        self.add('ok', (-0.05, 0.05, -0.03, 0.03), 1, drawn=False)
        self.assertEqual(self.tap((0.09, 0)), [])

    def test_near_miss_focuses_entry(self):
        self.add('name', (-0.3, 0.3, -0.03, 0.03), 1, item=PGEntry)
        self.assertClicked('name', self.tap((0, 0.07)))

    def test_tap_shorter_than_a_frame_still_snaps(self):
        self.add('ok', (-0.05, 0.05, -0.03, 0.03), 1)
        self.frame(0.5, 0.5, down=False)
        self.drain()
        self.frame(0.09, 0, down=False, press=True, release=True)
        self.assertClicked('ok', self.drain())

    def test_touch_controls_move_zone_is_left_alone(self):
        self.controls = SimpleNamespace(active=True, MOVE_ZONE=(0.4, 0.9))
        left = -ASPECT + 0.3
        self.add('chat', (-0.05, 0.05, -0.03, 0.03), 1, pos=(left, -0.7))
        self.assertNotPressed('chat', self.tap((left + 0.09, -0.7)))
        self.controls.active = False
        self.assertClicked('chat', self.tap((left + 0.09, -0.7)))

    def test_desktop_is_unchanged(self):
        showBase = SimpleNamespace(config=Mock(), taskMgr=Mock())
        showBase.config.GetBool.return_value = True
        showBase.config.GetFloat.return_value = 0.06
        self.assertIsNone(TouchTapAssist.install(showBase, platform='darwin'))
        showBase.taskMgr.add.assert_not_called()
        assist = TouchTapAssist.install(showBase, platform='ios')
        self.assertIsNotNone(assist)
        sorts = sorted(call.kwargs['sort'] for call in showBase.taskMgr.add.call_args_list)
        self.assertEqual(sorts, [-51, -49])
        assist = TouchTapAssist.install(showBase, platform='android')
        self.assertIsNotNone(assist)


if __name__ == '__main__':
    unittest.main()
