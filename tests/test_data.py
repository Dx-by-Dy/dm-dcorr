"""Data written through the device reads back unchanged and lands where the layout says."""

import random

import pytest

from conftest import DEFAULT_LOWER_MIB
from harness import (
    CHUNK_SIZE,
    CHUNKS_PER_METADATA_SECTOR,
    DATA_SECTORS,
    METADATA_ENTRY_SIZE,
    REGION_DATA_SECTORS,
    SECTOR_SIZE,
    layout,
    metadata_offset,
    metadata_sectors,
    pattern,
    physical_sector,
    run,
    stripe_parity,
)

ZERO_SECTOR = bytes(SECTOR_SIZE)


def test_capacity_excludes_metadata_and_parity(stack):
    """32 MiB below: two groups of 16 MiB, each a header of 2048 sectors and 32 columns of one region of 960
    sectors, nothing unused. A region has 116 chunks, and 30 regions in 32 hold data: 27840 sectors a group."""
    assert stack.lower_sectors == 65536
    reported = int(run("blockdev", "--getsz", stack.upper_path).stdout)
    assert reported == 2 * 30 * 116 * DATA_SECTORS


@pytest.mark.region_order
def test_layout_of_the_chunks_at_the_borders(stack):
    """The positions spelled out, apart from harness.py. A group of 16 MiB: the header, 2048 sectors with
    the superblock first, then 32 regions of 960 sectors from 2048, one to a column, each with its data after
    32 sectors of metadata, the leading copy after the 16 sectors of the trailing copy of the region before:
    two metadata blocks for 116 chunks, the second padded. Group 1 is the same from 32768. The interleave unit is
    the whole region, so the logical chunks fill region after region (D45).

    Regions 0 to 29 of a group hold the data, the logical chunks 0 to 3479, 27840 sectors, and regions 30 and
    31 the parity: slot 3480, the first of region 30 at 30848, is the first one of parity, of stripe 0. Logical sector
    27840 is the first of group 1. The trailing copy of a region is in the next one, and that of the last
    region of a group in the first region of the same group."""
    writes = {0: 2048 + 32, 928: 3008 + 32, 27832: 29888 + 32 + 115 * 8, 27840: 34816 + 32}
    for logical in writes:
        stack.upper.write(logical, pattern(logical, DATA_SECTORS))
    stack.upper.flush_settled()
    assert stack.lower.read(0)[:8] == stack.lower.read(32768)[:8] == b"dm-dcorr", "the superblocks"
    for logical, physical in writes.items():
        assert stack.lower.read(physical, DATA_SECTORS) == pattern(logical, DATA_SECTORS), f"logical {logical}"
    # Stripe 0 holds the chunks of logical sectors 0 and 928, the first ones of regions 0 and 1, and zeros
    data = [pattern(0, DATA_SECTORS), pattern(928, DATA_SECTORS)] + [bytes(CHUNK_SIZE)] * 28
    assert stack.lower.read(30848 + 32, DATA_SECTORS) == stripe_parity(data, 2)[0], "the first slot of parity"

    # The leading sector and the offset of the entry of each chunk written, and where its trailing copy is.
    leading = {0: (2048 + 16, 0), 928: (3008 + 16, 0), 27832: (29888 + 16 + 14, 3), 27840: (34816 + 16, 0)}
    trailing = {0: 3008, 928: 3968, 27832: 30848 + 14, 27840: 35776}
    for logical, (metadata, entry) in leading.items():
        sector = stack.lower.read(metadata)
        offset = entry * METADATA_ENTRY_SIZE
        assert sector[offset : offset + METADATA_ENTRY_SIZE] != bytes(METADATA_ENTRY_SIZE), f"sector {metadata}"
        rest = sector[:offset] + sector[offset + METADATA_ENTRY_SIZE :]
        assert rest == bytes(SECTOR_SIZE - METADATA_ENTRY_SIZE), f"sector {metadata}"
        assert stack.lower.read(trailing[logical]) == sector, f"trailing copy of logical {logical}"

    # Stripe 0 of group 1 holds logical sector 27840 alone: its parity is in the first slots of regions 62 and 63,
    # at 63616 and 64576, and the trailing copy of region 63 is at the start of region 32, with the one entry.
    parity = stripe_parity([pattern(27840, DATA_SECTORS)] + [bytes(CHUNK_SIZE)] * 29, 2)
    assert stack.lower.read(63616 + 32, DATA_SECTORS) == parity[0], "the first slot of region 62"
    assert stack.lower.read(64576 + 32, DATA_SECTORS) == parity[1], "the first slot of region 63"
    sector = stack.lower.read(64576 + 16)
    assert sector[:METADATA_ENTRY_SIZE] != bytes(METADATA_ENTRY_SIZE), "the leading entry of region 63"
    assert sector[METADATA_ENTRY_SIZE:] == bytes(SECTOR_SIZE - METADATA_ENTRY_SIZE), "the leading entry of region 63"
    assert stack.lower.read(34816) == sector, "trailing copy of region 63, of parity"


