import unittest

from ios_game_lifecycle import (HANDLED_SOURCE, MAX_SOURCES_PER_FRAME,
                                pump_until_active)


class LifecycleTests(unittest.TestCase):
    def test_active_app_pumps_once_without_sleep(self):
        events = []
        pump_until_active(lambda duration: events.append(("pump", duration)),
                          lambda: True,
                          lambda duration: events.append(("sleep", duration)))
        self.assertEqual(events, [("pump", 0.0)])

    def test_active_app_drains_every_pending_source_in_one_frame(self):
        results = iter((HANDLED_SOURCE, HANDLED_SOURCE, HANDLED_SOURCE, 3))
        calls = []

        def run_loop(duration):
            calls.append(duration)
            return next(results)

        pump_until_active(run_loop, lambda: True, lambda duration: None)
        self.assertEqual(calls, [0.0] * 4)

    def test_drain_is_bounded_per_frame(self):
        calls = []

        def run_loop(duration):
            calls.append(duration)
            return HANDLED_SOURCE

        pump_until_active(run_loop, lambda: True, lambda duration: None)
        self.assertEqual(len(calls), MAX_SOURCES_PER_FRAME)

    def test_inactive_app_waits_until_run_loop_processes_resume(self):
        events = []
        states = iter((False, False, False, True, True))
        pump_until_active(lambda duration: events.append(("pump", duration)),
                          lambda: next(states),
                          lambda duration: events.append(("sleep", duration)))
        self.assertEqual(events, [("pump", 0.0), ("pump", 0.05),
                                  ("sleep", 0.01), ("pump", 0.05)])


if __name__ == "__main__":
    unittest.main()
