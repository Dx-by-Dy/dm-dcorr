"""A flush from above fails when a write back fails while it waits, on the emulated drive of drive.py.

The pass of the worker that serves a flush remembers that a write back failed, whatever comes over the chunk before
the pass ends: a write from above over the failed entry takes it off the count of the failed ones, but its data is only
in RAM (finding 54).
"""

import threading
import time

from conftest import device_status
from drive import Fault
from harness import DATA_SECTORS, QUIET_SECTOR, metadata_sectors, pattern

X = QUIET_SECTOR
# Another chunk, a few regions on, so that its write back is a job of its own, with a metadata block of its own
Y = QUIET_SECTOR + 4096
OLD, NEW, NEXT = (pattern(name, DATA_SECTORS) for name in ("old", "new", "next"))
WAIT_SECONDS = 10


def test_a_flush_fails_when_a_write_back_failed_and_was_written_over(emulated):
    """The drive refuses the leading metadata of the write back of X and holds that of Y; meanwhile X is written again
    from above. The flush must fail, as the data of X is only in RAM."""
    stack = emulated
    lead_x, _ = metadata_sectors(X, stack.lower_sectors)
    lead_y, _ = metadata_sectors(Y, stack.lower_sectors)
    assert lead_x // 8 != lead_y // 8
    stack.upper.write(X, OLD)
    stack.upper.write(Y, OLD)
    stack.upper.flush_settled()

    y_data = stack.lower_layout.slot_sector(stack.lower_layout.slot(Y))
    held = threading.Event()
    state = {"refused": False, "held": False}

    def faults(request):
        if request.op != "write":
            return None
        if request.covers(lead_x) and not state["refused"]:
            state["refused"] = True
            return Fault()
        if request.covers(y_data) and state["refused"] and not state["held"]:
            state["held"] = True
            held.wait(WAIT_SECONDS)
        return None

    stack.drive.faults = faults
    stack.upper.write(X, NEW)
    stack.upper.write(Y, NEW)
    outcome = {}

    def flush():
        try:
            stack.upper.flush()
            outcome["ok"] = True
        except OSError as error:
            outcome["error"] = error

    flusher = threading.Thread(target=flush)
    flusher.start()
    deadline = time.monotonic() + WAIT_SECONDS
    while not (device_status()["failed"] and state["held"]):
        assert time.monotonic() < deadline, f"the write back of X did not fail while that of Y was held: {state}"
        time.sleep(0.01)
    stack.upper.write(X, NEXT)
    held.set()
    flusher.join(WAIT_SECONDS)
    assert not flusher.is_alive()
    stack.drive.faults = lambda request: None
    assert "error" in outcome, "the flush succeeded with X only in RAM"
    stack.upper.flush_settled()
    stack.lose_power()
    assert stack.upper.read(X, DATA_SECTORS) == NEXT

