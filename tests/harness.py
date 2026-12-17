"""Helpers shared by the tests: the on-disk layout and direct I/O on block devices."""

import bisect
import fcntl
import functools
import mmap
import os
import re
import signal
import struct
import subprocess
from dataclasses import dataclass

HANG_FILE = "/run/dcorr-tests.hung"
# What counts as a report of the kernel: a test fails on one (the fixture kernel_log of conftest.py), and so does a
# run with one while deploy/vm.sh test creates the device (guest_reports in deploy/vm/guest.sh).
KERNEL_REPORT = re.compile(
    r"BUG:|WARNING:|Oops|UBSAN:|blocked for more than|Kernel panic|possible circular locking"
)
HANG_EXIT_CODE = 3
KILL_GRACE_SECONDS = 20
FIO_SECONDS = 300

SECTOR_SIZE = 512
DATA_SECTORS = 8
CHUNK_SIZE = DATA_SECTORS * SECTOR_SIZE
CRC_SIZE = 8
# The metadata of a chunk: a CRC per data sector, CHUNKS_PER_METADATA_SECTOR chunks to a sector. The driver reads
# and writes it in metadata blocks of 4 KiB, CHUNKS_PER_METADATA_BLOCK chunks to a block.
METADATA_ENTRY_SIZE = DATA_SECTORS * CRC_SIZE
CHUNKS_PER_METADATA_SECTOR = SECTOR_SIZE // METADATA_ENTRY_SIZE
# The CRC of each sector of the entry of a chunk discarded while the parity of its stripe may still encode its data
# (D44), see DCORR_METADATA_TOMBSTONE in dcorr-format.h
TOMBSTONE = 0xC1A0DE5ADEADDA7A
METADATA_BLOCK_SECTORS = 8
CHUNKS_PER_METADATA_BLOCK = METADATA_BLOCK_SECTORS * CHUNKS_PER_METADATA_SECTOR
# A region: [trailing copy of the metadata of the region before | leading copy of its own | its slots]. Its size R
# comes from the size of a group and the number of columns, see Layout; the last metadata block of a copy is padded.
# The trailing copy of the last region of a group is in the first region of the group.
MAX_REGION_CHUNKS = 1024
# The interleave unit u of D45, in slots: its range and the default of dcorrsetup; the tests take INTERLEAVE, below.
MIN_INTERLEAVE = 1
MAX_INTERLEAVE = 1024
DEFAULT_INTERLEAVE = 128
# A unit of a whole region: the logical chunks of a region are neighbours, region after region of a band, for the
# tests about regions, streets and metadata blocks that address them by logical sectors.
REGION_ORDER = MAX_INTERLEAVE
# The lower device is a sequence of groups: [header of 1 MiB | c columns of L whole regions | unused]. The last
# group may be short, with c columns of fewer regions. The first c - m columns hold the data, in order, the last m
# are kept for parity. A copy of src/dcorr-format.h of its own, so that the tests check the layout of the driver.
SUPERBLOCK_SECTORS = 8
SUPERBLOCK_SIZE = SUPERBLOCK_SECTORS * SECTOR_SIZE
BITMAP_BLOCK_SECTORS = 8
BITMAP_BLOCK_SIZE = BITMAP_BLOCK_SECTORS * SECTOR_SIZE
BITMAP_HEADER_SIZE = 32
BITMAP_BLOCK_BITS = (BITMAP_BLOCK_SIZE - BITMAP_HEADER_SIZE) * 8
GROUP_HEADER_SECTORS = 2048
# The columns of a group the tests format with, as dcorrsetup by default, and their range.
COLUMNS = 32
PARITY_COLUMNS = 2
MIN_COLUMNS = 3
MAX_COLUMNS = 64
DATA_COLUMNS = COLUMNS - PARITY_COLUMNS
MIN_GROUPS = 2
GROUP_SIZES = [16 * 2048 << shift for shift in range(9)]  # 16 MiB to 4 GiB
DEFAULT_GROUP_SECTORS = 1024 * 2048
# The size of a group the tests format with, unless told otherwise: the smallest, so that a device of a few
# tens of MiB has several groups.
GROUP_SECTORS = GROUP_SIZES[0]


