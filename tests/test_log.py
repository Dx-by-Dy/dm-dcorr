"""The log of dirty stripes: a bit per stripe in the headers, set on the lower device before a write back to the
stripe, cleared by the sync once its parity is durable, and read at the first resume of a table, which recomputes
the stripes whose bit is set (D32, D37, points 1, 8 and 9).

The tests read the log, the bitmap of written chunks, the members and the parity from the lower device themselves,
see LowerView in harness.py. The crash tests of the log, over dm-log-writes, are in test_crash.py.
"""

import time

import pytest

from conftest import (
    RESYNC_SECONDS,
    UPPER_NAME,
    device_status,
    dmsetup_remove,
    kernel_messages,
    trace_mark,
    wait_for_resync,
    wait_for_write_back,
)
from harness import (
    BITMAP_BLOCK_BITS,
    BITMAP_BLOCK_SECTORS,
    DATA_SECTORS,
    DIRTY_LEAD,
    DIRTY_TRAIL,
    BitmapBlock,
    BlockDevice,
    LowerView,
    bitmap_block_sector,
    layout,
    pattern,
    run,
)
from test_lower_errors import FaultyStack, fails_with_eio
from test_streets import traced_on_test_disk

ROLES = {"leading": DIRTY_LEAD, "trailing": DIRTY_TRAIL}


def view(stack):
    return LowerView(stack.lower, stack.lower_layout)


def write_chunk(stack, slot, seed):
    stack.upper.write(stack.lower_layout.logical(slot), pattern(seed, DATA_SECTORS))
    return slot


def logged(messages, text):
    return any(text in message for message in messages)


def remove_upper(stack):
    stack.upper.close()
    dmsetup_remove(UPPER_NAME)


def create_upper(stack):
    """Creates the dcorr device again on the lower device as it is, and returns the kernel messages of its load."""
    with kernel_messages() as messages:
        run("dmsetup", "create", UPPER_NAME, stdin=stack.table)
    stack.upper = BlockDevice(stack.upper_path)
    return messages


def log_copy(stack, group, index, role):
    sector = bitmap_block_sector(stack.lower_layout, group, index, role)
    return BitmapBlock.parse(stack.lower.read(sector, BITMAP_BLOCK_SECTORS))


def copy_valid(stack, block, group, index, role):
    return block.valid(view(stack).salt) and (block.group, block.index, block.role) == (group, index, role)


