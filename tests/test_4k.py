"""A lower device with logical blocks of 4 KiB.

The driver reads and writes only whole blocks of 4 KiB below: chunks, metadata blocks, the superblock and
the blocks of the bitmap. The device on top takes the logical block of the lower device, so every request
from above is whole chunks too. The lower device here is a loop device with sectors of 4 KiB over a file,
under dm-dust with blocks of 4 KiB for the tests that need a block to fail. BlockDevice counts in sectors
of 512 bytes, so every request here is a multiple of 8 of them, at a border of 4 KiB.

The rest of the suite runs on a lower device with sectors of 512 bytes; a run of all of it over one of
4 KiB is in TODO.md.
"""

import os

import pytest

from conftest import FAULTY_NAME, UPPER_NAME, dmsetup_remove, drop_metadata, kernel_messages, warned
from harness import (
    CHUNKS_PER_METADATA_BLOCK,
    DATA_SECTORS,
    METADATA_BLOCK_SECTORS,
    REGION_CHUNKS,
    BlockDevice,
    capacity,
    format_device,
    metadata_blocks,
    pattern,
    queue_limit,
    run,
)
from test_filesystem import MOUNTPOINT, sha256

LOWER_MIB = 64
BLOCK_SIZE = 4096
# The chunks of region 0, two metadata blocks, the second padded; the first is shared by BAD_CHUNK.
CHUNKS = REGION_CHUNKS
AREA = CHUNKS * DATA_SECTORS
BAD_CHUNK = 1


