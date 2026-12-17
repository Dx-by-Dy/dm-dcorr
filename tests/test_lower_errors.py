"""Failures of the lower device: they fail only the I/O that needs the failed sector.

A data sector that fails to read is rebuilt from the other members of its stripe and its parity, and written in
place, which clears it in dm-dust (D42); the tests that want its read to fail fail the parity of its stripe too.

dm-dust sits between the driver and the lower device, with 512-byte blocks, so a data sector and a
metadata sector fail apart. Its blocks are sectors of the lower device. The driver reads and writes the
metadata in metadata blocks of 4 KiB, so a metadata sector that fails fails its whole block. A block fails reads once
added and enabled; a write to it clears it, unless it was added with a count of writes to fail
first, and until then reads of it fail too. Some tests load dm-flakey in its place instead.

The driver keeps the metadata of the regions it used in RAM, so a test about a metadata block that
fails to read makes the driver forget it first, as a suspend does. The metadata has two copies.
"""

import errno

import pytest

from conftest import (
    FAULTY_NAME,
    LOWER_NAME,
    UPPER_NAME,
    create_dcorr,
    device_events,
    device_status,
    dmsetup_remove,
    drop_metadata,
    kernel_messages,
    make_lower,
    wait_for_event,
    wait_for_write_back,
    warned,
)
from harness import (
    CHUNKS_PER_METADATA_BLOCK,
    DATA_SECTORS,
    GROUP_SECTORS,
    METADATA_BLOCK_SECTORS,
    POOLS,
    REGION_CHUNKS,
    BlockDevice,
    capacity,
    data_region_sector,
    lower_mib_for_regions,
    metadata_blocks,
    metadata_sector,
    metadata_sectors,
    parity_sectors,
    pattern,
    physical_sector,
    queue_limit,
    run,
)

# Two groups of 16 MiB; the trailing copy of region 0 is in region 1. dm-dust takes an empty flush,
# whose sector is 0, for a write to block 0, which clears a bad block 0 or fails the flush: block 0 is
# the superblock of group 0, which is never made bad.
LOWER_MIB = 32
CACHE_MIB = POOLS.cache_mib
# The chunks of region 0, two metadata blocks, the second padded: BAD_CHUNK and its neighbours share the first.
CHUNKS = REGION_CHUNKS
AREA = CHUNKS * DATA_SECTORS
BAD_CHUNK = 1
METADATA_AREAS = POOLS.metadata_areas


class FaultyStack:
    """The driver on dm-dust on a zeroed lower device."""

    def __init__(self, lower_mib=LOWER_MIB, group_sectors=GROUP_SECTORS):
        sectors = lower_mib * 2048
        self.lower = make_lower(sectors)
        self.lower_sectors = sectors
        self.group_sectors = group_sectors
        run("dmsetup", "create", FAULTY_NAME, stdin=f"0 {sectors} dust {self.lower} 0 512\n")
        create_dcorr(f"/dev/mapper/{FAULTY_NAME}", sectors, group_sectors=group_sectors)
        self.sectors = capacity(sectors, group_sectors)
        self.upper = BlockDevice(f"/dev/mapper/{UPPER_NAME}")

    def message(self, *words):
        run("dmsetup", "message", FAULTY_NAME, "0", *map(str, words))

    def fail(self, lower_sector, writes=None):
        """Makes reads of a lower sector fail and, with a count, that many writes to it."""
        self.message("addbadblock", lower_sector, *([] if writes is None else [writes]))
        self.message("enable")

    def load(self, table):
        """Replaces the table of the faulty device, which the driver keeps open."""
        run("dmsetup", "suspend", FAULTY_NAME)
        run("dmsetup", "reload", FAULTY_NAME, stdin=f"0 {self.lower_sectors} {table}\n")
        run("dmsetup", "resume", FAULTY_NAME)

    def heal(self):
        self.message("clearbadblocks")

    def close(self):
        self.upper.close()

    def remove(self):
        self.close()
        for name in (UPPER_NAME, FAULTY_NAME, LOWER_NAME):
            dmsetup_remove(name)


def flushed_write(device, start, data):
    """A write that has reached the lower device, both copies of its metadata too, or an error."""
    device.write(start, data)
    device.flush_settled()


@pytest.fixture
def faulty():
    stack = FaultyStack()
    flushed_write(stack.upper, 0, pattern("before", AREA))
    yield stack
    stack.remove()


def fails_with_eio(action):
    try:
        action()
    except OSError as error:
        assert error.errno == errno.EIO, error
        return True
    return False


