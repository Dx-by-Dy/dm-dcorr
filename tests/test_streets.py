"""Streets: the write back of neighbouring dirty sectors as one write of metadata and one of data.

A street is a run of dirty sectors of neighbouring chunks of one region. The worker writes it back as one
FUA write of the range of its leading metadata sectors, then one write of its data. A clean sector, the
border of a region and the limit, max_sectors of the lower device and 128 chunks, end it.

The tests read the log of dm-log-writes under the driver, see test_crash.py, and a stack on dm-dust for a
lower error, see test_lower_errors.py.
"""

import os

import pytest

from conftest import TEST_DISK, UPPER_NAME, device_status, dmsetup_remove, wait_for_write_back
from harness import DATA_SECTORS, BlockDevice, layout, metadata_sector, pattern, physical_sector, queue_limit
from logwrites import FUA, Entry, mark_index
from test_crash import LOG_NAME, LOWER_MIB, logged, write_and_flush  # noqa: F401
from test_lower_errors import AREA, FaultyStack, fails_with_eio, flushed_write  # noqa: F401
from test_lower_errors import LOWER_MIB as FAULTY_LOWER_MIB

LOWER_SECTORS = LOWER_MIB * 2048
# CACHE_STREET_CHUNKS in src/cache_internal.h.
STREET_CHUNKS = 128
TRACING = "/sys/kernel/tracing"
EVENTS = ("block_bio_queue", "block_rq_complete")


def street_limit():
    """The most sectors of a street over the log device: its max_sectors, at most STREET_CHUNKS chunks."""
    sectors = queue_limit(f"/dev/mapper/{LOG_NAME}", "max_sectors_kb") * 2
    return min(sectors, STREET_CHUNKS * DATA_SECTORS) // DATA_SECTORS * DATA_SECTORS


def between(entries, first, last):
    return entries[mark_index(entries, first) + 1 : mark_index(entries, last)]


def data_writes(entries, start, sectors):
    """The writes of data between two marks within the data of logical sectors [start, start + sectors)."""
    lower = {physical_sector(sector, LOWER_SECTORS) for sector in range(start, start + sectors)}
    return [entry for entry in entries if entry.data and entry.sector in lower]