class Stack4k:
    """The driver on dm-dust on a loop device with sectors of 4 KiB over a zeroed file."""

    def __init__(self, directory):
        self.lower_sectors = LOWER_MIB * 2048
        image = directory / "lower.img"
        with open(image, "wb") as file:
            file.truncate(self.lower_sectors * 512)
        self.loop = run("losetup", "--find", "--show", "--sector-size", str(BLOCK_SIZE), str(image)).stdout.strip()
        self.faulty = f"/dev/mapper/{FAULTY_NAME}"
        self.upper = None
        try:
            run("dmsetup", "create", FAULTY_NAME, stdin=f"0 {self.lower_sectors} dust {self.loop} 0 {BLOCK_SIZE}\n")
            format_device(self.faulty)
            self.table = f"0 {capacity(self.lower_sectors)} dcorr {self.faulty}\n"
            run("dmsetup", "create", UPPER_NAME, stdin=self.table)
            self.upper_path = f"/dev/mapper/{UPPER_NAME}"
            self.upper = BlockDevice(self.upper_path)
        except BaseException:
            self.remove()
            raise

    def fail(self, lower_sector):
        """Makes reads of the block of 4 KiB that holds a lower sector fail."""
        run("dmsetup", "message", FAULTY_NAME, "0", "addbadblock", str(lower_sector // METADATA_BLOCK_SECTORS))
        run("dmsetup", "message", FAULTY_NAME, "0", "enable")

    def heal(self):
        run("dmsetup", "message", FAULTY_NAME, "0", "clearbadblocks")

    def read_lower(self, sector, count):
        lower = BlockDevice(self.loop, readonly=True)
        try:
            return lower.read(sector, count)
        finally:
            lower.close()

    def copies(self, chunk):
        """The first lower sectors of both copies of the metadata block of a chunk, the leading one first."""
        return metadata_blocks(chunk * DATA_SECTORS, self.lower_sectors)

    def remove(self):
        if self.upper:
            self.upper.close()
        run("umount", MOUNTPOINT, check=False)
        for name in (UPPER_NAME, FAULTY_NAME):
            dmsetup_remove(name)
        run("losetup", "-d", self.loop)


@pytest.fixture
def stack4k(tmp_path):
    stack = Stack4k(tmp_path)
    stack.upper.write(0, pattern("before", AREA))
    stack.upper.flush_settled()
    yield stack
    stack.remove()


def chunk_reads(stack):
    """The chunks of the area that fail to read."""
    failed = []
    for chunk in range(CHUNKS):
        try:
            stack.upper.read(chunk * DATA_SECTORS, DATA_SECTORS)
        except OSError:
            failed.append(chunk)
    return failed


def test_the_device_on_top_takes_logical_blocks_of_4k(stack4k):
    assert queue_limit(stack4k.loop, "logical_block_size") == BLOCK_SIZE
    assert queue_limit(stack4k.upper_path, "logical_block_size") == BLOCK_SIZE
    assert queue_limit(stack4k.upper_path, "physical_block_size") == BLOCK_SIZE


def test_data_reads_back_with_its_metadata_read_again(stack4k):
    """Written over two metadata blocks and flushed, the data reads back once the metadata is read from the
    lower device again, and both copies of each metadata block are the same."""
    new = pattern("after", AREA - 2 * DATA_SECTORS)
    stack4k.upper.write(DATA_SECTORS, new)
    stack4k.upper.flush_settled()
    drop_metadata()
    expected = pattern("before", AREA)[: DATA_SECTORS * 512] + new + pattern("before", AREA)[(AREA - DATA_SECTORS) * 512 :]
    assert stack4k.upper.read(0, AREA) == expected
    for chunk in (0, CHUNKS_PER_METADATA_BLOCK):
        lead, trail = stack4k.copies(chunk)
        assert stack4k.read_lower(lead, METADATA_BLOCK_SECTORS) == stack4k.read_lower(trail, METADATA_BLOCK_SECTORS)
        assert stack4k.read_lower(lead, METADATA_BLOCK_SECTORS) != bytes(4096), "the metadata block is empty"


@pytest.mark.parametrize("copy", [0, 1], ids=["leading", "trailing"])
def test_a_metadata_block_failed_in_one_copy_is_read_from_the_other(stack4k, copy):
    """The other copy serves the reads with a warning; a write there writes the whole block in both copies."""
    stack4k.fail(stack4k.copies(BAD_CHUNK)[copy])
    drop_metadata()
    assert chunk_reads(stack4k) == []
    first = BAD_CHUNK * DATA_SECTORS
    assert warned(lambda: stack4k.upper.read(first, DATA_SECTORS), "is read with one copy of its metadata")

    new = pattern("after", DATA_SECTORS)
    stack4k.upper.write(first, new)
    stack4k.upper.flush_settled()
    stack4k.heal()
    lead, trail = stack4k.copies(BAD_CHUNK)
    assert stack4k.read_lower(lead, METADATA_BLOCK_SECTORS) == stack4k.read_lower(trail, METADATA_BLOCK_SECTORS)
    drop_metadata()
    with kernel_messages() as messages:
        assert stack4k.upper.read(first, DATA_SECTORS) == new
    assert not [message for message in messages if "one copy of its metadata" in message]


@pytest.mark.region_order
def test_a_metadata_block_failed_in_both_copies_fails_its_chunks(stack4k):
    """Exactly the chunks the block covers fail, and they read again once the block does."""
    for sector in stack4k.copies(BAD_CHUNK):
        stack4k.fail(sector)
    drop_metadata()
    assert chunk_reads(stack4k) == list(range(CHUNKS_PER_METADATA_BLOCK))
    stack4k.heal()
    drop_metadata()
    assert stack4k.upper.read(0, AREA) == pattern("before", AREA)


def test_ext4_keeps_a_file_across_a_new_table(stack4k):
    """ext4 with blocks of 4 KiB over the device: a file written and synced reads back the same after the
    device is created again, and fsck finds nothing."""
    stack4k.upper.close()
    stack4k.upper = None
    run("mkfs.ext4", "-F", "-q", "-b", str(BLOCK_SIZE), stack4k.upper_path)
    os.makedirs(MOUNTPOINT, exist_ok=True)
    run("mount", stack4k.upper_path, MOUNTPOINT)
    path = os.path.join(MOUNTPOINT, "file")
    with open(path, "wb") as file:
        for mib in range(16):
            file.write(pattern(mib, 2048))
        file.flush()
        os.fsync(file.fileno())
    digest = sha256(path)
    run("umount", MOUNTPOINT)
    dmsetup_remove(UPPER_NAME)
    run("dmsetup", "create", UPPER_NAME, stdin=stack4k.table)
    run("fsck.ext4", "-f", "-n", stack4k.upper_path)
    run("mount", stack4k.upper_path, MOUNTPOINT)
    assert sha256(path) == digest