def unreadable_sectors(device):
    """The sectors of the area that fail when read one at a time."""
    return [sector for sector in range(AREA) if fails_with_eio(lambda: device.read(sector))]


def unreadable_chunks(device):
    """The chunks of the area that fail when read one at a time.

    For a failed metadata block: each read of a chunk it covers reads the area again, as the block may
    read now, so reading its 512 sectors one at a time would take minutes."""
    return [chunk for chunk in range(CHUNKS) if fails_with_eio(lambda: device.read(chunk * DATA_SECTORS, DATA_SECTORS))]


def chunk_sectors(chunk):
    return list(range(chunk * DATA_SECTORS, (chunk + 1) * DATA_SECTORS))


def copies(chunk):
    """The lower sectors of both copies of the metadata sector of a chunk, each in a metadata block."""
    return metadata_sectors(chunk * DATA_SECTORS, LOWER_MIB * 2048)


def metadata_block_chunks(chunk):
    """The chunks whose metadata shares one metadata block with the metadata of this chunk."""
    first = chunk - chunk % CHUNKS_PER_METADATA_BLOCK
    return range(first, first + CHUNKS_PER_METADATA_BLOCK)


def sector_of(sector):
    """What the fixture wrote at a logical sector of the area."""
    return pattern("before", AREA)[sector * 512 :][:512]


@pytest.mark.parametrize("index", [0, DATA_SECTORS - 1], ids=["first sector", "last sector"])
def test_a_failed_data_sector_is_rebuilt_and_written_in_place(faulty, index):
    """The write in place clears the sector in dm-dust, so the next read needs no rebuild."""
    bad = BAD_CHUNK * DATA_SECTORS + index
    faulty.fail(physical_sector(bad, LOWER_MIB * 2048))

    before = device_status()
    assert faulty.upper.read(bad) == sector_of(bad)
    status = device_status()
    assert tuple(status[name] - before[name] for name in ("read_errors", "rebuilt", "rebuild_failed")) == (1, 1, 0)
    assert faulty.upper.read(0, AREA) == pattern("before", AREA)
    assert device_status()["read_errors"] == status["read_errors"]


def test_a_failed_write_in_place_leaves_the_sector_to_rebuild_again(faulty):
    """dm-dust fails the first write of the sector too: the read still gets its data, the write counts as an
    error, and the next read rebuilds it again, whose write clears it."""
    bad = BAD_CHUNK * DATA_SECTORS + 2
    faulty.fail(physical_sector(bad, LOWER_MIB * 2048), writes=1)

    before = device_status()
    assert faulty.upper.read(bad) == sector_of(bad)
    status = device_status()
    assert tuple(status[name] - before[name] for name in ("write_errors", "rebuilt", "rebuild_failed")) == (1, 1, 0)
    assert faulty.upper.read(bad) == sector_of(bad)
    assert device_status()["rebuilt"] == status["rebuilt"] + 1
    assert faulty.upper.read(bad) == sector_of(bad)
    assert device_status()["rebuilt"] == status["rebuilt"] + 1


@pytest.mark.parametrize("index", [0, DATA_SECTORS - 1], ids=["first sector", "last sector"])
def test_failed_data_sector_and_its_parity_fail_only_its_reads(faulty, index):
    bad = BAD_CHUNK * DATA_SECTORS + index
    faulty.fail(physical_sector(bad, LOWER_MIB * 2048))
    for sector in parity_sectors(bad, LOWER_MIB * 2048):
        faulty.fail(sector)

    assert unreadable_sectors(faulty.upper) == [bad]
    assert fails_with_eio(lambda: faulty.upper.read(0, AREA))
    assert faulty.upper.read(0, BAD_CHUNK * DATA_SECTORS) == pattern("before", AREA)[: BAD_CHUNK * DATA_SECTORS * 512]


@pytest.mark.region_order
def test_failed_metadata_sector_fails_only_the_chunks_of_its_block(faulty):
    """One sector of a metadata block fails in both copies: the whole block does not read, so its 64 chunks
    fail, and only they."""
    for sector in copies(BAD_CHUNK):
        faulty.fail(sector)
    drop_metadata()
    assert unreadable_chunks(faulty.upper) == list(metadata_block_chunks(BAD_CHUNK))