def set_logged(stack, stripe):
    """Sets the bit of a stripe in the newer copy of its block of the log on the lower device, as a crash after the
    write of the log and before the parity would leave it."""
    device = stack.lower_layout
    group, offset = divmod(device.stripe_number(stripe), device.group_stripes)
    index, bit = divmod(offset, BITMAP_BLOCK_BITS)
    block = view(stack).newer_copy(group, index, (DIRTY_LEAD, DIRTY_TRAIL))
    bits = bytearray(block.bits)
    bits[bit // 8] |= 1 << bit % 8
    block.bits = bytes(bits)
    block.generation += 1
    trace_mark("Altered")
    for role in ROLES.values():
        block.role = role
        stack.lower.write(bitmap_block_sector(device, group, index, role), block.pack(view(stack).salt))


def test_a_write_back_waits_for_the_bit_of_its_stripe_on_the_device(stack):
    """D37, point 1: the leading copy of the block of the log with the bit of a clean stripe is written with FUA
    and has completed, its flush included, before the data of the stripe is sent; the trailing copy follows."""
    device = stack.lower_layout
    lead = device.dirty_start(0)
    trail = device.trail_dirty_start(0)
    first = device.slot_sector(0)

    def write_back():
        stack.upper.write(0, pattern("street", DATA_SECTORS))
        stack.upper.flush()

    events = [event for event in traced_on_test_disk(write_back) if event[1].lstrip("F").startswith("W")]
    data = [i for i, (kind, _, sector, _) in enumerate(events) if kind == "queue" and sector == first]
    sent = [i for i, (kind, _, sector, _) in enumerate(events) if kind == "queue" and sector == lead]
    done = [i for i, (kind, _, sector, _) in enumerate(events) if kind == "complete" and sector == lead]
    trailing = [i for i, (kind, _, sector, _) in enumerate(events) if kind == "queue" and sector == trail]
    assert data, events
    assert sent and "F" in events[sent[0]][1][1:], "the log is not written with FUA"
    assert done and done[0] < data[0], "the data was sent before the bit of its stripe was durable"
    assert trailing and sent[0] < trailing[0], "no trailing copy of the log after the leading one"


# On the smallest pools the worker syncs by itself as the metadata areas crowd, which clears the bits of the stripes
# already written back.
@pytest.mark.normal_pools
def test_a_stripe_written_back_stays_dirty_in_the_log_until_a_flush(stack):
    """D37, points 1 and 8: a write back by age leaves the bits of its stripes set on the device, and no other; the
    sync of a flush clears them, once their parity is durable."""
    device = stack.lower_layout
    slots = [
        write_chunk(stack, device.member_slot(0, 0), "stripe 0"),
        write_chunk(stack, device.member_slot(5, 3), "stripe 5"),
        write_chunk(stack, device.member_slot(40, 29), "stripe 40"),
        write_chunk(stack, device.member_slot(device.group_slots() + 7, 2), "group 1"),
    ]
    wait_for_write_back()
    assert view(stack).dirty_stripes() == sorted(device.member_slot(slot, 0) for slot in slots)

    before = device_status()["log_writes"]
    stack.upper.flush_settled()
    assert view(stack).dirty_stripes() == []
    assert device_status()["log_writes"] > before
    view(stack).check(slots)


@pytest.mark.untraced("the log changed on the lower device behind the driver, outside the model of parity")
def test_the_first_resume_recomputes_the_stripes_dirty_in_the_log(stack):
    """D37, point 9: a table reads the log at its first resume and recomputes the stripes whose bit is set at once,
    with no flush; a stripe whose parity does not match but whose bit is clear is left as it is."""
    device = stack.lower_layout
    logged_stripe, other = device.member_slot(0, 0), device.member_slot(1, 0)
    slots = [write_chunk(stack, logged_stripe, "logged"), write_chunk(stack, other, "other")]
    stack.upper.flush_settled()
    view(stack).check(slots)
    remove_upper(stack)

    for stripe in (logged_stripe, other):
        parity = device.member_slot(stripe, device.columns - 1)
        stack.lower.write(device.slot_sector(parity), pattern(f"stale {stripe}", DATA_SECTORS))
    set_logged(stack, logged_stripe)
    before = view(stack)
    assert before.dirty_stripes() == [logged_stripe]
    assert not before.parity_matches(logged_stripe) and not before.parity_matches(other)

    messages = create_upper(stack)
    assert logged(messages, "1 stripes are dirty in the log"), messages
    status = wait_for_resync()
    assert status["stripe_ops"] >= 1, status
    view(stack).check_stripe(logged_stripe)
    assert not view(stack).parity_matches(other), "a stripe clear in the log was recomputed"

    stack.upper.flush_settled()
    assert view(stack).dirty_stripes() == []


def test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again(stack):
    """D37, point 7: a stripe that cannot be recomputed keeps its bit through flushes, so the table that replaces
    this one marks it again; once its damaged members are rewritten, a flush recomputes it and clears its bit. They
    are m + 1 at one offset, so that no try of the rebuild solves them (D44)."""
    device = stack.lower_layout
    stripe = device.member_slot(0, 0)
    damaged = [write_chunk(stack, device.member_slot(stripe, column), f"damaged {column}")
               for column in [1, *range(4, 4 + device.parity_columns)]]
    discarded = write_chunk(stack, device.member_slot(stripe, 3), "discarded")
    clean = write_chunk(stack, device.member_slot(5, 0), "clean")
    stack.upper.flush_settled()

    # A sector of the members changed behind the driver; the discard of another member has the stripe recomputed,
    # which reads the damaged ones.
    for slot in damaged:
        sector = device.slot_sector(slot) + 2
        stack.lower.write(sector, bytes(stack.lower.read(sector))[::-1])
    stack.upper.discard(device.logical(discarded), DATA_SECTORS)
    write_chunk(stack, device.member_slot(stripe, 2), "member")
    stack.upper.flush_settled()
    status = device_status()
    assert status["resync_pending"] == 1 and status["stale_stripes"] >= 1, status
    assert view(stack).dirty_stripes() == [stripe]

    remove_upper(stack)
    messages = create_upper(stack)
    assert logged(messages, "1 stripes are dirty in the log"), messages
    deadline = time.monotonic() + RESYNC_SECONDS
    while (status := device_status())["stale_stripes"] < 1:
        assert time.monotonic() < deadline, f"the new table did not try the stuck stripe: {status}"
        time.sleep(0.1)
    assert status["resync_pending"] == 1, status

    for slot in damaged:
        write_chunk(stack, slot, f"healed {slot}")
    stack.upper.flush_settled()
    assert device_status()["resync_pending"] == 0
    assert view(stack).dirty_stripes() == []
    view(stack).check([*damaged, clean])


@pytest.mark.parametrize("damaged", ["leading", "trailing", pytest.param("both", marks=pytest.mark.untraced(
    "the log changed on the lower device behind the driver, outside the model of parity"))])
def test_a_block_of_the_log_with_a_copy_invalid(stack, damaged):
    """A block of the log with one valid copy is taken from it and repaired by the next sync; one with none has
    every stripe of it recomputed at once, and is written again whole and clear."""
    device = stack.lower_layout
    slots = [write_chunk(stack, device.member_slot(3, 0), "data")]
    stack.upper.flush_settled()
    remove_upper(stack)
    roles = ROLES.values() if damaged == "both" else [ROLES[damaged]]
    for role in roles:
        stack.lower.flip_bit(bitmap_block_sector(device, 0, 0, role) + 1)

    messages = create_upper(stack)
    if damaged == "both":
        assert logged(messages, "block 0 of the bitmap of dirty stripes of group 0 is invalid in both copies, all its "
                                "bits are taken as set"), messages
        assert logged(messages, f"{device.stripes_of_group(0)} stripes are dirty in the log"), messages
        status = wait_for_resync()
        assert status["stripe_ops"] >= 1, status
    else:
        other = "trailing" if damaged == "leading" else "leading"
        assert logged(messages, f"has only its {other} copy valid"), messages
        assert device_status()["resync_pending"] == 0
    assert device_status()["log_errors"] == 1

    stack.upper.flush_settled()
    for role in ROLES.values():
        assert copy_valid(stack, log_copy(stack, 0, 0, role), 0, 0, role), f"copy {role} not written again"
    assert view(stack).dirty_stripes() == []
    view(stack).check(slots)


def test_a_failed_write_of_the_log_keeps_the_write_back_in_ram():
    """A write back to a clean stripe whose bit fails to reach the log is given up before its data is sent: the
    data stays in RAM and the flush fails; once the log writes again, the next flush writes it back."""
    stack = FaultyStack()
    try:
        device = layout(stack.lower_sectors, stack.group_sectors)
        lower = BlockDevice(stack.lower)
        data = pattern("kept", DATA_SECTORS)
        stack.fail(device.dirty_start(0), writes=1)
        stack.upper.write(0, data)
        assert fails_with_eio(stack.upper.flush), "the flush succeeded though the log failed to write"
        status = device_status()
        assert status["log_errors"] == 1, status
        assert lower.read(device.slot_sector(0), DATA_SECTORS) == bytes(DATA_SECTORS * 512), "data sent unlogged"
        assert stack.upper.read(0, DATA_SECTORS) == data

        stack.heal()
        stack.upper.flush_settled()
        assert lower.read(device.slot_sector(0), DATA_SECTORS) == data
        lower_view = LowerView(lower, device)
        assert lower_view.dirty_stripes() == []
        lower_view.check([0])
        lower.close()
    finally:
        stack.remove()


@pytest.mark.parametrize("zeroes", [False, True], ids=["discard", "write zeroes"])
@pytest.mark.region_order
def test_a_discard_logs_the_stripes_of_the_members_written_alone(stack, zeroes):
    """D43, point 2: a discard or a write zeroes sets the bits of the stripes whose member it clears, in one write of their block, and
    of no other stripe of its range; one over chunks never written writes nothing."""
    device = stack.lower_layout
    written = [write_chunk(stack, device.member_slot(offset, 0), f"stripe {offset}") for offset in (3, 10, 11)]
    stack.upper.flush_settled()
    assert view(stack).dirty_stripes() == []

    clear = stack.upper.zeroout if zeroes else stack.upper.discard
    before = device_status()["log_writes"]
    clear(device.logical(device.member_slot(20, 0)), 30 * DATA_SECTORS)
    assert device_status()["log_writes"] == before, "a discard of chunks never written wrote the log"
    clear(0, 15 * DATA_SECTORS)
    assert view(stack).dirty_stripes() == written
    # On the smallest pools a sync of crowded areas may follow the clear; it clears no bit of a marked stripe.
    assert device_status()["log_writes"] == before + 2, "not one write of both copies of the block"

    stack.upper.flush_settled()
    assert view(stack).dirty_stripes() == []
    view(stack).check(written)


@pytest.mark.region_order
def test_a_discard_whose_write_of_the_log_fails_clears_nothing_more():
    """D43, point 2: a discard whose write of the log fails ends with an I/O error at that point: the members of its
    stripes keep their data, on the device and in the cache, and so does the rest of its range, in a group whose log
    is fine. Once the log writes again, the same discard clears them all."""
    stack = FaultyStack()
    lower = BlockDevice(stack.lower)
    try:
        device = layout(stack.lower_sectors, stack.group_sectors)
        length = device.logical(device.group_slots()) + 16 * DATA_SECTORS
        slots = [device.member_slot(5, 0), device.member_slot(device.group_slots() + 5, 0)]
        data = {slot: pattern(f"slot {slot}", DATA_SECTORS) for slot in slots}
        for slot in slots:
            stack.upper.write(device.logical(slot), data[slot])
        stack.upper.flush_settled()
        data[slots[0]] = pattern("in the cache", 2) + data[slots[0]][2 * 512 :]
        stack.fail(device.dirty_start(0), writes=1)
        stack.upper.write(device.logical(slots[0]), data[slots[0]][: 2 * 512])
        before = device_status()
        assert fails_with_eio(lambda: stack.upper.discard(0, length)), "the discard succeeded though the log failed to write"
        status = device_status()
        assert status["log_errors"] == before["log_errors"] + 1, status
        assert status["discarded_chunks"] <= before["discarded_chunks"] + device.logical(slots[0]) // DATA_SECTORS, status
        stack.heal()
        for slot in slots:
            assert stack.upper.read(device.logical(slot), DATA_SECTORS) == data[slot], f"slot {slot} lost its data"
        stack.upper.flush_settled()
        lower_view = LowerView(lower, device)
        for slot in slots:
            assert lower_view.chunk(slot) == data[slot]
        lower_view.check(slots)

        stack.upper.discard(0, length)
        stack.upper.flush_settled()
        lower_view = LowerView(lower, device)
        for slot in slots:
            assert stack.upper.read(device.logical(slot), DATA_SECTORS) == bytes(DATA_SECTORS * 512)
            assert not lower_view.written(slot)
        assert lower_view.dirty_stripes() == []
        lower_view.check(slots)
    finally:
        lower.close()
        stack.remove()
