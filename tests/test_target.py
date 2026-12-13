"""The arguments and the table of the device mapper target."""

import os

import pytest

from conftest import (
    LOWER_NAME,
    OTHER_LOWER_NAME,
    OTHER_LOWER_OFFSET_MIB,
    OTHER_NAME,
    UPPER_NAME,
    dmsetup_remove,
    kernel_messages,
    make_lower,
)
from harness import (
    DATA_SECTORS,
    SECTOR_SIZE,
    TOOL,
    BlockDevice,
    capacity,
    format_device,
    layout,
    pattern,
    physical_sector,
    queue_limit,
    run,
)


@pytest.fixture
def lower():
    sectors = 32 * 2048  # two groups
    path = make_lower(sectors)
    format_device(path)
    yield path, sectors
    dmsetup_remove(UPPER_NAME)
    dmsetup_remove(LOWER_NAME)


def create(table):
    return run("dmsetup", "create", UPPER_NAME, stdin=table + "\n", check=False)


@pytest.mark.parametrize(
    "arguments",
    ["", "{path} extra", "/dev/mapper/no-such-device"],
    ids=["no arguments", "too many arguments", "missing device"],
)
def test_bad_arguments_are_rejected(lower, arguments):
    path, sectors = lower
    assert create(f"0 {sectors} dcorr {arguments.format(path=path)}").returncode != 0


def test_device_takes_the_usable_length(lower):
    path, sectors = lower
    assert create(f"0 {capacity(sectors)} dcorr {path}").returncode == 0
    assert int(run("blockdev", "--getsz", f"/dev/mapper/{UPPER_NAME}").stdout) == capacity(sectors)


@pytest.mark.parametrize("change", [DATA_SECTORS, -DATA_SECTORS], ids=["longer", "shorter"])
def test_a_length_other_than_the_capacity_is_rejected(lower, change):
    path, sectors = lower
    assert create(f"0 {capacity(sectors) + change} dcorr {path}").returncode != 0


def major_minor(path):
    device = os.stat(os.path.realpath(path)).st_rdev
    return f"{os.major(device)}:{os.minor(device)}"


def test_table_shows_the_lower_device(lower):
    """As every target: the lower device as major:minor."""
    path, sectors = lower
    assert create(f"0 {capacity(sectors)} dcorr {path}").returncode == 0
    fields = run("dmsetup", "table", UPPER_NAME).stdout.split()
    assert fields == ["0", str(capacity(sectors)), "dcorr", major_minor(path)]


def test_the_table_loads_again_as_dmsetup_gives_it(lower):
    """A table saved with dmsetup table creates the device again, on the same data."""
    path, sectors = lower
    assert create(f"0 {capacity(sectors)} dcorr {path}").returncode == 0
    data = pattern("saved", DATA_SECTORS)
    upper = BlockDevice(f"/dev/mapper/{UPPER_NAME}")
    try:
        upper.write(0, data)
        upper.flush()
    finally:
        upper.close()
    saved = run("dmsetup", "table", UPPER_NAME).stdout.strip()
    dmsetup_remove(UPPER_NAME)
    assert create(saved).returncode == 0
    upper = BlockDevice(f"/dev/mapper/{UPPER_NAME}")
    try:
        assert upper.read(0, DATA_SECTORS) == data
    finally:
        upper.close()


def table_fields():
    return run("dmsetup", "table", UPPER_NAME).stdout.split()


def message(*words):
    return run("dmsetup", "message", UPPER_NAME, "0", *words, check=False)


@pytest.mark.parametrize(
    "options, shown",
    [
        ("2 defer_parity 1", ["2", "defer_parity", "1"]),
        ("4 new_parity_mb 16 defer_parity 2", ["4", "defer_parity", "2", "new_parity_mb", "16"]),
        ("4 defer_parity 0 new_parity_mb 8", []),
        ("4 defer_parity 2 defer_parity 1", ["2", "defer_parity", "1"]),
        ("0", []),
    ],
    ids=["defer_parity", "both", "defaults given", "given twice", "none"],
)
def test_the_optional_arguments_are_taken_and_shown(lower, options, shown):
    """D of deferred parity and the size of the pool of the parity of new data (D39), in the way of device
    mapper: their number, then pairs; dmsetup table shows those that differ from their defaults."""
    path, sectors = lower
    assert create(f"0 {capacity(sectors)} dcorr {path} {options}").returncode == 0
    assert table_fields() == ["0", str(capacity(sectors)), "dcorr", major_minor(path), *shown]


