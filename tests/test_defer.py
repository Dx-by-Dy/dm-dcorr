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

import itertools
import threading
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
    trace_mark,
    wait_for_resync,
)
from test_parity import fail_writes, faulty_stack, write_whole_stripe  # noqa: F401 - faulty_stack is a fixture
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
    taken out of the parity of new data: deferred again, whole or in one sector. With D lowered to 0 instead, B is
    caught up first, D39 point 3, and the member goes by read-modify-write. Either way the parity matches the last
    data."""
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
        # The member goes by read-modify-write once B is caught up, so after the catch-ups are counted
        deadline = time.monotonic() + CATCH_UP_SECONDS
        while grew(before, status, "rmw_chunks") == (0,) and time.monotonic() < deadline:
            time.sleep(0.1)
            status = device_status()
        assert grew(before, status, "deferred_chunks", "defer_reads", "catch_ups", "rmw_chunks") == (2, 0, 2, 1), status
    else:
        assert grew(before, status, "deferred_chunks", "defer_reads", "catch_ups", "rmw_chunks") == (3, 1, 2, 0), status
    assert grew(before, status, "stale_stripes") == (0,), status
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
        trace_mark("Crash")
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



def wait_until(condition, what, seconds=CATCH_UP_SECONDS):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"{what}: {device_status()}"
        time.sleep(0.1)


def damage(stack, slot):
    """Writes over a chunk on the lower device, so that a read of it fails its CRC."""
    stack.lower.write(stack.lower_layout.slot_sector(slot), pattern("damaged", DATA_SECTORS))


def read_rebuilt(stack, slot, data):
    """A read of a damaged member gets it rebuilt from its stripe; the erasure is an error all the same (D42, point 5),
    which puts the group under guard."""
    before = device_status()
    assert stack.upper.read(stack.lower_layout.logical(slot), DATA_SECTORS) == data
    assert grew(before, device_status(), "rebuilt") == (DATA_SECTORS,)


class Busy:
    """Writes the members in column 0 of stripes BUSY_STRIPES of group 0 again and again, one every BUSY_PERIOD, in a
    thread: the cache always holds a dirty entry younger than its age of write back, so the worker never has nothing
    else to do and catches up only what it must. With D above 0 those members are deferred, one in each stripe."""

    def __init__(self, stack):
        self.stack = stack
        self.stop = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self.run)

    def run(self):
        device = self.stack.lower_layout
        try:
            for turn in itertools.count():
                for stripe in BUSY_STRIPES:
                    if self.stop.wait(BUSY_PERIOD):
                        return
                    write_member(self.stack, device.member_slot(stripe, 0), pattern(f"busy {turn}", DATA_SECTORS))
        except Exception as error:  # noqa: BLE001 - raised again in the test
            self.error = error

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join()
        if self.error and not exc[0]:
            raise self.error


# Not neighbours, so that no street of one takes the others before they are due
BUSY_STRIPES = range(20, 60, 3)
BUSY_PERIOD = 0.05


def test_an_error_puts_its_group_under_guard_until_the_table_is_replaced(stack):
    """D39, point 5, and the user's choice of 2026-12-05: a CRC mismatch met in group 1 puts it under guard: a member
    of its stripes goes by read-modify-write, while one of group 0 is still deferred; a suspend and a resume keep the
    guard, a table loaded in place of this one starts with none."""
    device = stack.lower_layout
    guarded = device.group_slots() + 20
    other = 40
    chunks = write_stripe(stack, guarded, "old 1") | write_stripe(stack, other, "old 0")
    bad = write_member(stack, device.member_slot(device.group_slots() + 80, 0), pattern("bad", DATA_SECTORS))
    stack.upper.flush_settled()
    message("defer_parity", 1)
    assert device_status()["guarded_groups"] == 0

    damage(stack, bad)
    read_rebuilt(stack, bad, pattern("bad", DATA_SECTORS))
    assert device_status()["guarded_groups"] == 1

    def rewrite(seed):
        before = device_status()
        for stripe in (guarded, other):
            slot = device.member_slot(stripe, 0)
            chunks[slot] = pattern(f"{seed} {stripe}", DATA_SECTORS)
            write_member(stack, slot, chunks[slot])
        stack.upper.flush()
        status = wait_for_catch_up()
        return grew(before, status, "deferred_chunks", "rmw_chunks")

    assert rewrite("guarded") == (1, 1)
    run("dmsetup", "suspend", UPPER_NAME)
    run("dmsetup", "resume", UPPER_NAME)
    assert device_status()["guarded_groups"] == 1
    assert rewrite("resumed") == (1, 1)

    stack.table = stack.table.rstrip("\n") + " 2 defer_parity 1\n"
    run("dmsetup", "reload", UPPER_NAME, stdin=stack.table)
    run("dmsetup", "resume", UPPER_NAME)
    assert device_status()["guarded_groups"] == 0
    assert rewrite("replaced") == (2, 0)

    stack.upper.flush_settled()
    view = LowerView(stack.lower, device)
    for stripe in (guarded, other):
        view.check_stripe(stripe)
        assert parity_on_device(stack, stripe) == parity_of(device, stripe, chunks)


def defer_while_busy(stack, stripe, old, columns):
    """Writes the members of a stripe that holds old in the columns given while the worker is busy, and waits until
    they are written back by age, deferred: the data on the device, its parity not. Returns the data as it is to
    be."""
    device = stack.lower_layout
    chunks = dict(old)
    before = device_status()
    for column in columns:
        slot = device.member_slot(stripe, column)
        chunks[slot] = pattern(f"new {column}", DATA_SECTORS)
        write_member(stack, slot, chunks[slot])
    view = LowerView(stack.lower, device)
    slots = [device.member_slot(stripe, column) for column in columns]
    wait_until(lambda: all(view.chunk(slot) == chunks[slot] for slot in slots),
               "the members were not written back by age")
    assert parity_on_device(stack, stripe) == parity_of(device, stripe, old), f"the parity changed: {grew(before, device_status(), 'deferred_chunks', 'rmw_chunks', 'catch_ups', 'stripe_ops', 'defer_reads')}"
    assert device_status()["deferred_chunks"] - before["deferred_chunks"] >= len(columns)
    return chunks


def wait_for_parity(stack, stripe, chunks):
    wait_until(lambda: parity_on_device(stack, stripe) == parity_of(stack.lower_layout, stripe, chunks),
               "the stripe was not caught up while the worker was busy")


# On the smallest pools the cache is under pressure at once, so the worker writes back the busy members as soon as
# they come and then has nothing else to do.
@pytest.mark.normal_pools
def test_the_deferred_stripes_of_a_group_gone_under_guard_are_caught_up_first(stack):
    """D39, point 5: once group 1 is under guard, its stripe with a deferred member is caught up at once, while the
    worker is busy: the stripes deferred in group 0 meanwhile wait for it to have nothing else to do."""
    device = stack.lower_layout
    stripe = device.group_slots() + 20
    old = write_stripe(stack, stripe, "old")
    bad = write_member(stack, device.member_slot(device.group_slots() + 80, 0), pattern("bad", DATA_SECTORS))
    stack.upper.flush_settled()
    message("defer_parity", 1)
    with Busy(stack):
        chunks = defer_while_busy(stack, stripe, old, [0])
        before = device_status()
        damage(stack, bad)
        read_rebuilt(stack, bad, pattern("bad", DATA_SECTORS))
        wait_for_parity(stack, stripe, chunks)
        status = device_status()
        assert status["guarded_groups"] == 1, status
        assert grew(before, status, "catch_ups") == (1,), status
        assert status["deferred_stripes"] > 0, f"the worker had nothing else to do: {status}"
    stack.upper.flush_settled()
    LowerView(stack.lower, device).check_stripe(stripe)


@pytest.mark.normal_pools
def test_a_lower_d_has_the_stripes_over_it_caught_up_first(stack):
    """D39, point 3: a stripe with two deferred members once D goes from 2 to 1 is caught up at once, while the
    worker is busy; the stripes of one deferred member wait."""
    device = stack.lower_layout
    stripe = device.group_slots() + 20
    old = write_stripe(stack, stripe, "old")
    stack.upper.flush_settled()
    message("defer_parity", 2)
    with Busy(stack):
        chunks = defer_while_busy(stack, stripe, old, [0, 1])
        before = device_status()
        message("defer_parity", 1)
        wait_for_parity(stack, stripe, chunks)
        status = device_status()
        assert grew(before, status, "catch_ups") == (1,), status
        assert status["deferred_stripes"] > 0, f"the worker had nothing else to do: {status}"
    stack.upper.flush_settled()
    LowerView(stack.lower, device).check_stripe(stripe)


def test_a_failed_deferred_write_has_its_stripe_recomputed(faulty_stack):
    """D39, point 7, and D37, point 6: a deferred write back that fails leaves the device with the old data or the
    new, so its stripe is marked, to be recomputed without its parity of new data, which is dropped; the failed
    flush puts every group under guard. Once the writes go through, the next flush writes the
    member back by read-modify-write."""
    stack = faulty_stack
    device = stack.lower_layout
    stripe = device.group_slots() + 5
    slots = write_whole_stripe(stack, stripe)
    message("defer_parity", 1)
    slot = device.member_slot(stripe, 2)
    before = device_status()

    fail_writes(stack, slot)
    try:
        write_member(stack, slot, pattern("failed", DATA_SECTORS))
        with pytest.raises(OSError):
            stack.upper.flush()
        failed = device_status()
    finally:
        fail_writes(stack)
    assert grew(before, failed, "deferred_chunks") == (1,), failed
    assert (failed["failed"], failed["guarded_groups"]) == (1, 2), failed
    # Recomputed by the resync of the flush, or, on the smallest pools, whose crowded sync fails first, still marked
    assert (failed["deferred_stripes"], failed["resync_pending"]) in ((0, 0), (1, 1)), failed

    stack.upper.flush_settled()
    status = device_status()
    assert (status["failed"], status["resync_pending"], status["deferred_stripes"]) == (0, 0, 0), status
    assert stack.upper.read(device.logical(slot), DATA_SECTORS) == pattern("failed", DATA_SECTORS)
    LowerView(stack.lower, device).check(slots)


def test_a_deferred_member_that_fails_its_crc_when_read_again_has_its_stripe_recomputed(held):
    """D39, point 7: the member of B deferred already is damaged on the device, then written again: the read before
    it changes the parity of new data fails its CRC, so B is marked and recomputed with the member written."""
    stack, device = held.stack, held.device
    before = device_status()
    new = held.defer_both()
    slot = device.member_slot(held.b, 0)
    damage(stack, slot)
    new[slot] = pattern("rewritten", DATA_SECTORS)
    write_member(stack, slot, new[slot])
    assert device_status()["deferred_stripes"] == 2, "the catch-up was not held while the test wrote"

    status = wait_for_catch_up()
    assert grew(before, status, "crc_mismatches", "guarded_groups") == (DATA_SECTORS, 1), status
    stack.upper.flush_settled()
    status = device_status()
    assert status["resync_pending"] == 0, status
    LowerView(stack.lower, device).check_stripe(held.b)
    assert parity_on_device(stack, held.b) == parity_of(device, held.b, new)


def test_members_that_fail_their_crc_at_the_catch_up_beyond_m_minus_d_leave_the_stripe_stuck(held):
    """D39, point 7, D37, point 7, and D42, point 4: two members of B not deferred are damaged before the catch-up of
    B, which fails their CRCs; with the deferred member they are three unknowns, more than the parities, so the first
    is not rebuilt (one alone is, see test_rebuild): B is stuck, its parity of new data dropped, its bit kept; once
    both are written again, each with a flush, the flush after the second recomputes B."""
    stack, device = held.stack, held.device
    before = device_status()
    new = held.defer_both()
    slots = [device.member_slot(held.b, column) for column in (2, 3)]
    for slot in slots:
        damage(stack, slot)
    assert device_status()["deferred_stripes"] == 2, "the catch-up was not held while the test damaged the members"

    # The first fails its CRC at its read, the second at the read of the stripe to rebuild the first
    status = wait_for_catch_up()
    assert grew(before, status, "catch_ups", "crc_mismatches", "rebuilt", "stale_stripes") == (
        1, 2 * DATA_SECTORS, 0, 1), status
    assert status["resync_pending"] == 1, status
    stack.upper.flush_settled()
    assert LowerView(stack.lower, device).dirty(held.b), "the bit of a stuck stripe was cleared"

    # One at a time: the first lets the resync of its flush try once more, which cannot rebuild the second, as the
    # parity on the device encodes the old data of the member deferred
    for slot in slots:
        new[slot] = pattern(f"written again {slot}", DATA_SECTORS)
        write_member(stack, slot, new[slot])
        stack.upper.flush_settled()
    status = device_status()
    assert status["resync_pending"] == 0, status
    LowerView(stack.lower, device).check_stripe(held.b)
    assert parity_on_device(stack, held.b) == parity_of(device, held.b, new)


@pytest.mark.untraced("a discard, outside the model of parity until K10")
def test_a_discard_of_a_deferred_member_has_its_stripe_recomputed(held):
    """D39, point 7, and D37: a discard of the member of B deferred while its catch-up waits marks B; the stripe
    operation that recomputes it takes the member as zeros, not from the parity of new data: A alone is caught up."""
    stack, device = held.stack, held.device
    before = device_status()
    new = held.defer_both()
    slot = device.member_slot(held.b, 0)
    stack.upper.discard(device.logical(slot), DATA_SECTORS)
    new[slot] = bytes(CHUNK_SIZE)

    status = wait_for_catch_up()
    assert grew(before, status, "catch_ups", "stale_stripes") == (1, 0), status
    stack.upper.flush_settled()
    assert device_status()["resync_pending"] == 0
    LowerView(stack.lower, device).check_stripe(held.b)
    assert parity_on_device(stack, held.b) == parity_of(device, held.b, new)


def test_a_deferred_member_written_again_once_its_group_is_under_guard_is_taken_out_first(held):
    """D39, points 1 and 5: while the catch-ups wait, a chunk X of group 1 damaged on the device is written in part,
    then the member of B deferred already is written again. The write back of X fails its CRC and puts group 1 under
    guard, so the member of B, written back next, may not be deferred again: the stripe operation that writes it
    back catches B up, reads the member whole and takes its value out of the parity of new data first."""
    stack, device = held.stack, held.device
    x = device.member_slot(device.group_slots() + 30, 0)
    message("defer_parity", 0)
    write_member(stack, x, pattern("x", DATA_SECTORS))
    stack.upper.flush_settled()
    message("defer_parity", 1)

    new = held.defer_both()
    damage(stack, x)
    write_member(stack, x, pattern("x again", 1))
    slot = device.member_slot(held.b, 0)
    new[slot] = pattern("rewritten", DATA_SECTORS)
    write_member(stack, slot, new[slot])
    assert device_status()["deferred_stripes"] == 2, "the catch-up was not held while the test wrote"

    status = wait_for_catch_up()
    assert status["guarded_groups"] == 1, status
    stack.upper.flush_settled()
    LowerView(stack.lower, device).check_stripe(held.b)
    assert parity_on_device(stack, held.b) == parity_of(device, held.b, new)