@pytest.mark.parametrize("copy", [0, 1], ids=["leading", "trailing"])
def test_metadata_block_failed_in_one_copy_fails_nothing_and_warns(faulty, copy):
    """The other copy serves the reads, with a warning; a write of a chunk there rewrites both copies."""
    faulty.fail(copies(BAD_CHUNK)[copy])
    drop_metadata()
    assert unreadable_sectors(faulty.upper) == []
    first = BAD_CHUNK * DATA_SECTORS
    assert warned(lambda: faulty.upper.read(first, DATA_SECTORS), "is read with one copy of its metadata")

    new = pattern("after", DATA_SECTORS)
    assert warned(lambda: flushed_write(faulty.upper, first, new), "is written with one copy of its metadata")
    lower = BlockDevice(faulty.lower)
    try:
        lead, trail = (lower.read(sector) for sector in copies(BAD_CHUNK))
    finally:
        lower.close()
    assert lead == trail, "the failed copy was written with what RAM had before, not with the other copy"
    drop_metadata()
    with kernel_messages() as messages:
        assert faulty.upper.read(first, DATA_SECTORS) == new
    assert not [message for message in messages if "one copy of its metadata" in message]


@pytest.mark.parametrize("chunk", [BAD_CHUNK, CHUNKS_PER_METADATA_BLOCK + 6], ids=["first block", "last block, padded"])
@pytest.mark.region_order
def test_a_failed_leading_block_is_rebuilt_from_the_trailing_copy(chunk):
    """The other entries of a leading metadata block that failed to read come from the trailing copy.

    Every area holds another region before the region of the chunk is read again, so what RAM had for
    the block is of no use. A write of one chunk there writes the whole leading block, which has to
    come out equal to the trailing one.

    The last block of region 0 is padded past its 116 chunks. The first chunks of region 1 are written too:
    the check before the write must take the entries of the padding for no chunk, not for those.
    """
    regions = METADATA_AREAS + 2
    faulty = FaultyStack(lower_mib_for_regions(regions))
    try:
        flushed_write(faulty.upper, 0, pattern("before", AREA))
        next_region = data_region_sector(1, faulty.lower_sectors)
        flushed_write(faulty.upper, next_region, pattern("next", CHUNKS_PER_METADATA_BLOCK * DATA_SECTORS))
        lead, trail = metadata_blocks(chunk * DATA_SECTORS, faulty.lower_sectors)
        faulty.fail(lead + METADATA_BLOCK_SECTORS - 1)
        drop_metadata()
        for region in range(1, regions):
            faulty.upper.read(data_region_sector(region, faulty.lower_sectors), DATA_SECTORS)
        first = chunk * DATA_SECTORS
        new = pattern("after", DATA_SECTORS)
        flushed_write(faulty.upper, first, new)
        lower = BlockDevice(faulty.lower)
        try:
            assert lower.read(lead, METADATA_BLOCK_SECTORS) == lower.read(trail, METADATA_BLOCK_SECTORS)
        finally:
            lower.close()
        expected = bytearray(pattern("before", AREA))
        expected[first * 512 : (first + DATA_SECTORS) * 512] = new
        drop_metadata()
        assert faulty.upper.read(0, AREA) == expected
    finally:
        faulty.remove()