@pytest.mark.parametrize(
    "options",
    [
        "1 defer_parity",
        "2 defer_parity",
        "2 defer_parity 3",
        "2 defer_parity x",
        "2 defer_parity -1",
        "2 new_parity_mb 1025",
        "2 no_such_argument 1",
        "3 defer_parity 1 new_parity_mb",
        "6 defer_parity 1 new_parity_mb 8 defer_parity 1",
        "2 defer_parity 1 extra",
    ],
    ids=[
        "no value",
        "fewer than counted",
        "D over m",
        "D not a number",
        "D negative",
        "pool too large",
        "unknown",
        "odd count",
        "too many",
        "more than counted",
    ],
)
def test_bad_optional_arguments_are_rejected(lower, options):
    """The device has 2 parity columns, so D goes up to 2; the pool up to 1024 MiB."""
    path, sectors = lower
    assert create(f"0 {capacity(sectors)} dcorr {path} {options}").returncode != 0


def test_the_message_sets_d_up_to_the_parity_columns(lower):
    """dmsetup message sets D at run time, from 0 to m, here 2; anything else is refused and changes nothing.
    The table saved then loads again with the D set."""
    path, sectors = lower
    assert create(f"0 {capacity(sectors)} dcorr {path}").returncode == 0
    base = ["0", str(capacity(sectors)), "dcorr", major_minor(path)]
    assert message("defer_parity", "2").returncode == 0
    assert table_fields() == [*base, "2", "defer_parity", "2"]
    for words in (["defer_parity", "3"], ["defer_parity", "x"], ["defer_parity"], ["no_such_message", "1"]):
        assert message(*words).returncode != 0, words
        assert table_fields() == [*base, "2", "defer_parity", "2"], words
    assert message("defer_parity", "1").returncode == 0
    saved = run("dmsetup", "table", UPPER_NAME).stdout.strip()
    dmsetup_remove(UPPER_NAME)
    assert create(saved).returncode == 0
    assert table_fields() == [*base, "2", "defer_parity", "1"]
    assert message("defer_parity", "0").returncode == 0
    assert table_fields() == base


def test_target_may_start_after_sector_0(lower):
    path, sectors = lower
    start = DATA_SECTORS * 8
    table = f"0 {start} zero\n{start} {capacity(sectors)} dcorr {path}"
    assert create(table).returncode == 0
    data = pattern(1, DATA_SECTORS)
    upper = BlockDevice(f"/dev/mapper/{UPPER_NAME}")
    below = BlockDevice(path)
    try:
        upper.write(start, data)
        upper.flush()
        assert below.read(physical_sector(0, sectors), DATA_SECTORS) == data
    finally:
        upper.close()
        below.close()


def test_the_limits_are_those_of_a_chunk_over_the_lower_device(lower):
    """Sectors of 512 bytes, a chunk as the physical block and the minimal I/O, the k interleave units of one
    index as the optimal I/O (D45); the limits of the lower device that do not depend on the layout stacked; no
    polling and no stable pages."""
    path, sectors = lower
    assert create(f"0 {capacity(sectors)} dcorr {path}").returncode == 0
    upper = f"/dev/mapper/{UPPER_NAME}"
    chunk = DATA_SECTORS * SECTOR_SIZE
    assert queue_limit(upper, "logical_block_size") == SECTOR_SIZE
    assert queue_limit(upper, "physical_block_size") == chunk
    assert queue_limit(upper, "minimum_io_size") == chunk
    device = layout(sectors)
    assert queue_limit(upper, "optimal_io_size") == (device.columns - device.parity_columns) * device.unit * chunk
    assert queue_limit(upper, "max_hw_sectors_kb") == queue_limit(path, "max_hw_sectors_kb")
    assert queue_limit(upper, "io_poll") == 0
    assert queue_limit(upper, "stable_writes") == 0


def superblock_uuid(path):
    fields = dict(line.split("=", 1) for line in run(TOOL, "dump", path).stdout.splitlines() if "=" in line)
    return fields["uuid"]


