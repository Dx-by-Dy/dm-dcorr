"""Deferred parity: a write back of data that leaves the parity of its stripe to a later catch-up (D39).

With D above 0, a write back of a data member writes the data alone while its stripe holds at most D deferred
members, its bit kept set in the log of dirty stripes, and the parity of its new data kept in RAM, in a pool of its
own. A member deferred already, or a chunk written in part, is read first. The catch-up is a stripe operation that
reads the members not deferred and takes the deferred ones from the parity of new data; it runs when the worker has
nothing else to do, at once when half of the pool is in use, for a member that would take its stripe over D, and at
a suspend, not at a flush. With the pool full a write back goes by read-modify-write.

Most tests hold a catch-up back: reads of one member of a stripe, HELD, are delayed by dm-delay, so that the
catch-up of that stripe waits HOLD_MS for it, and the worker with it. Meanwhile the lower device shows the state
before the catch-up of the other stripes, which the tests read themselves and compare with the parity computed in
Python (D38), see LowerView in harness.py.
"""

import time

import pytest

from conftest import (
    DEFAULT_LOWER_MIB,
    FAULTY_NAME,
    LOWER_NAME,
    OTHER_LOWER_NAME,
    OTHER_LOWER_OFFSET_MIB,
    OTHER_NAME,
    UPPER_NAME,
    Stack,
    device_status,
    dmsetup_remove,
    kernel_messages,
    make_lower,
    wait_for_resync,
)
from harness import (
    CHUNK_SIZE,
    DATA_SECTORS,
    SECTOR_SIZE,
    BlockDevice,
    LowerView,
    capacity,
    format_device,
    layout,
    pattern,
    run,
    stripe_parity,
)

# Reads of the member HELD answer this late, writes at once
HOLD_MS = 5000
# Longer than any catch-up of these tests that is not held
CATCH_UP_SECONDS = 30 + HOLD_MS / 1000


def message(*words, name=UPPER_NAME):
    run("dmsetup", "message", name, "0", *map(str, words))


def wait_for_catch_up(name=UPPER_NAME, seconds=CATCH_UP_SECONDS):
    """Waits until no stripe has deferred members, with no flush; returns the counters then."""
    deadline = time.monotonic() + seconds
    while (status := device_status(name))["deferred_stripes"]:
        assert time.monotonic() < deadline, f"the deferred stripes were not caught up: {status}"
        time.sleep(0.1)
    return status


def grew(before, after, *names):
    return tuple(after[name] - before[name] for name in names)


def write_member(stack, slot, data):
    """Writes data at the start of the chunk of a data slot; returns the slot."""
    stack.upper.write(stack.lower_layout.logical(slot), data)
    return slot


def write_stripe(stack, stripe, seed):
    """Writes every data member of a stripe whole; returns the data by slot."""
    device = stack.lower_layout
    chunks = {}
    for column in range(device.columns - device.parity_columns):
        slot = device.member_slot(stripe, column)
        chunks[slot] = pattern(f"{seed} {column}", DATA_SECTORS)
        write_member(stack, slot, chunks[slot])
    return chunks


def parity_of(device, stripe, chunks):
    """The parity of a stripe whose data members hold chunks, by slot."""
    data_columns = device.columns - device.parity_columns
    return stripe_parity([chunks[device.member_slot(stripe, column)] for column in range(data_columns)],
                         device.parity_columns)


def parity_on_device(stack, stripe, lower=None):
    """The parity members of a stripe on the lower device of a stack, or on another copy of it."""
    device = stack.lower_layout
    view = LowerView(lower or stack.lower, device)
    return [view.chunk(device.member_slot(stripe, column))
            for column in range(device.columns - device.parity_columns, device.columns)]


