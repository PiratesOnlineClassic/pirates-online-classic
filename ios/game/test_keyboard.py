import json
import unittest

from ios_game_keyboard import KeyboardBridge, replacement


class Entry:
    def __init__(self, text=""):
        self.text = text
        self.options = {"focus": 1, "obscured": 0}
        self.cursor = 0

    def get(self):
        return self.text

    def setCursorPosition(self, position):
        self.cursor = position

    def __getitem__(self, key):
        return self.options[key]

    def __setitem__(self, key, value):
        self.options[key] = value


class Native:
    def __init__(self):
        self.events = []
        self.synced = []

    def POCIOSKeyboardDrain(self):
        events, self.events = self.events, []
        return json.dumps(events)

    def POCIOSKeyboardSync(self, *args):
        self.synced.append(args)


class Device:
    def __init__(self):
        self.events = []

    def button_down(self, button):
        self.events.append(("down", button))

    def button_up(self, button):
        self.events.append(("up", button))

    def keystroke(self, codepoint):
        self.events.append(("text", codepoint))

    @staticmethod
    def backspace():
        return "backspace"

    @staticmethod
    def enter():
        return "enter"


class KeyboardTests(unittest.TestCase):
    def setUp(self):
        self.entry = Entry("A😀éZ")
        self.native = Native()
        self.device = Device()
        self.bridge = KeyboardBridge(self.native, self.focus, self.device, self.device)
        self.bridge.tick()

    def focus(self):
        if self.entry is not None and self.entry["focus"]:
            return self.entry
        return None

    def queue(self, kind, **values):
        self.native.events.append(dict(session=self.bridge.session, kind=kind, **values))

    def test_unicode_replacement_and_composed_delete_use_codepoints(self):
        self.assertEqual(replacement("A😀éZ", "A海Z"), (1, 3, "海"))
        self.queue("edit", text="A海Z")
        self.bridge.tick()
        self.assertEqual(self.entry.cursor, 3)
        self.assertEqual(self.device.events, [
            ("down", "backspace"), ("up", "backspace"),
            ("down", "backspace"), ("up", "backspace"), ("text", ord("海"))])
        self.assertEqual(replacement("e\u0301", ""), (0, 2, ""))

    def test_return_is_panda_button_then_blur_next_frame(self):
        self.queue("submit")
        self.bridge.tick()
        self.assertEqual(self.device.events, [("down", "enter"), ("up", "enter")])
        self.assertEqual(self.entry["focus"], 1)
        self.bridge.tick()
        self.assertEqual(self.entry["focus"], 0)
        self.assertEqual(self.native.synced[-1], (0, b"", 0))

    def test_hide_and_focus_loss_do_not_submit_or_reopen(self):
        self.queue("dismiss")
        self.bridge.tick()
        self.bridge.tick()
        self.assertEqual(self.device.events, [])
        self.assertEqual(self.native.synced[-1], (0, b"", 0))

    def test_destroy_or_switch_discards_stale_events(self):
        self.queue("edit", text="wrong field")
        self.entry = Entry("new")
        self.bridge.tick()
        self.assertEqual(self.device.events, [])
        self.assertEqual(self.native.synced[-1][1], b"new")

    def test_snapshots_wait_for_panda_traversal_and_callbacks(self):
        self.queue("edit", text="A海Z")
        self.queue("submit")
        self.bridge.tick()
        self.assertNotIn(("down", "enter"), self.device.events)
        self.entry.text = "A海Z"
        self.bridge.tick()
        self.assertEqual(self.device.events[-2:], [("down", "enter"), ("up", "enter")])

    def test_utf8_sync_and_no_linebreak_keystrokes(self):
        self.assertEqual(self.native.synced[-1][1], "A😀éZ".encode("utf-8"))
        self.queue("edit", text="A😀éZ\r\n海")
        self.bridge.tick()
        self.assertEqual(self.device.events, [("text", ord("海"))])


if __name__ == "__main__":
    unittest.main()
