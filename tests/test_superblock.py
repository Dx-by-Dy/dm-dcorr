"""The superblock: dcorrsetup writes it into the header of every group, the driver checks the copies of
groups 0 and 1, and the layout follows from it.

The superblock is built here by hand as well, with the layout and crc64_be of harness.py, so that the
driver is seen to take one made apart from dcorrsetup, and to refuse each field that is wrong.
"""

import math
import os
import struct
from fractions import Fraction

import pytest

from conftest import LOWER_NAME, TEST_DISK, UPPER_NAME, dmsetup_remove, kernel_messages, make_lower
from harness import (
    BITMAP_BLOCK_SECTORS,
    BITMAP_BLOCK_SIZE,
    BITMAP_HEADER_SIZE,
    BITMAP_LEAD,
    BITMAP_TRAIL,
    COLUMNS,
    DATA_COLUMNS,
    DATA_SECTORS,
    DEFAULT_GROUP_SECTORS,
    DEFAULT_INTERLEAVE,
    DIRTY_LEAD,
    DIRTY_TRAIL,
    GROUP_HEADER_SECTORS,
    GROUP_SECTORS,
    GROUP_SIZES,
    REGION_CHUNKS,
    SUPERBLOCK_CRC_OFFSET,
    SUPERBLOCK_SECTORS,
    TOOL,
    BlockDevice,
    bitmap_block_crc,
    capacity,
    crc64_be,
    format_device,
    layout,
    pattern,
    physical_sector,
    run,
    stripe_parity,
    superblock_crc,
    table_line,
)

LOWER_MIB = 32  # two groups of 16 MiB
# Offsets and formats of the fields of struct dcorr_superblock in src/dcorr-format.h.
FIELDS = {
    "version": (8, "<I"),
    "group": (12, "<I"),
    "generation": (16, "<Q"),
    "flags": (24, "<Q"),
    "uuid": (32, "16s"),
    "salt": (48, "16s"),
    "lower_sectors": (64, "<Q"),
    "capacity": (72, "<Q"),
    "chunk_sectors": (80, "<I"),
    "region_chunks": (84, "<I"),
    "metadata_entry_bytes": (88, "<I"),
    "bitmap_block_bits": (92, "<I"),
    "columns": (96, "<I"),
    "parity_columns": (100, "<I"),
    "header_sectors": (104, "<Q"),
    "group_sectors": (112, "<Q"),
    "groups": (120, "<Q"),
    "group_regions": (128, "<Q"),
    "last_group_regions": (136, "<Q"),
    "bitmap_blocks": (144, "<Q"),
    "dirty_blocks": (152, "<Q"),
    "interleave_chunks": (160, "<Q"),
}
# The layout fields that dump prints and harness.py computes.
LAYOUT_FIELDS = (
    "lower_sectors",
    "group_sectors",
    "groups",
    "columns",
    "parity_columns",
    "region_chunks",
    "group_regions",
    "last_group_regions",
    "capacity",
    "bitmap_blocks",
    "dirty_blocks",
    "interleave_chunks",
)
# Groups of 256 MiB, the smallest with two regions to a column, so the smallest with a short last group: three
# groups, the last of one region to a column.
SHORT_GROUP_MIB = 256
SHORT_LOWER_MIB = 641
NO_GROUP_1 = "no valid copy at the start of group 1 for any size of a group"


def get_field(superblock, name):
    offset, form = FIELDS[name]
    return struct.unpack_from(form, superblock, offset)[0]


def set_field(superblock, name, value):
    offset, form = FIELDS[name]
    struct.pack_into(form, superblock, offset, value)


def create(path, sectors, length=None, group_sectors=GROUP_SECTORS):
    table = f"0 {capacity(sectors, group_sectors) if length is None else length} dcorr {path}\n"
    return run("dmsetup", "create", UPPER_NAME, stdin=table, check=False)


def dump(path, check=True):
    result = run(TOOL, "dump", path, check=check)
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line), result


