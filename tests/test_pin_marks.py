"""The pin marks stay until the last flush of a sync succeeds (D52), on the emulated drive of drive.py.

The pin marks of a metadata area say which of its chunks were written back since the last flush, which of those failed,
and which chunks a discard cleared, whose entries wait to be zeroed. A suspend whose sync is refused keeps them, and the
same table resumed, or the next one, holds them as its own; a sync takes them off only once its last flush succeeds. Else
a drive that drops a write with a refused flush leaves the trailing copy of the CRC accepting the data before.
"""

import errno
import os
import re
import time

import pytest

from conftest import UPPER_NAME, device_status, read_kmsg, trace_mark
from drive import Fault
from harness import DATA_SECTORS, QUIET_SECTOR, metadata_sectors, pattern, run, slot_entries

# A chunk udev does not read: its metadata is read, and its copies settled, when the test says
CHUNK = QUIET_SECTOR
ZEROS = bytes(DATA_SECTORS * 512)
OLD, NEW, NEXT = (pattern(name, DATA_SECTORS) for name in ("old", "new", "next"))
NAMES = {ZEROS: "zeros", OLD: "old", NEW: "new", NEXT: "next"}
WAIT_SECONDS = 10


def wait_until(done, what):
    """Waits for the driver to do something after a flush from above has completed, as the trailing copies are written
    then."""
    deadline = time.monotonic() + WAIT_SECONDS
    while not done():
        assert time.monotonic() < deadline, what
        time.sleep(0.01)


def data_sector(stack):
    return stack.lower_layout.slot_sector(stack.lower_layout.slot(CHUNK))


def covers(start, count=DATA_SECTORS):
    return lambda sector: start <= sector < start + count


def read_chunk(stack):
    """The name of what the chunk reads, "error" for a read that fails, "other" for anything else."""
    try:
        return NAMES.get(stack.upper.read(CHUNK, DATA_SECTORS), "other")
    except OSError as error:
        assert error.errno == errno.EIO
        return "error"


def refuse_flushes(*drops):
    """The faults of a drive that refuses the next flushes, one for each item of drops, each dropping the sectors that
    item names, or nothing for None."""
    left = list(drops)

    def faults(request):
        if request.op == "flush" and left:
            drop = left.pop(0)
            return Fault(drops=drop)

    faults.left = left
    return faults


def change_table(how, *options):
    """Suspends the device and resumes it, the same table or a new one loaded first."""
    if how == "reload":
        run("dmsetup", "reload", *options, UPPER_NAME, stdin=table_of())
    run("dmsetup", "suspend", UPPER_NAME)
    trace_mark("Damaged")
    run("dmsetup", "resume", UPPER_NAME)


def table_of():
    return run("dmsetup", "table", UPPER_NAME).stdout


def written_again(stack):
    """OLD written and flushed, then NEW written to the cache."""
    stack.upper.write(CHUNK, OLD)
    stack.upper.flush_settled()
    stack.drive.forget()
    stack.upper.write(CHUNK, NEW)


@pytest.mark.parametrize("how", ["resume", "reload"])
def test_a_suspend_whose_sync_dropped_the_data_keeps_the_marks(emulated, how):
    """The sync of a suspend is refused and the drive drops the data written back with it; the same table resumed, or the
    next one, acknowledges a flush. The data before must not read by the trailing copy of its CRC, which no sync wrote
    (finding 66)."""
    stack = emulated
    written_again(stack)
    faults = refuse_flushes(covers(data_sector(stack)))
    stack.drive.faults = faults
    change_table(how)
    assert not faults.left, "the flush was not refused"
    stack.drive.faults = lambda request: None
    stack.upper.flush_settled()
    assert read_chunk(stack) in ("new", "error")


# On the smallest pools a write back pins the metadata areas of the parity regions of its stripe too, more than the two
# there hold, so the driver syncs by itself before the flush this test refuses.
@pytest.mark.normal_pools
def test_a_last_flush_refused_keeps_the_marks(emulated):
    """Two refused flushes, as of a dying drive: the first drops the data written back, the last of the next sync the
    trailing copy of its CRC. After a suspend and a resume the data before must not read by that copy (finding 70)."""
    stack = emulated
    written_again(stack)
    data = data_sector(stack)
    _, trail = metadata_sectors(CHUNK, stack.lower_sectors)
    state = {"trail": False, "data": True}

    def faults(request):
        if request.op == "write" and request.covers(trail):
            state["trail"] = True
        if request.op != "flush":
            return None
        if state["data"]:
            state["data"] = False
            return Fault(drops=covers(data))
        if state["trail"]:
            state["trail"] = None
            return Fault(drops=lambda sector: sector == trail)
        return None

    stack.drive.faults = faults
    with pytest.raises(OSError):
        stack.upper.flush()
    stack.upper.flush()
    wait_until(lambda: state["trail"] is None, "the last flush was not refused")
    stack.drive.faults = lambda request: None
    change_table("resume")
    stack.upper.flush_settled()
    assert read_chunk(stack) in ("new", "error")


def reads_after_any_loss(stack):
    """What the chunk reads after a loss of power at each request since the last forget() that made anything durable."""
    recording = stack.drive.recording()
    found = []
    for request in recording.requests:
        if request.op != "flush" and not request.fua:
            continue
        stack.lose_power(state=recording.state_after(request.index))
        found.append(read_chunk(stack))
    return found