@pytest.mark.parametrize(
    "failed, state",
    [
        ("leading", "copies equal"),
        ("leading", "crash after the data"),
        ("leading", "crash after the data, read again"),
        ("trailing", "crash before the data"),
    ],
)
@pytest.mark.region_order
def test_a_block_rebuilt_from_one_copy_keeps_its_neighbours_readable(faulty, failed, state):
    """A copy of a metadata block that fails to read is filled from the other one in RAM, and a write of a
    chunk there would write the whole block from RAM. That is right while the copies agree. After a crash in a
    write back they differ, and the data of the chunk matches only one of them: filled from the other, the
    block would lose the CRC that matched, and once written the chunk would fail for good, though the block
    reads again. So before such a block is written, the copy is read again, and while it fails the chunks of
    the block are read and checked against the copy that reads.

    The chunk is left as a crash leaves it: the new data with the trailing copy still old, or the old data
    with the leading copy already new, and the parity of its stripe old, as it is written after the data (D37), so
    that no read rebuilds the new data from it. Then the copy that holds the CRC of the data fails to read, a
    neighbouring chunk is written, and the block is healed. With the leading copy failed the write back of
    the neighbour fails until then, and its flush with it; with the trailing one failed the neighbour is
    written and its trailing block left. "copies equal" is the positive control, the copies left as the flush
    made them; "read again" heals the copy before the neighbour is written, so it is read again and written.
    """
    first = BAD_CHUNK * DATA_SECTORS
    old = pattern("before", AREA)[first * 512 :][: DATA_SECTORS * 512]
    new = pattern("after", DATA_SECTORS)
    lead, trail = copies(BAD_CHUNK)
    parity = parity_sectors(first, LOWER_MIB * 2048)
    lower = BlockDevice(faulty.lower)
    try:
        old_trail = lower.read(trail)
        old_parity = [lower.read(sector, DATA_SECTORS) for sector in parity]
        flushed_write(faulty.upper, first, new)
        expected = new
        if state != "copies equal":
            lower.write(trail, old_trail)
        if state == "crash before the data":
            lower.write(physical_sector(first, LOWER_MIB * 2048), old)
            for sector, data in zip(parity, old_parity):
                lower.write(sector, data)
            expected = old
    finally:
        lower.close()

    faulty.fail(lead if failed == "leading" else trail)
    drop_metadata()
    neighbour = (BAD_CHUNK + 1) * DATA_SECTORS
    if state.endswith("read again"):
        faulty.heal()
    faulty.upper.write(neighbour, pattern("neighbour", DATA_SECTORS))
    if state == "crash after the data":
        assert fails_with_eio(faulty.upper.flush), "the block was written over the only CRC of the chunk"
        faulty.heal()
    faulty.upper.flush_settled()
    faulty.heal()
    drop_metadata()
    assert faulty.upper.read(neighbour, DATA_SECTORS) == pattern("neighbour", DATA_SECTORS)
    assert not fails_with_eio(lambda: faulty.upper.read(first, DATA_SECTORS)), "the chunk fails for good"
    assert faulty.upper.read(first, DATA_SECTORS) == expected


def test_failed_trailing_write_is_counted_and_warned(faulty):
    """A write whose trailing copy of the metadata fails still succeeds: the data and one copy are there.

    dm-dust fails reads of the sector as well until it is written, so the chunk keeps one copy after
    the metadata is read again; once the sector takes writes, the next write of the chunk restores it.
    """
    faulty.fail(copies(BAD_CHUNK)[1], writes=1)
    first = BAD_CHUNK * DATA_SECTORS
    new = pattern("after", DATA_SECTORS)
    flushed_write(faulty.upper, first, new)
    assert device_status()["trail_errors"] == 1
    assert warned(lambda: faulty.upper.read(first, DATA_SECTORS), "is read with one copy of its metadata")
    assert faulty.upper.read(0, AREA)[first * 512 :][: DATA_SECTORS * 512] == new

    again = pattern("again", DATA_SECTORS)
    flushed_write(faulty.upper, first, again)
    assert device_status()["trail_errors"] == 1
    drop_metadata()
    with kernel_messages() as messages:
        assert faulty.upper.read(first, DATA_SECTORS) == again
    assert not [message for message in messages if "one copy of its metadata" in message]


@pytest.mark.region_order
def test_device_works_again_once_the_sector_reads(faulty):
    faulty.fail(physical_sector(BAD_CHUNK * DATA_SECTORS, LOWER_MIB * 2048))
    for sector in copies(BAD_CHUNK + 1):
        faulty.fail(sector)
    drop_metadata()
    assert set(unreadable_chunks(faulty.upper)) > {BAD_CHUNK}, "the metadata block read"
    faulty.heal()
    assert faulty.upper.read(0, AREA) == pattern("before", AREA)


@pytest.mark.parametrize(
    "chunk, start, sectors",
    [(BAD_CHUNK, 0, DATA_SECTORS), (BAD_CHUNK, 2, 1), (BAD_CHUNK + 1, 0, DATA_SECTORS)],
    ids=["whole chunk", "one sector", "whole neighbouring chunk"],
)
@pytest.mark.region_order
def test_write_fails_when_its_metadata_block_does_not_read(faulty, chunk, start, sectors):
    """Its CRCs cannot be merged with the other entries of the block in either copy, so the write fails.

    A whole chunk too, as its metadata block holds the entries of its neighbours. The write back fails
    before any I/O, so the chunk keeps its old data, which cannot be read back to check it, as its
    metadata does not read: only the error and the other chunks are checked.
    """
    for sector in copies(BAD_CHUNK):
        faulty.fail(sector)
    drop_metadata()
    first = chunk * DATA_SECTORS + start
    assert fails_with_eio(lambda: flushed_write(faulty.upper, first, pattern("after", sectors)))
    faulty.heal()
    readable = [sector for sector in range(AREA) if sector not in chunk_sectors(chunk)]
    assert not set(unreadable_sectors(faulty.upper)) & set(readable)