class Held:
    """The driver on a lower device whose reads of one member of stripe A answer HOLD_MS late.

    A and B are stripes of group 1, which udev does not read, far enough apart that no batch takes both. Both are
    written whole and flushed before D is set, so that their parity on the lower device encodes old data. The
    member HELD of A in column 1 is read by the catch-up of A, which then waits; a deferred write back of A in
    column 0 starts it once the worker has nothing else to do.
    """

    def __init__(self):
        sectors = DEFAULT_LOWER_MIB * 2048
        lower = make_lower(sectors)
        format_device(lower)
        device = layout(sectors)
        self.a = device.group_slots() + 10
        self.b = device.group_slots() + 60
        start = device.slot_sector(device.member_slot(self.a, 1))
        end = start + DATA_SECTORS
        run("dmsetup", "create", FAULTY_NAME, stdin=(
            f"0 {start} linear {lower} 0\n"
            f"{start} {DATA_SECTORS} delay {lower} {start} {HOLD_MS} {lower} {start} 0\n"
            f"{end} {sectors - end} linear {lower} {end}\n"))
        table = f"0 {capacity(sectors)} dcorr /dev/mapper/{FAULTY_NAME}\n"
        run("dmsetup", "create", UPPER_NAME, stdin=table)
        self.stack = Stack(sectors, lower, f"/dev/mapper/{UPPER_NAME}", table)
        self.stack.open()

        self.old = write_stripe(self.stack, self.a, "old A") | write_stripe(self.stack, self.b, "old B")
        self.stack.upper.flush_settled()
        message("defer_parity", 1)

    @property
    def device(self):
        return self.stack.lower_layout

    def defer_both(self):
        """Writes the members of A and B in column 0 whole and flushes: both deferred, the catch-up of A held, that
        of B waiting behind it. Returns the data as it is to be, by slot."""
        new = dict(self.old)
        for stripe, seed in ((self.a, "new A"), (self.b, "new B")):
            slot = self.device.member_slot(stripe, 0)
            new[slot] = pattern(seed, DATA_SECTORS)
            write_member(self.stack, slot, new[slot])
        self.stack.upper.flush()
        return new

    def remove(self):
        self.stack.close()
        for name in (UPPER_NAME, FAULTY_NAME, LOWER_NAME):
            dmsetup_remove(name)


@pytest.fixture
def held():
    held = Held()
    yield held
    held.remove()


def test_a_deferred_write_back_leaves_the_parity_to_the_catch_up(held):
    """D39, points 1, 2 and 6: the data goes alone, the parity on the device keeps encoding the old data and the bit
    of the stripe stays set through the sync of a flush; the catch-up, after the flush, brings the parity to the new
    data without a read-modify-write, and the next flush clears the bit."""
    stack, device = held.stack, held.device
    before = device_status()
    new = held.defer_both()

    view = LowerView(stack.lower, device)
    status = device_status()
    for stripe in (held.a, held.b):
        slot = device.member_slot(stripe, 0)
        assert view.chunk(slot) == new[slot], "the deferred data is not on the device after the flush"
        assert parity_on_device(stack, stripe) == parity_of(device, stripe, held.old), (
            "the parity changed before the catch-up")
        assert view.dirty(stripe), "the sync cleared the bit of a stripe with deferred members"
    assert grew(before, status, "deferred_chunks", "rmw_chunks", "catch_ups") == (2, 0, 0), status
    assert status["deferred_stripes"] == 2, f"the catch-up was not held while the test looked: {status}"

    status = wait_for_catch_up()
    assert grew(before, status, "deferred_chunks", "rmw_chunks", "catch_ups", "stale_stripes") == (2, 0, 2, 0), status
    stack.upper.flush_settled()
    view = LowerView(stack.lower, device)
    for stripe in (held.a, held.b):
        view.check_stripe(stripe)
        assert parity_on_device(stack, stripe) == parity_of(device, stripe, new)
    assert view.dirty_stripes() == []


