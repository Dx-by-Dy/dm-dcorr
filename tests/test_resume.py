"""What a table does at its resume, before it reads anything (D50), on the emulated drive of drive.py.

What a table reads may be only in the cache of the drive, after a restart of the host or a suspend whose sync failed.
So it flushes the drive first; if the drive refuses that three times, the table is shut: it reads, and writes nothing
until the next resume.
"""

import errno

import pytest

from conftest import UPPER_NAME, device_status, trace_mark
from drive import Fault
from harness import BITMAP_LEAD, DATA_SECTORS, QUIET_SECTOR, bitmap_block_sector, bitmap_place, metadata_sectors, pattern, run

# A chunk udev does not read: its metadata is read, and its copies settled, when the test says
CHUNK = QUIET_SECTOR
ZEROS = bytes(DATA_SECTORS * 512)
OLD, NEW, NEXT = (pattern(name, DATA_SECTORS) for name in ("old", "new", "next"))
NAMES = {ZEROS: "zeros", OLD: "old", NEW: "new", NEXT: "next"}
ATTEMPTS = 3


def bitmap_sector(stack):
    """The leading copy of the block of the bitmap of written chunks that has the bit of the chunk."""
    group, index, _ = bitmap_place(stack.lower_layout, CHUNK)
    return bitmap_block_sector(stack.lower_layout, group, index, BITMAP_LEAD)


def writes_of(requests, sector):
    return [request.index for request in requests if request.op == "write" and request.covers(sector)]


def refuse_flushes(number, drops=None):
    """The faults of a drive that refuses the next flushes, as many as number."""
    left = [number]

    def faults(request):
        if request.op == "flush" and left[0]:
            left[0] -= 1
            return Fault(drops=drops)

    return faults


def suspend_and_resume():
    run("dmsetup", "suspend", UPPER_NAME)
    run("dmsetup", "resume", UPPER_NAME)


def written_twice(stack):
    """OLD, flushed, then NEW over it, up to the write of the trailing copy of its CRC: that copy is only in the cache of the
    drive. Returns the state."""
    stack.upper.write(CHUNK, OLD)
    stack.upper.flush_settled()
    stack.drive.forget()
    stack.upper.write(CHUNK, NEW)
    stack.upper.flush_settled()
    _, trail = metadata_sectors(CHUNK, stack.lower_sectors)
    state = stack.drive.state_after(writes_of(stack.drive.requests, trail)[0])
    assert trail in state.cache
    return state


def reads_after_any_loss(stack):
    """The names of what the chunk reads after a loss of power at each request since the last forget() that made anything
    durable, a flush or a write with FUA, with nothing of the cache of the drive kept; "error" for a read that fails."""
    recording = stack.drive.recording()
    found = []
    for request in recording.requests:
        if request.op != "flush" and not request.fua:
            continue
        stack.lose_power(state=recording.state_after(request.index))
        try:
            found.append(NAMES.get(stack.upper.read(CHUNK, DATA_SECTORS), "other"))
        except OSError as error:
            assert error.errno == errno.EIO
            found.append("error")
    return found


@pytest.mark.parametrize("table", ["new", "same"])
def test_a_resume_flushes_before_it_reads(emulated, table):
    """The first request of a resume that is not for the superblock is a flush: of a new table before the bitmaps, of the same
    one resumed before any metadata or data."""
    stack = emulated
    stack.upper.write(CHUNK, OLD)
    stack.upper.flush_settled()
    if table == "new":
        stack.down()
        stack.drive.forget()
        stack.up()
        first = next(r.index for r in stack.drive.requests if r.op == "read" and r.covers(bitmap_sector(stack)))
    else:
        run("dmsetup", "suspend", UPPER_NAME)
        stack.drive.forget()
        run("dmsetup", "resume", UPPER_NAME)
        assert stack.upper.read(CHUNK, DATA_SECTORS) == OLD
        first = next(r.index for r in stack.drive.requests if r.op == "read")
    assert "flush" in [request.op for request in stack.drive.requests[:first]]


def test_a_discard_in_the_cache_at_a_restart(emulated):
    """The clear of a bit is only in the cache of the drive when the host restarts: the next table takes it for durable.

    The trailing copy of the CRC is still that of the data before, so the write back that goes over the leading copy
    leaves the data below, whose bit a loss of power brings back, with no CRC.
    """
    stack = emulated
    state = written_twice(stack)
    stack.lose_power(state=state)
    stack.drive.forget()
    stack.upper.discard(CHUNK, DATA_SECTORS)
    stack.upper.flush()
    cleared = writes_of(stack.drive.requests, bitmap_sector(stack))[0]
    stack.restart_host(state=stack.drive.state_after(cleared))
    assert stack.upper.read(CHUNK, DATA_SECTORS) == ZEROS
    stack.drive.forget()
    stack.upper.write(CHUNK, NEXT)
    stack.upper.flush_settled()
    found = reads_after_any_loss(stack)
    assert found[-1] == "next" and set(found) <= {"zeros", "new", "next"}, found


def test_the_same_table_after_a_suspend_that_failed(emulated):
    """The sync of a suspend fails and the same table is resumed, with data that may be only in the cache of the drive: a read settles
    the chunk, which must not take the CRC of data a loss of power takes back."""
    stack = emulated
    stack.upper.write(CHUNK, OLD)
    stack.upper.flush_settled()
    stack.upper.write(CHUNK, NEW)
    stack.drive.faults = refuse_flushes(1)
    run("dmsetup", "suspend", UPPER_NAME)
    trace_mark("Damaged")
    stack.drive.forget()
    run("dmsetup", "resume", UPPER_NAME)
    assert stack.upper.read(CHUNK, DATA_SECTORS) == NEW
    stack.upper.flush_settled()
    found = reads_after_any_loss(stack)
    assert found[-1] == "new" and set(found) <= {"old", "new"}, found


