"""Lost writes: acknowledged by the lower device, never on its medium.

A faulty device sits between the driver and the lower device: `linear` everywhere, and dm-flakey with
`drop_writes`, always down, over the sectors whose writes are to be lost; reads go through. It is loaded
after a write from above and before its write back, by age, so that only the write back is lost, then
the plain table again.

The threat model says what to expect: the data of a write back lost fails its CRC at once, as the chunk is fresh
until the sync after it and only its leading copy, with the new CRC, accepts it (D51); a first write lost fails at
once too; a lost copy of metadata or of a block of the bitmap is covered by the other copy; data lost
with both copies of its metadata passes as old for ever. Data that fails its CRC is rebuilt from the parity of its
stripe, which the write back updated, and written in place (D42): so a lost write of data alone is found and
repaired once its CRC is durable.
"""

import pytest

from conftest import (
    FAULTY_NAME,
    LOWER_NAME,
    UPPER_NAME,
    create_dcorr,
    device_status,
    dmsetup_remove,
    make_lower,
    wait_for_write_back,
)
from harness import (
    BITMAP_BLOCK_SECTORS,
    BITMAP_LEAD,
    BITMAP_TRAIL,
    DATA_SECTORS,
    BitmapBlock,
    BlockDevice,
    bitmap_block_sector,
    capacity,
    layout,
    metadata_sector,
    pattern,
    physical_sector,
    run,
    trail_sector,
)

LOWER_MIB = 32
# A chunk in region 0, written by the fixture with its neighbours; and one never written.
CHUNK = 5
FIRST = CHUNK * DATA_SECTORS
NEVER = 20 * DATA_SECTORS


class LossyStack:
    """The driver on a faulty device that loses the writes to the ranges given, on a zeroed lower device."""

    def __init__(self):
        self.lower_sectors = LOWER_MIB * 2048
        self.lower_path = make_lower(self.lower_sectors)
        run("dmsetup", "create", FAULTY_NAME, stdin=self.table([]))
        create_dcorr(f"/dev/mapper/{FAULTY_NAME}", self.lower_sectors)
        self.table_line = f"0 {capacity(self.lower_sectors)} dcorr /dev/mapper/{FAULTY_NAME}\n"
        self.upper = BlockDevice(f"/dev/mapper/{UPPER_NAME}")
        self.lower = BlockDevice(self.lower_path)

    @property
    def layout(self):
        return layout(self.lower_sectors)

    def table(self, ranges):
        """`linear` everywhere, dm-flakey dropping writes over the (start, sectors) ranges."""
        lines = []
        position = 0
        for start, sectors in sorted(ranges):
            if start > position:
                lines.append(f"{position} {start - position} linear {self.lower_path} {position}")
            lines.append(f"{start} {sectors} flakey {self.lower_path} {start} 0 1 1 drop_writes")
            position = start + sectors
        if position < self.lower_sectors:
            lines.append(f"{position} {self.lower_sectors - position} linear {self.lower_path} {position}")
        return "\n".join(lines) + "\n"

    def lose(self, *ranges):
        """From now on, writes to these ranges of the lower device are acknowledged and lost."""
        run("dmsetup", "suspend", FAULTY_NAME)
        run("dmsetup", "reload", FAULTY_NAME, stdin=self.table(ranges))
        run("dmsetup", "resume", FAULTY_NAME)

    def heal(self):
        self.lose()

    def write_back_lost(self, start, data, *ranges):
        """Writes into the cache, then lets the write back by age happen while the ranges lose writes."""
        self.upper.write(start, data)
        self.lose(*ranges)
        wait_for_write_back()
        self.heal()

    def recreate_upper(self):
        self.upper.close()
        dmsetup_remove(UPPER_NAME)
        run("dmsetup", "create", UPPER_NAME, stdin=self.table_line)
        self.upper = BlockDevice(f"/dev/mapper/{UPPER_NAME}")

    def data(self, logical):
        """The range of the data slot of the chunk of a logical sector on the lower device."""
        return physical_sector(logical - logical % DATA_SECTORS, self.lower_sectors), DATA_SECTORS

    def lead(self, logical):
        return metadata_sector(logical, self.lower_sectors), 1

    def trail(self, logical):
        return trail_sector(logical, self.lower_sectors), 1

    def remove(self):
        self.upper.close()
        self.lower.close()
        for name in (UPPER_NAME, FAULTY_NAME, LOWER_NAME):
            dmsetup_remove(name)