@pytest.mark.parametrize(
    "lower_sector, start, sectors",
    [
        (physical_sector(BAD_CHUNK * DATA_SECTORS + 3, LOWER_MIB * 2048), BAD_CHUNK * DATA_SECTORS, DATA_SECTORS),
        (physical_sector(BAD_CHUNK * DATA_SECTORS + 3, LOWER_MIB * 2048), BAD_CHUNK * DATA_SECTORS + 3, 1),
        (metadata_sector(BAD_CHUNK * DATA_SECTORS, LOWER_MIB * 2048), BAD_CHUNK * DATA_SECTORS, DATA_SECTORS),
        (metadata_sector(BAD_CHUNK * DATA_SECTORS, LOWER_MIB * 2048), BAD_CHUNK * DATA_SECTORS + 3, 1),
    ],
    ids=["data of a whole chunk", "data of one sector", "metadata of a whole chunk", "metadata of one sector"],
)
def test_failed_write_is_reported(faulty, lower_sector, start, sectors):
    """A write whose data or metadata fails to reach the lower device reports it, and the device goes on.

    The failed write back is counted in write_errors.

    The error may come from the write or from the flush after it. The metadata of the region is in
    RAM since the fixture wrote it, so a write back does not read the metadata block, which dm-dust
    would fail as well.
    """
    errors = device_status()["write_errors"]
    faulty.fail(lower_sector, writes=1)
    assert fails_with_eio(lambda: flushed_write(faulty.upper, start, pattern("after", sectors)))
    assert device_status()["write_errors"] > errors

    faulty.heal()
    new = pattern("again", sectors)
    flushed_write(faulty.upper, start, new)
    assert faulty.upper.read(start, sectors) == new


def test_a_write_back_that_failed_leaves_the_trailing_copy(faulty):
    """The CRCs of a write back go into the trailing copy at the sync only if its data was written.

    The leading copy has the CRC of the new data, which the device refuses, and only the trailing one still
    accepts the old data below. The device goes on refusing, so the driver is removed with the new data in RAM
    alone, which leaves the lower device as a crash would: the chunk reads its old data.
    """
    first = BAD_CHUNK * DATA_SECTORS
    lead, trail = copies(BAD_CHUNK)
    lower = BlockDevice(faulty.lower)
    try:
        old_lead, old_trail = lower.read(lead), lower.read(trail)
        # dm-dust splits a write by its blocks of one sector, and refuses only those that are bad
        for sector in range(DATA_SECTORS):
            faulty.fail(physical_sector(first, LOWER_MIB * 2048) + sector, writes=255)
        faulty.upper.write(first, pattern("after", DATA_SECTORS))
        # The second flush starts once the sync of the first has written the trailing copies
        for _ in range(2):
            assert fails_with_eio(faulty.upper.flush)
        assert lower.read(lead) != old_lead, "the write back did not reach the leading copy"
        assert lower.read(trail) == old_trail
    finally:
        lower.close()

    faulty.close()
    dmsetup_remove(UPPER_NAME)
    faulty.heal()
    create_dcorr(f"/dev/mapper/{FAULTY_NAME}", faulty.lower_sectors, format=False)
    faulty.upper = BlockDevice(f"/dev/mapper/{UPPER_NAME}")
    assert faulty.upper.read(0, AREA) == pattern("before", AREA)
    others = [sector for sector in range(AREA) if sector not in chunk_sectors(BAD_CHUNK)]
    assert not set(unreadable_sectors(faulty.upper)) & set(others)


def test_writes_fail_while_reads_go_on(faulty):
    """dm-flakey fails every write and lets reads through, as a drive that can no longer write.

    Whole, partial and crossing writes stay in the cache: they read back, and every flush fails
    while they are not on the lower device. Once dm-linear is back, a flush writes them back.
    """
    faulty.load(f"flakey {faulty.lower} 0 0 1 1 error_writes")
    expected = bytearray(pattern("before", AREA))
    for start, sectors in [(0, DATA_SECTORS), (BAD_CHUNK * DATA_SECTORS + 2, 1), (5, 6)]:
        data = pattern(f"after {start}", sectors)
        assert fails_with_eio(lambda: flushed_write(faulty.upper, start, data)), (start, sectors)
        expected[start * 512 : (start + sectors) * 512] = data
    assert faulty.upper.read(0, AREA) == expected
    assert fails_with_eio(faulty.upper.flush), "a flush succeeded with chunks not written back"
    assert device_status()["failed"] > 0

    faulty.load(f"linear {faulty.lower} 0")
    faulty.upper.flush()
    assert device_status()["failed"] == 0
    assert faulty.upper.read(0, AREA) == expected
    flushed_write(faulty.upper, 0, pattern("again", AREA))
    assert faulty.upper.read(0, AREA) == pattern("again", AREA)