def region_metadata_blocks(region_chunks):
    """Metadata blocks of one copy of the metadata of a region, the last one padded."""
    return -(-region_chunks // CHUNKS_PER_METADATA_BLOCK)


def region_sectors(region_chunks):
    """Sectors of a region on the lower device: two copies of its metadata, then its slots."""
    return 2 * region_metadata_blocks(region_chunks) * METADATA_BLOCK_SECTORS + region_chunks * DATA_SECTORS


def region_chunks_in(sectors):
    """The most slots of a region that fits in this many sectors, its metadata with it."""
    chunks = 0
    while region_sectors(chunks + 1) <= sectors:
        chunks += 1
    return chunks


@functools.cache
def group_shape(group_sectors, columns=COLUMNS):
    """Regions of a column L and slots of a region R of a group: L is the smallest number for which a region
    of the largest size that fits holds at most MAX_REGION_CHUNKS slots."""
    room = group_sectors - GROUP_HEADER_SECTORS
    column_regions = 1
    while region_chunks_in(room // (columns * column_regions)) > MAX_REGION_CHUNKS:
        column_regions += 1
    return column_regions, region_chunks_in(room // (columns * column_regions))


# A region of the groups the tests format with: smaller than the largest, so its last metadata block is padded.
REGION_CHUNKS = group_shape(GROUP_SECTORS)[1]
REGION_METADATA_BLOCKS = region_metadata_blocks(REGION_CHUNKS)
REGION_METADATA_SECTORS = REGION_METADATA_BLOCKS * METADATA_BLOCK_SECTORS
REGION_DATA_SECTORS = REGION_CHUNKS * DATA_SECTORS
REGION_DATA_OFFSET = 2 * REGION_METADATA_SECTORS
REGION_SECTORS = region_sectors(REGION_CHUNKS)

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "dcorrsetup")


@dataclass(frozen=True)
class Layout:
    """Where everything lies on a lower device of a given size."""

    lower_sectors: int
    group_sectors: int
    groups: int
    columns: int
    parity_columns: int
    region_chunks: int
    column_regions: int
    group_regions: int
    last_group_regions: int
    capacity: int
    bitmap_blocks: int
    dirty_blocks: int
    interleave: int

    @property
    def interleave_chunks(self):
        """u, as the superblock names it."""
        return self.interleave

    @property
    def unit(self):
        """Slots of a whole interleave unit, U = min(u, R)."""
        return min(self.interleave, self.region_chunks)

    @property
    def region_metadata_sectors(self):
        """Sectors of one copy of the metadata of a region."""
        return region_metadata_blocks(self.region_chunks) * METADATA_BLOCK_SECTORS

    @property
    def region_sectors(self):
        return region_sectors(self.region_chunks)

    @property
    def region_data_offset(self):
        """Offset of the slots in a region, after both copies of metadata."""
        return 2 * self.region_metadata_sectors

    @property
    def group_capacity(self):
        """Logical sectors of a group that is not short."""
        return (self.columns - self.parity_columns) * self.column_regions * self.region_chunks * DATA_SECTORS

    @property
    def regions(self):
        return (self.groups - 1) * self.group_regions + self.last_group_regions

    def group_start(self, group):
        """First sector of a group, where its header and its superblock are."""
        return group * self.group_sectors

    def regions_of_group(self, group):
        return self.last_group_regions if group == self.groups - 1 else self.group_regions

    def region_start(self, region):
        group, index = divmod(region, self.group_regions)
        return self.group_start(group) + GROUP_HEADER_SECTORS + index * self.region_sectors

    def trail_region(self, region):
        """The region that holds the trailing copy of the metadata of this one, in the same group."""
        group, index = divmod(region, self.group_regions)
        return group * self.group_regions + (index + 1) % self.regions_of_group(group)

    def column_slots(self, group):
        """Slots of a column of a group, L x R, or fewer in a short last group."""
        return self.regions_of_group(group) // self.columns * self.region_chunks

    def slot(self, logical):
        """The slot of the chunk of a logical sector, numbered across the regions of the device: band by band, and
        in a band unit by unit over the data columns (D45), as dcorr_chunk_slot."""
        group, in_group = divmod(logical, self.group_capacity)
        index = in_group // DATA_SECTORS
        data = self.columns - self.parity_columns
        region, unit = self.region_chunks, self.unit
        whole = region // unit * unit
        band, in_band = divmod(index, data * region)
        if in_band < data * whole:
            column = in_band % (data * unit) // unit
            offset = in_band // (data * unit) * unit + in_band % unit
        else:
            column, rest = divmod(in_band - data * whole, region - whole)
            offset = whole + rest
        return group * self.group_slots() + column * self.column_slots(group) + band * region + offset

    def unit_left(self, slot):
        """Slots from a slot to the end of its interleave unit, itself included: the logical chunks that follow
        that of the slot are its neighbouring slots this far."""
        whole = self.region_chunks // self.unit * self.unit
        offset = slot % self.region_chunks
        return self.unit - offset % self.unit if offset < whole else self.region_chunks - offset

    def data_slots(self, group):
        """Slots of a group in its data columns, its first ones."""
        return self.regions_of_group(group) // self.columns * (self.columns - self.parity_columns) * self.region_chunks

    def region_logical(self, region):
        """The logical sector of the first chunk of a region, None if the region holds only parity. The chunks
        of the region that follow are the logical ones that follow only within its first interleave unit."""
        group, index = divmod(region, self.group_regions)
        if index * self.region_chunks >= self.data_slots(group):
            return None
        return self.logical(region * self.region_chunks)

    def logical(self, slot):
        """The logical sector of a slot of data, as dcorr_slot_logical."""
        group, in_group = divmod(slot, self.group_slots())
        assert in_group < self.data_slots(group), f"slot {slot} holds parity"
        data = self.columns - self.parity_columns
        region, unit = self.region_chunks, self.unit
        whole = region // unit * unit
        column, rest = divmod(in_group, self.column_slots(group))
        band, offset = divmod(rest, region)
        if offset < whole:
            index = band * data * region + offset // unit * data * unit + column * unit + offset % unit
        else:
            index = band * data * region + data * whole + column * (region - whole) + offset - whole
        return group * self.group_capacity + index * DATA_SECTORS

    def slot_sector(self, slot):
        """First sector of a slot on the lower device."""
        region, index = divmod(slot, self.region_chunks)
        return self.region_start(region) + self.region_data_offset + index * DATA_SECTORS

    def group_slots(self):
        return self.group_regions * self.region_chunks

    def slot_column(self, slot):
        """The column of a slot in its group; the last parity_columns hold parity."""
        group, in_group = divmod(slot, self.group_slots())
        return in_group // self.region_chunks // (self.regions_of_group(group) // self.columns)

    def member_slot(self, slot, column):
        """The slot of the member in a column of the stripe of a slot: the same index of the same region of
        each column of the group."""
        group, in_group = divmod(slot, self.group_slots())
        column_slots = self.regions_of_group(group) // self.columns * self.region_chunks
        return group * self.group_slots() + column * column_slots + in_group % column_slots

    def stripe_members(self, slot):
        """The slots of the stripe of a slot, its data members first, then its parity members."""
        return [self.member_slot(slot, column) for column in range(self.columns)]

    def lead_area_start(self, region):
        """First sector of the leading copy of the metadata of a region."""
        return self.region_start(region) + self.region_metadata_sectors

    def trail_area_start(self, region):
        """First sector of the trailing copy of the metadata of a region, in the region after it."""
        return self.region_start(self.trail_region(region))

    def lead_bitmap_start(self, group):
        return self.group_start(group) + SUPERBLOCK_SECTORS

    def trail_bitmap_start(self, group):
        """The trailing copy of the bitmap of a group, in the header of the next group."""
        holder = (group + 1) % self.groups
        return self.group_start(holder) + SUPERBLOCK_SECTORS + self.bitmap_blocks * BITMAP_BLOCK_SECTORS

    def dirty_start(self, group):
        """The leading copy of the bitmap of dirty stripes of a group, after both copies of the bitmap."""
        return self.group_start(group) + SUPERBLOCK_SECTORS + 2 * self.bitmap_blocks * BITMAP_BLOCK_SECTORS

    def trail_dirty_start(self, group):
        """The trailing copy of the bitmap of dirty stripes of a group, in the header of the next group."""
        holder = (group + 1) % self.groups
        return self.dirty_start(holder) + self.dirty_blocks * BITMAP_BLOCK_SECTORS

    @property
    def group_stripes(self):
        """Stripes of a group that is not short, the bits of a group in the bitmap of dirty stripes."""
        return self.column_regions * self.region_chunks

    def stripes_of_group(self, group):
        return self.regions_of_group(group) // self.columns * self.region_chunks

    def stripe_number(self, slot):
        """The number of the stripe of a slot, its bit in the bitmap of dirty stripes counted over the groups:
        the offset of its member in a column, group by group, as cache_stripe_index."""
        group, in_group = divmod(self.member_slot(slot, 0), self.group_slots())
        return group * self.group_stripes + in_group

    def stripe_slot(self, number):
        """The slot of the member in column 0 of a stripe, from its number."""
        group, offset = divmod(number, self.group_stripes)
        return group * self.group_slots() + offset


def layout(lower_sectors, group_sectors=GROUP_SECTORS, columns=COLUMNS, parity_columns=PARITY_COLUMNS,
           interleave=None):
    """The layout of a lower device, None if it holds fewer than MIN_GROUPS groups; the interleave unit INTERLEAVE
    unless told otherwise."""
    interleave = INTERLEAVE if interleave is None else interleave
    return _layout(lower_sectors, group_sectors, columns, parity_columns, interleave)


@functools.cache
def _layout(lower_sectors, group_sectors, columns, parity_columns, interleave):
    assert group_sectors in GROUP_SIZES, f"{group_sectors} is not a size of a group"
    assert MIN_INTERLEAVE <= interleave <= MAX_INTERLEAVE, f"{interleave} is not an interleave unit"
    column_regions, region_chunks = group_shape(group_sectors, columns)
    full, rest = divmod(lower_sectors, group_sectors)
    regions = columns * column_regions
    last = max(rest - GROUP_HEADER_SECTORS, 0) // region_sectors(region_chunks) // columns * columns
    groups = full + (last > 0)
    if groups < MIN_GROUPS:
        return None
    last_regions = last or regions
    data = columns - parity_columns
    capacity = ((groups - 1) * column_regions + last_regions // columns) * data * region_chunks * DATA_SECTORS
    bitmap_blocks = -(-regions * region_chunks // BITMAP_BLOCK_BITS)
    # A bit for each stripe of a group: L * R.
    dirty_blocks = -(-column_regions * region_chunks // BITMAP_BLOCK_BITS)
    return Layout(
        lower_sectors,
        group_sectors,
        groups,
        columns,
        parity_columns,
        region_chunks,
        column_regions,
        regions,
        last_regions,
        capacity,
        bitmap_blocks,
        dirty_blocks,
        interleave,
    )


def capacity(lower_sectors, group_sectors=GROUP_SECTORS):
    """Logical size in sectors of a device on top of a lower device of this size."""
    return layout(lower_sectors, group_sectors).capacity


def data_regions(device):
    """The regions of a layout that hold data, in order; those of the parity columns are left out."""
    return [region for region in range(device.regions) if device.region_logical(region) is not None]


def lower_mib_for_regions(regions, group_sectors=GROUP_SECTORS):
    """The smallest lower device in MiB with at least this many regions that hold data."""
    mib = 1
    while True:
        device = layout(mib * 2048, group_sectors)
        if device and len(data_regions(device)) >= regions:
            return mib
        mib += 1


# udev reads the first 2.5 MiB of a device and some of its last MiB when it is created and after each resume,
# which loads the metadata areas of the regions there. The logical chunks from QUIET_SECTOR on lie past the first
# 4 MiB, so udev never reads them. In the order of regions (REGION_ORDER, or any unit of R slots or more, as the
# default in groups of GROUP_SECTORS) the regions of data from QUIET_REGION on hold only such chunks, and those
# QUIET_MARGIN_REGIONS from the end are kept away from its last 4 MiB: no one reads them but a test. With a smaller
# unit a region holds chunks from all over its band, which in band 0 takes in the first 4 MiB: a test that needs
# its region unread is marked region_order.
QUIET_REGION = -(-(4 << 11) // REGION_DATA_SECTORS)
QUIET_MARGIN_REGIONS = QUIET_REGION
QUIET_SECTOR = QUIET_REGION * REGION_DATA_SECTORS


def quiet_region_sector(index, lower_sectors):
    """The logical sector of the first chunk of a region of data that udev does not read, from 0."""
    return data_region_sector(QUIET_REGION + index, lower_sectors)


def lower_mib_for_quiet_regions(regions):
    """The smallest lower device in MiB with this many regions of data that udev does not read."""
    return lower_mib_for_regions(QUIET_REGION + regions + QUIET_MARGIN_REGIONS)


def lower_mib_for_capacity(mib, group_sectors=GROUP_SECTORS):
    """The smallest lower device in MiB whose device on top holds at least this many MiB."""
    lower = mib
    while not layout(lower * 2048, group_sectors) or capacity(lower * 2048, group_sectors) < mib * 2048:
        lower += 1
    return lower


def data_region_sector(index, lower_sectors, group_sectors=GROUP_SECTORS):
    """The logical sector of the first chunk of the region that holds data with this index among them, from 0.

    The regions of the parity columns hold no data, so the index of a region among those that do is its number
    only up to the first parity column of group 0."""
    device = layout(lower_sectors, group_sectors)
    return device.region_logical(data_regions(device)[index])


def physical_sector(logical, lower_sectors, group_sectors=GROUP_SECTORS):
    """Sector on the lower device that holds a logical data sector."""
    device = layout(lower_sectors, group_sectors)
    return device.slot_sector(device.slot(logical)) + logical % DATA_SECTORS


def parity_sectors(logical, lower_sectors, group_sectors=GROUP_SECTORS):
    """Sectors on the lower device of the parity members of the stripe of a logical sector, at the offset of the
    sector in its chunk: damaged with it, they leave nothing to rebuild it from (D42)."""
    device = layout(lower_sectors, group_sectors)
    members = device.stripe_members(device.slot(logical))
    return [device.slot_sector(slot) + logical % DATA_SECTORS for slot in members[device.columns - device.parity_columns :]]


def metadata_sector(logical, lower_sectors, group_sectors=GROUP_SECTORS):
    """Sector on the lower device that holds the leading copy of the CRCs for a logical data sector,
    among other chunks."""
    device = layout(lower_sectors, group_sectors)
    region, index = divmod(device.slot(logical), device.region_chunks)
    return device.lead_area_start(region) + index // CHUNKS_PER_METADATA_SECTOR


def trail_sector(logical, lower_sectors, group_sectors=GROUP_SECTORS):
    """Sector on the lower device that holds the trailing copy of the CRCs for a logical data sector."""
    device = layout(lower_sectors, group_sectors)
    region, index = divmod(device.slot(logical), device.region_chunks)
    return device.trail_area_start(region) + index // CHUNKS_PER_METADATA_SECTOR


def metadata_sectors(logical, lower_sectors, group_sectors=GROUP_SECTORS):
    """Both copies of the metadata sector of a logical data sector: the leading one, then the trailing one."""
    return metadata_sector(logical, lower_sectors, group_sectors), trail_sector(logical, lower_sectors, group_sectors)


def slot_entries(lower, device, slot):
    """The CRCs of the entry of a slot in both copies of its metadata on a lower device: the leading ones, then the
    trailing ones."""
    region, index = divmod(slot, device.region_chunks)
    sector = index // CHUNKS_PER_METADATA_SECTOR
    offset = index % CHUNKS_PER_METADATA_SECTOR * METADATA_ENTRY_SIZE
    return tuple(list(struct.unpack("<8Q", lower.read(start + sector)[offset : offset + METADATA_ENTRY_SIZE]))
                 for start in (device.lead_area_start(region), device.trail_area_start(region)))


def parity_copies_differ(lower, logical, lower_sectors, group_sectors=GROUP_SECTORS):
    """How many parity slots of the stripe of a logical sector have their two copies of the metadata different on
    a lower device, as a crash after the leading copy leaves them: the next write back of each settles it."""
    device = layout(lower_sectors, group_sectors)
    members = device.stripe_members(device.slot(logical))
    differ = 0
    for slot in members[device.columns - device.parity_columns :]:
        lead, trail = slot_entries(lower, device, slot)
        differ += lead != trail
    return differ


def metadata_blocks(logical, lower_sectors, group_sectors=GROUP_SECTORS):
    """The first sectors on the lower device of both copies of the metadata block of a logical data sector: the
    leading one, then the trailing one."""
    lead, trail = metadata_sectors(logical, lower_sectors, group_sectors)
    return lead - lead % METADATA_BLOCK_SECTORS, trail - trail % METADATA_BLOCK_SECTORS


def metadata_offset(logical, lower_sectors, group_sectors=GROUP_SECTORS):
    """Offset in bytes of the entry of the chunk of a logical sector in its metadata sector, by its index in
    its region."""
    device = layout(lower_sectors, group_sectors)
    return device.slot(logical) % device.region_chunks % CHUNKS_PER_METADATA_SECTOR * METADATA_ENTRY_SIZE


def queue_limit(path, name):
    """A limit of the queue of a block device, from sysfs, as an integer."""
    device = os.path.basename(os.path.realpath(path))
    with open(f"/sys/block/{device}/queue/{name}") as limit:
        return int(limit.read())


def format_device(path, force=False, group_sectors=GROUP_SECTORS, columns=None, redundancy=None, interleave=None):
    """Writes a fresh superblock to a device with dcorrsetup, with groups of the size given, and the columns
    and the redundancy given, or those of dcorrsetup by default, and the interleave unit given, or INTERLEAVE."""
    options = ["--force"] if force else []
    options += ["--interleave", str(INTERLEAVE if interleave is None else interleave)]
    if columns is not None:
        options += ["--columns", str(columns)]
    if redundancy is not None:
        options += ["--redundancy", str(redundancy)]
    changed(path, formatted=True)
    run(TOOL, "format", *options, "--group-size", f"{group_sectors // 2048}M", path)


def table_line(path):
    """The table line of dmsetup for a formatted device, from dcorrsetup."""
    return run(TOOL, "table", path).stdout


CRC64_POLY = 0x42F0E1EBA9EA3693
CRC64_TABLE = []
for _byte in range(256):
    _crc = _byte << 56
    for _ in range(8):
        _crc = (_crc << 1 ^ CRC64_POLY if _crc & 1 << 63 else _crc << 1) & (1 << 64) - 1
    CRC64_TABLE.append(_crc)


def crc64_be(crc, data):
    """crc64_be of the kernel: CRC-64/ECMA-182, no reflection, no final xor, continuing crc."""
    for byte in data:
        crc = CRC64_TABLE[(crc >> 56 ^ byte) & 0xFF] ^ crc << 8 & (1 << 64) - 1
    return crc


BITMAP_LEAD = 0
BITMAP_TRAIL = 1
# The roles of the blocks of the bitmap of dirty stripes, enum dcorr_bitmap_role
DIRTY_LEAD = 2
DIRTY_TRAIL = 3
SALT_OFFSET = 48
SALT_SIZE = 16
# Where the CRC of the superblock lies; it is taken over the whole superblock with this field zeroed.
SUPERBLOCK_CRC_OFFSET = 168


def data_crc(salt, logical, data):
    """The CRC of a data sector: over the salt of the device, the logical sector as le64, then the data."""
    return crc64_be(crc64_be(0, salt), struct.pack("<Q", logical) + bytes(data))


def parity_crc(salt, lower, data):
    """The CRC of a sector of a parity slot: as of data, with the sector of the lower device for the logical one
    (D33)."""
    return data_crc(salt, lower, data)


# The code of the parity, D38 in docs/en/DECISIONS.md, computed here from its definition and not from the driver:
# Reed-Solomon over GF(2^8) with the polynomial 0x11d, parity member i at the point i, data member j at m + j, and
# the coefficient a_ij = y_j / (i ^ y_j) of the Cauchy matrix scaled so that its first row is all ones.
GF_POLYNOMIAL = 0x11D


def _gf_tables():
    exp, log = [0] * 255, [0] * 256
    x = 1
    for i in range(255):
        exp[i] = x
        log[x] = i
        x <<= 1
        if x & 0x100:
            x ^= GF_POLYNOMIAL
    assert x == 1, "2 must generate the field"
    return exp, log


GF_EXP, GF_LOG = _gf_tables()


def gf_mul(a, b):
    return 0 if a == 0 or b == 0 else GF_EXP[(GF_LOG[a] + GF_LOG[b]) % 255]


def gf_inv(a):
    assert a, "zero has no inverse"
    return GF_EXP[(255 - GF_LOG[a]) % 255]


def parity_coef(parity_columns, parity, data):
    """The coefficient of data member j in parity i, D38."""
    y = parity_columns + data
    return gf_mul(y, gf_inv(parity ^ y))


# The product by each element, as a table for bytes.translate.
GF_PRODUCTS = [bytes(gf_mul(c, x) for x in range(256)) for c in range(256)]


def stripe_parity(data, parity_columns):
    """The parity chunks of a stripe from its data chunks, in order, D38."""
    size = len(data[0])
    parity = []
    for i in range(parity_columns):
        total = 0
        for j, chunk in enumerate(data):
            total ^= int.from_bytes(chunk.translate(GF_PRODUCTS[parity_coef(parity_columns, i, j)]), "big")
        parity.append(total.to_bytes(size, "big"))
    return parity


def superblock_crc(superblock):
    """The CRC of a superblock: over the whole superblock with its crc zeroed, without the salt."""
    return crc64_be(0, bytes(superblock[:SUPERBLOCK_CRC_OFFSET]) + bytes(8) + bytes(superblock[SUPERBLOCK_CRC_OFFSET + 8 :]))


def bitmap_block_crc(block, salt):
    """The CRC of a block of the bitmap: over the salt of the device, then over the block with crc zeroed."""
    return crc64_be(crc64_be(0, salt), bytes(8) + bytes(block[8:]))


@dataclass
class BitmapBlock:
    """A block of the bitmap of written chunks, struct dcorr_bitmap_block of src/dcorr-format.h."""

    crc: int
    generation: int
    group: int
    index: int
    role: int
    bits: bytes

    @classmethod
    def parse(cls, data):
        crc, generation, group, index, role = struct.unpack_from("<QQQII", data)
        return cls(crc, generation, group, index, role, bytes(data[BITMAP_HEADER_SIZE:BITMAP_BLOCK_SIZE]))

    def valid(self, salt):
        return self.crc == bitmap_block_crc(self.pack(fix_crc=False), salt)

    def pack(self, salt=None, fix_crc=True):
        """The block as on the device, with the CRC computed from the salt if one is given."""
        data = bytearray(struct.pack("<QQQII", self.crc, self.generation, self.group, self.index, self.role))
        data += self.bits
        if fix_crc and salt is not None:
            struct.pack_into("<Q", data, 0, bitmap_block_crc(data, salt))
        return bytes(data)

    def bit(self, number):
        return bool(self.bits[number // 8] >> (number % 8) & 1)


def bitmap_place(layout, logical):
    """The group of the chunk of a logical sector, its block of the bitmap and its bit in the block: the bitmap
    has a bit per slot of a group."""
    group, in_group = divmod(layout.slot(logical), layout.group_slots())
    index, bit = divmod(in_group, BITMAP_BLOCK_BITS)
    return group, index, bit


def bitmap_block_sector(layout, group, index, role):
    """Where a copy of a block of the bitmap of written chunks or of dirty stripes of a group lies on the lower
    device."""
    start = {
        BITMAP_LEAD: layout.lead_bitmap_start,
        BITMAP_TRAIL: layout.trail_bitmap_start,
        DIRTY_LEAD: layout.dirty_start,
        DIRTY_TRAIL: layout.trail_dirty_start,
    }[role](group)
    return start + index * BITMAP_BLOCK_SECTORS


ZERO_CHUNK = bytes(CHUNK_SIZE)


class Image:
    """A lower device in memory, read as a BlockDevice is: the state a replay of a log of writes leads to."""

    def __init__(self, sectors):
        self.data = bytearray(sectors * SECTOR_SIZE)

    def read(self, sector, count=1):
        return bytes(self.data[sector * SECTOR_SIZE : (sector + count) * SECTOR_SIZE])

    def write(self, sector, data):
        self.data[sector * SECTOR_SIZE : sector * SECTOR_SIZE + len(data)] = data


class LowerView:
    """What a lower device holds, read as the driver would: the bits of both bitmaps, the chunks and their leading
    CRCs; lower is a BlockDevice or an Image."""

    def __init__(self, lower, device):
        self.lower = lower
        self.device = device
        self.salt = lower.read(0)[SALT_OFFSET : SALT_OFFSET + SALT_SIZE]
        self.blocks = {}

    def newer_copy(self, group, index, roles):
        """The valid copy of a block with the larger generation, None if neither is valid."""
        if (group, index, roles) not in self.blocks:
            copies = []
            for role in roles:
                sector = bitmap_block_sector(self.device, group, index, role)
                block = BitmapBlock.parse(self.lower.read(sector, BITMAP_BLOCK_SECTORS))
                if block.valid(self.salt) and (block.group, block.index, block.role) == (group, index, role):
                    copies.append(block)
            self.blocks[group, index, roles] = max(copies, key=lambda block: block.generation) if copies else None
        return self.blocks[group, index, roles]

    def bitmap_block(self, group, index):
        """The newer valid copy of a block of the bitmap of written chunks."""
        block = self.newer_copy(group, index, (BITMAP_LEAD, BITMAP_TRAIL))
        assert block, f"no valid copy of block {index} of the bitmap of group {group}"
        return block

    def written(self, slot):
        group, in_group = divmod(slot, self.device.group_slots())
        index, bit = divmod(in_group, BITMAP_BLOCK_BITS)
        return self.bitmap_block(group, index).bit(bit)

    def dirty(self, stripe):
        """Whether the bit of a stripe, by the slot of a member, is set in the bitmap of dirty stripes; a block
        invalid in both copies has every bit set."""
        group, offset = divmod(self.device.stripe_number(stripe), self.device.group_stripes)
        index, bit = divmod(offset, BITMAP_BLOCK_BITS)
        block = self.newer_copy(group, index, (DIRTY_LEAD, DIRTY_TRAIL))
        return block is None or block.bit(bit)

    def dirty_stripes(self):
        """The stripes whose bit is set, by the slot of their member in column 0."""
        stripes = []
        for group in range(self.device.groups):
            for offset in range(self.device.stripes_of_group(group)):
                stripe = self.device.stripe_slot(group * self.device.group_stripes + offset)
                if self.dirty(stripe):
                    stripes.append(stripe)
        return stripes

    def chunk(self, slot):
        """The chunk in a slot, zeros if its bit is clear, as the code counts it (D38)."""
        if not self.written(slot):
            return ZERO_CHUNK
        return bytes(self.lower.read(self.device.slot_sector(slot), DATA_SECTORS))

    def lead_crcs(self, slot):
        region, index = divmod(slot, self.device.region_chunks)
        sector = self.device.lead_area_start(region) + index // CHUNKS_PER_METADATA_SECTOR
        offset = index % CHUNKS_PER_METADATA_SECTOR * METADATA_ENTRY_SIZE
        entry = self.lower.read(sector)[offset : offset + METADATA_ENTRY_SIZE]
        return struct.unpack(f"<{DATA_SECTORS}Q", entry)

    def stripes_of(self, slots):
        """The stripes of slots, by the slot of their member in column 0."""
        return sorted({self.device.member_slot(slot, 0) for slot in slots})

    def parity_matches(self, stripe):
        """Whether the parity slots of a stripe hold the parity of its data, without their CRCs."""
        device = self.device
        members = device.stripe_members(stripe)
        data_columns = device.columns - device.parity_columns
        expected = stripe_parity([self.chunk(slot) for slot in members[:data_columns]], device.parity_columns)
        return [self.chunk(slot) for slot in members[data_columns:]] == expected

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


# What a request of the lower device writes or reads, by its place in the layout: data, parity, the leading and the
# trailing copies of the metadata, of the bitmap of written chunks and of the log of dirty stripes, the superblock,
# and other for anything outside them (D47: what a mechanism costs, counted by the tests of test_cost.py and by
# tools/write-cost.py alike).
KINDS = ("data", "parity", "metadata-lead", "metadata-trail", "bitmap-lead", "bitmap-trail", "log-lead", "log-trail",
         "superblock", "other")


class Places:
    """Where each sector of the lower device belongs: kinds by intervals, slots by their region."""

    def __init__(self, layout):
        self.layout = layout
        spans = []
        for group in range(layout.groups):
            start = layout.group_start(group)
            spans.append((start, start + SUPERBLOCK_SECTORS, "superblock", None))
            bitmap = layout.bitmap_blocks * BITMAP_BLOCK_SECTORS
            dirty = layout.dirty_blocks * BITMAP_BLOCK_SECTORS
            spans.append((layout.lead_bitmap_start(group), layout.lead_bitmap_start(group) + bitmap, "bitmap-lead", None))
            spans.append((layout.trail_bitmap_start(group), layout.trail_bitmap_start(group) + bitmap, "bitmap-trail",
                          None))
            spans.append((layout.dirty_start(group), layout.dirty_start(group) + dirty, "log-lead", None))
            spans.append((layout.trail_dirty_start(group), layout.trail_dirty_start(group) + dirty, "log-trail", None))
            for index in range(layout.regions_of_group(group)):
                region = group * layout.group_regions + index
                at, meta = layout.region_start(region), layout.region_metadata_sectors
                spans.append((at, at + meta, "metadata-trail", None))
                spans.append((at + meta, at + 2 * meta, "metadata-lead", None))
                spans.append((at + 2 * meta, at + layout.region_sectors, "slots", region))
        spans.sort()
        for before, after in zip(spans, spans[1:]):
            assert before[1] <= after[0], f"places overlap: {before} {after}"
        self.spans = spans
        self.starts = [span[0] for span in spans]
        self.data_columns = layout.columns - layout.parity_columns

    def pieces(self, sector, sectors):
        """Splits a request into (kind, sectors, slot or None), a slot for each chunk of data or parity."""
        end = sector + sectors
        while sector < end:
            index = bisect.bisect_right(self.starts, sector) - 1
            span = self.spans[index] if index >= 0 else None
            if span is None or sector >= span[1]:
                following = self.starts[index + 1] if index + 1 < len(self.starts) else end
                stop = min(end, following)
                yield "other", stop - sector, None
                sector = stop
                continue
            start, stop, kind, region = span
            stop = min(stop, end)
            if kind != "slots":
                yield kind, stop - sector, None
                sector = stop
                continue
            while sector < stop:
                chunk_end = min(stop, start + ((sector - start) // DATA_SECTORS + 1) * DATA_SECTORS)
                slot = region * self.layout.region_chunks + (sector - start) // DATA_SECTORS
                column = self.layout.slot_column(slot)
                yield ("parity" if column >= self.data_columns else "data"), chunk_end - sector, slot
                sector = chunk_end


def request_flags(flags):
    """The operation of a request or a bio and whether a flush comes before it and FUA after, from the flags the
    block tracepoints print (blk_fill_rwbs in block/blk-core.c): F for a flush before, the operation (W, R, D, DE, F,
    N), F for FUA."""
    before = len(flags) > 1 and flags[0] == "F" and flags[1] in "WRDFN"
    rest = flags[1:] if before else flags
    op, rest = rest[:1], rest[1:]
    if op == "D" and rest.startswith("E"):
        rest = rest[1:]
    return op, before, rest.startswith("F")


class Cost:
    """What a list of bios (flags, sector, sectors) of the lower device costs: bytes and bios read and written by
    kind of place, flushes (a bio with a flush before it, with data or without), FUA writes and discards."""

    def __init__(self, places, bios):
        self.bytes = {(kind, op): 0 for kind in KINDS for op in "RW"}
        self.bios = {(kind, op): 0 for kind in KINDS for op in "RW"}
        self.flushes = self.fua = self.discards = 0
        self.fua_kinds = {kind: 0 for kind in KINDS}
        for flags, sector, sectors in bios:
            op, before, after = request_flags(flags)
            self.flushes += before
            if op == "D":
                self.discards += 1
            if op not in "RW" or not sectors:
                continue
            kinds = set()
            for kind, piece, _ in places.pieces(sector, sectors):
                self.bytes[kind, op] += piece * SECTOR_SIZE
                kinds.add(kind)
            for kind in kinds:
                self.bios[kind, op] += 1
                if op == "W" and after:
                    self.fua_kinds[kind] += 1
            self.fua += op == "W" and after

    def chunks(self, kind, op="W"):
        """Chunks written (or read) to places of the kind, for data and parity."""
        return self.bytes[kind, op] / CHUNK_SIZE

    def blocks(self, kind, op="W"):
        """The same in blocks of 4 KiB, for the metadata, the bitmaps and the log."""
        return self.bytes[kind, op] / (METADATA_BLOCK_SECTORS * SECTOR_SIZE)

    def summary(self):
        """The kinds touched, in blocks of 4 KiB read and written, and the flushes and FUA writes, for messages."""
        touched = {f"{kind} {op}": f"{self.bytes[kind, op] / 4096:g}/{self.bios[kind, op]}"
                   for kind in KINDS for op in "RW" if self.bytes[kind, op]}
        return f"{touched} flushes {self.flushes} fua {self.fua} {self.fua_kinds}"


class BioTrace:
    """The bios sent to a block device while it is open, from the tracepoint block_bio_queue in an instance of tracefs
    of its own. A bio is traced at the first device it is sent to, so on a lower device of dm-linear these are the
    bios of the driver as it sends them, not their clones on the disk below. A trace that lost events fails."""

    INSTANCE = "/sys/kernel/tracing/instances/dcorr-bios"
    BUFFER_KB = 16384
    LINE = re.compile(r"block_bio_queue: (\d+),(\d+) (\S+) (\d+) \+ (\d+)")
    LOST = re.compile(r"^(?:overrun|dropped events): (\d+)$", re.M)

    def __init__(self, path):
        rdev = os.stat(os.path.realpath(path)).st_rdev
        self.dev = (os.major(rdev), os.minor(rdev))
        self.bios = []

    def _write(self, name, value):
        with open(f"{self.INSTANCE}/{name}", "w") as f:
            f.write(value)

    def __enter__(self):
        if os.path.isdir(self.INSTANCE):
            os.rmdir(self.INSTANCE)
        os.mkdir(self.INSTANCE)
        self._write("buffer_size_kb", str(self.BUFFER_KB))
        self._write("trace_clock", "global")
        self._write("events/block/block_bio_queue/filter", f"dev == {self.dev[0] << 20 | self.dev[1]}")
        self._write("events/block/block_bio_queue/enable", "1")
        self._write("tracing_on", "1")
        return self

    def __exit__(self, *exception):
        try:
            self._write("tracing_on", "0")
            self._write("events/block/block_bio_queue/enable", "0")
            lost = 0
            for cpu in os.listdir(f"{self.INSTANCE}/per_cpu"):
                with open(f"{self.INSTANCE}/per_cpu/{cpu}/stats") as stats:
                    lost += sum(int(n) for n in self.LOST.findall(stats.read()))
            with open(f"{self.INSTANCE}/trace") as trace:
                for line in trace:
                    match = self.LINE.search(line)
                    if match and (int(match[1]), int(match[2])) == self.dev:
                        self.bios.append((match[3], int(match[4]), int(match[5])))
        finally:
            os.rmdir(self.INSTANCE)
        assert not lost, f"the trace of the bios lost events: {lost}"


def pattern(seed, sectors):
    """Reproducible data in which every sector differs from all the others."""
    data = bytearray()
    for sector in range(sectors):
        block = f"{seed}:{sector}:".encode() * 64
        data += block[:SECTOR_SIZE].ljust(SECTOR_SIZE, b"#")
    return bytes(data)


@dataclass(frozen=True)
class Pools:
    """The sizes of the pools of the driver, chosen when it was built (src/pools.h)."""

    small_pools: bool
    cache_entries: int
    cache_jobs: int
    cache_settles: int
    metadata_areas: int
    parity_entries: int
    max_in_flight: int

    @property
    def cache_mib(self):
        return self.cache_entries * CHUNK_SIZE >> 20


def read_pools(parameters="/sys/module/dm_dcorr/parameters"):
    """The sizes of the pools of the loaded driver, from its read only parameters."""
    values = {}
    try:
        for name in Pools.__dataclass_fields__:
            with open(os.path.join(parameters, name)) as value:
                text = value.read().strip()
            values[name] = text == "Y" if name == "small_pools" else int(text)
    except FileNotFoundError:
        raise RuntimeError("the dcorr module is not loaded, run: deploy/vm.sh reinit") from None
    return Pools(**values)


# Read once: the module the tests run against is loaded before them, and a reload keeps its sizes.
POOLS = read_pools()

# The interleave unit the tests format with, unless one asks for another: that of dcorrsetup on the ordinary pools,
# 1 on the smallest, where each chunk of a write in a row goes to another column, so to another region and another
# metadata area, and the few entries of the cache are members of one stripe.
INTERLEAVE = 1 if POOLS.small_pools else DEFAULT_INTERLEAVE

# On the smallest pools a write back of a stripe takes more metadata areas than there are, and the parity pool holds
# one stripe, so the driver writes back about 600 KiB/s; the tests that write much write this many times less there.
SMALL_POOLS_DATA_DIVISOR = 16


def pool_mib(mib):
    """The MiB a test writes: mib on the ordinary pools, SMALL_POOLS_DATA_DIVISOR times less, at least 1, on the smallest."""
    return max(1, mib // SMALL_POOLS_DATA_DIVISOR) if POOLS.small_pools else mib


def lockdep_on():
    """Whether lockdep still checks: it turns itself off at its first report, for the rest of the boot.

    None on a kernel without lockdep.
    """
    try:
        with open("/proc/lockdep_stats") as stats:
            for line in stats:
                name, _, value = line.partition(":")
                if name.strip() == "debug_locks":
                    return value.strip() == "1"
    except FileNotFoundError:
        pass
    return None


def declare_hang(reason):
    """Ends the run at once: stuck I/O never finishes, so no later test could pass.

    Leaves the kernel's view of the hang in its log and tells deploy/vm/guest.sh about it.
    A thread stuck in the kernel keeps this process alive after its exit, which is why the
    wrapper has to be told, and why all descriptors are closed: otherwise the SSH session
    would stay open for as long as the process exists.
    """
    test = os.environ.get("PYTEST_CURRENT_TEST", "no test running")
    message = f"\nHANG in {test}: {reason}\n"
    os.write(2, message.encode())
    for dump in ("w", "t"):  # blocked tasks, then all tasks and the busy workqueues
        with open("/proc/sysrq-trigger", "w") as trigger:
            trigger.write(dump)
    with open(HANG_FILE, "w") as file:
        file.write(message)
    os.closerange(0, 1024)
    os._exit(HANG_EXIT_CODE)


def run(*cmd, timeout=120, check=True, stdin=None):
    """Runs a command in its own process group; a process that survives SIGKILL is a hang."""
    process = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL if stdin is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        try:
            process.communicate(timeout=KILL_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            declare_hang(f"{cmd[0]} is still alive {KILL_GRACE_SECONDS}s after SIGKILL")
        raise
    result = subprocess.CompletedProcess(cmd, process.returncode, stdout, stderr)
    if check:
        result.check_returncode()
    return result


def fio(path, timeout=FIO_SECONDS, **options):
    defaults = {
        "name": "load",
        "filename": path,
        "direct": 1,
        "ioengine": "libaio",
        "group_reporting": 1,
    }
    arguments = [f"--{key}={value}" for key, value in (defaults | options).items()]
    result = run("fio", *arguments, timeout=timeout, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


BLKDISCARD = 0x1277  # _IO(0x12, 119) of <linux/fs.h>
BLKZEROOUT = 0x127F  # _IO(0x12, 127) of <linux/fs.h>


def changed(path, formatted=False):
    """Called before a test writes to a device itself, or formats it, which makes it a new one; conftest.py marks the
    place in the trace of the protocol, if the device is not one of the driver."""


class BlockDevice:
    """Sector-addressed I/O that bypasses the page cache.

    The page cache would hide reads from the driver, and a buffered write to the lower
    device would write back a whole 4 KiB block, damaging the neighbouring sectors.
    """

    def __init__(self, path, readonly=False):
        self.path = path
        self.fd = os.open(path, (os.O_RDONLY if readonly else os.O_RDWR) | os.O_DIRECT)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def read(self, sector, count=1):
        """Returns the sectors read, fewer than requested at the end of the device."""
        size = count * SECTOR_SIZE
        with mmap.mmap(-1, _page_aligned(size)) as buffer:
            done = os.preadv(self.fd, [memoryview(buffer)[:size]], sector * SECTOR_SIZE)
            return buffer[:done]

    def write(self, sector, data, flags=0):
        """Writes whole sectors; flags=os.RWF_DSYNC makes it a FUA write."""
        assert len(data) % SECTOR_SIZE == 0, "writes must be whole sectors"
        changed(self.path)
        with mmap.mmap(-1, _page_aligned(len(data))) as buffer:
            buffer[: len(data)] = data
            done = os.pwritev(
                self.fd, [memoryview(buffer)[: len(data)]], sector * SECTOR_SIZE, flags
            )
        assert done == len(data), f"short write: {done} of {len(data)} bytes"

    def discard(self, sector, count):
        """Discards sectors with the BLKDISCARD ioctl, as blkdiscard does; raises OSError if it fails."""
        changed(self.path)
        fcntl.ioctl(self.fd, BLKDISCARD, struct.pack("QQ", sector * SECTOR_SIZE, count * SECTOR_SIZE))

    def zeroout(self, sector, count):
        """Zeroes sectors with the BLKZEROOUT ioctl, as blkdiscard -z does: write zeroes where the device
        has it, ordinary writes of zeros otherwise; raises OSError if it fails."""
        changed(self.path)
        fcntl.ioctl(self.fd, BLKZEROOUT, struct.pack("QQ", sector * SECTOR_SIZE, count * SECTOR_SIZE))

    def flush(self):
        """Makes the writes so far durable; only then are they sure to be on the device below."""
        os.fsync(self.fd)

    def flush_settled(self):
        """A flush after which the driver leaves the device below alone.

        The driver completes a flush once the data is durable, and writes the trailing copy of the
        metadata after that. Its worker takes the second flush only once that is done, so a test
        that looks at the device below or damages it waits for it this way.
        """
        self.flush()
        self.flush()

    def patch(self, sector, offset, data):
        """Replaces bytes inside one sector, leaving the rest of the device untouched."""
        contents = bytearray(self.read(sector))
        contents[offset : offset + len(data)] = data
        assert len(contents) == SECTOR_SIZE, "a patch must stay inside the sector"
        self.write(sector, bytes(contents))

    def flip_bit(self, sector, byte=0, bit=0):
        """Flips one bit of a sector, leaving the rest of the device untouched."""
        data = bytearray(self.read(sector))
        data[byte] ^= 1 << bit
        self.write(sector, bytes(data))


def _page_aligned(size):
    return (size + mmap.PAGESIZE - 1) // mmap.PAGESIZE * mmap.PAGESIZE