def metadata_writes(entries, start, sectors):
    """The writes of entries that cover a leading metadata sector of the chunks of [start, start + sectors)."""
    lead = {metadata_sector(sector, LOWER_SECTORS) for sector in range(start, start + sectors, DATA_SECTORS)}
    return [
        entry
        for entry in entries
        if entry.data and lead & set(range(entry.sector, entry.sector + len(entry.data) // 512))
    ]


# On the smallest pools the cache holds 8 chunks, so a street never grows this long.
@pytest.mark.normal_pools
@pytest.mark.parametrize("again", [False, True], ids=["first write back", "written again"])
def test_a_sequential_write_is_one_street(logged, again):
    """16 chunks written in a row go below as one FUA write of their 2 leading metadata sectors, then one
    write of their data, and count as one street.

    Before streets, it was 16 FUA writes of one sector and 16 writes of a chunk.
    """
    sectors = 16 * DATA_SECTORS
    if again:
        write_and_flush(logged.upper_path, [(0, pattern("old", sectors))])
    logged.mark("start")
    streets = device_status()["streets"]
    write_and_flush(logged.upper_path, [(0, pattern("new", sectors))])
    assert device_status()["streets"] == streets + 1
    logged.mark("end")
    entries = between(logged.finish(), "start", "end")

    data = data_writes(entries, 0, sectors)
    metadata = metadata_writes(entries, 0, sectors)
    assert [len(entry.data) // 512 for entry in data] == [sectors], data
    assert [len(entry.data) // 512 for entry in metadata] == [2], metadata
    assert metadata[0].flags & FUA, "the leading metadata of the street is not a FUA write"
    assert metadata[0].index < data[0].index, "the data reached the disk before the leading metadata"


def street_sizes(logged, old, new):
    """Writes old and flushes it, then new, and returns the sizes of the data writes of new, in order."""
    if old:
        write_and_flush(logged.upper_path, old)
    logged.mark("start")
    write_and_flush(logged.upper_path, new)
    logged.mark("end")
    entries = between(logged.finish(), "start", "end")
    sizes = []
    for start, data in new:
        sizes += [len(entry.data) // 512 for entry in data_writes(entries, start, len(data) // 512)]
    return sizes, entries


def test_a_clean_sector_breaks_a_street(logged):
    """Over chunks already written, a clean sector between two runs makes two streets, whose leading
    metadata sector is the same one, written once for each."""
    sectors = 4 * DATA_SECTORS
    sizes, entries = street_sizes(
        logged, [(0, pattern("old", sectors))], [(0, pattern("a", 20)), (21, pattern("b", sectors - 21))]
    )
    assert sorted(sizes) == [11, 20]
    assert len(metadata_writes(entries, 0, sectors)) == 2


def test_the_border_of_a_region_breaks_a_street(logged):
    """Four chunks across the border of regions 0 and 1 are two streets, one in each region."""
    border = layout(LOWER_SECTORS).region_logical(1)
    start = border - 2 * DATA_SECTORS
    sizes, _ = street_sizes(logged, None, [(start, pattern("across", 4 * DATA_SECTORS))])
    assert sorted(sizes) == [2 * DATA_SECTORS, 2 * DATA_SECTORS]


# On the smallest pools the cache holds 8 chunks, so a street never grows this long.
@pytest.mark.normal_pools
@pytest.mark.parametrize("max_sectors_kb", [None, 64], ids=["128 chunks", "max_sectors of the lower device"])
def test_the_limit_breaks_a_street(logged, max_sectors_kb):
    """More chunks in a row than a street may take are cut at the limit, at the border of a chunk.

    The disk of the VM takes requests of 4 MiB, so the limit is 128 chunks; with max_sectors of the device
    below lowered to 64 KiB before the driver is created, it is 16 chunks.
    """
    if max_sectors_kb:
        dmsetup_remove(UPPER_NAME)
        device = os.path.basename(os.path.realpath(f"/dev/mapper/{LOG_NAME}"))
        with open(f"/sys/block/{device}/queue/max_sectors_kb", "w") as limit_file:
            limit_file.write(str(max_sectors_kb))
        logged.create_upper(f"/dev/mapper/{LOG_NAME}")
    limit = street_limit()
    assert limit == (max_sectors_kb * 2 if max_sectors_kb else STREET_CHUNKS * DATA_SECTORS)
    sectors = limit + 2 * DATA_SECTORS
    sizes, _ = street_sizes(logged, None, [(0, pattern("long", sectors))])
    assert sorted(sizes, reverse=True) == [limit, 2 * DATA_SECTORS]


# On the smallest pools the cache holds 8 chunks, so a street never grows this long.
@pytest.mark.normal_pools
def test_a_crash_inside_a_street_leaves_each_sector_old_or_new(logged):
    """A crash at any entry between two flushes over a street, and with its data write cut at any of some
    sectors, leaves every sector of it readable with its old or its new data.

    The leading metadata of the whole street is durable before any of its data is sent, and the trailing
    copy keeps the CRCs of the old data until the new is flushed.
    """
    sectors = 16 * DATA_SECTORS
    start, length = 3, sectors - 5
    old = pattern("old", sectors)
    new = pattern("new", length)
    write_and_flush(logged.upper_path, [(0, old)])
    logged.mark("old")
    write_and_flush(logged.upper_path, [(start, new)])
    logged.mark("new")
    entries = logged.finish()
    first, last = mark_index(entries, "old"), mark_index(entries, "new")
    expected_new = old[: start * 512] + new + old[(start + length) * 512 :]

    def check(prefix, what):
        device = logged.replay(prefix)
        try:
            contents = device.read(0, sectors)
        except OSError as error:
            pytest.fail(f"the street does not read after a crash {what}: {error}")
        finally:
            device.close()
        for sector in range(sectors):
            got = contents[sector * 512 : (sector + 1) * 512]
            assert got in (old[sector * 512 : (sector + 1) * 512], expected_new[sector * 512 : (sector + 1) * 512]), (
                f"sector {sector} is neither old nor new after a crash {what}"
            )

    for index in range(first, last + 1):
        check(entries[: index + 1], f"at entry {index}")

    data = data_writes(entries[first:last], start, length)
    assert len(data) == 1, data
    cut = data[0]
    count = len(cut.data) // 512
    for kept in (1, count // 2, count - 1):
        partial = Entry(cut.index, cut.sector, cut.flags, cut.data[: kept * 512], None)
        check(entries[: cut.index] + [partial], f"with {kept} of the {count} sectors of the data written")


@pytest.fixture
def faulty():
    stack = FaultyStack()
    flushed_write(stack.upper, 0, pattern("before", AREA))
    yield stack
    stack.remove()


# On the smallest pools the cache holds 8 chunks, so a street never grows this long.
@pytest.mark.normal_pools
def test_a_lower_error_inside_a_street_fails_all_its_chunks(faulty):
    """A data sector that fails to write in the middle of a street fails every chunk of it, and the next
    flush writes them all back.

    Before streets, only the chunk of the sector failed.
    """
    chunks = AREA // DATA_SECTORS
    bad = physical_sector(chunks // 2 * DATA_SECTORS + 3, FAULTY_LOWER_MIB * 2048)
    new = pattern("after", AREA)
    faulty.fail(bad, writes=1)
    assert fails_with_eio(lambda: flushed_write(faulty.upper, 0, new))
    assert device_status()["failed"] == chunks

    faulty.upper.flush()
    assert device_status()["failed"] == 0
    assert faulty.upper.read(0, AREA) == new


# On the smallest pools the cache holds 8 chunks, so a street never grows this long.
@pytest.mark.normal_pools
def test_a_street_takes_a_barrier_for_any_of_its_chunks(logged):
    """A street whose chunk other than the first was written back since the last flush syncs first, once."""
    written = 5 * DATA_SECTORS
    device_path = logged.upper_path
    device = BlockDevice(device_path)
    try:
        device.write(written, pattern("by age", DATA_SECTORS))
    finally:
        device.close()
    wait_for_write_back()
    barriers = device_status()["barriers"]
    write_and_flush(device_path, [(0, pattern("street", 8 * DATA_SECTORS))])
    assert device_status()["barriers"] == barriers + 1


def traced_on_test_disk(action):
    """Runs the action and returns the bios queued on the test disk and its requests completed, in order.

    Each is (event, flags, sector, sectors), the flags as blk_fill_rwbs gives them; a FUA write on a disk
    with a write cache completes as the write, then the flush after it, then the write again with no
    sectors.
    """
    device = os.stat(TEST_DISK).st_rdev
    disk = f" {os.major(device)},{os.minor(device)} "
    with open(f"{TRACING}/trace", "w") as trace:
        trace.write("")
    for event in EVENTS:
        with open(f"{TRACING}/events/block/{event}/enable", "w") as enable:
            enable.write("1")
    try:
        action()
    finally:
        for event in EVENTS:
            with open(f"{TRACING}/events/block/{event}/enable", "w") as enable:
                enable.write("0")
    events = []
    with open(f"{TRACING}/trace") as trace:
        for line in trace:
            if disk not in line:
                continue
            kind = "queue" if "block_bio_queue:" in line else "complete"
            # RWBS [()] SECTOR + COUNT
            fields = line.split(disk)[1].replace("() ", "").split()
            events.append((kind, fields[0], int(fields[1]), int(fields[3])))
    return events


# On the smallest pools the cache holds 8 chunks, so a street never grows this long.
@pytest.mark.normal_pools
def test_the_data_of_a_street_is_sent_once_its_leading_metadata_is_durable(stack):
    """On the test disk, the data write of a street is queued only after the FUA write of its leading
    metadata sectors has completed, its flush included.

    The log of dm-log-writes cannot show it: it logs a FUA write at once and other writes at the next
    flush, so the metadata comes first there whatever the order.
    """
    sectors = 16 * DATA_SECTORS
    lead = metadata_sector(0, stack.lower_sectors)
    first = physical_sector(0, stack.lower_sectors)

    def write_back():
        stack.upper.write(0, pattern("street", sectors))
        stack.upper.flush()

    events = [event for event in traced_on_test_disk(write_back) if event[1].lstrip("F").startswith("W")]
    data = [i for i, (kind, _, sector, _) in enumerate(events) if kind == "queue" and sector == first]
    sent = [i for i, (kind, _, sector, _) in enumerate(events) if kind == "queue" and sector == lead]
    done = [i for i, (kind, _, sector, _) in enumerate(events) if kind == "complete" and sector == lead]
    assert len(data) == 1 and events[data[0]][3] == sectors, events
    assert len(sent) == 1 and "F" in events[sent[0]][1][1:], "the leading metadata is not one FUA write"
    assert done and max(done) < data[0], "the data was sent before the leading metadata was durable"