# Fills a cache of the ordinary size.
@pytest.mark.normal_pools
def test_a_cache_full_of_failed_chunks_refuses_writes():
    """With every write back failing, the entries fill up and then new writes fail.

    What was taken in stays readable, and reaches the lower device once it takes writes again.
    """
    faulty = FaultyStack(2 * CACHE_MIB)  # 90 MiB on top, more than the cache takes
    try:
        faulty.load(f"flakey {faulty.lower} 0 0 1 1 error_writes")
        accepted = 0
        while accepted <= CACHE_MIB:
            if fails_with_eio(lambda: faulty.upper.write(accepted * 2048, pattern(accepted, 2048))):
                break
            accepted += 1
        assert 0 < accepted <= CACHE_MIB, f"{accepted} MiB taken in by a cache of {CACHE_MIB} MiB"
        assert faulty.upper.read(0, 2048) == pattern(0, 2048)

        faulty.load(f"linear {faulty.lower} 0")
        faulty.upper.flush()
        assert device_status()["failed"] == 0
        for mib in range(accepted):
            assert faulty.upper.read(mib * 2048, 2048) == pattern(mib, 2048), f"MiB {mib}"
    finally:
        faulty.remove()


def test_a_failed_read_is_counted_and_logged_with_the_device(faulty):
    """read_errors counts it, and the log names the device as dmsetup does, the logical sector and the sector
    of the lower device. Each read rebuilds it, which clears it, so each fails it again."""
    bad = BAD_CHUNK * DATA_SECTORS + 3
    lower = physical_sector(bad, LOWER_MIB * 2048)

    def fail_and_read():
        faulty.fail(lower)
        assert faulty.upper.read(bad) == sector_of(bad)

    errors = device_status()["read_errors"]
    fail_and_read()
    assert device_status()["read_errors"] == errors + 1
    text = f"dcorr {UPPER_NAME}: read at sector {bad} (lower sector {lower}, 1 sectors) failed on the lower device"
    assert warned(fail_and_read, text)


