"""Parity: the write back of data computes the parity of its stripes and writes it to the parity slots.

Each write back of data is a stripe operation over the stripes of its chunks: the other data members are read from
the lower device and checked by their CRCs, a chunk never written counting as zeros, and the parity goes into parity
entries of the cache, written back after the data with the CRC of their sector of the lower device (D33, D37, D38).
So once a flush has made everything durable, every stripe written to holds on the lower device the parity of its
data. The tests compute that parity in Python from the definition of the code in D38, not from the driver, and read
the members, the bitmap of written chunks and the metadata from the lower device themselves.

A discard leaves the parity of its stripes stale until the correction stage gives discards their parity, so no test
here discards.
"""

import os
import random
import struct
import time

import pytest

from conftest import LOWER_NAME, UPPER_NAME, device_status, dmsetup_remove, make_lower, wait_for_write_back
from harness import (
    BITMAP_BLOCK_BITS,
    BITMAP_BLOCK_SECTORS,
    BITMAP_LEAD,
    BITMAP_TRAIL,
    CHUNK_SIZE,
    CHUNKS_PER_METADATA_SECTOR,
    DATA_SECTORS,
    METADATA_ENTRY_SIZE,
    POOLS,
    SALT_OFFSET,
    SALT_SIZE,
    SECTOR_SIZE,
    BitmapBlock,
    bitmap_block_sector,
    format_device,
    layout,
    parity_crc,
    pattern,
    run,
    stripe_parity,
)

ZERO_CHUNK = bytes(CHUNK_SIZE)
# CACHE_STRIPE_BATCH in src/cache_internal.h
STRIPE_BATCH = 128
# CACHE_AGE_MS in src/cache_internal.h, in seconds
CACHE_AGE = 1.0


def flushed(stack):
    """Flushes the device, so that the data, its parity, their metadata and the bitmap are on the lower device."""
    os.fsync(stack.upper.fd)


class LowerView:
    """What the lower device of a stack holds: the bits of the bitmap, the chunks and their leading CRCs."""

    def __init__(self, stack):
        self.stack = stack
        self.device = stack.lower_layout
        self.salt = stack.lower.read(0)[SALT_OFFSET : SALT_OFFSET + SALT_SIZE]
        self.blocks = {}

    def bitmap_block(self, group, index):
        """The newer valid copy of a block of the bitmap of written chunks."""
        if (group, index) not in self.blocks:
            copies = []
            for role in (BITMAP_LEAD, BITMAP_TRAIL):
                sector = bitmap_block_sector(self.device, group, index, role)
                block = BitmapBlock.parse(self.stack.lower.read(sector, BITMAP_BLOCK_SECTORS))
                if block.valid(self.salt):
                    copies.append(block)
            assert copies, f"no valid copy of block {index} of the bitmap of group {group}"
            self.blocks[group, index] = max(copies, key=lambda block: block.generation)
        return self.blocks[group, index]

    def written(self, slot):
        group, in_group = divmod(slot, self.device.group_slots())
        index, bit = divmod(in_group, BITMAP_BLOCK_BITS)
        return self.bitmap_block(group, index).bit(bit)

    def chunk(self, slot):
        """The chunk in a slot, zeros if its bit is clear, as the code counts it (D38)."""
        if not self.written(slot):
            return ZERO_CHUNK
        return bytes(self.stack.lower.read(self.device.slot_sector(slot), DATA_SECTORS))

    def lead_crcs(self, slot):
        region, index = divmod(slot, self.device.region_chunks)
        sector = self.device.lead_area_start(region) + index // CHUNKS_PER_METADATA_SECTOR
        offset = index % CHUNKS_PER_METADATA_SECTOR * METADATA_ENTRY_SIZE
        entry = self.stack.lower.read(sector)[offset : offset + METADATA_ENTRY_SIZE]
        return struct.unpack(f"<{DATA_SECTORS}Q", entry)

    def stripes_of(self, slots):
        """The stripes of slots, by the slot of their member in column 0."""
        return sorted({self.device.member_slot(slot, 0) for slot in slots})

    def check_stripe(self, stripe):
        """Asserts that the parity slots of a stripe hold the parity of its data, with their CRCs."""
        device = self.device
        members = device.stripe_members(stripe)
        data_columns = device.columns - device.parity_columns
        data = [self.chunk(slot) for slot in members[:data_columns]]
        expected = stripe_parity(data, device.parity_columns)
        for i, slot in enumerate(members[data_columns:]):
            if not self.written(slot):
                assert expected[i] == ZERO_CHUNK, f"parity {i} of stripe {stripe} was never written"
                continue
            actual = self.chunk(slot)
            assert actual == expected[i], f"parity {i} of stripe {stripe} does not match its data"
            lower = device.slot_sector(slot)
            crcs = self.lead_crcs(slot)
            for sector in range(DATA_SECTORS):
                part = actual[sector * SECTOR_SIZE : (sector + 1) * SECTOR_SIZE]
                assert crcs[sector] == parity_crc(self.salt, lower + sector, part), (
                    f"CRC of sector {sector} of parity {i} of stripe {stripe}"
                )

    def check(self, slots):
        stripes = self.stripes_of(slots)
        for stripe in stripes:
            self.check_stripe(stripe)
        return len(stripes)


def logical_of(device, slot):
    """The logical sector of a slot of data."""
    group, in_group = divmod(slot, device.group_slots())
    assert in_group < device.data_slots(group), f"slot {slot} holds parity"
    return group * device.group_capacity + in_group * DATA_SECTORS


def slots_of(device, start, sectors):
    return {device.slot(sector) for sector in range(start, start + sectors, DATA_SECTORS)} | {
        device.slot(start + sectors - 1)
    }


