"""The emulated drive of drive.py does what the tests that use it rely on, without the driver and under it."""

import errno
import os

import pytest

from drive import Fault
from harness import DATA_SECTORS, QUIET_SECTOR, BlockDevice, pattern


@pytest.fixture
def bare(make_drive):
    """A drive alone, with a device open on it, and no request counted yet."""
    drive = make_drive(4)
    device = BlockDevice(drive.path)
    drive.forget()
    yield drive, device
    device.close()


def writes(drive):
    return [request for request in drive.requests if request.op == "write"]


def test_a_write_is_durable_once_flushed(bare):
    """Written, it reads back and is in the cache alone; a flush puts it on the medium, a loss of power takes it."""
    drive, device = bare
    device.write(8, pattern("flushed", 8))
    assert device.read(8, 8) == pattern("flushed", 8)
    assert drive.state().read(8, 8, durable=True) == bytes(8 * 512)
    device.flush()
    device.write(8, pattern("only written", 8))
    state = drive.state()
    state.lose_power()
    assert state.read(8, 8) == pattern("flushed", 8)


def test_a_fua_write_is_durable_alone(bare):
    """A write with FUA is on the medium when it completes, and leaves the cache of the other sectors as it is. The
    kernel flushes after such a write from user space, so the state is that after the write itself."""
    drive, device = bare
    device.write(8, pattern("cached", 8))
    device.write(16, pattern("fua", 8), os.RWF_DSYNC)
    assert [request.fua for request in writes(drive)] == [False, True]
    state = drive.state_after(writes(drive)[1].index)
    state.lose_power()
    assert state.read(8, 16) == bytes(8 * 512) + pattern("fua", 8)


def test_a_loss_of_power_keeps_the_sectors_named(bare):
    """A write torn by the loss: half its sectors are new, the others old."""
    drive, device = bare
    device.write(8, pattern("old", 8))
    device.flush()
    device.write(8, pattern("new", 8))
    state = drive.state()
    state.lose_power(lambda sector: sector < 12)
    assert state.read(8, 8) == pattern("new", 8)[: 4 * 512] + pattern("old", 8)[4 * 512 :]


@pytest.mark.parametrize("fault, error, lands", [
    (Fault(), True, False), (Fault(lands=True), True, True), (Fault(error=False), False, False),
], ids=["refused", "refused but written", "lost"])
def test_the_write_chosen_fails(bare, fault, error, lands):
    """The second of three writes fails as told, and no other."""
    drive, device = bare
    drive.faults = lambda request: fault if request.op == "write" and len(writes(drive)) == 1 else None
    device.write(0, pattern("first", 8))
    if error:
        with pytest.raises(OSError) as raised:
            device.write(8, pattern("second", 8))
        assert raised.value.errno == errno.EIO
    else:
        device.write(8, pattern("second", 8))
    device.write(16, pattern("third", 8))
    second = pattern("second", 8) if lands else bytes(8 * 512)
    assert device.read(0, 24) == pattern("first", 8) + second + pattern("third", 8)


@pytest.mark.parametrize("drops", [None, lambda sector: sector < 8], ids=["keeps all", "drops one write"])
def test_a_flush_refused(bare, drops):
    """It completes with an error and makes nothing durable; the next one does, but without what the refused dropped."""
    drive, device = bare
    device.write(0, pattern("first", 8))
    device.write(8, pattern("second", 8))
    refused = []

    def once(request):
        if request.op == "flush" and not refused:
            refused.append(request)
            return Fault(drops=drops)

    drive.faults = once
    with pytest.raises(OSError):
        device.flush()
    assert drive.state().read(0, 16, durable=True) == bytes(16 * 512)
    device.flush()
    first = bytes(8 * 512) if drops else pattern("first", 8)
    assert device.read(0, 16) == first + pattern("second", 8)
    assert not drive.state().cache


def test_the_state_after_any_request(bare):
    """Built from the requests, it is the state the drive had then."""
    drive, device = bare
    states = {-1: drive.state()}
    for number in range(4):
        device.write(8 * number, pattern(str(number), 8), os.RWF_DSYNC if number == 2 else 0)
        states[len(drive.requests) - 1] = drive.state()
    device.flush()
    states[len(drive.requests) - 1] = drive.state()
    assert len(states) == 6
    for index, state in states.items():
        built = drive.state_after(index)
        assert built.medium == state.medium and built.cache == state.cache, index


def test_the_drive_outlives_the_host(emulated):
    """Under the driver: what a restart of the host leaves in the cache of the drive is read by the next table, and gone after a
    loss of power, which the chunk flushed before is not."""
    stack, chunk, other = emulated, QUIET_SECTOR, QUIET_SECTOR + DATA_SECTORS
    stack.upper.write(chunk, pattern("flushed", DATA_SECTORS))
    stack.upper.flush_settled()
    data = stack.lower_layout.slot_sector(stack.lower_layout.slot(other))
    stack.upper.write(other, pattern("in the cache", DATA_SECTORS))
    stack.upper.flush_settled()
    assert stack.drive.state().read(data, DATA_SECTORS, durable=True) == pattern("in the cache", DATA_SECTORS)
    # The state before the drive made that data durable, with the host gone then
    sent = next(r.index for r in stack.drive.requests if r.op == "write" and r.data == pattern("in the cache", DATA_SECTORS))
    before = stack.drive.state_after(sent)
    assert any(sector in before.cache for sector in range(data, data + DATA_SECTORS))
    stack.lose_power(state=before)
    assert stack.upper.read(chunk, DATA_SECTORS) == pattern("flushed", DATA_SECTORS)
    assert stack.upper.read(other, DATA_SECTORS) == bytes(DATA_SECTORS * 512)
    stack.upper.write(other, pattern("again", DATA_SECTORS))
    stack.upper.flush_settled()
    stack.restart_host()
    assert stack.upper.read(other, DATA_SECTORS) == pattern("again", DATA_SECTORS)