def test_a_failed_metadata_read_is_counted_in_blocks():
    """Three metadata blocks of the leading copy fail: each read of the area counts all three, and the reads
    go on.

    udev reads the area of region 0 again after the resume, so how many reads there are is not known;
    a count of copies instead of blocks would give that number, rarely a multiple of three. Groups of 64 MiB,
    whose regions hold more than three blocks.
    """
    group_sectors = 64 * 2048
    faulty = FaultyStack(2 * group_sectors // 2048, group_sectors)
    try:
        chunks = 3 * CHUNKS_PER_METADATA_BLOCK
        area = chunks * DATA_SECTORS
        flushed_write(faulty.upper, 0, pattern("before", area))
        for chunk in range(BAD_CHUNK, chunks, CHUNKS_PER_METADATA_BLOCK):
            faulty.fail(metadata_sector(chunk * DATA_SECTORS, faulty.lower_sectors, group_sectors))
        errors = device_status()["metadata_read_errors"]
        drop_metadata()
        assert faulty.upper.read(0, area) == pattern("before", area)
        counted = device_status()["metadata_read_errors"] - errors
        assert counted >= 3 and counted % 3 == 0, counted
    finally:
        faulty.remove()


def test_a_failed_flush_is_counted(faulty):
    """dm-flakey fails the flush of the lower device with nothing to write back: flush_errors counts it."""
    status = device_status()
    faulty.load(f"flakey {faulty.lower} 0 0 1 1 error_writes")
    assert fails_with_eio(faulty.upper.flush)
    after = device_status()
    assert after["flush_errors"] == status["flush_errors"] + 1
    assert after["write_errors"] == status["write_errors"]

    faulty.load(f"linear {faulty.lower} 0")
    faulty.upper.flush()
    assert device_status()["flush_errors"] == after["flush_errors"]


# On the smallest pools the worker syncs before every chunk, so no chunk is written back twice before a flush.
@pytest.mark.normal_pools
@pytest.mark.parametrize("flush", ["none", "failed"])
def test_a_chunk_written_back_again_after_a_failed_flush_takes_a_barrier(faulty, flush):
    """A chunk written back holds its old or its new data until the lower device flushes, so the next write
    back of it takes a barrier first. A flush that fails has made nothing durable, so the same holds after it.

    "none" is the positive control: no flush between the two write backs, and the second one takes a barrier.
    """
    first = BAD_CHUNK * DATA_SECTORS
    faulty.upper.write(first, pattern("second", DATA_SECTORS))
    wait_for_write_back()
    if flush == "failed":
        faulty.load(f"flakey {faulty.lower} 0 0 1 1 error_writes")
        assert fails_with_eio(faulty.upper.flush)
        faulty.load(f"linear {faulty.lower} 0")
    barriers = device_status()["barriers"]
    faulty.upper.write(first, pattern("third", DATA_SECTORS))
    wait_for_write_back()
    assert device_status()["barriers"] == barriers + 1, "written back again with no barrier"
    faulty.upper.flush_settled()
    assert faulty.upper.read(first, DATA_SECTORS) == pattern("third", DATA_SECTORS)


# On the smallest pools the worker syncs before every chunk, so no chunk is written back twice before a flush.
@pytest.mark.normal_pools
def test_a_chunk_whose_barrier_fails_is_not_written_back(faulty):
    """A chunk written back since the last flush waits for a barrier before its next write back. When the flush
    of the barrier fails nothing has become durable, so the write back is given up before any I/O: the entry
    fails and keeps its data, and a flush once the lower device works again writes it back.

    The write back counts no error of its own: one that was sent through a lower device that fails writes would.
    """
    first = BAD_CHUNK * DATA_SECTORS
    faulty.upper.write(first, pattern("second", DATA_SECTORS))
    wait_for_write_back()
    faulty.load(f"flakey {faulty.lower} 0 0 1 1 error_writes")
    try:
        before = device_status()
        faulty.upper.write(first, pattern("third", DATA_SECTORS))
        wait_for_write_back()
        after = device_status()
    finally:
        faulty.load(f"linear {faulty.lower} 0")
    assert after["barriers"] == before["barriers"] + 1
    assert after["failed"] == 1
    assert after["write_errors"] == before["write_errors"], "the write back was sent"
    faulty.upper.flush_settled()
    assert device_status()["failed"] == 0
    assert faulty.upper.read(first, DATA_SECTORS) == pattern("third", DATA_SECTORS)


# A chunk past the area the fixture writes, never written.
NEW_CHUNK = CHUNKS + 4


def reload_upper(faulty):
    """dmsetup reload of the driver with the same table, then resume: the old table is suspended, the new one
    resumed, then the old one destroyed."""
    run("dmsetup", "reload", UPPER_NAME, stdin=f"0 {faulty.sectors} dcorr /dev/mapper/{FAULTY_NAME}\n")
    run("dmsetup", "resume", UPPER_NAME)


@pytest.mark.parametrize(
    "change",
    [
        # On the smallest pools a write back pins the metadata areas of the parity regions of its stripe too, more
        # than the two there hold, so the driver flushes by itself before the flush this test expects to be the first.
        pytest.param("written", marks=pytest.mark.normal_pools),
        "discarded",
    ],
)
@pytest.mark.parametrize("refused", ["at the suspend", "at the resume too"])
def test_a_reload_after_a_failed_suspend_takes_the_bitmap_of_the_old_table(faulty, change, refused):
    """The suspend of the old table writes its bitmap; when its sync fails, the bits it changed since the last
    good sync are only in its RAM, and the new table takes them instead of reading the device.

    "written": a chunk first written and written back since then reads its data under the new table, not
    zeros, and the bit reaches the device with its next flush. "discarded": a written chunk discarded since then
    reads zeros, not its old data; its bit is still set on the device, so its first write back under the new
    table takes a barrier. The positive control is test_a_reload_keeps_the_bits_the_old_table_sets in
    test_bitmap.py, where the suspend writes the bitmap.

    With the flushes of the resume refused too, the new table is shut (D50): it has the bitmap all the same, and keeps
    it for the next resume, as the device does not have those bits.
    """
    if change == "written":
        start = NEW_CHUNK * DATA_SECTORS
        faulty.upper.write(start, pattern("new", DATA_SECTORS))
        wait_for_write_back()
        expected = pattern("new", DATA_SECTORS)
    else:
        start = BAD_CHUNK * DATA_SECTORS
        faulty.upper.discard(start, DATA_SECTORS)
        expected = bytes(DATA_SECTORS * 512)

    faulty.load(f"flakey {faulty.lower} 0 0 1 1 error_writes")
    try:
        with kernel_messages() as messages:
            if refused == "at the suspend":
                run("dmsetup", "suspend", UPPER_NAME)
                faulty.load(f"linear {faulty.lower} 0")
            reload_upper(faulty)
    finally:
        faulty.load(f"linear {faulty.lower} 0")
    assert any("took the bitmap of the table it replaces" in message for message in messages), messages
    assert faulty.upper.read(start, DATA_SECTORS) == expected
    assert device_status()["shut"] == (refused == "at the resume too")
    if refused == "at the resume too":
        run("dmsetup", "suspend", UPPER_NAME)
        run("dmsetup", "resume", UPPER_NAME)
        assert device_status()["shut"] == 0
        assert faulty.upper.read(start, DATA_SECTORS) == expected

    if change == "discarded":
        update = pattern("update", 1)
        faulty.upper.write(start + 2, update)
        wait_for_write_back()
        # The new table finds the stripe of the discard in the log (D43) and clears its parity slots at once, which pins
        # their metadata areas: on the smallest pools the write back starts with a crowded flush, as good as a barrier.
        status = device_status()
        assert status["barriers"] == 1 or status["crowded_flushes"], "a first write back of a discarded chunk took no barrier"
        expected = expected[: 2 * 512] + update + expected[3 * 512 :]
    faulty.upper.flush_settled()
    faulty.upper.close()
    dmsetup_remove(UPPER_NAME)
    create_dcorr(f"/dev/mapper/{FAULTY_NAME}", faulty.lower_sectors, format=False)
    faulty.upper = BlockDevice(f"/dev/mapper/{UPPER_NAME}")
    assert faulty.upper.read(start, DATA_SECTORS) == expected


# On the smallest pools a write back pins the metadata areas of the parity regions of its stripe too, more than
# the two there hold, so the driver flushes by itself before the flush this test expects to be the first.
@pytest.mark.normal_pools
def test_a_removal_after_a_failed_suspend_says_the_bits_are_lost(faulty):
    """With no table to take it, the bitmap the last sync failed to write is lost with the table: the
    destructor says so, and a chunk first written since the last good flush reads as zeros afterwards."""
    start = NEW_CHUNK * DATA_SECTORS
    faulty.upper.write(start, pattern("new", DATA_SECTORS))
    wait_for_write_back()
    faulty.load(f"flakey {faulty.lower} 0 0 1 1 error_writes")
    try:
        faulty.upper.close()
        with kernel_messages() as messages:
            dmsetup_remove(UPPER_NAME)
    finally:
        faulty.load(f"linear {faulty.lower} 0")
    # Named by its number: the name is gone by the time the table is destroyed.
    assert any("1 blocks of the bitmap are lost" in message for message in messages), messages
    create_dcorr(f"/dev/mapper/{FAULTY_NAME}", faulty.lower_sectors, format=False)
    faulty.upper = BlockDevice(f"/dev/mapper/{UPPER_NAME}")
    assert faulty.upper.read(start, DATA_SECTORS) == bytes(DATA_SECTORS * 512)


def test_the_first_error_raises_one_device_mapper_event(faulty):
    """dmsetup wait sees an event at the first error of the table, and none at the errors after it."""
    events = device_events()
    bad = BAD_CHUNK * DATA_SECTORS
    for attempt in range(4):
        # Each read rebuilds the sector, which clears it
        faulty.fail(physical_sector(bad, LOWER_MIB * 2048))
        assert faulty.upper.read(bad) == sector_of(bad)
        if attempt == 0:
            assert wait_for_event(after=events), "no event after the first error"
            assert device_events() == events + 1
    assert not wait_for_event(after=events + 1, seconds=2), "a later error raised an event"


def test_write_zeroes_is_not_offered_over_a_lower_device_without_it(faulty):
    """dm-dust has no write zeroes, so the driver offers none: the kernel zeroes with ordinary writes, which
    set the bits of the chunks, so they read from the lower device afterwards."""
    assert queue_limit(f"/dev/mapper/{FAULTY_NAME}", "write_zeroes_max_bytes") == 0
    assert queue_limit(faulty.upper.path, "write_zeroes_max_bytes") == 0
    first = BAD_CHUNK * DATA_SECTORS
    faulty.upper.zeroout(first, 2 * DATA_SECTORS)
    faulty.upper.flush_settled()
    unwritten = device_status()["unwritten_reads"]
    assert faulty.upper.read(first, 2 * DATA_SECTORS) == bytes(2 * DATA_SECTORS * 512)
    assert device_status()["unwritten_reads"] == unwritten