def write(stack, start, data):
    stack.upper.write(start, data)
    return slots_of(stack.lower_layout, start, len(data) // SECTOR_SIZE)


def test_a_write_back_puts_the_parity_of_its_stripe_on_the_lower_device(stack):
    slots = write(stack, 0, pattern("first", DATA_SECTORS))
    flushed(stack)

    view = LowerView(stack)
    assert view.check(slots) == 1
    status = device_status()
    assert status["stripe_ops"] >= 1 and status["stale_stripes"] == 0, status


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
    view = LowerView(stack)
    view.check(slots)

    # A rewrite of one sector of a chunk written before: the rest of it comes from the lower device.
    start = logical_of(device, device.member_slot(stripe, 3))
    write(stack, start + 6, pattern("rewritten", 1))
    flushed(stack)
    LowerView(stack).check(slots)


def test_long_writes_cross_columns(stack):
    """A write over three columns of the groups of 16 MiB, whose columns are one region each: the stripe
    operations of the later columns wait for the jobs of the earlier ones on the same stripes."""
    device = stack.lower_layout
    start = (device.region_chunks - 5) * DATA_SECTORS
    rng = random.Random(1)
    slots = write(stack, start, rng.randbytes(300 * CHUNK_SIZE))
    flushed(stack)
    LowerView(stack).check(slots)

    # Random rewrites of single sectors among them, written back together.
    for _ in range(40):
        slots |= write(stack, start + rng.randrange(300 * DATA_SECTORS), rng.randbytes(SECTOR_SIZE))
    flushed(stack)
    LowerView(stack).check(slots)


def test_a_street_longer_than_a_stripe_operation_goes_in_batches(make_stack):
    """The regions of the groups of 64 MiB hold 488 slots: a street of 300 chunks there is computed in batches
    of CACHE_STRIPE_BATCH stripes, and with the smallest pools in batches of as many as the free entries hold."""
    stack = make_stack(lower_mib=128, group_sectors=64 * 2048)
    device = stack.lower_layout
    assert device.region_chunks > STRIPE_BATCH + 172
    start = 10 * DATA_SECTORS
    slots = write(stack, start, random.Random(2).randbytes(300 * CHUNK_SIZE))
    flushed(stack)
    assert LowerView(stack).check(slots) == 300


@pytest.mark.parametrize("columns, parity_columns", [(3, 1), (5, 2), (10, 3), (64, 4)])
def test_the_parity_of_other_columns_and_redundancy(make_stack, columns, parity_columns):
    if parity_columns >= POOLS.cache_entries:
        pytest.skip("the cache of the smallest pools holds too few entries for these parity columns")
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
    LowerView(stack).check(slots)
    assert device_status()["stale_stripes"] == 0


def test_a_member_that_fails_its_crc_leaves_the_parity_of_its_stripe_stale(stack):
    """D37, point 7: a member whose CRC fails cannot go into the parity; the data is still written back."""
    device = stack.lower_layout
    stripe = device.slot(0)
    damaged = device.member_slot(stripe, 1)
    write(stack, logical_of(device, damaged), pattern("damaged", DATA_SECTORS))
    flushed(stack)
    LowerView(stack).check({damaged})

    # A sector of the member changed on the lower device behind the driver: its CRC no longer matches.
    sector = device.slot_sector(damaged) + 2
    stack.lower.write(sector, bytes(stack.lower.read(sector))[::-1])
    before = device_status()
    data = pattern("other member", DATA_SECTORS)
    write(stack, logical_of(device, device.member_slot(stripe, 2)), data)
    flushed(stack)

    status = device_status()
    assert status["stale_stripes"] == before["stale_stripes"] + 1, status
    assert status["crc_mismatches"] > before["crc_mismatches"], status
    assert stack.upper.read(logical_of(device, device.member_slot(stripe, 2)), DATA_SECTORS) == data
    with pytest.raises(AssertionError, match="does not match its data"):
        LowerView(stack).check_stripe(stripe)


@pytest.mark.skipif(not POOLS.small_pools, reason="only the cache of the smallest pools is that small")
def test_a_table_with_more_parity_columns_than_entries_of_the_cache_is_refused():
    sectors = 64 * 2048
    lower = make_lower(sectors)
    try:
        columns, parity_columns = 64, POOLS.cache_entries
        format_device(lower, columns=columns, redundancy=repr(parity_columns / columns))
        size = layout(sectors, columns=columns, parity_columns=parity_columns).capacity
        result = run("dmsetup", "create", UPPER_NAME, stdin=f"0 {size} dcorr {lower}\n", check=False)
        assert result.returncode != 0
    finally:
        dmsetup_remove(UPPER_NAME)
        dmsetup_remove(LOWER_NAME)


@pytest.mark.skipif(not POOLS.small_pools, reason="only the cache of the smallest pools leaves so few entries beside the reserve")
def test_writes_beside_a_large_reserve_find_the_worker_under_pressure(make_stack):
    """With 6 of the 8 entries kept for parity, writes take the other two, and a write that waits for one finds the
    worker writing back: the pressure is counted over the entries writes may take. Counted over all of them, it
    would never be reached, and every wait would last until an entry is old enough to be written back by age."""
    stack = make_stack(columns=64, parity_columns=6)
    chunks = 40
    began = time.monotonic()
    for chunk in range(chunks):
        stack.upper.write(chunk * DATA_SECTORS, pattern(chunk, DATA_SECTORS))
    elapsed = time.monotonic() - began
    assert device_status()["free_waits"] > 0
    assert elapsed < chunks / 2 * CACHE_AGE / 3, f"{chunks} writes took {elapsed:.1f} s"
