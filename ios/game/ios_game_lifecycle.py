"""Cooperate with UIKit while the single-threaded Panda loop is running."""


def pump_until_active(run_loop, is_active, sleep):
    run_loop(0.001)
    while not is_active():
        run_loop(0.05)
        if not is_active():
            sleep(0.01)