class Lower:
    """A zeroed lower device, formatted unless told otherwise, and the superblocks of its groups."""

    def __init__(self, sectors=LOWER_MIB * 2048, formatted=True, group_sectors=GROUP_SECTORS, columns=None,
                 redundancy=None, interleave=None):
        self.sectors = sectors
        self.group_sectors = group_sectors
        self.columns = COLUMNS if columns is None else columns
        self.parity_columns = parity_columns_of(self.columns, redundancy)
        # None: that of the test, harness.INTERLEAVE
        self.interleave = interleave
        self.path = make_lower(sectors)
        if formatted:
            format_device(self.path, group_sectors=group_sectors, columns=columns, redundancy=redundancy,
                          interleave=self.interleave)

    @property
    def layout(self):
        return layout(self.sectors, self.group_sectors, self.columns, self.parity_columns, self.interleave)

    def read(self, sector, count):
        device = BlockDevice(self.path)
        try:
            return bytearray(device.read(sector, count))
        finally:
            device.close()

    def superblock(self, group):
        return self.read(self.layout.group_start(group), SUPERBLOCK_SECTORS)

    def write_superblock(self, group, superblock, fix_crc=True):
        if fix_crc:
            struct.pack_into("<Q", superblock, SUPERBLOCK_CRC_OFFSET, superblock_crc(superblock))
        device = BlockDevice(self.path)
        try:
            device.write(self.layout.group_start(group), bytes(superblock))
        finally:
            device.close()

    def change(self, which, **fields):
        """Changes fields of the superblock of a group; not named group, which is a field."""
        superblock = self.superblock(which)
        for name, value in fields.items():
            set_field(superblock, name, value)
        self.write_superblock(which, superblock)

    def damage(self, group):
        self.write_superblock(group, bytearray(SUPERBLOCK_SECTORS * 512), fix_crc=False)


@pytest.fixture
def lowers():
    """Makes lower devices; removes them and the driver on top afterwards."""

    def make(*args, **kwargs):
        return Lower(*args, **kwargs)

    yield make
    dmsetup_remove(UPPER_NAME)
    dmsetup_remove(LOWER_NAME)


def parity_columns_of(columns, redundancy):
    """The parity columns dcorrsetup derives: the redundancy, a fraction or a percentage, 1/16 by default,
    times the columns, rounded half up, at least 1."""
    if redundancy is None:
        share = Fraction(1, 16)
    elif str(redundancy).endswith("%"):
        share = Fraction(str(redundancy)[:-1]) / 100
    else:
        share = Fraction(str(redundancy))
    return max(1, math.floor(share * columns + Fraction(1, 2)))


def created(lower, **kwargs):
    """Puts the driver on a lower device; returns whether it was taken and the kernel messages. The length is
    the capacity of the layout of the lower device, unless a size of a group or a length is given."""
    if "group_sectors" not in kwargs and lower.layout:
        kwargs.setdefault("length", lower.layout.capacity)
    kwargs.setdefault("group_sectors", lower.group_sectors)
    with kernel_messages() as messages:
        result = create(lower.path, lower.sectors, **kwargs)
    return result.returncode == 0, messages


def logged(messages, text):
    return any(text in message for message in messages)


def write_and_flush(path, writes):
    upper = BlockDevice(path)
    try:
        for start, data in writes:
            upper.write(start, data)
        upper.flush_settled()
    finally:
        upper.close()


