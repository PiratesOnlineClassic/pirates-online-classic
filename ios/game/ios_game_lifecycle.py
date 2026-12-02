"""Cooperate with UIKit while the single-threaded Panda loop is running."""

# CFRunLoopRunInMode result when returnAfterSourceHandled stopped it early.
HANDLED_SOURCE = 4
# Bounds a frame's UIKit work if a source keeps re-signalling itself.
MAX_SOURCES_PER_FRAME = 64


def pump_until_active(run_loop, is_active, sleep):
    # Drain every pending source (each touch callback is one), so touch moves
    # are delivered as they happen instead of one per frame lagging behind.
    for _ in range(MAX_SOURCES_PER_FRAME):
        if run_loop(0.0) != HANDLED_SOURCE:
            break
    while not is_active():
        run_loop(0.05)
        if not is_active():
            sleep(0.01)