def test_the_catch_up_takes_the_deferred_members_from_the_parity_of_new_data(held):
    """D39, point 1: the catch-up does not read a deferred member: with that member damaged on the lower device
    before it, the parity still encodes the data written, and no CRC mismatch is met."""
    stack, device = held.stack, held.device
    before = device_status()
    new = held.defer_both()
    deferred = device.member_slot(held.b, 0)
    stack.lower.write(device.slot_sector(deferred), pattern("damaged", DATA_SECTORS))
    assert device_status()["deferred_stripes"] == 2, "the catch-up was not held while the test damaged the member"

    status = wait_for_catch_up()
    assert grew(before, status, "catch_ups", "stale_stripes", "crc_mismatches") == (2, 0, 0), status
    stack.upper.flush_settled()
    assert parity_on_device(stack, held.b) == parity_of(device, held.b, new)


@pytest.mark.parametrize("rewrite", ["whole", "one sector", "D lowered"])
def test_a_member_deferred_already_is_read_before_it_changes_the_parity_of_new_data(held, rewrite):
    """D39, point 1: the member of B written again while the catch-ups wait is read first, and its previous value
    taken out of the parity of new data: deferred again, whole or in one sector; or, with D lowered to 0, by the
    stripe operation that writes it back and catches B up. Either way the parity matches the last data."""
    stack, device = held.stack, held.device
    before = device_status()
    new = held.defer_both()
    slot = device.member_slot(held.b, 0)
    if rewrite == "D lowered":
        message("defer_parity", 0)
    if rewrite == "one sector":
        sector = pattern("rewritten", 1)
        write_member(stack, slot, sector)
        new[slot] = sector + new[slot][SECTOR_SIZE:]
    else:
        new[slot] = pattern("rewritten", DATA_SECTORS)
        write_member(stack, slot, new[slot])
    assert device_status()["deferred_stripes"] == 2, "the catch-up was not held while the test wrote"

    status = wait_for_catch_up()
    if rewrite == "D lowered":
        assert grew(before, status, "deferred_chunks", "defer_reads", "catch_ups") == (2, 0, 2), status
    else:
        assert grew(before, status, "deferred_chunks", "defer_reads", "catch_ups") == (3, 1, 2), status
    assert grew(before, status, "rmw_chunks", "stale_stripes") == (0, 0), status
    stack.upper.flush_settled()
    view = LowerView(stack.lower, device)
    view.check_stripe(held.b)
    assert view.chunk(slot) == new[slot]
    assert parity_on_device(stack, held.b) == parity_of(device, held.b, new)


def test_a_chunk_written_in_part_is_read_before_it_is_deferred(stack):
    """D39, point 1, and the user's choice of 2026-12-05: a chunk written in part and not deferred yet is read, as
    the parity of new data covers it whole."""
    device = stack.lower_layout
    stripe = device.member_slot(device.group_slots() + 20, 0)
    chunks = write_stripe(stack, stripe, "old")
    stack.upper.flush_settled()
    message("defer_parity", 2)
    before = device_status()

    slot = device.member_slot(stripe, 4)
    part = pattern("part", 3)
    stack.upper.write(device.logical(slot) + 2, part)
    chunks[slot] = chunks[slot][: 2 * SECTOR_SIZE] + part + chunks[slot][5 * SECTOR_SIZE :]
    stack.upper.flush()

    status = wait_for_catch_up()
    assert grew(before, status, "deferred_chunks", "defer_reads", "catch_ups", "rmw_chunks") == (1, 1, 1, 0), status
    stack.upper.flush_settled()
    LowerView(stack.lower, device).check_stripe(stripe)
    assert parity_on_device(stack, stripe) == parity_of(device, stripe, chunks)


@pytest.mark.parametrize("defer", [1, 2])
def test_d_bounds_the_deferred_members_of_a_stripe(stack, defer):
    """D39, points 1 and 3: two members of a stripe written back together; with D = 2 both are deferred and caught
    up once, with D = 1 the second is written back by the stripe operation that catches the stripe up."""
    device = stack.lower_layout
    stripe = device.member_slot(device.group_slots() + 30, 0)
    chunks = write_stripe(stack, stripe, "old")
    stack.upper.flush_settled()
    message("defer_parity", defer)
    before = device_status()

    for column in (0, 1):
        slot = device.member_slot(stripe, column)
        chunks[slot] = pattern(f"new {column}", DATA_SECTORS)
        write_member(stack, slot, chunks[slot])
    stack.upper.flush()

    status = wait_for_catch_up()
    assert grew(before, status, "deferred_chunks", "catch_ups", "rmw_chunks", "stripe_ops") == (defer, 1, 0, 1), status
    stack.upper.flush_settled()
    LowerView(stack.lower, device).check_stripe(stripe)
    assert parity_on_device(stack, stripe) == parity_of(device, stripe, chunks)


