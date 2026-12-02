"""Persistent crash, stall and input evidence for the iOS development host."""

import faulthandler
import os
import sys
import threading
import time
import traceback

INPUTS = ("forward", "reverse", "turnLeft", "turnRight", "jump")


class GameLog:
    def __init__(self, directory, keep=10, stall_seconds=8.0, clock=time.monotonic):
        os.makedirs(directory, exist_ok=True)
        old = sorted(name for name in os.listdir(directory)
                     if name.startswith("ios-") and name.endswith(".log"))
        for name in old[:max(0, len(old) - keep + 1)]:
            os.unlink(os.path.join(directory, name))
        self.path = os.path.join(directory, time.strftime("ios-%Y%m%d-%H%M%S-") + "%d.log" % os.getpid())
        self.file = open(self.path, "a", buffering=1, encoding="utf-8", errors="backslashreplace")
        self.stall_seconds = stall_seconds
        self.clock = clock
        self.next_arm = 0.0
        self.frames = 0
        faulthandler.enable(self.file, all_threads=True)
        threading.excepthook = lambda args: self.exception(
            "thread " + str(args.thread), args.exc_type, args.exc_value, args.exc_traceback)
        self.write("log started pid=%d" % os.getpid())

    def write(self, message):
        self.file.write("%s %s\n" % (time.strftime("%H:%M:%S"), message))

    def exception(self, context, exc_type=None, value=None, trace=None):
        if exc_type is None:
            exc_type, value, trace = sys.exc_info()
        self.write("exception in " + context)
        self.file.write("".join(traceback.format_exception(exc_type, value, trace)))
        self.file.flush()

    def capture_output(self):
        """Send native and Python stdout/stderr to the log file."""
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.flush()
        for fd in (1, 2):
            os.dup2(self.file.fileno(), fd)
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(line_buffering=True)

    def heartbeat(self):
        """Called once per frame; dumps every thread's stack if frames stop."""
        self.frames += 1
        now = self.clock()
        if now >= self.next_arm:
            faulthandler.dump_traceback_later(self.stall_seconds, repeat=True, file=self.file)
            self.next_arm = now + 1.0

    def pause(self):
        """Stop stall dumps while UIKit has the app suspended."""
        if self.next_arm:
            faulthandler.cancel_dump_traceback_later()
            self.next_arm = 0.0
            self.write("watchdog paused frames=%d" % self.frames)


class InputTrace:
    """Low-volume log of touch-control input and frame progress."""

    def __init__(self, log, base, input_state, interval=5.0):
        from direct.showbase.DirectObject import DirectObject

        self.log = log
        self.base = base
        self.input_state = input_state
        self.interval = interval
        self.next_report = 0.0
        self.next_uikit = 0.0
        self.last_size = None
        self.listener = DirectObject()
        for event in ("poc-touch-begin", "poc-touch-end", "poc-touch-cancel"):
            self.listener.accept(event, self.record, [event])
        for name in INPUTS:
            self.listener.accept(input_state.getEventName(name), self.record,
                                 ["input " + name])
        log.write("input trace installed " + self.snapshot())

    def snapshot(self):
        avatar = getattr(self.base, "localAvatar", None)
        state = pos = None
        if avatar is not None and not avatar.isEmpty():
            state = getattr(getattr(avatar, "gameFSM", None), "state", None)
            pos = tuple(round(value, 1) for value in avatar.getPos(self.base.render))
        win = self.base.win
        size = (win.getXSize(), win.getYSize()) if win is not None else None
        held = [name for name in INPUTS if self.input_state.isSet(name)]
        return "frames=%d state=%s pos=%s size=%s held=%s touch=%s" % (
            self.log.frames, state, pos, size, held, self.touch_state(avatar))

    @staticmethod
    def touch_state(avatar):
        controls = getattr(avatar, "touchControls", None)
        if controls is None:
            return None
        gui = getattr(avatar, "guiMgr", None)
        game = getattr(avatar, "gameFSM", None)
        try:
            from panda3d.core import PGItem
            from direct.gui.DirectGuiBase import DirectGuiWidget
            item = PGItem.getFocusItem()
            focus = None if item is None else "%s(active=%s guiDict=%s)" % (
                item.getName(), item.getActive(),
                item.getId() in DirectGuiWidget.guiDict)
        except Exception as error:
            focus = "?%r" % (error,)
        try:
            import builtins
            properties = builtins.base.win.getProperties()
            foreground = properties.getForeground() if properties.hasForeground() else "unset"
        except Exception as error:
            foreground = "?%r" % (error,)
        return ("active=%s game=%s transition=%s gui=%s ignoreKeys=%s focus=%s "
                "foreground=%s touches=%s") % (
            controls.active, getattr(game, "state", None),
            game.isInTransition() if game is not None else None,
            getattr(gui, "state", None), getattr(gui, "ignoreAllKeys", None),
            focus, foreground, dict(controls.touches))

    def record(self, event, *args):
        self.log.write("event %s args=%s %s" % (event, args, self.snapshot()))

    def tick(self):
        now = self.log.clock()
        if now >= self.next_report:
            self.next_report = now + self.interval
            self.log.write("heartbeat " + self.snapshot())
        win = self.base.win
        size = (win.getXSize(), win.getYSize()) if win is not None else None
        if size != self.last_size or now >= self.next_uikit:
            self.last_size = size
            self.next_uikit = now + 30.0
            try:
                import ios_game_uikit
                self.log.write("size %s\n%s" % (size, ios_game_uikit.describe()))
            except Exception:
                self.log.exception("uikit snapshot")