# On the smallest pools a write back pins the metadata areas of the parity regions of its stripe too, more than the two
# there hold, so the driver syncs by itself before the flush this test refuses, and takes no barrier of its own.
@pytest.mark.normal_pools
def test_a_write_back_after_a_refused_last_flush_takes_a_barrier(emulated):
    """The last flush of a sync is refused: the trailing copy may not be on the drive, so the next write back of the chunk
    waits for a sync that writes it again, and a loss of power in that write back leaves a copy that accepts the data
    there (finding 45)."""
    stack = emulated
    written_again(stack)
    _, trail = metadata_sectors(CHUNK, stack.lower_sectors)
    seen = [False]

    def faults(request):
        if request.op == "write" and request.covers(trail):
            seen[0] = True
        elif request.op == "flush" and seen[0]:
            seen[0] = None
            return Fault()
        return None

    stack.drive.faults = faults
    stack.upper.flush()
    wait_until(lambda: seen[0] is None, "the last flush was not refused")
    stack.drive.faults = lambda request: None
    barriers = device_status()["barriers"]
    stack.drive.forget()
    stack.upper.write(CHUNK, NEXT)
    stack.upper.flush_settled()
    assert device_status()["barriers"] > barriers
    found = reads_after_any_loss(stack)
    assert found[-1] == "next" and set(found) <= {"new", "next"}, found


@pytest.mark.parametrize("how", ["resume", "reload"])
def test_the_entries_of_a_discard_before_a_failed_suspend_are_zeroed(emulated, how):
    """A chunk is discarded, and the sync of the suspend is refused: the next sync, of the same table or the next one,
    zeroes its entries in both copies, as the old data would pass them once the block of the bitmap is lost."""
    stack = emulated
    stack.upper.write(CHUNK, OLD)
    stack.upper.flush_settled()
    stack.upper.discard(CHUNK, DATA_SECTORS)
    faults = refuse_flushes(None)
    stack.drive.faults = faults
    change_table(how)
    assert not faults.left, "the flush was not refused"
    stack.drive.faults = lambda request: None
    stack.upper.flush_settled()
    lead, trail = slot_entries(stack.lower, stack.lower_layout, stack.lower_layout.slot(CHUNK))
    assert lead == [0] * DATA_SECTORS and trail == [0] * DATA_SECTORS, (lead, trail)
    assert read_chunk(stack) == "zeros"


def test_the_entries_zeroed_before_a_refused_last_flush_are_zeroed_again(emulated):
    """A chunk is discarded, and the last flush of the sync that zeroes its entries is refused, dropping the writes of both
    copies: the marks stay, and the next sync zeroes the entries again, as the old data would pass them once the block of
    the bitmap is lost."""
    stack = emulated
    stack.upper.write(CHUNK, OLD)
    stack.upper.flush_settled()
    lead, trail = metadata_sectors(CHUNK, stack.lower_sectors)
    stack.upper.discard(CHUNK, DATA_SECTORS)
    seen = {"lead": False, "trail": False, "refused": False}

    def faults(request):
        if request.op == "write":
            seen["lead"] |= request.covers(lead)
            seen["trail"] |= request.covers(trail)
        elif request.op == "flush" and seen["lead"] and seen["trail"] and not seen["refused"]:
            seen["refused"] = True
            return Fault(drops=lambda sector: sector in (lead, trail))
        return None

    stack.drive.faults = faults
    stack.upper.flush()
    wait_until(lambda: seen["refused"], f"the last flush was not refused: {seen}")
    stack.drive.faults = lambda request: None
    stack.upper.flush_settled()
    entries = slot_entries(stack.lower, stack.lower_layout, stack.lower_layout.slot(CHUNK))
    assert entries == ([0] * DATA_SECTORS, [0] * DATA_SECTORS), entries


# On the smallest pools a write back pins the metadata areas of the parity regions of its stripe too, more than the two
# there hold, so the driver syncs by itself before the suspend whose flush this test refuses.
@pytest.mark.normal_pools
def test_a_removal_after_a_failed_suspend_says_the_marks_it_loses(emulated):
    """A removal loses the pin marks, as it loses a bitmap not written, and says how many chunks they were."""
    stack = emulated
    written_again(stack)
    stack.drive.faults = refuse_flushes(None)
    fd = os.open("/dev/kmsg", os.O_RDONLY | os.O_NONBLOCK)
    try:
        os.lseek(fd, 0, os.SEEK_END)
        stack.down()
        messages = [message for message in read_kmsg(fd) if "pin marks" in message]
    finally:
        os.close(fd)
    stack.drive.faults = lambda request: None
    stack.up()
    counts = [int(found.group(1)) for message in messages if (found := re.search(r"pin marks of (\d+) chunks", message))]
    assert counts and counts[0] > 0, messages


def test_a_table_read_only_holds_the_marks_handed_to_it(emulated):
    """The sync of a suspend drops the data written back, and a table read only follows: it holds the pin marks handed to
    it, so the data before does not read by the trailing copy, and writes nothing to the drive."""
    stack = emulated
    written_again(stack)
    stack.drive.faults = refuse_flushes(covers(data_sector(stack)))
    run("dmsetup", "reload", "--readonly", UPPER_NAME, stdin=table_of())
    run("dmsetup", "suspend", UPPER_NAME)
    trace_mark("Damaged")
    stack.drive.faults = lambda request: None
    stack.drive.forget()
    run("dmsetup", "resume", UPPER_NAME)
    stack.upper.close()
    stack.upper = type(stack.upper)(stack.upper_path, True)
    assert read_chunk(stack) in ("new", "error")
    assert not [request for request in stack.drive.requests if request.op == "write"]
