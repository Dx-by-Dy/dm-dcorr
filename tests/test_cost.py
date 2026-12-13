"""What a mechanism costs below (D47): the bytes and the bios it sends to the lower device, counted.

A cost test is a benchmark with its answer checked: it counts what a mechanism writes and reads below, by kind of
place (data, parity, the leading and the trailing copies of the metadata, of the bitmap of written chunks and of the
log of dirty stripes), and the flushes and FUA writes, and compares them with what the design says it costs. The
bytes depend on the protocol alone, not on the machine, so the counts are exact where the protocol fixes them, and
bounds where the order of the write back does. The bios are taken from the tracepoint block_bio_queue of the lower
device (BioTrace of harness.py), with the places tools/write-cost.py counts a whole disk by.

What a sync costs, see cache_sync: a flush of the lower device; with new bits of the bitmap of written chunks, their
first copies and a flush; then the trailing copies of the metadata of the chunks written back, the second copies of
the bitmap and the first copies of the blocks of the log whose bits are cleared, and a flush once more if any was
written; then the second copies of those blocks of the log with FUA. A flush from above completes after the second
flush, so the tests end with flush_settled, whose second flush waits for the rest and costs one flush more.
"""

import random

import pytest

from conftest import device_status, wait_for_write_back
from harness import (
    CHUNK_SIZE,
    DATA_SECTORS,
    POOLS,
    BioTrace,
    Cost,
    LowerView,
    Places,
    pattern,
)
from test_defer import wait_for_catch_up
from test_parity import flushed, grew, logical_of, write, write_whole_stripe


def traced(stack, action):
    """Runs the action and returns what it cost below."""
    with BioTrace(stack.lower_path) as trace:
        action()
    return Cost(Places(stack.lower_layout), trace.bios)


def blocks(cost, op="W"):
    """4 KiB blocks written (or read) by kind, the kinds touched only."""
    return {kind: cost.blocks(kind, o) for kind, o in cost.bytes if o == op and cost.bytes[kind, o]}


def bios(cost, op="W"):
    return {kind: cost.bios[kind, o] for kind, o in cost.bios if o == op and cost.bios[kind, o]}


# On the smallest pools the two metadata areas do not hold the regions of the data and of its m parities, so the
# worker syncs by itself as they crowd.
@pytest.mark.normal_pools
def test_a_first_write_of_a_chunk_costs_its_street_its_parity_and_a_sync(stack):
    """One chunk written for the first time, then a flush, at 30 + 2: the metadata areas of its region and of the m
    regions of its parity read, both copies; its data and its m parities written, neither read, as the bitmap of
    written chunks has them as zeros; the leading copy of each of the 1 + m metadata blocks with FUA before its
    street, the bit of its stripe in the log, both copies with FUA, before the data. The sync: a flush, the bit of
    the chunk in the first copy of the bitmap, a flush, the trailing copies of the metadata, the second copy of the
    bitmap and the bit of the stripe cleared in the first copy of the log, a flush, the second copy of the log with
    FUA; the second flush of flush_settled finds nothing to write."""
    device = stack.lower_layout
    m = device.parity_columns
    meta = device.region_metadata_sectors // DATA_SECTORS

    def action():
        stack.upper.write(0, pattern("one", DATA_SECTORS))
        stack.upper.flush_settled()

    cost = traced(stack, action)
    assert blocks(cost, "R") == {"metadata-lead": (1 + m) * meta, "metadata-trail": (1 + m) * meta}, cost.summary()
    assert blocks(cost) == {"data": 1, "parity": m, "metadata-lead": 1 + m, "metadata-trail": 1 + m,
                            "bitmap-lead": 1, "bitmap-trail": 1, "log-lead": 2, "log-trail": 2}, cost.summary()
    assert bios(cost) == blocks(cost), cost.summary()
    assert (cost.flushes, cost.fua) == (3 + 1, (1 + m) + 1 + 2), cost.summary()
    assert cost.fua_kinds["metadata-lead"] == 1 + m and cost.fua_kinds["log-trail"] == 2, cost.summary()


