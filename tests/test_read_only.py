"""A table read only writes nothing to the lower device (D53), on the emulated drive of drive.py.

It is what one loads to look at a device without changing it, after a crash among others. It settles no chunk whose
copies differ, gives the reader what it rebuilds and writes it nowhere, and marks the stripes of the log in RAM, so
that a rebuild there takes the rule of a stripe marked (D42, point 4).
"""

import errno

import pytest

from conftest import UPPER_NAME, device_status, trace_mark, wait_for_write_back
from harness import DATA_SECTORS, QUIET_SECTOR, BlockDevice, metadata_sectors, pattern, run

# A chunk udev does not read: its metadata is read, and its copies settled, when the test says
CHUNK = QUIET_SECTOR
OLD, NEW = (pattern(name, DATA_SECTORS) for name in ("old", "new"))


def data_sector(stack):
    return stack.lower_layout.slot_sector(stack.lower_layout.slot(CHUNK))


def read_only_after(stack, state):
    """The host goes, the drive keeps state, and a table read only is loaded: nothing of what it does is counted yet."""
    trace_mark("Replaced")
    with stack.drive.host_gone(state):
        stack.down()
    stack.drive.forget()
    run("dmsetup", "create", "--readonly", UPPER_NAME, stdin=stack.table)
    stack.upper = BlockDevice(stack.upper_path, True)


def writes(stack):
    return [request for request in stack.drive.requests if request.op == "write"]


def test_a_table_read_only_settles_nothing(emulated):
    """A crash leaves the copies of the CRC of a chunk different, the data durable: a read under a table read only takes
    the data by its leading copy, and writes no trailing copy (finding 62). A flush from above goes to the drive as it
    is."""
    stack = emulated
    stack.upper.write(CHUNK, OLD)
    stack.upper.flush_settled()
    stack.upper.write(CHUNK, NEW)
    stack.upper.flush()
    _, trail = metadata_sectors(CHUNK, stack.lower_sectors)
    state = stack.drive.state()
    state.lose_power(lambda sector: sector != trail)
    read_only_after(stack, state)
    assert stack.upper.read(CHUNK, DATA_SECTORS) == NEW
    assert stack.upper.read(CHUNK, DATA_SECTORS) == NEW
    stack.upper.flush()
    assert [request for request in stack.drive.requests if request.op == "flush"]
    assert not writes(stack)


def test_a_table_read_only_rebuilds_without_a_write(emulated):
    """A damaged chunk reads, rebuilt, under a table read only, at each read, and the drive keeps the damage (finding
    62)."""
    stack = emulated
    stack.upper.write(CHUNK, NEW)
    stack.upper.flush_settled()
    data = data_sector(stack)
    state = stack.drive.state()
    # One sector damaged, rebuilt at each read
    state.medium[data * 512] ^= 1
    read_only_after(stack, state)
    for times in (1, 2):
        assert stack.upper.read(CHUNK, DATA_SECTORS) == NEW
        assert device_status()["rebuilt"] == times
    assert not writes(stack)
    assert stack.drive.state().read(data, DATA_SECTORS) != NEW


# On the smallest pools the write back syncs by itself, so the new data is durable before the crash.
@pytest.mark.normal_pools
def test_a_table_read_only_rebuilds_by_the_rule_of_a_stripe_marked(emulated):
    """A crash amid a write back: the stripe is dirty in the log, the leading copy of the CRC holds the new data, the
    trailing one the old, and the data and the parity on the drive are old; the data is then damaged. A table read only
    marks the stripe by the log, and its rebuild takes a value only where both copies accept it, so the read fails
    (finding 38); unmarked, it took the old data by the trailing copy."""
    stack = emulated
    stack.upper.write(CHUNK, OLD)
    stack.upper.flush_settled()
    stack.upper.write(CHUNK, NEW)
    wait_for_write_back()
    state = stack.drive.state()
    state.lose_power()
    data = data_sector(stack)
    assert state.read(data, DATA_SECTORS) == OLD
    state.medium[data * 512] ^= 1
    read_only_after(stack, state)
    assert device_status()["resync_pending"] >= 1
    try:
        stack.upper.read(CHUNK, DATA_SECTORS)
        raise AssertionError("the damaged chunk was read")
    except OSError as error:
        assert error.errno == errno.EIO
    assert not writes(stack)