def test_a_flush_refused_drops_what_the_table_read(emulated):
    """The first flush after a restart of the host is refused and drops the trailing copy of a CRC, the next ones succeed: the
    table must not go on with the copy it has read."""
    stack = emulated
    state = written_twice(stack)
    _, trail = metadata_sectors(CHUNK, stack.lower_sectors)
    stack.drive.faults = refuse_flushes(1, drops=lambda sector: sector == trail)
    stack.restart_host(state=state)
    assert stack.upper.read(CHUNK, DATA_SECTORS) == NEW
    stack.drive.forget()
    stack.upper.write(CHUNK, NEXT)
    for _ in range(2):  # the write back may fail with the flush refused, and be tried again
        try:
            stack.upper.flush()
        except OSError:
            pass
    stack.upper.flush_settled()
    found = reads_after_any_loss(stack)
    assert found[-1] == "next" and set(found) <= {"new", "next"}, found


def test_a_table_whose_flushes_are_refused_is_shut(emulated):
    """With every flush of the resume refused the table reads, and writes nothing: a write, a discard and a flush from above fail.
    The next resume with the drive well again opens it."""
    stack = emulated
    stack.lose_power(state=written_twice(stack))
    stack.drive.faults = refuse_flushes(1000)
    stack.restart_host()
    flushes = [request for request in stack.drive.requests if request.op == "flush"]
    assert len(flushes) == ATTEMPTS and device_status()["shut"] == 1
    assert stack.upper.read(CHUNK, DATA_SECTORS) == NEW
    for action in (lambda: stack.upper.write(CHUNK, NEXT), lambda: stack.upper.discard(CHUNK, DATA_SECTORS), stack.upper.flush):
        with pytest.raises(OSError):
            action()
    assert stack.upper.read(CHUNK, DATA_SECTORS) == NEW
    assert not [request for request in stack.drive.requests if request.op == "write"]

    stack.drive.faults = lambda request: None
    suspend_and_resume()
    assert device_status()["shut"] == 0
    stack.upper.write(CHUNK, NEXT)
    stack.upper.flush_settled()
    stack.lose_power()
    assert stack.upper.read(CHUNK, DATA_SECTORS) == NEXT


def test_a_table_that_was_shut_reads_the_bitmap_again(emulated):
    """A table shut reads the clear of a bit that is only in the cache of the drive. A flush of its next resume is refused and
    drops it: the table opened then goes by what the drive has, the bit set, not by what it had read."""
    stack = emulated
    stack.lose_power(state=written_twice(stack))
    stack.drive.forget()
    stack.upper.discard(CHUNK, DATA_SECTORS)
    stack.upper.flush()
    block = bitmap_sector(stack)
    cleared = writes_of(stack.drive.requests, block)[0]
    stack.drive.faults = refuse_flushes(ATTEMPTS)
    stack.restart_host(state=stack.drive.state_after(cleared))
    assert device_status()["shut"] == 1
    assert stack.upper.read(CHUNK, DATA_SECTORS) == ZEROS
    stack.drive.faults = refuse_flushes(1, drops=lambda sector: block <= sector < block + 8)
    suspend_and_resume()
    assert device_status()["shut"] == 0
    assert stack.upper.read(CHUNK, DATA_SECTORS) == NEW
    stack.drive.forget()
    stack.upper.write(CHUNK, NEXT)
    stack.upper.flush_settled()
    found = reads_after_any_loss(stack)
    assert found[-1] == "next" and set(found) <= {"new", "next"}, found


def test_a_table_shut_rebuilds_without_a_write(emulated):
    """A damaged chunk reads, rebuilt, under a table shut, and the drive keeps the damage; opened, the table writes it in
    place."""
    stack = emulated
    stack.upper.write(CHUNK, NEW)
    stack.upper.flush_settled()
    data = stack.lower_layout.slot_sector(stack.lower_layout.slot(CHUNK))
    state = stack.drive.state()
    state.medium[data * 512] ^= 1
    stack.drive.faults = refuse_flushes(ATTEMPTS)
    stack.restart_host(state=state)
    assert device_status()["shut"] == 1
    assert stack.upper.read(CHUNK, DATA_SECTORS) == NEW
    assert device_status()["rebuilt"] == 1
    assert not [request for request in stack.drive.requests if request.op == "write"]
    suspend_and_resume()
    assert stack.upper.read(CHUNK, DATA_SECTORS) == NEW
    assert stack.drive.state().read(data, DATA_SECTORS) == NEW


def test_a_table_shut_keeps_the_data_it_could_not_write(emulated):
    """The drive refuses every request of a suspend and the flushes of the resume: the data written before is only in RAM, reads from
    there, and reaches the drive once the table opens."""
    stack = emulated
    stack.upper.write(CHUNK, OLD)
    stack.upper.flush_settled()
    stack.upper.write(CHUNK, NEW)
    stack.drive.faults = lambda request: None if request.op == "read" else Fault()
    suspend_and_resume()
    assert device_status()["shut"] == 1 and device_status()["failed"] == 1
    assert stack.upper.read(CHUNK, DATA_SECTORS) == NEW
    suspend_and_resume()
    assert device_status()["shut"] == 1 and device_status()["failed"] == 1
    stack.drive.faults = lambda request: None
    suspend_and_resume()
    stack.upper.flush_settled()
    stack.lose_power()
    assert stack.upper.read(CHUNK, DATA_SECTORS) == NEW