# On the smallest pools the two metadata areas do not hold the regions of the data and of the parity, so their
# metadata is read again.
@pytest.mark.normal_pools
def test_a_rewrite_reads_its_old_data_and_the_old_parity_only(make_stack):
    """D37, points 3 and 4: with every data member of a stripe of 8 + 2 written, a rewrite of one sector reads its
    chunk and the two parity slots, 3 reads, where a stripe operation would read the 8 data members, and writes the
    sector, the two parities and their metadata. The sync writes no bitmap, as no bit is new: two flushes, and one of
    the second flush of flush_settled."""
    stack = make_stack(columns=10, parity_columns=2)
    device = stack.lower_layout
    stripe = device.slot(5 * DATA_SECTORS)
    slots = write_whole_stripe(stack, stripe)
    stack.upper.flush_settled()

    before = device_status()

    def action():
        write(stack, logical_of(device, stripe) + 3, pattern("rewritten", 1))
        stack.upper.flush_settled()

    cost = traced(stack, action)
    assert grew(before, device_status(), "rmw_chunks", "rmw_parity", "stripe_ops") == (1, 2, 0)
    assert bios(cost, "R") == {"data": 1, "parity": 2}, cost.summary()
    assert blocks(cost, "R") == {"data": 1, "parity": 2}, cost.summary()
    assert blocks(cost) == {"data": 1 / 8, "parity": 2, "metadata-lead": 3, "metadata-trail": 3, "log-lead": 2,
                            "log-trail": 2}, cost.summary()
    assert (cost.flushes, cost.fua) == (2 + 1, 3 + 1 + 2), cost.summary()
    LowerView(stack.lower, stack.lower_layout).check(slots)


# On the smallest pools the cache holds 8 chunks and the pool the parity entries of one stripe, so the pressure
# writes the parity back before the flush.
@pytest.mark.normal_pools
def test_the_deltas_of_many_writes_go_into_one_write_of_each_parity(make_stack):
    """D37, point 4: a sector rewritten in each data member of a stripe, then one flush: the 8 deltas gather in
    the two parity entries, each read and written back once."""
    stack = make_stack(columns=10, parity_columns=2)
    device = stack.lower_layout
    stripe = device.slot(9 * DATA_SECTORS)
    slots = write_whole_stripe(stack, stripe)
    stack.upper.flush_settled()

    before = device_status()

    def action():
        for column in range(8):
            write(stack, logical_of(device, device.member_slot(stripe, column)) + column % 8, pattern(column, 1))
        stack.upper.flush_settled()

    cost = traced(stack, action)
    assert grew(before, device_status(), "rmw_chunks", "rmw_parity", "stripe_ops") == (8, 2, 0)
    assert blocks(cost, "R") == {"data": 8, "parity": 2}, cost.summary()
    assert bios(cost)["parity"] == 2 and blocks(cost)["parity"] == 2, cost.summary()
    LowerView(stack.lower, stack.lower_layout).check(slots)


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
    data = random.Random(45).randbytes(chunks * CHUNK_SIZE)
    slots = set()

    def action():
        slots.update(write(stack, 0, data))
        flushed(stack)

    cost = traced(stack, action)
    rmw_chunks, rmw_parity = grew(before, device_status(), "rmw_chunks", "rmw_parity")
    assert rmw_chunks == chunks
    assert rmw_parity <= stripes * device.parity_columns * 5 // 4, (rmw_parity, stripes)
    assert cost.chunks("data") == chunks, cost.summary()
    assert cost.chunks("parity") <= stripes * device.parity_columns * 5 // 4, cost.summary()
    assert LowerView(stack.lower, stack.lower_layout).check(slots) == stripes


# On the smallest pools the metadata areas crowd, and the worker syncs by itself, which clears the bits.
@pytest.mark.normal_pools
def test_the_log_is_written_once_for_a_stripe_until_a_sync_clears_it(stack):
    """D37, point 1: the bit of a stripe goes into the log, both copies with FUA, at the first write back of a member
    of it; a write back of another member while the bit is set writes no log; a member of a clean stripe writes it
    again."""
    device = stack.lower_layout

    def write_back(slot, seed):
        def action():
            stack.upper.write(logical_of(device, slot), pattern(seed, DATA_SECTORS))
            wait_for_write_back()
        return traced(stack, action)

    first = write_back(device.member_slot(0, 0), "first")
    again = write_back(device.member_slot(0, 1), "again")
    clean = write_back(device.member_slot(7, 2), "clean")
    for cost, log in ((first, 1), (again, 0), (clean, 1)):
        assert (cost.blocks("log-lead"), cost.blocks("log-trail")) == (log, log), cost.summary()
        assert (cost.fua_kinds["log-lead"], cost.fua_kinds["log-trail"]) == (log, log), cost.summary()