def test_layout_of_interleaved_chunks(make_stack):
    """The positions spelled out, apart from harness.py, with an interleave unit of 3 slots (D45), in the groups of
    16 MiB of the test above: a region of 116 slots is 38 units of 3 and a shorter last one of 2. Logical chunks 0 to 2
    are slots 0 to 2 of region 0, chunks 3 to 5 those of region 1, and so on to chunk 89 in region 29; chunk 90 is
    slot 3 of region 0 again. The 30 × 114 = 3420 chunks of the whole units come first, then the last units: chunks
    3420 and 3421 are slots 114 and 115 of region 0, chunk 3422 slot 114 of region 1, chunk 3479 slot 115 of region
    29, the last of group 0. Slot s of region r lies at 2048 + 960 r + 32 + 8 s."""
    stack = make_stack(interleave=3)
    chunks = {0: (0, 0), 1: (0, 1), 3: (1, 0), 89: (29, 2), 90: (0, 3), 3419: (29, 113), 3420: (0, 114),
              3421: (0, 115), 3422: (1, 114), 3479: (29, 115)}
    for chunk in chunks:
        stack.upper.write(chunk * DATA_SECTORS, pattern(chunk, DATA_SECTORS))
    stack.upper.flush_settled()
    for chunk, (region, slot) in chunks.items():
        physical = 2048 + 960 * region + 32 + 8 * slot
        assert stack.lower.read(physical, DATA_SECTORS) == pattern(chunk, DATA_SECTORS), f"chunk {chunk}"
    # Chunks 0 and 3 are members of stripe 0, in columns 0 and 1, the others zeros: its first parity is in slot 0 of
    # region 30.
    data = [pattern(0, DATA_SECTORS), pattern(3, DATA_SECTORS)] + [bytes(CHUNK_SIZE)] * 28
    assert stack.lower.read(2048 + 960 * 30 + 32, DATA_SECTORS) == stripe_parity(data, 2)[0], "the first slot of parity"


def test_fresh_device_reads_zeros(stack):
    assert stack.upper.read(0, 64) == bytes(64 * SECTOR_SIZE)


@pytest.mark.parametrize("start", [0, 1, 7, 8, 13], ids=lambda s: f"start{s}")
@pytest.mark.parametrize("sectors", [1, 2, 7, 8, 9, 16, 64, 128, 256, 2048], ids=lambda s: f"{s}s")
def test_roundtrip(stack, start, sectors):
    data = pattern("roundtrip", sectors)
    stack.upper.write(start, data)
    assert stack.upper.read(start, sectors) == data


@pytest.mark.parametrize(
    "start",
    [0, REGION_DATA_SECTORS - 2 * DATA_SECTORS - 3, layout(DEFAULT_LOWER_MIB * 2048).group_capacity - 2 * DATA_SECTORS - 3],
    ids=["start of a region", "across regions", "across groups"],
)
def test_data_lands_at_the_layout_position(stack, start):
    sectors = 4 * DATA_SECTORS
    data = pattern("layout", sectors)
    stack.upper.write(start, data)
    stack.upper.flush()
    for logical in range(start, start + sectors):
        expected = data[(logical - start) * SECTOR_SIZE :][:SECTOR_SIZE]
        assert stack.lower.read(physical_sector(logical, stack.lower_sectors)) == expected, f"sector {logical}"
    assert stack.upper.read(start, sectors) == data


def test_the_last_chunk_of_the_device(stack):
    last = stack.sectors - DATA_SECTORS
    data = pattern("last", DATA_SECTORS)
    stack.upper.write(last, data)
    stack.upper.flush()
    assert stack.lower.read(physical_sector(last, stack.lower_sectors), DATA_SECTORS) == data
    assert stack.upper.read(last, DATA_SECTORS) == data


