import faulthandler
import os
import shutil
import threading
import time
import unittest

from ios_game_log import GameLog

HERE = os.path.dirname(os.path.abspath(__file__))


class GameLogTests(unittest.TestCase):
    def setUp(self):
        self.directory = os.path.join(HERE, ".test-logs")
        shutil.rmtree(self.directory, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.addCleanup(setattr, threading, "excepthook", threading.excepthook)
        self.addCleanup(faulthandler.disable)
        self.addCleanup(faulthandler.cancel_dump_traceback_later)

    def read(self, log):
        log.file.flush()
        with open(log.path) as stream:
            return stream.read()

    def test_stalled_frame_loop_dumps_main_thread_stack(self):
        log = GameLog(self.directory, stall_seconds=0.2)
        log.heartbeat()
        time.sleep(0.5)
        self.assertIn("test_stalled_frame_loop_dumps_main_thread_stack", self.read(log))

    def test_paused_watchdog_does_not_dump(self):
        log = GameLog(self.directory, stall_seconds=0.2)
        log.heartbeat()
        log.pause()
        time.sleep(0.4)
        self.assertNotIn("most recent call first", self.read(log))

    def test_exception_traceback_is_persisted(self):
        log = GameLog(self.directory)
        try:
            raise ValueError("forward freeze")
        except ValueError:
            log.exception("client_main")
        self.assertIn("ValueError: forward freeze", self.read(log))

    def test_old_logs_are_pruned(self):
        os.makedirs(self.directory)
        for index in range(5):
            open(os.path.join(self.directory, "ios-0%d.log" % index), "w").close()
        log = GameLog(self.directory, keep=3)
        self.assertEqual(sorted(os.listdir(self.directory)),
                         ["ios-03.log", "ios-04.log", os.path.basename(log.path)])


if __name__ == "__main__":
    unittest.main()