@pytest.fixture
def lossy():
    stack = LossyStack()
    stack.upper.write(FIRST - DATA_SECTORS, pattern("old", 3 * DATA_SECTORS))
    stack.upper.flush_settled()
    yield stack
    stack.remove()


OLD = pattern("old", 3 * DATA_SECTORS)[DATA_SECTORS * 512 :][: DATA_SECTORS * 512]


# On the smallest pools a write back pins the metadata areas of the parity regions of its stripe too, more than
# the two there hold, so the driver flushes by itself before the flush this test expects to be the first.
@pytest.mark.normal_pools
@pytest.mark.parametrize("sectors", [DATA_SECTORS, 1], ids=["whole chunk", "one sector"])
def test_lost_data_of_a_rewrite_is_rebuilt_at_once(lossy, sectors):
    """Before the flush the trailing copy still holds the CRC of the old data, but the chunk is fresh, so only the
    leading one, with the CRC of the new data, counts (D51): the old data fails it, the new data is rebuilt from the
    parity at the first read and written in place, so it reads after the flush and after the target is created again."""
    slot = lossy.data(FIRST)
    new = pattern("new", sectors)
    lossy.write_back_lost(FIRST, new, slot)
    assert lossy.lower.read(*slot) == OLD, "dm-flakey did not drop the write back"

    before = device_status()
    assert lossy.upper.read(FIRST, DATA_SECTORS) == new + OLD[sectors * 512 :]
    status = device_status()
    assert (status["crc_mismatches"] - before["crc_mismatches"], status["rebuilt"] - before["rebuilt"]) == (
        sectors,
        sectors,
    ), status
    lossy.upper.flush_settled()
    assert lossy.upper.read(FIRST, DATA_SECTORS) == new + OLD[sectors * 512 :]
    assert device_status()["rebuilt"] == status["rebuilt"]
    lossy.recreate_upper()
    assert lossy.upper.read(FIRST, DATA_SECTORS) == new + OLD[sectors * 512 :]


def test_lost_data_of_a_first_write_is_rebuilt_at_once(lossy):
    """The bit is set once the write back is acknowledged; the zeros below match neither copy, as the CRC of
    zeros starts from the seed, so the new data is rebuilt from the parity and written in place."""
    slot = lossy.data(NEVER)
    new = pattern("new", DATA_SECTORS)
    lossy.write_back_lost(NEVER, new, slot)
    assert lossy.lower.read(*slot) == bytes(DATA_SECTORS * 512), "dm-flakey did not drop the write back"

    before = device_status()
    assert lossy.upper.read(NEVER, DATA_SECTORS) == new
    assert device_status()["rebuilt"] - before["rebuilt"] == DATA_SECTORS
    lossy.upper.flush_settled()
    lossy.recreate_upper()
    assert lossy.upper.read(NEVER, DATA_SECTORS) == new


def test_a_lost_leading_copy_is_covered_by_the_trailing_one(lossy):
    """The data reaches the device and its leading metadata sector does not: the trailing copy, written from
    RAM after the flush, covers it; the next write back finds the copies different and settles them."""
    new = pattern("new", DATA_SECTORS)
    lead = lossy.lead(FIRST)
    before = lossy.lower.read(*lead)
    lossy.write_back_lost(FIRST, new, lead)
    assert lossy.lower.read(*lead) == before, "dm-flakey did not drop the leading copy"

    assert lossy.upper.read(FIRST, DATA_SECTORS) == new
    lossy.upper.flush_settled()
    lossy.recreate_upper()
    assert lossy.upper.read(FIRST, DATA_SECTORS) == new
    assert lossy.lower.read(*lead) != lossy.lower.read(*lossy.trail(FIRST))

    status = device_status()
    newer = pattern("newer", DATA_SECTORS)
    lossy.upper.write(FIRST, newer)
    lossy.upper.flush_settled()
    after = device_status()
    assert (after["settle_reads"], after["settle_mismatches"]) == (
        status["settle_reads"] + 1,
        status["settle_mismatches"],
    )
    assert lossy.lower.read(*lead) == lossy.lower.read(*lossy.trail(FIRST))
    lossy.recreate_upper()
    assert lossy.upper.read(FIRST, DATA_SECTORS) == newer


