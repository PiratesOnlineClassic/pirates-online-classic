"""iOS-only UIKit editor -> real Panda keyboard device, preserving PGEntry rules."""

import ctypes
import json


def replacement(old, new):
    """Return a code-point range and committed insertion (never UTF-16 offsets)."""
    start = 0
    while start < min(len(old), len(new)) and old[start] == new[start]:
        start += 1
    end = len(old)
    tail = len(new)
    while end > start and tail > start and old[end - 1] == new[tail - 1]:
        end -= 1
        tail -= 1
    return start, end, new[start:tail]


class KeyboardBridge:
    def __init__(self, native, focused_entry, device, buttons):
        self.native = native
        self.focused_entry = focused_entry
        self.device = device
        self.buttons = buttons
        self.entry = None
        self.session = 0
        self.blur_after_input = None
        self.pending = []

    def press(self, button):
        self.device.button_down(button)
        self.device.button_up(button)

    def tick(self):
        # A queued Return must traverse dataLoop/eventManager before focus is cleared.
        if self.blur_after_input is not None:
            entry = self.blur_after_input
            self.blur_after_input = None
            if self.focused_entry() is entry:
                entry["focus"] = 0
        entry = self.focused_entry()
        if entry is not self.entry:
            self.entry = entry
            self.session += 1
            self.pending.clear()
        events = json.loads(self.native.POCIOSKeyboardDrain())
        self.pending.extend(event for event in events
                            if event["session"] == self.session and entry is not None)
        # Process at most one snapshot per Panda frame: text/overflow handlers may
        # alter the field, hide it, or even destroy it when input is traversed.
        if self.pending:
            event = self.pending.pop(0)
            kind = event["kind"]
            if kind == "edit":
                start, end, text = replacement(entry.get(), event["text"])
                entry.setCursorPosition(end)
                for _ in range(end - start):
                    self.press(self.buttons.backspace())
                for char in text:
                    if char not in "\r\n":
                        self.device.keystroke(ord(char))
                return
            if kind == "submit":
                self.press(self.buttons.enter())
                self.blur_after_input = entry
                return
            if kind == "dismiss":
                entry["focus"] = 0
                self.entry = None
                self.pending.clear()
                entry = None
        self.native.POCIOSKeyboardSync(
            self.session if entry is not None else 0,
            entry.get().encode("utf-8") if entry is not None else b"",
            int(entry["obscured"]) if entry is not None else 0,
        )


def create_bridge():
    from direct.gui.DirectEntry import DirectEntry
    from direct.gui.DirectGuiBase import DirectGuiWidget
    from direct.showbase import ShowBaseGlobal
    from panda3d.core import KeyboardButton, PGItem

    native = ctypes.CDLL(None)
    native.POCIOSKeyboardSync.argtypes = [ctypes.c_ulonglong, ctypes.c_char_p, ctypes.c_int]
    native.POCIOSKeyboardSync.restype = None
    native.POCIOSKeyboardDrain.argtypes = []
    native.POCIOSKeyboardDrain.restype = ctypes.c_char_p

    def focused_entry():
        focus = PGItem.getFocusItem()
        if focus is None:
            return None
        entry = DirectGuiWidget.guiDict.get(focus.getId())
        if (isinstance(entry, DirectEntry) and not entry.isEmpty()
                and not entry.isHidden() and entry.guiItem.getActive()):
            return entry
        return None

    class Device:
        def __getattr__(self, name):
            # ShowBase/window do not exist yet when the bootstrap installs us.
            return getattr(ShowBaseGlobal.base.win.getInputDevice(0), name)

    return KeyboardBridge(native, focused_entry, Device(), KeyboardButton)
