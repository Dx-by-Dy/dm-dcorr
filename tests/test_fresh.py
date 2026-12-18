"""A fresh chunk, written back since the last sync, is accepted by its leading copy only (D51), on the emulated drive of drive.py.

Until the sync after a write back, the trailing copy of the CRC of the chunk holds that of the data before it. When the
drive loses the write of the data, or a refused flush drops the parity, the data before must not pass by that copy: not in
a stripe operation, which would put it into the parity, nor in a rebuild. A discard of another member marks the stripe,
which drops its parity entries, so it waits until they are written back first.
"""

import errno
import time

import pytest

from conftest import UPPER_NAME, device_status, trace_mark, wait_for_write_back
from drive import Fault
from harness import DATA_SECTORS, QUIET_SECTOR, pattern, run

# A chunk udev does not read
A = QUIET_SECTOR
OLD, NEW, OTHER, GARBAGE = (pattern(name, DATA_SECTORS) for name in ("old", "new", "other member", "garbage"))
NAMES = {OLD: "old", NEW: "new"}
WAIT_SECONDS = 10


def stripe(stack):
    """The layout, the slot of A and the slot of another data member of its stripe."""
    layout = stack.lower_layout
    a = layout.slot(A)
    data = layout.stripe_members(a)[: layout.columns - layout.parity_columns]
    return layout, a, next(slot for slot in data if slot != a)


def lose_first_write(sector):
    """The faults of a drive that loses the first write over a sector, acknowledged."""
    left = [1]

    def faults(request):
        if request.op == "write" and request.covers(sector) and left[0]:
            left[0] -= 1
            return Fault(error=False)

    return faults


def wait_for_write(drive, sector):
    """Waits until the drive has taken a write over a sector."""
    deadline = time.monotonic() + WAIT_SECONDS
    while not any(request.op == "write" and request.covers(sector) for request in drive.requests):
        assert time.monotonic() < deadline, "no write back of the chunk"
        time.sleep(0.01)


def read_a(stack):
    """The name of what A reads, "error" for a read that fails, "other" for anything else."""
    try:
        return NAMES.get(stack.upper.read(A, DATA_SECTORS), "other")
    except OSError as error:
        assert error.errno == errno.EIO
        return "error"


def written_stripe(stack):
    """A and another member of its stripe written and flushed. Returns the lower sector of the data of A and the
    logical sector of the other member."""
    layout, a, b = stripe(stack)
    stack.upper.write(A, OLD)
    stack.upper.write(layout.logical(b), OTHER)
    stack.upper.flush_settled()
    stack.drive.forget()
    return layout.slot_sector(a), layout.logical(b)


@pytest.mark.parametrize("parity", ["written back", "in the cache"])
def test_a_lost_write_beside_a_discard_of_another_member(emulated, parity):
    """The drive loses the write back of A, then another member of the stripe is discarded, which marks it, before the
    sync: the resync must not take the old data of A into the parity, nor drop the delta of A while its parity entry
    holds it, so that A is rebuilt after the flush (finding 55)."""
    stack = emulated
    data, other = written_stripe(stack)
    stack.drive.faults = lose_first_write(data)
    stack.upper.write(A, NEW)
    if parity == "written back":
        wait_for_write_back()
    else:
        # The parity entry is written back a second after the data, by its age
        wait_for_write(stack.drive, data)
    stack.upper.discard(other, DATA_SECTORS)
    stack.upper.flush_settled()
    assert read_a(stack) == "new"


def test_a_lost_deferred_write_beside_a_discard_of_another_member(emulated):
    """The same with the parity of A deferred: the parity of new data has the new data until the resync, which rebuilds
    A from it."""
    stack = emulated
    data, other = written_stripe(stack)
    run("dmsetup", "message", UPPER_NAME, "0", "defer_parity", "1")
    stack.drive.faults = lose_first_write(data)
    stack.upper.write(A, NEW)
    wait_for_write_back()
    status = device_status()
    assert status["deferred_chunks"] == 1, status
    stack.upper.discard(other, DATA_SECTORS)
    stack.upper.flush_settled()
    assert read_a(stack) == "new"


# On the smallest pools a write back pins the metadata areas of the parity regions of its stripe too, more than the two
# there hold, so the driver syncs by itself before the flush whose first flush of the drive this test refuses.
@pytest.mark.normal_pools
def test_a_parity_dropped_does_not_rebuild_the_old_data(emulated):
    """The flush of the sync after the write back of A is refused, and the drive drops the parity with it; A reads new,
    then is damaged: the rebuild from the parity of before gives the old data, which the trailing copy of the CRC still
    accepts. The read must fail instead (finding 60)."""
    stack = emulated
    layout, a, _ = stripe(stack)
    data, _ = written_stripe(stack)
    parity = [layout.slot_sector(slot) for slot in layout.stripe_members(a)[layout.columns - layout.parity_columns:]]
    left = [1]

    def faults(request):
        if request.op == "flush" and left[0]:
            left[0] -= 1
            return Fault(drops=lambda sector: any(start <= sector < start + DATA_SECTORS for start in parity))

    stack.drive.faults = faults
    stack.upper.write(A, NEW)
    with pytest.raises(OSError):
        stack.upper.flush()
    assert not left[0], "the flush was not refused"
    assert read_a(stack) == "new"
    trace_mark("Damaged")
    stack.lower.write(data, GARBAGE)
    assert read_a(stack) == "error"
