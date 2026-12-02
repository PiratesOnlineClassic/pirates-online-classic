import unittest

from ios_game_lifecycle import pump_until_active


class LifecycleTests(unittest.TestCase):
    def test_active_app_pumps_once_without_sleep(self):
        events = []
        pump_until_active(lambda duration: events.append(("pump", duration)),
                          lambda: True,
                          lambda duration: events.append(("sleep", duration)))
        self.assertEqual(events, [("pump", 0.001)])

    def test_inactive_app_waits_until_run_loop_processes_resume(self):
        events = []
        states = iter((False, False, False, True, True))
        pump_until_active(lambda duration: events.append(("pump", duration)),
                          lambda: next(states),
                          lambda duration: events.append(("sleep", duration)))
        self.assertEqual(events, [("pump", 0.001), ("pump", 0.05),
                                  ("sleep", 0.01), ("pump", 0.05)])


if __name__ == "__main__":
    unittest.main()
