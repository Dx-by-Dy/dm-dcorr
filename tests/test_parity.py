"""Parity: the write back of data keeps the parity of its stripes on the parity slots.

A write back of data goes by read-modify-write: the old data of its chunks is read and checked by its CRCs, a chunk
never written counting as zeros, and the delta, times the coefficient of each parity, goes to the parity entries of
its stripe once the write has succeeded; a parity entry is written back by read-modify-write of the old parity, with
the CRC of its sector of the lower device (D33, D37, D38). A stripe marked for its resync, after a failure, a CRC
mismatch or a discard, goes by a stripe operation instead, which reads every data member, at the next write back of
a member or at the next flush. So once a flush has made everything durable, every stripe written to holds on the
lower device the parity of its data, but a stripe stuck, whose member not in the cache fails its CRC or its read.
Some tests put dm-flakey between the driver and the lower device, to make its writes fail. The tests compute
that parity in Python from the definition of the code in D38, not from the driver, and read the members, the bitmap
of written chunks and the metadata from the lower device themselves.
"""

import os
import random

import pytest

from conftest import (
    DEFAULT_LOWER_MIB,
    FAULTY_NAME,
    LOWER_NAME,
    UPPER_NAME,
    Stack,
    device_status,
    dmsetup_remove,
    drop_metadata,
    make_lower,
    wait_for_write_back,
)
from harness import (
    CHUNKS_PER_METADATA_SECTOR,
    CHUNK_SIZE,
    DATA_SECTORS,
    GROUP_SECTORS,
    POOLS,
    REGION_ORDER,
    SECTOR_SIZE,
    BlockDevice,
    LowerView,
    format_device,
    layout,
    pattern,
    run,
    stripe_parity,
)
from test_lower_errors import FaultyStack

# CACHE_STRIPE_BATCH in src/cache_internal.h
STRIPE_BATCH = 128


def flushed(stack):
    """Flushes the device, so that the data, its parity, their metadata and the bitmap are on the lower device."""
    os.fsync(stack.upper.fd)


def logical_of(device, slot):
    """The logical sector of a slot of data."""
    return device.logical(slot)


def slots_of(device, start, sectors):
    return {device.slot(sector) for sector in range(start, start + sectors, DATA_SECTORS)} | {
        device.slot(start + sectors - 1)
    }