def read_back(path, writes):
    upper = BlockDevice(path)
    try:
        for start, data in writes:
            assert upper.read(start, len(data) // 512) == data, f"sector {start}"
    finally:
        upper.close()


def test_the_superblock_built_by_the_tests_is_taken(lowers):
    """The positive control of the tests below: superblocks rewritten with the CRC of harness.py work."""
    assert crc64_be(0, b"123456789") == 0x6C40DF5F0B497347, "not CRC-64/ECMA-182"
    lower = lowers()
    for group in range(2):
        superblock = lower.superblock(group)
        assert get_field(superblock, "group") == group
        assert struct.unpack_from("<Q", superblock, SUPERBLOCK_CRC_OFFSET)[0] == superblock_crc(superblock), "another CRC"
        set_field(superblock, "generation", 1)
        lower.write_superblock(group, superblock)
    taken, messages = created(lower)
    assert taken, messages


def test_a_device_without_a_superblock_is_refused(lowers):
    lower = lowers(formatted=False)
    taken, messages = created(lower)
    assert not taken
    assert logged(messages, f"no valid superblock: group 0: no magic, group 1: {NO_GROUP_1}"), messages


WRONG_FIELDS = [
    ({"version": 2}, "unsupported version"),
    ({"flags": 1}, "unknown flags"),
    ({"chunk_sectors": 16}, "parameters other than those of version 1"),
    ({"region_chunks": 2048}, "a layout other than the one computed"),
    ({"bitmap_block_bits": 32768}, "parameters other than those of version 1"),
    # Columns and parity columns in their ranges, but not those the format laid the device out for.
    ({"columns": 16}, "a layout other than the one computed"),
    ({"parity_columns": 3}, "a layout other than the one computed"),
    ({"columns": 2}, "columns out of range"),
    ({"columns": 65}, "columns out of range"),
    ({"parity_columns": 0}, "columns out of range"),
    ({"parity_columns": COLUMNS}, "columns out of range"),
    ({"header_sectors": 4096}, "parameters other than those of version 1"),
    ({"group_sectors": 24 * 2048}, "a size of a group not in the list"),
    ({"lower_sectors": LOWER_MIB * 2048 + 8}, "formatted for a device of another size"),
    ({"capacity": capacity(LOWER_MIB * 2048) - 8}, "a layout other than the one computed"),
    ({"groups": 3}, "a layout other than the one computed"),
    ({"group_regions": 4}, "a layout other than the one computed"),
    ({"last_group_regions": 2}, "a layout other than the one computed"),
    ({"bitmap_blocks": 2}, "a layout other than the one computed"),
    ({"dirty_blocks": 2}, "a layout other than the one computed"),
    ({"interleave_chunks": 0}, "an interleave unit out of range"),
    ({"interleave_chunks": 1025}, "an interleave unit out of range"),
]


def field_id(value):
    return "-".join(f"{name}={value[name]}" for name in value) if isinstance(value, dict) else None


@pytest.mark.parametrize("fields, reason", WRONG_FIELDS, ids=field_id)
def test_a_wrong_field_in_both_copies_is_refused(lowers, fields, reason):
    lower = lowers()
    for group in range(2):
        lower.change(group, **fields)
    taken, messages = created(lower)
    assert not taken
    assert logged(messages, f"group 0: {reason}, group 1: "), messages


@pytest.mark.parametrize(
    "fields, reason",
    WRONG_FIELDS
    + [
        ({"group": 2}, "the number of another group"),
        ({"group_sectors": 32 * 2048}, "a size of a group other than the one of its place"),
    ],
    ids=field_id,
)
def test_a_wrong_field_in_group_1_is_seen(lowers, fields, reason):
    """The copy of group 1 is checked as that of group 0 is, and the device comes up from group 0."""
    lower = lowers()
    lower.change(1, **fields)
    taken, messages = created(lower)
    assert taken, messages
    assert logged(messages, f"the superblock of group 1 is not valid: {reason}"), messages


def test_a_group_size_with_too_few_groups_is_refused(lowers):
    """Groups of 32 MiB on 32 MiB make one group: the copy of group 0 is refused for it."""
    lower = lowers()
    lower.change(0, group_sectors=32 * 2048)
    lower.change(1, version=2)
    taken, messages = created(lower)
    assert not taken
    assert logged(messages, "group 0: too few groups for its size of a group"), messages


def test_copies_with_the_numbers_swapped_are_refused(lowers):
    """A copy found where another belongs, as by a misdirected write, is not taken for it."""
    lower = lowers()
    lower.change(0, group=1)
    lower.change(1, group=0)
    taken, messages = created(lower)
    assert not taken
    assert logged(messages, f"group 0: the number of another group, group 1: {NO_GROUP_1}"), messages


def test_a_damaged_crc_is_refused(lowers):
    lower = lowers()
    for group in range(2):
        superblock = lower.superblock(group)
        superblock[200] ^= 1  # in the reserved bytes, which only the CRC covers
        lower.write_superblock(group, superblock, fix_crc=False)
    taken, messages = created(lower)
    assert not taken
    assert logged(messages, f"group 0: CRC mismatch, group 1: {NO_GROUP_1}"), messages


@pytest.mark.parametrize("group", [0, 1])
def test_one_damaged_copy_is_covered_by_the_other(lowers, group):
    """The device comes up from the other copy, warns, and holds the data written before in both groups."""
    lower = lowers()
    assert create(lower.path, lower.sectors).returncode == 0
    writes = [(0, pattern("group 0", DATA_SECTORS)), (lower.layout.group_capacity, pattern("group 1", DATA_SECTORS))]
    write_and_flush(f"/dev/mapper/{UPPER_NAME}", writes)
    dmsetup_remove(UPPER_NAME)

    lower.damage(group)
    taken, messages = created(lower)
    assert taken, messages
    assert logged(messages, f"the superblock of group {group} is not valid: no magic"), messages
    assert logged(messages, f"superblock of group {1 - group}, generation 1"), messages
    read_back(f"/dev/mapper/{UPPER_NAME}", writes)


@pytest.mark.parametrize("group_mib", [16, 32, 64, 1024], ids=lambda mib: f"{mib} MiB")
def test_group_1_is_found_for_each_size_when_group_0_is_damaged(lowers, group_mib):
    """With group 0 gone the size of a group is not known: the start of group 1 is probed for each size,
    from the largest; the larger ones land on the headers of other groups, the smaller ones inside group 0."""
    group_sectors = group_mib * 2048
    sectors = min(5 * group_sectors // 2, 2048 * 2048)
    lower = lowers(sectors, group_sectors=group_sectors)
    assert create(lower.path, lower.sectors, group_sectors=group_sectors).returncode == 0
    starts = [0, lower.layout.group_capacity - DATA_SECTORS, lower.layout.group_capacity, lower.layout.capacity - DATA_SECTORS]
    writes = [(start, pattern(start, DATA_SECTORS)) for start in starts]
    write_and_flush(f"/dev/mapper/{UPPER_NAME}", writes)
    dmsetup_remove(UPPER_NAME)

    lower.damage(0)
    taken, messages = created(lower)
    assert taken, messages
    assert logged(messages, f"superblock of group 1, generation 1, groups of {group_sectors} sectors"), messages
    read_back(f"/dev/mapper/{UPPER_NAME}", writes)


def test_a_format_with_larger_groups_wipes_group_1_of_the_smaller_sizes(lowers):
    """Formatted with groups of 16 MiB, then of 32 MiB: the copy of group 1 of the first format would lie
    in the data of group 0, which the probe tries after group 1 of 32 MiB, so with both copies of the second
    format damaged the probe would take the first format. The second format wipes it, and the device is
    refused."""
    lower = lowers(64 * 2048)
    stale = lower.superblock(1)
    format_device(lower.path, force=True, group_sectors=32 * 2048)
    assert lower.read(16 * 2048, SUPERBLOCK_SECTORS) == bytes(SUPERBLOCK_SECTORS * 512)
    lower.group_sectors = 32 * 2048
    lower.damage(0)
    lower.damage(1)
    taken, messages = created(lower)
    assert not taken
    assert logged(messages, "no valid superblock"), messages

    # The positive control: put the stale copy back, and the probe takes it, with the layout of 16 MiB.
    device = BlockDevice(lower.path)
    try:
        device.write(16 * 2048, bytes(stale))
    finally:
        device.close()
    taken, messages = created(lower, group_sectors=16 * 2048)
    assert taken, messages
    assert logged(messages, f"groups of {16 * 2048} sectors"), messages


def test_a_superblock_stored_as_data_does_not_win_the_probe(lowers):
    """Formatted with groups of 32 MiB, the start of group 1 for groups of 16 MiB lies in the data of group 0.
    A superblock stored there as data, the image of one for this device with groups of 16 MiB, as a dump of the
    lower device kept on it would hold, is valid for that place. With group 0 damaged the probe tries the
    larger size first and takes group 1 at its own place, so the image does not refuse the device, its length
    not that of the layout the image gives.

    dcorrsetup dump probes as the driver does. test_a_format_with_larger_groups_wipes_group_1_of_the_smaller_sizes
    shows that the probe takes such a copy when no larger one is valid; here it is written through the driver,
    and dcorrsetup cannot wipe it.
    """
    group_sectors = 32 * 2048
    lower = lowers(64 * 2048, group_sectors=group_sectors)
    place = 16 * 2048
    logical = next(
        sector for sector in range(0, lower.layout.group_capacity, DATA_SECTORS)
        if physical_sector(sector, lower.sectors, group_sectors) == place
    )
    image = lower.superblock(1)
    small = layout(lower.sectors, 16 * 2048)
    for name in LAYOUT_FIELDS:
        set_field(image, name, getattr(small, name))
    struct.pack_into("<Q", image, SUPERBLOCK_CRC_OFFSET, superblock_crc(image))
    assert create(lower.path, lower.sectors, group_sectors=group_sectors).returncode == 0
    writes = [(0, pattern("first", DATA_SECTORS)), (logical, bytes(image))]
    write_and_flush(f"/dev/mapper/{UPPER_NAME}", writes)
    dmsetup_remove(UPPER_NAME)
    assert lower.read(place, SUPERBLOCK_SECTORS) == image, "the image is not at the start of group 1 of 16 MiB"

    lower.damage(0)
    fields, _ = dump(lower.path)
    assert (fields["group1_start"], fields["group_sectors"]) == (str(group_sectors), str(group_sectors)), fields
    taken, messages = created(lower)
    assert taken, messages
    assert logged(messages, f"superblock of group 1, generation 1, groups of {group_sectors} sectors"), messages
    read_back(f"/dev/mapper/{UPPER_NAME}", writes)


def test_both_damaged_copies_are_refused(lowers):
    lower = lowers()
    lower.damage(0)
    lower.damage(1)
    taken, _ = created(lower)
    assert not taken


@pytest.mark.parametrize("newer", [0, 1])
def test_the_copy_with_the_larger_generation_is_taken(lowers, newer):
    lower = lowers()
    lower.change(newer, generation=2)
    taken, messages = created(lower)
    assert taken, messages
    assert logged(messages, f"superblock of group {newer}, generation 2"), messages


@pytest.mark.parametrize("field", ["salt", "uuid"])
def test_copies_that_differ_in_the_same_generation_warn(lowers, field):
    """A copy of another device of the same size in group 1, as a header written to the wrong device."""
    lower = lowers()
    lower.change(1, **{field: os.urandom(16)})
    taken, messages = created(lower)
    assert taken, messages
    assert logged(messages, "differ in the same generation, taking group 0"), messages
    assert logged(messages, "superblock of group 0, generation 1"), messages


def test_copies_that_agree_do_not_warn(lowers):
    """The control of the test above."""
    lower = lowers()
    taken, messages = created(lower)
    assert taken, messages
    assert not [message for message in messages if "superblock" in message and "WARN" in message]


def test_a_device_of_another_size_is_refused(lowers):
    """The size of the device below must be the one it was formatted for."""
    lower = lowers()
    dmsetup_remove(LOWER_NAME)
    run("dmsetup", "create", LOWER_NAME, stdin=f"0 {lower.sectors + 2048} linear {TEST_DISK} 0\n")
    taken, messages = created(lower, length=capacity(lower.sectors))
    assert not taken
    assert logged(messages, "group 0: formatted for a device of another size"), messages


# Two full groups of the smallest size: a short one would need a region in each column, which with one region to a
# column takes the room of a whole group.
SMALLEST = 2 * GROUP_SECTORS


@pytest.mark.parametrize("change", [-DATA_SECTORS, 0], ids=["too small", "smallest"])
def test_the_smallest_device(lowers, change):
    """Two groups; a chunk less, and neither the tool nor the driver takes it."""
    sectors = SMALLEST + change
    lower = lowers(sectors, formatted=False)
    result = run(TOOL, "format", "--group-size", "16M", lower.path, check=False)
    if change:
        assert layout(sectors) is None
        assert result.returncode != 0 and "too small" in result.stderr
        taken, messages = created(lower, length=8)
        assert not taken
        assert logged(messages, "no valid superblock"), messages
    else:
        assert result.returncode == 0, result.stderr
        assert capacity(sectors) == 2 * DATA_COLUMNS * REGION_CHUNKS * DATA_SECTORS
        assert layout(sectors).groups == 2 and layout(sectors).last_group_regions == COLUMNS
        taken, messages = created(lower)
        assert taken, messages


@pytest.mark.parametrize(
    "sectors, group_mib",
    [
        (SMALLEST, 16),
        (LOWER_MIB * 2048, 16),
        (LOWER_MIB * 2048 + 300, 16),
        (42 * 2048, 16),  # the end too short for a group
        (100 * 2048, 16),
        (100 * 2048, 32),
        (SHORT_LOWER_MIB * 2048, SHORT_GROUP_MIB),  # a short last group of one region to a column
        (2048 * 2048, 1024),
    ],
    ids=lambda value: str(value),
)
def test_dcorrsetup_gives_the_layout_of_the_tests(lowers, sectors, group_mib):
    lower = lowers(sectors, group_sectors=group_mib * 2048)
    fields, _ = dump(lower.path)
    expected = lower.layout
    assert fields["group0"] == fields["group1"] == "valid"
    assert int(fields["group1_start"]) == expected.group_start(1)
    for name in LAYOUT_FIELDS:
        assert int(fields[name]) == getattr(expected, name), name
    assert int(fields["header_sectors"]) == GROUP_HEADER_SECTORS
    assert table_line(lower.path) == f"0 {expected.capacity} dcorr {lower.path}\n"
    taken, messages = created(lower)
    assert taken, messages


@pytest.mark.parametrize(
    "group_mib, columns",
    [(16, None), (1024, None), (1024, 3)],
    ids=["16 MiB", "1024 MiB", "1024 MiB, 3 columns"],
)
def test_the_header_of_every_group_holds_its_superblock_and_bitmaps(lowers, group_mib, columns):
    """Every group: a superblock with its number; the leading bitmap of the group and the trailing one of
    the group before, empty, numbered, each with a CRC that starts from the salt; the same of the bitmap of
    dirty stripes, with roles of its own.

    With 3 columns of 83 regions at 1 GiB the dirty stripes of a group take 3 blocks."""
    group_sectors = group_mib * 2048
    lower = lowers(2048 * 2048 if group_mib == 1024 else 42 * 2048, group_sectors=group_sectors, columns=columns)
    device = lower.layout
    assert device.dirty_blocks == (3 if columns else 1)
    salt = get_field(lower.superblock(0), "salt")
    for group in range(device.groups):
        superblock = lower.superblock(group)
        assert get_field(superblock, "group") == group
        assert struct.unpack_from("<Q", superblock, SUPERBLOCK_CRC_OFFSET)[0] == superblock_crc(superblock)
        for name in LAYOUT_FIELDS:
            assert get_field(superblock, name) == getattr(device, name), name
        assert get_field(superblock, "salt") == salt
        previous = (group - 1) % device.groups
        blocks = [
            (device.lead_bitmap_start(group), group, BITMAP_LEAD, device.bitmap_blocks),
            (device.trail_bitmap_start(previous), previous, BITMAP_TRAIL, device.bitmap_blocks),
            (device.dirty_start(group), group, DIRTY_LEAD, device.dirty_blocks),
            (device.trail_dirty_start(previous), previous, DIRTY_TRAIL, device.dirty_blocks),
        ]
        for start, covered, role, count in blocks:
            assert 0 <= start - device.group_start(group) < GROUP_HEADER_SECTORS, "a copy outside the header"
            for index in range(count):
                block = lower.read(start + index * BITMAP_BLOCK_SECTORS, BITMAP_BLOCK_SECTORS)
                crc, generation, holder, number, kind = struct.unpack_from("<QQQII", block)
                assert (generation, holder, number, kind) == (1, covered, index, role), (group, role, index)
                assert crc == bitmap_block_crc(block, salt), (group, role, index)
                assert crc != crc64_be(0, bytes(8) + bytes(block[8:])), "the salt is not in the CRC"
                assert block[BITMAP_HEADER_SIZE:] == bytes(BITMAP_BLOCK_SIZE - BITMAP_HEADER_SIZE)


@pytest.mark.parametrize("size", ["3M", "8M", "24M", "8G", "0M", "16", "16K"])
def test_dcorrsetup_refuses_a_size_of_a_group_not_in_the_list(lowers, size):
    lower = lowers(formatted=False)
    result = run(TOOL, "format", "--group-size", size, lower.path, check=False)
    assert result.returncode != 0 and "power of two" in result.stderr, result.stderr


def test_dcorrsetup_formats_with_groups_of_1_gib_by_default(lowers):
    lower = lowers(2048 * 2048, formatted=False)
    run(TOOL, "format", lower.path)
    fields, _ = dump(lower.path)
    assert int(fields["group_sectors"]) == DEFAULT_GROUP_SECTORS
    # Eight regions to a column of 991 slots, the largest that fit with at most 1024
    assert int(fields["group_regions"]) == 8 * COLUMNS and int(fields["groups"]) == 2
    assert int(fields["region_chunks"]) == 991
    assert int(fields["capacity"]) == 2 * 8 * DATA_COLUMNS * 991 * DATA_SECTORS
    assert int(fields["interleave_chunks"]) == DEFAULT_INTERLEAVE


@pytest.mark.parametrize(
    "columns, redundancy, expected",
    [
        (None, None, (32, 2)),
        (10, None, (10, 1)),  # 10/16 rounds to 1
        (64, None, (64, 4)),
        (None, "25%", (32, 8)),
        (10, "0.25", (10, 3)),  # 2.5 rounds up
        (20, "0.1", (20, 2)),
        (3, "0.5", (3, 2)),  # 1.5 rounds up, one column of data left
        (3, "1%", (3, 1)),  # at least one
        (4, "50%", (4, 2)),
    ],
    ids=lambda value: str(value),
)
def test_dcorrsetup_derives_the_parity_columns_from_the_redundancy(lowers, columns, redundancy, expected):
    """The columns and the redundancy given, or the defaults, give c and m in the superblock, the layout of
    harness.py for them, and a device the driver takes."""
    lower = lowers(columns=columns, redundancy=redundancy)
    assert (lower.columns, lower.parity_columns) == expected
    fields, _ = dump(lower.path)
    assert (int(fields["columns"]), int(fields["parity_columns"])) == expected
    for name in LAYOUT_FIELDS:
        assert int(fields[name]) == getattr(lower.layout, name), name
    assert table_line(lower.path) == f"0 {lower.layout.capacity} dcorr {lower.path}\n"
    taken, messages = created(lower)
    assert taken, messages


@pytest.mark.parametrize("columns", ["2", "65", "0", "-3", "3.5", "x", ""])
def test_dcorrsetup_refuses_columns_out_of_range(lowers, columns):
    lower = lowers(formatted=False)
    result = run(TOOL, "format", "--columns", columns, "--group-size", "16M", lower.path, check=False)
    assert result.returncode != 0 and "from 3 to 64" in result.stderr, result.stderr


@pytest.mark.parametrize("interleave", ["0", "1025", "-1", "1.5", "x", ""])
def test_dcorrsetup_refuses_an_interleave_unit_out_of_range(lowers, interleave):
    lower = lowers(formatted=False)
    result = run(TOOL, "format", "--interleave", interleave, "--group-size", "16M", lower.path, check=False)
    assert result.returncode != 0 and "from 1 to 1024" in result.stderr, result.stderr


@pytest.mark.parametrize("interleave", [1, 1024])
def test_dcorrsetup_keeps_the_interleave_unit_given(lowers, interleave):
    lower = lowers(interleave=interleave)
    fields, _ = dump(lower.path)
    assert int(fields["interleave_chunks"]) == interleave
    taken, messages = created(lower)
    assert taken, messages


@pytest.mark.parametrize("redundancy", ["0", "1", "0%", "100%", "-0.1", "x", "10%%", "0.1x"])
def test_dcorrsetup_refuses_a_redundancy_out_of_range(lowers, redundancy):
    lower = lowers(formatted=False)
    result = run(TOOL, "format", "--redundancy", redundancy, "--group-size", "16M", lower.path, check=False)
    assert result.returncode != 0 and "above 0 and below 1" in result.stderr, result.stderr


@pytest.mark.parametrize("columns, redundancy", [(3, "0.9"), (4, "90%")], ids=lambda value: str(value))
def test_dcorrsetup_refuses_a_redundancy_that_leaves_no_data(lowers, columns, redundancy):
    """2.7 of 3 and 3.6 of 4 round to every column; one less is taken."""
    lower = lowers(formatted=False)
    for parity, refused in ((columns, True), (columns - 1, False)):
        share = redundancy if refused else f"{parity / columns:.4f}"
        result = run(
            TOOL, "format", "--columns", str(columns), "--redundancy", share, "--group-size", "16M", lower.path,
            check=False,
        )
        if refused:
            assert result.returncode != 0 and "leaves no column for data" in result.stderr, result.stderr
        else:
            assert result.returncode == 0, result.stderr
            assert int(dump(lower.path)[0]["parity_columns"]) == parity


def region_chunks_of_data(device, region):
    """Logical chunks of a region, in sectors, at the borders of its interleave units: its first and last slot,
    the last of its first unit and the first of its second, the last of its whole units and the first of the
    shorter one after them; none for a region of parity."""
    if device.region_logical(region) is None:
        return []
    whole = device.region_chunks // device.unit * device.unit
    offsets = {0, device.unit - 1, device.unit, whole - 1, whole, device.region_chunks - 1}
    first = region * device.region_chunks
    return [device.logical(first + offset) for offset in sorted(offsets) if offset < device.region_chunks]


@pytest.mark.parametrize(
    "columns, redundancy, column_regions, interleave",
    [
        (None, None, 2, None),
        (None, None, 2, 1),
        (None, None, 2, 3),
        (None, None, 2, 1024),
        (3, None, 21, None),
        (10, "0.25", 7, None),
    ],
    ids=["32 columns", "32 columns, u = 1", "32 columns, u = 3", "32 columns, u = 1024", "3 columns",
         "10 columns, 3 of parity"],
)
def test_every_region_lies_where_the_layout_says(lowers, columns, redundancy, column_regions, interleave):
    """A chunk at each border of the interleave units of each region lands where harness.py puts it (D45).

    The device is two full groups and a short one, so this covers the borders of the groups, of the data
    columns and of the regions of a column; u = 1 and 3 cut a region into units that do not divide it, 1024 makes
    the whole region one unit, and the default is 1 on the smallest pools and 128 on the others.
    """
    lower = lowers(SHORT_LOWER_MIB * 2048, group_sectors=SHORT_GROUP_MIB * 2048, columns=columns,
                   redundancy=redundancy, interleave=interleave)
    device = lower.layout
    assert device.groups == 3 and device.column_regions == column_regions
    assert device.last_group_regions < device.group_regions
    assert created(lower)[0]
    starts = []
    for region in range(device.regions):
        starts += region_chunks_of_data(device, region)
    assert len(set(starts)) == len(starts)
    assert max(starts) == device.capacity - DATA_SECTORS
    writes = [(start, pattern(start, DATA_SECTORS)) for start in starts]
    write_and_flush(f"/dev/mapper/{UPPER_NAME}", writes)
    below = BlockDevice(lower.path)
    try:
        for start, data in writes:
            assert below.read(device.slot_sector(device.slot(start)), DATA_SECTORS) == data, start
    finally:
        below.close()


@pytest.mark.parametrize(
    "columns, redundancy",
    [
        (None, None),
        (3, "0.5"),
        (10, "0.25"),
        # On the smallest pools each stripe operation checks 57 members against the metadata of as many regions, two
        # at a time in RAM, which takes longer than a test may.
        pytest.param(64, "0.1", marks=pytest.mark.normal_pools),
    ],
    ids=["32 columns, 2 of parity", "3 columns, 2 of parity", "10 columns, 3 of parity", "64 columns, 6 of parity"],
)
def test_data_never_lands_in_the_parity_columns_nor_outside_the_regions(lowers, columns, redundancy):
    """The whole device written: the slots of the parity columns hold the parity of the data of their stripes
    (D38), read from where the layout puts it, the unused end of every group stays zero, and the headers keep
    the superblocks."""
    sectors = 39 * 2048  # two groups and an unused end of 7 MiB, too short for a group of any of these columns
    lower = lowers(sectors, columns=columns, redundancy=redundancy)
    device = lower.layout
    assert device.groups == 2
    assert created(lower)[0]
    upper = BlockDevice(f"/dev/mapper/{UPPER_NAME}")
    try:
        for start in range(0, device.capacity, 2048):
            upper.write(start, pattern(start, min(2048, device.capacity - start)))
        upper.flush_settled()
    finally:
        upper.close()

    below = BlockDevice(lower.path)
    try:
        for group in range(device.groups):
            first = group * device.group_regions * device.region_chunks
            data = device.data_slots(group)
            slots = device.regions_of_group(group) * device.region_chunks
            assert slots - data == device.parity_columns * slots // device.columns
            data_columns = device.columns - device.parity_columns
            for stripe in sorted({device.member_slot(slot, 0) for slot in range(first + data, first + slots)}):
                members = device.stripe_members(stripe)
                expected = stripe_parity(
                    [bytes(below.read(device.slot_sector(slot), DATA_SECTORS)) for slot in members[:data_columns]],
                    device.parity_columns,
                )
                for i, slot in enumerate(members[data_columns:]):
                    assert below.read(device.slot_sector(slot), DATA_SECTORS) == expected[i], f"slot {slot}"
            end = (
                device.region_start(group * device.group_regions + device.regions_of_group(group) - 1)
                + device.region_sectors
            )
            limit = device.group_start(group + 1) if group + 1 < device.groups else sectors
            if group + 1 < device.groups:
                assert end <= limit
            if end < limit:
                assert below.read(end, limit - end) == bytes((limit - end) * 512), f"after the regions of group {group}"
            assert below.read(device.group_start(group))[:8] == b"dm-dcorr"
    finally:
        below.close()
    data_columns = device.columns - device.parity_columns
    assert device.data_slots(0) == data_columns * device.column_regions * device.region_chunks


@pytest.mark.parametrize("group_mib", [1024, 4096], ids=lambda mib: f"{mib} MiB")
def test_a_large_device(tmp_path, group_mib):
    """A sparse file of 40 GiB: chunks at the borders of the groups land where harness.py puts them.

    Only the headers and the chunks written take space in the file.
    """
    group_sectors = group_mib * 2048
    image = tmp_path / "large.img"
    with open(image, "wb") as file:
        file.truncate(40 << 30)
    loop = run("losetup", "--find", "--show", str(image)).stdout.strip()
    try:
        sectors = int(run("blockdev", "--getsz", loop).stdout)
        expected = layout(sectors, group_sectors)
        format_device(loop, group_sectors=group_sectors)
        fields, _ = dump(loop)
        for name in LAYOUT_FIELDS:
            assert int(fields[name]) == getattr(expected, name), name
        run("dmsetup", "create", UPPER_NAME, stdin=table_line(loop))
        upper = BlockDevice(f"/dev/mapper/{UPPER_NAME}")
        below = BlockDevice(loop)
        starts = []
        for group in (0, 1, expected.groups - 1):
            starts += [group * expected.group_capacity, (group + 1) * expected.group_capacity - DATA_SECTORS]
        starts = sorted(set(min(start, expected.capacity - DATA_SECTORS) for start in starts))
        try:
            for start in starts:
                upper.write(start, pattern(start, DATA_SECTORS))
            upper.flush_settled()
            for start in starts:
                assert below.read(physical_sector(start, sectors, group_sectors), DATA_SECTORS) == pattern(
                    start, DATA_SECTORS
                ), start
        finally:
            upper.close()
            below.close()
    finally:
        dmsetup_remove(UPPER_NAME)
        run("losetup", "--detach", loop, check=False)


def test_format_keeps_a_valid_superblock_without_force(lowers):
    lower = lowers()
    before, _ = dump(lower.path)
    result = run(TOOL, "format", "--group-size", "16M", lower.path, check=False)
    assert result.returncode != 0 and "--force" in result.stderr
    assert dump(lower.path)[0]["uuid"] == before["uuid"]
    format_device(lower.path, force=True)
    assert dump(lower.path)[0]["uuid"] != before["uuid"]


def test_format_keeps_a_superblock_found_only_in_group_1(lowers):
    """Without force the format looks for group 1 as the driver does, so a damaged group 0 is not enough."""
    lower = lowers()
    lower.damage(0)
    result = run(TOOL, "format", "--group-size", "16M", lower.path, check=False)
    assert result.returncode != 0 and "--force" in result.stderr


def test_format_refuses_a_device_in_use(lowers):
    lower = lowers()
    assert create(lower.path, lower.sectors).returncode == 0
    result = run(TOOL, "format", "--force", "--group-size", "16M", lower.path, check=False)
    assert result.returncode != 0 and "in use" in result.stderr


def test_dump_of_a_device_without_a_superblock_fails(lowers):
    lower = lowers(formatted=False)
    fields, result = dump(lower.path, check=False)
    assert result.returncode != 0
    assert fields["group0"] == "no magic"
    assert fields["group1"] == NO_GROUP_1
