"""Flushes and FUA writes on the device reach the lower device.

The bios queued on the test disk are seen through the block_bio_queue trace event. A write is
durable once it is FUA or a flush is queued after it, so after an fsync every write it caused must
be one or the other.
"""

import os
import stat
import time
from dataclasses import dataclass

import pytest

from conftest import LOWER_NAME, TEST_DISK, UPPER_NAME, dmsetup_remove, make_lower
from harness import (
    DATA_SECTORS,
    QUIET_SECTOR,
    BioTrace,
    BlockDevice,
    metadata_offset,
    pattern,
    request_flags,
    run,
    trail_sector,
)

TRACING = "/sys/kernel/tracing"
EVENT = f"{TRACING}/events/block/block_bio_queue/enable"
MOUNTPOINT = "/mnt/dcorr_durability"
FS_LOWER_MIB = 64
CACHE_AGE_SECONDS = 1


@dataclass
class Bio:
    """One bio queued on the test disk, from its line in the trace."""

    preflush: bool
    op: str
    fua: bool
    sector: int
    sectors: int

    @property
    def is_write(self):
        return self.op == "W" and self.sectors > 0


def write_file(path, value):
    with open(path, "w") as file:
        file.write(value)


def parse_rwbs(rwbs):
    """The flags of blk_fill_rwbs: F for a preflush, the operation, then F for FUA."""
    preflush = rwbs.startswith("F")
    rest = rwbs[1:] if preflush else rwbs
    return preflush, rest[:1], "F" in rest[1:]


def bios_on_test_disk(action):
    """Runs the action and returns the bios it queued on the test disk, in order."""
    device = os.stat(TEST_DISK).st_rdev
    disk = f" {os.major(device)},{os.minor(device)} "
    write_file(f"{TRACING}/trace", "")
    write_file(EVENT, "1")
    try:
        action()
    finally:
        write_file(EVENT, "0")
    bios = []
    with open(f"{TRACING}/trace") as trace:
        for line in trace:
            if disk not in line:
                continue
            fields = line.split(disk)[1].split()
            # RWBS SECTOR + COUNT [TASK]
            preflush, op, fua = parse_rwbs(fields[0])
            bios.append(Bio(preflush, op, fua, int(fields[1]), int(fields[3])))
    return bios


def writes_left_in_the_cache(bios):
    """The writes that are neither FUA nor followed by a flush."""
    left = []
    for bio in bios:
        if bio.preflush:
            left.clear()
        if bio.is_write and not bio.fua:
            left.append(bio)
    return left


def write_and_fsync(path, sector):
    fd = os.open(path, os.O_RDWR)
    try:
        os.lseek(fd, sector * 512, os.SEEK_SET)
        os.write(fd, pattern("fsync", 8))
        os.fsync(fd)
    finally:
        os.close(fd)


def queue_attribute(path, name):
    """An attribute of the request queue of a block device given by its path."""
    disk = os.path.basename(os.path.realpath(path))
    with open(f"/sys/block/{disk}/queue/{name}") as file:
        return file.read().strip()


def test_the_test_disk_has_a_write_cache():
    """Without one, the tests below would prove nothing."""
    assert stat.S_ISBLK(os.stat(TEST_DISK).st_mode)
    assert queue_attribute(TEST_DISK, "write_cache") == "write back"


def test_device_reports_a_write_cache_and_fua(stack):
    """Otherwise the layers above send neither flushes nor FUA writes."""
    assert queue_attribute(stack.upper_path, "write_cache") == "write back"
    assert queue_attribute(stack.upper_path, "fua") == "1"


def test_fsync_on_the_lower_device_flushes(stack):
    """The control for the test below: this way of counting does see flushes."""
    bios = bios_on_test_disk(lambda: write_and_fsync(stack.lower_path, 0))
    assert any(bio.preflush for bio in bios)


def write_and_fsync_settled(path, sector):
    """A write and an fsync, then a wait longer than the cache of the driver keeps dirty data.

    The flush from above completes before the sync of the driver writes the trailing copies of the metadata
    and the second copies of the blocks of the bitmap, and flushes them: stopped at once, the trace may catch
    those writes without their flush. The wait lets them in whole, and a write left in the cache would be
    written back meanwhile, with no flush after it.
    """
    write_and_fsync(path, sector)
    time.sleep(CACHE_AGE_SECONDS * 2)


def test_fsync_on_the_device_flushes(stack):
    bios = bios_on_test_disk(lambda: write_and_fsync_settled(stack.upper_path, 0))
    assert any(bio.preflush for bio in bios)
    assert not writes_left_in_the_cache(bios)