def test_metadata_is_written_outside_the_data(stack):
    """The entry of the chunk changes in its sector, in both copies; the other entries and the next sector do not."""
    chunk = 3
    stack.upper.write(chunk * DATA_SECTORS, pattern("metadata", DATA_SECTORS))
    stack.upper.flush_settled()
    offset = metadata_offset(chunk * DATA_SECTORS, stack.lower_sectors)
    next_chunk = CHUNKS_PER_METADATA_SECTOR * DATA_SECTORS
    for lower, following in zip(
        metadata_sectors(chunk * DATA_SECTORS, stack.lower_sectors), metadata_sectors(next_chunk, stack.lower_sectors)
    ):
        sector = stack.lower.read(lower)
        assert sector[offset : offset + METADATA_ENTRY_SIZE] != bytes(METADATA_ENTRY_SIZE), lower
        assert sector[:offset] + sector[offset + METADATA_ENTRY_SIZE :] == bytes(SECTOR_SIZE - METADATA_ENTRY_SIZE)
        assert stack.lower.read(following) == ZERO_SECTOR, following


@pytest.mark.parametrize("sector", range(DATA_SECTORS))
def test_partial_write_to_an_empty_chunk(stack, sector):
    data = pattern("partial", 1)
    stack.upper.write(sector, data)
    expected = bytearray(CHUNK_SIZE)
    expected[sector * SECTOR_SIZE : (sector + 1) * SECTOR_SIZE] = data
    assert stack.upper.read(0, DATA_SECTORS) == bytes(expected)


@pytest.mark.parametrize("sector", range(DATA_SECTORS))
def test_partial_write_keeps_the_crcs_of_its_neighbours(stack, sector):
    original = pattern("original", DATA_SECTORS)
    stack.upper.write(0, original)
    stack.upper.flush()
    update = pattern("update", 1)
    stack.upper.write(sector, update)
    stack.upper.flush()
    expected = bytearray(original)
    expected[sector * SECTOR_SIZE : (sector + 1) * SECTOR_SIZE] = update
    # Each sector is read on its own, as its own CRC must match.
    for current in range(DATA_SECTORS):
        start = current * SECTOR_SIZE
        assert stack.upper.read(current) == bytes(expected[start : start + SECTOR_SIZE])


def test_write_across_a_chunk_boundary(stack):
    stack.upper.write(0, pattern("before", 2 * DATA_SECTORS))
    update = pattern("across", 4)
    stack.upper.write(DATA_SECTORS - 2, update)
    assert stack.upper.read(DATA_SECTORS - 2, 4) == update
    before = pattern("before", 2 * DATA_SECTORS)
    assert stack.upper.read(0, DATA_SECTORS - 2) == before[: (DATA_SECTORS - 2) * SECTOR_SIZE]
    assert stack.upper.read(DATA_SECTORS + 2, DATA_SECTORS - 2) == before[
        (DATA_SECTORS + 2) * SECTOR_SIZE :
    ]


def test_last_sector_of_the_device(stack):
    last = stack.sectors - 1
    data = pattern("last", 1)
    stack.upper.write(last, data)
    assert stack.upper.read(last) == data


def test_read_past_the_end_is_short(stack):
    last = stack.sectors - 1
    data = pattern("short", 1)
    stack.upper.write(last, data)
    assert stack.upper.read(last, 2) == data
    assert stack.upper.read(stack.sectors) == b""


def test_write_past_the_end_fails(stack):
    with pytest.raises(OSError):
        stack.upper.write(stack.sectors, pattern("past", 1))


def test_data_survives_recreating_the_device(stack):
    data = pattern("persistent", 3 * DATA_SECTORS + 5)
    stack.upper.write(3, data)
    stack.recreate_upper()
    assert stack.upper.read(3, 3 * DATA_SECTORS + 5) == data


def test_random_writes_match_a_reference_copy(stack):
    """Random sizes and positions over a small area, so that writes overlap a lot."""
    rng = random.Random(20261109)
    area = 32 * DATA_SECTORS
    reference = bytearray(area * SECTOR_SIZE)
    for step in range(1500):
        start = rng.randrange(area)
        count = rng.randint(1, min(3 * DATA_SECTORS, area - start))
        offset = start * SECTOR_SIZE
        if rng.random() < 0.6:
            data = rng.randbytes(count * SECTOR_SIZE)
            stack.upper.write(start, data)
            reference[offset : offset + len(data)] = data
        else:
            expected = bytes(reference[offset : offset + count * SECTOR_SIZE])
            assert stack.upper.read(start, count) == expected, f"step {step}"
    assert stack.upper.read(0, area) == bytes(reference)