@pytest.mark.normal_pools
def test_with_the_pool_full_a_write_back_goes_by_read_modify_write(make_stack):
    """D39, point 2: a pool of 1 MiB holds the parity of new data of 128 stripes at m = 2; of 200 chunks of one column
    written back together, the first 128 are deferred and the others go by read-modify-write. Groups of 64 MiB, whose
    columns hold 488 chunks; the cache of the ordinary build holds them all."""
    stack = make_stack(lower_mib=128, group_sectors=64 * 2048)
    stack.table = stack.table.rstrip("\n") + " 4 defer_parity 1 new_parity_mb 1\n"
    stack.recreate_upper()
    before = device_status()

    data = pattern("long", 200 * DATA_SECTORS)
    stack.upper.write(0, data)
    stack.upper.flush()

    status = wait_for_catch_up()
    assert grew(before, status, "deferred_chunks", "new_parity_full", "rmw_chunks", "catch_ups") == (
        128, 72, 72, 128), status
    stack.upper.flush_settled()
    slots = {stack.lower_layout.slot(sector) for sector in range(0, 200 * DATA_SECTORS, DATA_SECTORS)}
    assert LowerView(stack.lower, stack.lower_layout).check(slots) == 200
    assert stack.upper.read(0, 200 * DATA_SECTORS) == data


@pytest.fixture
def copy_lower():
    """A lower device of its own further on the test disk, for a copy of another one, removed with its driver."""
    path = make_lower(DEFAULT_LOWER_MIB * 2048, name=OTHER_LOWER_NAME, offset_mib=OTHER_LOWER_OFFSET_MIB)
    yield path
    dmsetup_remove(OTHER_NAME)
    dmsetup_remove(OTHER_LOWER_NAME)


def test_a_crash_with_deferred_stripes_has_them_recomputed_at_the_first_resume(held, copy_lower):
    """D39, point 4, and D37, point 9: the lower device copied while A and B wait for their catch-up, as a crash
    would leave it, with their new data, their old parity and their bits set; the driver on the copy recomputes both
    at its first resume, with no flush. The device copied goes first, as the driver refuses a second device with the
    UUID of a device in use."""
    stack, device = held.stack, held.device
    new = held.defer_both()
    copy = BlockDevice(copy_lower)
    try:
        for sector in range(0, stack.lower_sectors, CHUNK_SIZE // SECTOR_SIZE * 256):
            copy.write(sector, stack.lower.read(sector, CHUNK_SIZE // SECTOR_SIZE * 256))
        assert device_status()["deferred_stripes"] == 2, "the catch-up was not held while the test copied"
        held.remove()

        view = LowerView(copy, device)
        assert view.dirty_stripes() == [held.a, held.b]
        for stripe in (held.a, held.b):
            assert parity_on_device(stack, stripe, copy) == parity_of(device, stripe, held.old)

        with kernel_messages() as messages:
            run("dmsetup", "create", OTHER_NAME, stdin=f"0 {capacity(stack.lower_sectors)} dcorr {copy_lower}\n")
        assert any("2 stripes are dirty in the log" in line for line in messages), messages
        status = wait_for_resync(OTHER_NAME)
        assert status["stripe_ops"] == 2 and status["stale_stripes"] == 0, status
        view = LowerView(copy, device)
        for stripe in (held.a, held.b):
            view.check_stripe(stripe)
            assert parity_on_device(stack, stripe, copy) == parity_of(device, stripe, new)
    finally:
        copy.close()