def flush_device(path):
    fd = os.open(path, os.O_RDWR)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def test_a_flush_with_nothing_new_flushes_the_lower_device_once(stack):
    """With everything written back and its trailing copies written, a flush from above makes one flush of the
    lower device, and nothing else reaches it, even after it completes.

    The sync flushes again after the trailing copies and the second copies of the bitmap only when it wrote
    some, so the second flush of flush_settled leaves the lower device alone once it completes, and a test
    that counts what reaches the lower device after it sees nothing late.
    """
    write_and_fsync(stack.upper_path, 0)
    flush_device(stack.upper_path)

    def flush_and_wait():
        flush_device(stack.upper_path)
        time.sleep(CACHE_AGE_SECONDS)

    bios = bios_on_test_disk(flush_and_wait)
    assert len([bio for bio in bios if bio.preflush]) == 1, bios
    assert not [bio for bio in bios if bio.is_write], bios


def test_the_first_settle_of_a_table_flushes_first(stack):
    """A table has flushed the lower device before it settles a chunk, at its resume (D50), as the data it reads may
    be only in the cache of the device.

    Data written before the table was created, by another one or before a crash of the host, may not be durable,
    and the settle puts its CRC into the trailing copy with FUA: were the data lost then, neither copy would
    accept what is below. The trailing copy of a chunk udev does not read is damaged, so that the copies differ as
    after a crash, the table created again, and the chunk written: the first bio that writes its trailing
    copy has a flush before it, sent since the table was created.
    """
    stack.upper.write(QUIET_SECTOR, pattern("before", DATA_SECTORS))
    stack.upper.flush_settled()
    trail = trail_sector(QUIET_SECTOR, stack.lower_sectors)
    stack.lower.flip_bit(trail, byte=metadata_offset(QUIET_SECTOR, stack.lower_sectors))
    stack.upper.close()
    dmsetup_remove(UPPER_NAME)

    with BioTrace(stack.lower_path) as trace:
        run("dmsetup", "create", UPPER_NAME, stdin=stack.table)
        stack.upper = BlockDevice(stack.upper_path)
        stack.upper.write(QUIET_SECTOR, pattern("after", DATA_SECTORS))
        stack.upper.flush_settled()
    assert stack.status()["settle_reads"] == 1
    bios = [(*request_flags(flags), sector, sectors) for flags, sector, sectors in trace.bios]
    settle = next(i for i, (op, _, _, sector, sectors) in enumerate(bios)
                  if op == "W" and sector <= trail < sector + sectors)
    assert bios[settle][2], "the settle writes the trailing copy without FUA"
    assert any(flush for _, flush, *_ in bios[: settle + 1]), bios[: settle + 1]


@pytest.fixture
def ext4(request, make_stack):
    """ext4 on the device or, for the control, on the lower device alone, with nothing left to write.

    With 1 KiB blocks the commit block covers a piece of a chunk, so its metadata is read, then written.
    """
    where, block_size = request.param
    if where == "device":
        path = make_stack(FS_LOWER_MIB).upper_path
    else:
        path = make_lower(FS_LOWER_MIB * 2048)
    # Without lazy initialisation, so that no background thread writes while the bios are traced.
    run("mkfs.ext4", "-F", "-q", "-b", str(block_size), "-E", "lazy_itable_init=0,lazy_journal_init=0", path)
    os.makedirs(MOUNTPOINT, exist_ok=True)
    run("mount", path, MOUNTPOINT)
    run("sync")
    yield where
    run("umount", MOUNTPOINT, check=False)
    if where != "device":
        dmsetup_remove(LOWER_NAME)


def create_file_and_fsync():
    """A new file makes the journal commit, whose commit block is a FUA write.

    Then it waits longer than the cache of the driver keeps dirty data: a FUA write left in it
    would be written back meanwhile, with no flush after it.
    """
    fd = os.open(os.path.join(MOUNTPOINT, "file"), os.O_WRONLY | os.O_CREAT, 0o644)
    try:
        os.write(fd, os.urandom(64 * 1024))
        os.fsync(fd)
    finally:
        os.close(fd)
    time.sleep(CACHE_AGE_SECONDS * 2)


@pytest.mark.parametrize(
    "ext4",
    [("lower device", 4096), ("device", 4096), ("device", 1024)],
    ids=["lower device", "device, 4k blocks", "device, 1k blocks"],
    indirect=True,
)
def test_fsync_on_ext4_leaves_nothing_in_the_cache(ext4):
    """Every write of the fsync is FUA or flushed, the metadata of the chunks included.

    On the lower device it is the control: the checker passes there, and sees the FUA write of the
    journal commit. The cache of the driver turns a FUA write into a write back and a flush.
    """
    bios = bios_on_test_disk(create_file_and_fsync)
    if ext4 == "device":
        assert any(bio.preflush for bio in bios), "no flush: the journal commit was not seen"
    else:
        assert any(bio.fua for bio in bios), "no FUA write: the journal commit was not seen"
    assert not writes_left_in_the_cache(bios)