def in_use(messages, name, path):
    """Whether the driver logged that device `name` was refused, the superblock of `path` held by another."""
    text = f"dcorr {name}: the superblock {superblock_uuid(path)} is in use by"
    return any(text in message for message in messages)


def test_a_second_device_on_the_same_lower_device_is_refused(lower):
    """Each device keeps its cache, its metadata and its bitmap in RAM and writes them from there, so two
    devices over one lower device would not see each other's writes, and each would overwrite the bitmap of
    the other. Device mapper takes the second table, so the driver refuses it, and takes it once the first
    device is gone."""
    path, sectors = lower
    table = f"0 {capacity(sectors)} dcorr {path}"
    assert create(table).returncode == 0
    try:
        with kernel_messages() as messages:
            assert run("dmsetup", "create", OTHER_NAME, stdin=table + "\n", check=False).returncode != 0
        assert in_use(messages, OTHER_NAME, path), messages
        dmsetup_remove(UPPER_NAME)
        assert run("dmsetup", "create", OTHER_NAME, stdin=table + "\n", check=False).returncode == 0
    finally:
        dmsetup_remove(OTHER_NAME)


def test_a_copy_of_a_lower_device_in_use_is_refused(lower):
    """A copy of the lower device holds the same format, so a device over it while the original is in use is
    refused as well, as two devices on the same superblock: device mapper sees two lower devices, the driver
    the UUID of the superblock. The copy formatted again, with a UUID of its own, is taken."""
    path, sectors = lower
    copy = make_lower(sectors, name=OTHER_LOWER_NAME, offset_mib=OTHER_LOWER_OFFSET_MIB)
    try:
        run("dd", f"if={path}", f"of={copy}", "bs=1M", "iflag=direct", "oflag=direct")
        assert superblock_uuid(copy) == superblock_uuid(path)
        assert create(f"0 {capacity(sectors)} dcorr {path}").returncode == 0
        table = f"0 {capacity(sectors)} dcorr {copy}\n"
        with kernel_messages() as messages:
            assert run("dmsetup", "create", OTHER_NAME, stdin=table, check=False).returncode != 0
        assert in_use(messages, OTHER_NAME, copy), messages
        format_device(copy, force=True)
        assert run("dmsetup", "create", OTHER_NAME, stdin=table, check=False).returncode == 0
    finally:
        dmsetup_remove(OTHER_NAME)
        dmsetup_remove(OTHER_LOWER_NAME)


def test_two_targets_of_one_table_on_one_lower_device_are_refused(lower):
    """The exception of a reload, two tables of the same device, does not cover two targets of one table."""
    path, sectors = lower
    length = capacity(sectors)
    with kernel_messages() as messages:
        assert create(f"0 {length} dcorr {path}\n{length} {length} dcorr {path}").returncode != 0
    assert in_use(messages, UPPER_NAME, path), messages


def loop_device(image, sector_size=SECTOR_SIZE):
    return run("losetup", "--find", "--show", "--sector-size", str(sector_size), str(image)).stdout.strip()


def test_a_lower_device_with_logical_blocks_over_4k_is_refused(tmp_path):
    """The driver reads and writes whole blocks of 4 KiB below, so larger logical blocks are refused, by
    dcorrsetup and by the driver. The same image, formatted, loads over a loop device with sectors of 512
    bytes, as a control, and is refused over one with sectors of 8 KiB; tests of 4 KiB are in test_4k.py."""
    sectors = 32 * 2048
    image = tmp_path / "lower.img"
    with open(image, "wb") as file:
        file.truncate(sectors * SECTOR_SIZE)
    table = f"0 {capacity(sectors)} dcorr {{}}"
    loop = loop_device(image)
    try:
        format_device(loop)
        assert create(table.format(loop)).returncode == 0
        dmsetup_remove(UPPER_NAME)
    finally:
        run("losetup", "-d", loop)

    loop = loop_device(image, 8192)
    try:
        assert queue_limit(loop, "logical_block_size") == 8192
        refused = run(TOOL, "format", "--force", loop, check=False)
        assert refused.returncode != 0 and "larger than 4096 bytes" in refused.stderr, refused.stderr
        with kernel_messages() as messages:
            assert create(table.format(loop)).returncode != 0
        assert any("logical blocks of 8192 bytes" in message for message in messages), messages
    finally:
        dmsetup_remove(UPPER_NAME)
        run("losetup", "-d", loop)