def write(stack, start, data):
    stack.upper.write(start, data)
    return slots_of(stack.lower_layout, start, len(data) // SECTOR_SIZE)


def lower_reads(stack):
    """Reads the lower device has completed, from its statistics in sysfs."""
    name = os.path.basename(os.path.realpath(stack.lower_path))
    with open(f"/sys/block/{name}/stat") as stat:
        return int(stat.read().split()[0])


def write_whole_stripe(stack, stripe):
    """Writes every data member of a stripe whole, and flushes; returns their slots."""
    device = stack.lower_layout
    slots = set()
    for column in range(device.columns - device.parity_columns):
        slots |= write(stack, logical_of(device, device.member_slot(stripe, column)), pattern(column, DATA_SECTORS))
    flushed(stack)
    LowerView(stack.lower, stack.lower_layout).check(slots)
    return slots


def grew(before, after, *names):
    return tuple(after[name] - before[name] for name in names)


def test_a_write_back_puts_the_parity_of_its_stripe_on_the_lower_device(stack):
    slots = write(stack, 0, pattern("first", DATA_SECTORS))
    flushed(stack)

    view = LowerView(stack.lower, stack.lower_layout)
    assert view.check(slots) == 1
    status = device_status()
    assert status["rmw_chunks"] >= 1 and status["stale_stripes"] == 0, status


def test_the_parity_follows_every_member_of_a_stripe(stack):
    """Members in every data column of one stripe, written one after another, some partly, some rewritten."""
    device = stack.lower_layout
    stripe = device.slot(7 * DATA_SECTORS)
    data_columns = device.columns - device.parity_columns
    slots = set()
    for column in range(0, data_columns, 3):
        start = logical_of(device, device.member_slot(stripe, column))
        slots |= write(stack, start + column % DATA_SECTORS, pattern(f"member {column}", 1 + column % 5))
        wait_for_write_back()
    flushed(stack)
    view = LowerView(stack.lower, stack.lower_layout)
    view.check(slots)

    # A rewrite of one sector of a chunk written before: the rest of it comes from the lower device.
    start = logical_of(device, device.member_slot(stripe, 3))
    write(stack, start + 6, pattern("rewritten", 1))
    flushed(stack)
    LowerView(stack.lower, stack.lower_layout).check(slots)


def test_long_writes_cross_columns(stack):
    """A write over three columns of the groups of 16 MiB, whose columns are one region each: the stripe
    operations of the later columns wait for the jobs of the earlier ones on the same stripes."""
    device = stack.lower_layout
    start = (device.region_chunks - 5) * DATA_SECTORS
    rng = random.Random(1)
    slots = write(stack, start, rng.randbytes(300 * CHUNK_SIZE))
    flushed(stack)
    LowerView(stack.lower, stack.lower_layout).check(slots)

    # Random rewrites of single sectors among them, written back together.
    for _ in range(40):
        slots |= write(stack, start + rng.randrange(300 * DATA_SECTORS), rng.randbytes(SECTOR_SIZE))
    flushed(stack)
    LowerView(stack.lower, stack.lower_layout).check(slots)


def test_a_street_longer_than_a_batch_goes_in_batches(make_stack):
    """The regions of the groups of 64 MiB hold 488 slots: a street of 300 chunks there goes in batches of
    CACHE_STRIPE_BATCH stripes, and with the smallest pools in batches of as many as the pool of parity holds."""
    stack = make_stack(lower_mib=128, group_sectors=64 * 2048, interleave=REGION_ORDER)
    device = stack.lower_layout
    assert device.region_chunks > STRIPE_BATCH + 172
    start = 10 * DATA_SECTORS
    slots = write(stack, start, random.Random(2).randbytes(300 * CHUNK_SIZE))
    flushed(stack)
    assert LowerView(stack.lower, stack.lower_layout).check(slots) == 300


@pytest.mark.normal_pools
def test_a_write_in_a_row_gathers_the_deltas_of_whole_stripes(make_stack):
    """D45: at 4 + 2 in groups of 64 MiB a region holds more stripes than the parity pool, and a write in a row of 6
    interleave units of each data column fills 768 whole stripes. The worker gathers a run of a column inside one
    interleave unit only, so the write backs go unit by unit in their order of age and the k units of one index bring
    their deltas to the same parity entries: each parity written about once, not once for each member, as when a
    gather ran a column over all its units at once and filled the pool with the delta of one member each."""
    stack = make_stack(lower_mib=128, columns=6, parity_columns=2, group_sectors=64 * 2048, interleave=128)
    device = stack.lower_layout
    data_columns = device.columns - device.parity_columns
    units = 6
    stripes = units * device.unit
    assert device.unit == 128 and device.region_chunks >= stripes
    assert stripes * device.parity_columns > POOLS.parity_entries
    chunks = data_columns * stripes

    before = device_status()
    slots = write(stack, 0, random.Random(45).randbytes(chunks * CHUNK_SIZE))
    flushed(stack)
    rmw_chunks, rmw_parity = grew(before, device_status(), "rmw_chunks", "rmw_parity")
    assert rmw_chunks == chunks
    assert rmw_parity <= stripes * device.parity_columns * 5 // 4, (rmw_parity, stripes)
    assert LowerView(stack.lower, stack.lower_layout).check(slots) == stripes


@pytest.mark.parametrize("columns, parity_columns", [(3, 1), (5, 2), (10, 3), (64, 4)])
def test_the_parity_of_other_columns_and_redundancy(make_stack, columns, parity_columns):
    stack = make_stack(columns=columns, parity_columns=parity_columns)
    device = stack.lower_layout
    rng = random.Random(columns)
    slots = set()
    # A run in group 0, members of one stripe in its other columns, and a run in the last group.
    slots |= write(stack, 3 * DATA_SECTORS + 2, rng.randbytes(20 * CHUNK_SIZE + 3 * SECTOR_SIZE))
    for column in range(1, columns - parity_columns):
        slots |= write(stack, logical_of(device, device.member_slot(device.slot(0), column)), rng.randbytes(CHUNK_SIZE))
    slots |= write(stack, stack.sectors - 12 * DATA_SECTORS, rng.randbytes(12 * CHUNK_SIZE))
    flushed(stack)
    LowerView(stack.lower, stack.lower_layout).check(slots)
    assert device_status()["stale_stripes"] == 0


def test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written(stack):
    """D37, point 7: a member whose CRC fails cannot go into the parity; the data is still written back, and the
    stripe is not tried again until one of its members is written.

    Only a stripe operation reads the other members: a discard of one marks the stripe for its resync first. The
    members that fail are m + 1 at one offset, so that no try of the rebuild solves them (D44)."""
    device = stack.lower_layout
    stripe = device.slot(0)
    damaged = {device.member_slot(stripe, column) for column in [1, *range(5, 5 + device.parity_columns)]}
    discarded = device.member_slot(stripe, 3)
    for slot in damaged:
        write(stack, logical_of(device, slot), pattern(f"damaged {slot}", DATA_SECTORS))
    write(stack, logical_of(device, discarded), pattern("discarded", DATA_SECTORS))
    flushed(stack)
    LowerView(stack.lower, stack.lower_layout).check(damaged)

    # A sector of the members changed on the lower device behind the driver: their CRCs no longer match.
    for slot in damaged:
        sector = device.slot_sector(slot) + 2
        stack.lower.write(sector, bytes(stack.lower.read(sector))[::-1])
    stack.upper.discard(logical_of(device, discarded), DATA_SECTORS)
    before = device_status()
    data = pattern("other member", DATA_SECTORS)
    write(stack, logical_of(device, device.member_slot(stripe, 2)), data)
    flushed(stack)

    # Stale at the write back; the member written lets the resync of the flush try once more, stale again.
    status = device_status()
    assert grew(before, status, "stale_stripes") == (2,), status
    assert status["resync_pending"] == 1, status
    assert status["crc_mismatches"] > before["crc_mismatches"], status
    assert stack.upper.read(logical_of(device, device.member_slot(stripe, 2)), DATA_SECTORS) == data
    with pytest.raises(AssertionError, match="does not match its data"):
        LowerView(stack.lower, stack.lower_layout).check_stripe(stripe)

    # Stuck: a flush with nothing written does not try again.
    before = device_status()
    flushed(stack)
    assert grew(before, device_status(), "stale_stripes", "stripe_ops") == (0, 0)

    # Another member written: its data goes without parity, and the resync of the flush tries once more.
    before = device_status()
    write(stack, logical_of(device, device.member_slot(stripe, 4)), pattern("plain", DATA_SECTORS))
    flushed(stack)
    assert grew(before, device_status(), "stale_stripes", "stripe_ops", "rmw_chunks") == (1, 0, 0)

    # The damaged members rewritten whole: the resync of the flush recomputes the stripe.
    for slot in damaged:
        write(stack, logical_of(device, slot), pattern(f"healed {slot}", DATA_SECTORS))
    flushed(stack)
    assert device_status()["resync_pending"] == 0
    LowerView(stack.lower, stack.lower_layout).check(damaged)


def test_a_discard_has_a_stuck_stripe_tried_again(stack):
    """D43, point 3: a stripe stuck for damaged members is recomputed at the flush after they are discarded, as they
    are zeros then and no longer read. They are m + 1 at one offset, so that no try of the rebuild solves them (D44)."""
    device = stack.lower_layout
    stripe = device.slot(0)
    damaged = [device.member_slot(stripe, column) for column in [1, *range(5, 5 + device.parity_columns)]]
    kept = device.member_slot(stripe, 2)
    discarded = device.member_slot(stripe, 3)
    for slot in (*damaged, kept, discarded):
        write(stack, logical_of(device, slot), pattern(f"member {slot}", DATA_SECTORS))
    flushed(stack)

    for slot in damaged:
        sector = device.slot_sector(slot) + 2
        stack.lower.write(sector, bytes(stack.lower.read(sector))[::-1])
    stack.upper.discard(logical_of(device, discarded), DATA_SECTORS)
    flushed(stack)
    before = device_status()
    assert before["resync_pending"] == 1, before
    flushed(stack)
    assert grew(before, device_status(), "stale_stripes", "stripe_ops") == (0, 0), "the stripe is not stuck"

    for slot in damaged:
        stack.upper.discard(logical_of(device, slot), DATA_SECTORS)
    flushed(stack)
    status = device_status()
    assert grew(before, status, "stale_stripes", "stripe_ops") == (0, 1), status
    assert status["resync_pending"] == 0, status
    LowerView(stack.lower, stack.lower_layout).check({kept})


@pytest.mark.region_order
def test_a_stripe_operation_takes_no_neighbour_that_goes_by_read_modify_write(stack):
    """A batch holds stripes that go one way only (D40): the neighbour of a stripe marked for its resync, written back
    with it, goes by read-modify-write, which reads none of its other members, not by the stripe operation of the
    marked one, which would read them all and leave it stuck on a member that fails its CRC. On the smallest pools
    the parity pool holds one stripe, so a batch has one stripe anyway."""
    device = stack.lower_layout
    marked = device.slot(0)
    neighbour = device.slot(DATA_SECTORS)
    discarded = device.member_slot(marked, 3)
    damaged = device.member_slot(neighbour, 1)
    write(stack, logical_of(device, discarded), pattern("discarded", DATA_SECTORS))
    write(stack, logical_of(device, damaged), pattern("damaged", DATA_SECTORS))
    flushed(stack)

    # A member of the neighbour changed behind the driver, and a member of the other stripe discarded, which marks it.
    sector = device.slot_sector(damaged) + 2
    stack.lower.write(sector, bytes(stack.lower.read(sector))[::-1])
    stack.upper.discard(logical_of(device, discarded), DATA_SECTORS)
    before = device_status()

    # Column 0 of both stripes in one write, so their chunks go in one street and their stripes in one batch.
    slots = write(stack, 0, pattern("both", 2 * DATA_SECTORS))
    assert slots == {marked, neighbour}
    flushed(stack)

    status = device_status()
    assert grew(before, status, "stripe_ops", "rmw_chunks", "stale_stripes", "crc_mismatches") == (1, 1, 0, 0), status
    assert status["resync_pending"] == 0, status
    LowerView(stack.lower, stack.lower_layout).check({marked})


# On the smallest pools the two metadata areas do not hold the regions of the data and of the parity, so their
# metadata is read again.
@pytest.mark.normal_pools
def test_a_rewrite_reads_its_old_data_and_the_old_parity_only(make_stack):
    """D37, points 3 and 4: with every data member of a stripe of 8 + 2 written, a rewrite of one sector reads its
    chunk and the two parity slots, 3 reads, where a stripe operation would read the 8 data members."""
    stack = make_stack(columns=10, parity_columns=2)
    device = stack.lower_layout
    stripe = device.slot(5 * DATA_SECTORS)
    slots = write_whole_stripe(stack, stripe)

    before, reads = device_status(), lower_reads(stack)
    write(stack, logical_of(device, stripe) + 3, pattern("rewritten", 1))
    flushed(stack)
    assert lower_reads(stack) - reads == 3
    assert grew(before, device_status(), "rmw_chunks", "rmw_parity", "stripe_ops") == (1, 2, 0)
    LowerView(stack.lower, stack.lower_layout).check(slots)


# On the smallest pools the cache holds 8 chunks and the pool the parity entries of one stripe, so the pressure
# writes the parity back before the flush.
@pytest.mark.normal_pools
def test_the_deltas_of_many_writes_go_into_one_write_of_each_parity(make_stack):
    """D37, point 4: a sector rewritten in each data member of a stripe, then one flush: the 8 deltas gather in
    the two parity entries, each written back once."""
    stack = make_stack(columns=10, parity_columns=2)
    device = stack.lower_layout
    stripe = device.slot(9 * DATA_SECTORS)
    slots = write_whole_stripe(stack, stripe)

    before = device_status()
    for column in range(8):
        write(stack, logical_of(device, device.member_slot(stripe, column)) + column % 8, pattern(column, 1))
    flushed(stack)
    assert grew(before, device_status(), "rmw_chunks", "rmw_parity", "stripe_ops") == (8, 2, 0)
    LowerView(stack.lower, stack.lower_layout).check(slots)


def test_a_rewrite_over_old_data_that_fails_its_crc_recomputes_the_stripe(make_stack):
    """D37, point 6: the old data of a sector rewritten fails its CRC, so no delta can be built on it; the stripe
    is recomputed by a stripe operation, which takes that sector from the cache."""
    stack = make_stack(columns=10, parity_columns=2)
    device = stack.lower_layout
    stripe = device.slot(11 * DATA_SECTORS)
    slots = write_whole_stripe(stack, stripe)

    sector = device.slot_sector(stripe) + 2
    stack.lower.write(sector, bytes(stack.lower.read(sector))[::-1])
    before = device_status()
    data = pattern("over the damage", 1)
    write(stack, logical_of(device, stripe) + 2, data)
    flushed(stack)
    status = device_status()
    assert grew(before, status, "stripe_ops", "stale_stripes") == (1, 0), status
    assert status["crc_mismatches"] > before["crc_mismatches"], status
    assert stack.upper.read(logical_of(device, stripe) + 2) == data
    LowerView(stack.lower, stack.lower_layout).check(slots)


def test_a_discard_has_its_stripe_recomputed_at_the_next_write_back(make_stack):
    """A discard turns a member into zeros with no delta: it marks the stripe for its resync, and the next write
    back of a member recomputes it."""
    stack = make_stack(columns=10, parity_columns=2)
    device = stack.lower_layout
    stripe = device.slot(13 * DATA_SECTORS)
    slots = write_whole_stripe(stack, stripe)

    stack.upper.discard(logical_of(device, device.member_slot(stripe, 1)), DATA_SECTORS)
    before = device_status()
    write(stack, logical_of(device, device.member_slot(stripe, 2)) + 5, pattern("after the discard", 1))
    flushed(stack)
    assert grew(before, device_status(), "stripe_ops", "stale_stripes") == (1, 0)
    LowerView(stack.lower, stack.lower_layout).check(slots)

    # Recomputed, the stripe goes by read-modify-write again.
    before = device_status()
    write(stack, logical_of(device, device.member_slot(stripe, 4)) + 1, pattern("again", 1))
    flushed(stack)
    assert grew(before, device_status(), "rmw_chunks", "stripe_ops") == (1, 0)
    LowerView(stack.lower, stack.lower_layout).check(slots)


@pytest.mark.skipif(not POOLS.small_pools, reason="only the smallest pools hold the parity entries of one stripe")
def test_a_pool_of_one_stripe_serves_the_write_backs_of_many(stack):
    """The smallest pools hold the parity entries of one stripe: the write back of the next stripe waits until the
    worker has written the entries back, and every stripe ends with its parity."""
    device = stack.lower_layout
    assert POOLS.parity_entries < 2 * device.parity_columns
    # The first six slots of column 0, in six stripes, whatever the interleave unit
    slots = set()
    for slot in range(6):
        slots |= write(stack, logical_of(device, slot), pattern(f"stripe {slot}", DATA_SECTORS))
    flushed(stack)
    assert LowerView(stack.lower, stack.lower_layout).check(slots) == 6
    assert device_status()["parity_waits"] > 0


def faulty_table(lower_path, sectors, slots, device):
    """`linear` everywhere, dm-flakey failing the writes to the slots given."""
    lines = []
    position = 0
    for start in sorted(device.slot_sector(slot) for slot in slots):
        if start > position:
            lines.append(f"{position} {start - position} linear {lower_path} {position}")
        lines.append(f"{start} {DATA_SECTORS} flakey {lower_path} {start} 0 1 1 error_writes")
        position = start + DATA_SECTORS
    if position < sectors:
        lines.append(f"{position} {sectors - position} linear {lower_path} {position}")
    return "\n".join(lines) + "\n"


def fail_writes(stack, *slots):
    """From now on, the writes to the slots fail, and so do the flushes of the lower device, as dm-flakey sends them
    to every part of its table; with no slots, every write goes through again."""
    run("dmsetup", "suspend", FAULTY_NAME)
    run("dmsetup", "reload", FAULTY_NAME,
        stdin=faulty_table(stack.lower_path, stack.lower_sectors, slots, stack.lower_layout))
    run("dmsetup", "resume", FAULTY_NAME)


@pytest.fixture
def faulty_stack():
    """A device of 10 + 2 columns on a faulty device over its lower device, `linear` until a test fails writes.

    The lower device is read directly, under the faulty one."""
    sectors = DEFAULT_LOWER_MIB * 2048
    lower_path = make_lower(sectors)
    format_device(lower_path, columns=10, redundancy=repr(2 / 10))
    device = layout(sectors, GROUP_SECTORS, 10, 2)
    run("dmsetup", "create", FAULTY_NAME, stdin=faulty_table(lower_path, sectors, [], device))
    table = f"0 {device.capacity} dcorr /dev/mapper/{FAULTY_NAME}\n"
    run("dmsetup", "create", UPPER_NAME, stdin=table)
    stack = Stack(sectors, lower_path, f"/dev/mapper/{UPPER_NAME}", table, columns=10, parity_columns=2)
    stack.open()
    yield stack
    stack.close()
    for name in (UPPER_NAME, FAULTY_NAME, LOWER_NAME):
        dmsetup_remove(name)


# On the smallest pools the metadata areas are crowded, so the worker syncs before it reads the old data, and that
# sync fails through dm-flakey before any parity is written.
@pytest.mark.normal_pools
def test_a_failed_write_of_parity_has_its_stripe_recomputed_at_a_flush(faulty_stack):
    """D37, point 6: a write back of parity that fails marks its stripe, as the parity on the device is no longer
    known; the resync of each flush recomputes it, and once the writes go through again the stripe matches."""
    stack = faulty_stack
    device = stack.lower_layout
    stripe = device.slot(3 * DATA_SECTORS)
    slots = write_whole_stripe(stack, stripe)

    fail_writes(stack, device.member_slot(stripe, device.columns - 1))
    try:
        before = device_status()
        write(stack, logical_of(device, stripe) + 1, pattern("delta", 1))
        # dm-flakey fails the flushes of the lower device too
        with pytest.raises(OSError):
            flushed(stack)
        failed = device_status()
    finally:
        fail_writes(stack)
    assert failed["write_errors"] > before["write_errors"], failed
    assert failed["resync_pending"] == 1, failed

    flushed(stack)
    status = device_status()
    assert status["resync_pending"] == 0, status
    assert status["stripe_ops"] > failed["stripe_ops"], status
    LowerView(stack.lower, stack.lower_layout).check(slots)


def test_a_failed_write_of_data_drops_its_delta(faulty_stack):
    """D37, points 3 and 6: the delta of a write of data that fails is never added, as the device may hold the old
    data or the new; the stripe is recomputed, and once the writes go through again the next flush writes the data
    back by read-modify-write, its delta counted once."""
    stack = faulty_stack
    device = stack.lower_layout
    stripe = device.slot(5 * DATA_SECTORS)
    slots = write_whole_stripe(stack, stripe)
    target = logical_of(device, device.member_slot(stripe, 2)) + 4
    data = pattern("written twice", 1)

    fail_writes(stack, device.member_slot(stripe, 2))
    try:
        write(stack, target, data)
        with pytest.raises(OSError):
            flushed(stack)
        failed = device_status()
    finally:
        fail_writes(stack)
    assert failed["failed"] == 1, failed

    flushed(stack)
    status = device_status()
    assert (status["failed"], status["resync_pending"]) == (0, 0), status
    assert stack.upper.read(target) == data
    LowerView(stack.lower, stack.lower_layout).check(slots)


def test_old_parity_that_fails_its_crc_has_its_stripe_recomputed(make_stack):
    """D37, point 6: the old parity of a delta fails its CRC, so no delta can be added to it; the stripe is marked,
    and the resync of the flush recomputes both parities."""
    stack = make_stack(columns=10, parity_columns=2)
    device = stack.lower_layout
    stripe = device.slot(15 * DATA_SECTORS)
    slots = write_whole_stripe(stack, stripe)

    sector = device.slot_sector(device.member_slot(stripe, device.columns - 2)) + 6
    stack.lower.write(sector, bytes(byte ^ 0xFF for byte in stack.lower.read(sector)))
    before = device_status()
    write(stack, logical_of(device, stripe) + 6, pattern("over damaged parity", 1))
    flushed(stack)
    status = device_status()
    assert grew(before, status, "stripe_ops", "stale_stripes") == (1, 1), status
    assert status["crc_mismatches"] > before["crc_mismatches"], status
    assert status["resync_pending"] == 0, status
    LowerView(stack.lower, stack.lower_layout).check(slots)


def test_a_discard_alone_has_its_stripe_recomputed_at_the_next_flush(make_stack):
    """A discard of a member with no write after it: the resync of the flush recomputes its stripe."""
    stack = make_stack(columns=10, parity_columns=2)
    device = stack.lower_layout
    stripe = device.slot(17 * DATA_SECTORS)
    slots = write_whole_stripe(stack, stripe)

    stack.upper.discard(logical_of(device, device.member_slot(stripe, 1)), DATA_SECTORS)
    before = device_status()
    flushed(stack)
    status = device_status()
    assert grew(before, status, "stripe_ops") == (1,), status
    assert status["resync_pending"] == 0, status
    LowerView(stack.lower, stack.lower_layout).check(slots)


def test_a_stripe_discarded_whole_has_its_parity_cleared_not_written(make_stack):
    """Every data member of a stripe discarded: its parity is zeros, which a clear bit of each parity slot says, so
    the resync clears the bits and writes no parity; the old parity stays on the device, unread."""
    stack = make_stack(columns=10, parity_columns=2)
    device = stack.lower_layout
    stripe = device.slot(19 * DATA_SECTORS)
    slots = write_whole_stripe(stack, stripe)
    parity = device.stripe_members(stripe)[device.columns - device.parity_columns :]
    old = [bytes(stack.lower.read(device.slot_sector(slot), DATA_SECTORS)) for slot in parity]

    for column in range(device.columns - device.parity_columns):
        stack.upper.discard(logical_of(device, device.member_slot(stripe, column)), DATA_SECTORS)
    before = device_status()
    flushed(stack)
    status = device_status()
    assert grew(before, status, "stripe_ops") == (0,), status
    assert status["resync_pending"] == 0, status
    view = LowerView(stack.lower, stack.lower_layout)
    assert [view.written(slot) for slot in parity] == [False, False]
    assert [bytes(stack.lower.read(device.slot_sector(slot), DATA_SECTORS)) for slot in parity] == old
    view.check(slots)


def test_a_stripe_operation_does_not_write_the_parity_of_a_stripe_marked_at_a_column_before():
    """D40: a stripe operation gives back unwritten the parity of a stripe marked before the streets of a parity
    column, as the model drops a parity entry whose write back has not started. On dm-dust, a stripe S of group 1,
    which udev does not read, is marked as the writes of its last parity fail, and stays marked through a suspend.
    Then the leading copy of the metadata block of its first parity fails to read, and the parity of the next stripe
    in that block does not match the trailing copy: the block may not be written from RAM, so the resync of the flush
    gives up the street of the first parity in the worker, which marks S again before the street of the last parity,
    which keeps the parity it had though its writes go through again. A write that fails on the device could end
    after the next street is sent, which the model takes too."""
    stack = FaultyStack()
    lower = BlockDevice(stack.lower)
    try:
        device = layout(stack.lower_sectors)
        stripe = device.group_slots() + 10
        data_columns = device.columns - device.parity_columns
        first, last = device.member_slot(stripe, data_columns), device.member_slot(stripe, device.columns - 1)
        neighbour = device.member_slot(stripe + 1, data_columns)
        region, index = divmod(first, device.region_chunks)
        lead = device.lead_area_start(region) + index // CHUNKS_PER_METADATA_SECTOR
        assert divmod(neighbour, device.region_chunks) == (region, index + 1)
        assert (index + 1) // CHUNKS_PER_METADATA_SECTOR == index // CHUNKS_PER_METADATA_SECTOR

        old = [pattern(f"op {column}", DATA_SECTORS) for column in range(data_columns)]
        for column in range(data_columns):
            stack.upper.write(device.logical(device.member_slot(stripe, column)), old[column])
        stack.upper.write(device.logical(device.member_slot(stripe + 1, 0)), pattern("next", DATA_SECTORS))
        stack.upper.flush_settled()

        # dm-dust fails each sector of a bio apart, so every sector of the chunk
        for sector in range(DATA_SECTORS):
            stack.fail(device.slot_sector(last) + sector, writes=100)
        stack.upper.write(device.logical(device.member_slot(stripe, 0)), pattern("new", DATA_SECTORS))
        wait_for_write_back()
        assert device_status()["resync_pending"] == 1
        stack.fail(lead, writes=100)
        lower.flip_bit(device.slot_sector(neighbour) + 2, byte=100, bit=3)
        drop_metadata()
        assert device_status()["resync_pending"] == 1, "the resync of the suspend went through"

        for sector in range(DATA_SECTORS):
            stack.message("removebadblock", device.slot_sector(last) + sector)
        stack.upper.flush_settled()
        assert device_status()["resync_pending"] == 1
        parity = bytes(lower.read(device.slot_sector(last), DATA_SECTORS))
        assert parity == stripe_parity(old, device.parity_columns)[-1], "the last parity was written"
    finally:
        lower.close()
        stack.remove()