def test_data_lost_with_both_copies_of_its_metadata_passes_as_old(lossy):
    """The blind spot of the threat model, pinned: nothing on the device tells the old data from a lost write.
    TODO.md, "A lost write passes as the old contents"; the scrub of the correction stage may find it from the
    parity, which holds the new data.

    The chunk is in group 1, which udev does not read: a read before the target is created again would find the old
    data failing the CRC of the new data the driver holds in RAM, rebuild the new data from the parity and write it
    in place, where the old CRCs on the device would fail it after."""
    start = lossy.layout.group_capacity + FIRST
    lossy.upper.write(start, OLD)
    lossy.upper.flush_settled()
    ranges = (lossy.data(start), lossy.lead(start), lossy.trail(start))
    lossy.upper.write(start, pattern("new", DATA_SECTORS))
    lossy.lose(*ranges)
    wait_for_write_back()
    lossy.upper.flush_settled()
    lossy.heal()
    lossy.recreate_upper()
    assert lossy.upper.read(start, DATA_SECTORS) == OLD


@pytest.mark.parametrize("role", [BITMAP_LEAD, BITMAP_TRAIL], ids=["leading", "trailing"])
def test_a_lost_copy_of_a_block_of_the_bitmap_is_covered_by_the_other(lossy, role):
    """A first write whose bit reaches only one copy of its block: the other copy keeps its older generation,
    and the newer one is taken when the target is created again."""
    block = (bitmap_block_sector(lossy.layout, 0, 0, role), BITMAP_BLOCK_SECTORS)
    before = BitmapBlock.parse(lossy.lower.read(*block))
    new = pattern("new", DATA_SECTORS)
    lossy.upper.write(NEVER, new)
    lossy.lose(block)
    lossy.upper.flush_settled()
    lossy.heal()
    assert BitmapBlock.parse(lossy.lower.read(*block)) == before, "dm-flakey did not drop the copy"

    lossy.recreate_upper()
    assert lossy.upper.read(NEVER, DATA_SECTORS) == new


@pytest.mark.parametrize("trailing", ["written", "lost"])
def test_old_data_put_back_is_found_once_the_new_was_read(lossy, trailing):
    """The trailing copy of a rewrite is lost, as a crash after the flush and before the trailing copy leaves
    it: the leading copy has the CRC of the new data and the trailing one that of the old. Once the target is
    created again the new data reads and is flushed, so it is durable; yet the trailing copy keeps the old CRC
    until the chunk is written again, and the old data, put back below by a drive that lost the write from its
    cache, would pass for ever. So the read that matched only the leading copy hands the chunk to the worker to
    settle.

    "written" is the positive control: with both copies new, the old data put back fails its CRC. Failing it, it
    is rebuilt from the parity, which holds the new data, and written in place (D42).
    """
    new = pattern("new", DATA_SECTORS)
    lossy.upper.write(FIRST, new)
    if trailing == "lost":
        lossy.lose(lossy.trail(FIRST))
    lossy.upper.flush_settled()
    lossy.heal()
    lossy.recreate_upper()
    assert lossy.upper.read(FIRST, DATA_SECTORS) == new
    lossy.upper.flush_settled()

    lossy.lower.write(lossy.data(FIRST)[0], OLD)
    before = device_status()
    assert lossy.upper.read(FIRST, DATA_SECTORS) == new
    assert device_status()["rebuilt"] - before["rebuilt"] == DATA_SECTORS