# On the smallest pools the two metadata areas do not hold the regions of the data and of its m parities, so the
# worker syncs by itself as they crowd.
@pytest.mark.normal_pools
@pytest.mark.parametrize("first", [True, False], ids=["new bits", "no new bits"])
def test_what_a_sync_costs(stack, first):
    """The sync of a flush after a chunk written back by age: 3 flushes with a new bit of the bitmap of written
    chunks, 2 without, and the second flush of flush_settled 1, with nothing to write; written, the trailing copies of
    the 1 + m metadata blocks, the bitmap if a bit is new, and the bit of the stripe cleared in the log, its second
    copy with FUA. A sync with nothing to do is a flush."""
    device = stack.lower_layout
    m = device.parity_columns
    if not first:
        stack.upper.write(0, pattern("old", DATA_SECTORS))
        stack.upper.flush_settled()
    stack.upper.write(0, pattern("new", DATA_SECTORS))
    wait_for_write_back()

    cost = traced(stack, stack.upper.flush_settled)
    bitmap = {"bitmap-lead": 1, "bitmap-trail": 1} if first else {}
    assert blocks(cost) == {"metadata-trail": 1 + m, "log-lead": 1, "log-trail": 1, **bitmap}, cost.summary()
    assert (cost.flushes, cost.fua) == ((3 if first else 2) + 1, 1), cost.summary()
    assert cost.fua_kinds["log-trail"] == 1, cost.summary()

    idle = traced(stack, stack.upper.flush)
    assert (blocks(idle), blocks(idle, "R"), idle.flushes, idle.fua) == ({}, {}, 1, 0), idle.summary()


def defer(stack, d):
    stack.table = stack.table.rstrip("\n") + f" 2 defer_parity {d}\n"
    stack.recreate_upper()


def test_a_deferred_member_costs_its_data_then_a_catch_up_of_the_other_members(make_stack):
    """D39, point 1: at 4 + 2 with D = 2, a member of a stripe written whole goes below alone, its data and its
    metadata, no read; its catch-up is a stripe operation that reads the k - 1 other data members, not the deferred
    one, and writes the m parities, read by none: k - 1 reads where a read-modify-write reads 1 + m."""
    stack = make_stack(columns=6, parity_columns=2)
    device = stack.lower_layout
    k, m = device.columns - device.parity_columns, device.parity_columns
    stripe = device.slot(5 * DATA_SECTORS)
    slots = write_whole_stripe(stack, stripe)
    stack.upper.flush_settled()
    defer(stack, m)
    before = device_status()

    def action():
        write(stack, logical_of(device, stripe), pattern("deferred", DATA_SECTORS))
        stack.upper.flush()
        wait_for_catch_up()
        stack.upper.flush_settled()

    cost = traced(stack, action)
    assert grew(before, device_status(), "deferred_chunks", "catch_ups", "rmw_chunks", "defer_reads") == (1, 1, 0, 0)
    assert (cost.chunks("data", "R"), cost.chunks("parity", "R")) == (k - 1, 0), cost.summary()
    assert (cost.chunks("data"), cost.chunks("parity")) == (1, m), cost.summary()
    LowerView(stack.lower, stack.lower_layout).check(slots)


@pytest.mark.normal_pools
def test_a_write_in_a_row_with_d_equal_to_m_catches_up_once_for_every_d_plus_1_members(make_stack):
    """D39: a stripe holds at most D deferred members, so in a write in a row at 4 + 2 with D = m = 2 its first two
    members are deferred, the third goes with the catch-up of the stripe, and the fourth is deferred again and caught
    up once more: ceil(k / (D + 1)) = 2 catch-ups of each stripe, m parities written by each, twice what a write of the
    whole stripe would write, and the k - 1 members before the last read by the second (TODO_OPTIMIZATION.md, Parity:
    the catch-up of a stripe in a row could wait for its last member)."""
    stack = make_stack(lower_mib=128, columns=6, parity_columns=2, group_sectors=64 * 2048, interleave=128)
    device = stack.lower_layout
    k, m = device.columns - device.parity_columns, device.parity_columns
    defer(stack, m)
    stripes = 6 * device.unit
    assert device.region_chunks >= stripes
    chunks = k * stripes
    before = device_status()
    data = random.Random(39).randbytes(chunks * CHUNK_SIZE)
    slots = set()

    def action():
        slots.update(write(stack, 0, data))
        stack.upper.flush()
        wait_for_catch_up()
        stack.upper.flush_settled()

    cost = traced(stack, action)
    catch_ups = stripes * -(-k // (m + 1))
    assert grew(before, device_status(), "deferred_chunks", "catch_ups", "rmw_chunks") == (
        stripes * (k - 1), catch_ups, 0)
    assert (cost.chunks("data"), cost.chunks("parity")) == (chunks, catch_ups * m), cost.summary()
    assert (cost.chunks("data", "R"), cost.chunks("parity", "R")) == (stripes * (k - 1), 0), cost.summary()
    assert LowerView(stack.lower, stack.lower_layout).check(slots) == stripes
