"""The rebuild at a read (D42): a data member that fails its CRC is rebuilt from the other members of its stripe and
its parity, given to the read and written in place.

A read with an erasure goes to the worker, which reads every member of the stripe again once nothing is in flight on
it, solves the code for the sectors of the read that fail, at each offset in the chunk apart, and takes a value only
if a copy of the CRC of the chunk accepts it. Up to m members may be lost at each offset, a lost parity counted among
them. In a stripe with deferred members a member not deferred has them among its unknowns, and a deferred one is solved
from the parity of new data. In a stripe marked for its resync, whose parity may be behind its data, a value is taken
only if both copies of the CRC accept it, or the leading one for a chunk written back since the last sync, and a chunk
with a copy lost is not rebuilt unless the copy left is so. A stripe operation, a resync
or a catch-up, rebuilds a member it reads the same way, and writes it in place before it computes the parity.

In a stripe marked for its resync the parity may still encode the data of members discarded since (D44): a sector the
first try does not rebuild, with them as zeros, is tried with them among the unknowns, then each by its entry, with
its data below where a copy of its CRC accepts it, unchecked where it holds the tombstone that a sync before the resync
leaves, and among the unknowns where none does, then with those with a tombstone among the unknowns too, quietly, as
no read from above wants their data. The sync after the resync replaces the tombstones by zeros. A value its CRC
rejects is
solved again with the next choice of the parities, as a stale one may pass its own CRC.

The stripes are in group 1, which udev does not read when the device comes, so that only the tests read them. The
members are damaged on the lower device behind the driver; the reads of dm-dust that fail are in test_lower_errors.
"""

import concurrent.futures
import errno
import time

import pytest

from conftest import (FAULTY_NAME, UPPER_NAME, create_dcorr, device_status, dmsetup_remove, drop_metadata,
                      wait_for_resync, wait_for_write_back)
from harness import (DATA_SECTORS, SECTOR_SIZE, TOMBSTONE, BlockDevice, LowerView, layout, metadata_sectors, pattern,
                     slot_entries)
from test_defer import held, message, parity_of, parity_on_device, wait_for_catch_up, write_member, write_stripe  # noqa: F401 - a fixture
from test_lower_errors import FaultyStack
from test_parity import fail_writes, faulty_stack, write_whole_stripe  # noqa: F401 - faulty_stack is a fixture

# The offset in group 1 of the stripes of the tests
STRIPE = 10


def whole_stripe(stack):
    """Writes every data member of a stripe of group 1 whole and flushes; returns the stripe and its data by slot."""
    stripe = stack.lower_layout.group_slots() + STRIPE
    chunks = write_stripe(stack, stripe, "rebuild")
    stack.upper.flush_settled()
    return stripe, chunks


def damage(stack, slot, sector):
    """Flips a bit of a sector of a chunk on the lower device, behind the driver."""
    stack.lower.flip_bit(stack.lower_layout.slot_sector(slot) + sector, byte=100, bit=3)


def read_member(stack, slot, first=0, sectors=DATA_SECTORS):
    return stack.upper.read(stack.lower_layout.logical(slot) + first, sectors)


def grew(before, after, *names):
    return tuple(after[name] - before[name] for name in names)


@pytest.mark.parametrize("columns, parity_columns", [(3, 1), (5, 2), (10, 3), (64, 4)])
def test_up_to_m_data_members_lost_at_one_offset_are_rebuilt(make_stack, columns, parity_columns):
    """Each read rebuilds its own member, the others lost among the unknowns, and writes it in place."""
    stack = make_stack(columns=columns, parity_columns=parity_columns)
    device = stack.lower_layout
    stripe, chunks = whole_stripe(stack)
    lost = [device.member_slot(stripe, column) for column in range(min(parity_columns, columns - parity_columns))]
    for slot in lost:
        damage(stack, slot, 3)

    before = stack.status()
    for slot in lost:
        assert read_member(stack, slot) == chunks[slot], f"slot {slot}"
    status = stack.status()
    assert grew(before, status, "rebuilt", "rebuild_failed") == (len(lost), 0), status
    for slot in lost:
        assert stack.lower.read(device.slot_sector(slot), DATA_SECTORS) == chunks[slot], f"slot {slot} in place"


def test_erasures_are_counted_per_sector(stack):
    """With m = 2, two members lost at one offset and two others at another: each offset is within the parity
    (D42, point 2), though four members of the stripe are damaged."""
    device = stack.lower_layout
    stripe, chunks = whole_stripe(stack)
    slots = [device.member_slot(stripe, column) for column in range(4)]
    for slot, sector in zip(slots, (1, 1, 5, 5)):
        damage(stack, slot, sector)

    before = stack.status()
    for slot in slots:
        assert read_member(stack, slot) == chunks[slot], f"slot {slot}"
    assert grew(before, stack.status(), "rebuilt", "rebuild_failed") == (4, 0)


def test_more_erasures_at_one_offset_than_parities_fail_only_that_sector(stack):
    device = stack.lower_layout
    stripe, chunks = whole_stripe(stack)
    slots = [device.member_slot(stripe, column) for column in range(3)]
    for slot in slots:
        damage(stack, slot, 2)

    before = stack.status()
    with pytest.raises(OSError) as error:
        read_member(stack, slots[0])
    assert error.value.errno == errno.EIO
    assert grew(before, stack.status(), "rebuilt", "rebuild_failed") == (0, 1)
    for sector in (0, 1, 3, 7):
        assert read_member(stack, slots[0], sector, 1) == chunks[slots[0]][sector * SECTOR_SIZE :][:SECTOR_SIZE]


@pytest.mark.parametrize("parity", [0, 1])
def test_a_lost_parity_is_an_erasure_too(stack, parity):
    """A data member and a parity lost at one offset: the other parity rebuilds the member."""
    device = stack.lower_layout
    stripe, chunks = whole_stripe(stack)
    slot = device.member_slot(stripe, 4)
    damage(stack, slot, 6)
    damage(stack, device.member_slot(stripe, device.columns - device.parity_columns + parity), 6)

    before = stack.status()
    assert read_member(stack, slot) == chunks[slot]
    assert grew(before, stack.status(), "crc_mismatches", "rebuilt", "rebuild_failed") == (2, 1, 0)


def test_a_chunk_with_new_data_in_the_cache_is_rebuilt_after_its_write_back(stack):
    """A read of a damaged sector of a chunk with another sector dirty in the cache: the rebuild waits for its write
    back, as the parity on the device does not hold it until then."""
    device = stack.lower_layout
    stripe, chunks = whole_stripe(stack)
    slot = device.member_slot(stripe, 2)
    damage(stack, slot, 0)
    new = pattern("new", 1)
    stack.upper.write(device.logical(slot) + 7, new)

    before = stack.status()
    assert read_member(stack, slot, 0, 1) == chunks[slot][:SECTOR_SIZE]
    assert grew(before, stack.status(), "rebuilt", "rebuild_failed") == (1, 0)
    assert read_member(stack, slot, 7, 1) == new


def marked_stripe(stack, data):
    """Writes a stripe whole, then its member in column 0 again while the writes of its parity fail, with the data it
    held or new data: the stripe is marked for its resync. Returns the stripe, the member and its data."""
    device = stack.lower_layout
    stripe = device.slot(3 * DATA_SECTORS)
    write_whole_stripe(stack, stripe)
    slot = device.member_slot(stripe, 0)
    new = pattern(0 if data == "same" else "new", DATA_SECTORS)

    data_columns = device.columns - device.parity_columns
    fail_writes(stack, *(device.member_slot(stripe, column) for column in range(data_columns, device.columns)))
    try:
        stack.upper.write(device.logical(slot), new)
        wait_for_write_back()
    finally:
        fail_writes(stack)
    assert stack.status()["resync_pending"] == 1
    return stripe, slot, new


# On the smallest pools the metadata areas are crowded, so the worker syncs before it reads the old data, and that
# sync fails through dm-flakey before any parity is written.
@pytest.mark.normal_pools
@pytest.mark.parametrize("data", ["same", "new"])
def test_a_stripe_to_recompute_is_rebuilt_only_where_both_copies_of_the_crc_accept(faulty_stack, data):
    """D42, point 4: a member written back while the writes of the parity of its stripe fail: the stripe is marked
    for its resync. With new data its parity encodes the old data, which the trailing copy of the CRC still accepts
    until the next flush: the read of the member damaged fails, as the leading copy does not accept it. With the data
    it held its parity still encodes it, both copies accept it, and it is rebuilt."""
    stack = faulty_stack
    device = stack.lower_layout
    stripe, slot, new = marked_stripe(stack, data)
    assert stack.lower.read(device.slot_sector(slot), DATA_SECTORS) == new
    damage(stack, slot, 0)

    before = stack.status()
    if data == "same":
        assert read_member(stack, slot) == new
        assert grew(before, stack.status(), "rebuilt", "rebuild_failed") == (1, 0)
        assert stack.lower.read(device.slot_sector(slot), DATA_SECTORS) == new, "not in place"
    else:
        with pytest.raises(OSError) as error:
            read_member(stack, slot)
        assert error.value.errno == errno.EIO
        assert grew(before, stack.status(), "rebuilt", "rebuild_failed") == (0, 1)
    assert stack.status()["resync_pending"] == 1


# On the normal pools only, as above.
@pytest.mark.normal_pools
@pytest.mark.parametrize("data", ["same", "new"])
def test_a_resync_rebuilds_a_member_only_where_both_copies_of_the_crc_accept(faulty_stack, data):
    """D42, point 4: the stripe is marked as above, and the resync of the next flush reads the member damaged. With
    the data it held its parity still encodes it, both copies accept it: it is rebuilt, written in place, and the
    stripe recomputed. With new data the value solved is the old data, which only the trailing copy accepts: the
    parity is left stale, and the stripe stays marked."""
    stack = faulty_stack
    device = stack.lower_layout
    stripe, slot, new = marked_stripe(stack, data)
    damage(stack, slot, 0)

    before = stack.status()
    stack.upper.flush_settled()
    status = stack.status()
    if data == "same":
        assert grew(before, status, "rebuilt", "stale_stripes") == (1, 0), status
        assert status["resync_pending"] == 0, status
        assert stack.lower.read(device.slot_sector(slot), DATA_SECTORS) == new, "not in place"
        LowerView(stack.lower, device).check_stripe(stripe)
    else:
        assert grew(before, status, "rebuilt", "stale_stripes") == (0, 1), status
        assert status["resync_pending"] == 1, status


# On the normal pools only, as above.
@pytest.mark.normal_pools
@pytest.mark.parametrize("by", ["read", "resync"])
def test_a_stale_parity_that_passes_its_crc_is_passed_over(faulty_stack, by):
    """A member written with new data while the writes of the first parity of its stripe fail: the stripe is marked,
    the second parity encodes the new data, and the first still the old, which its trailing copy of the CRC accepts.
    Another member damaged is solved with the first parity, which gives a value its CRC rejects, then with the second,
    which gives the right one: by a read before the resync, or by the resync of the flush, which then recomputes the
    stripe. The model tries every choice of the parities too."""
    stack = faulty_stack
    device = stack.lower_layout
    stripe = device.slot(3 * DATA_SECTORS)
    data_columns = device.columns - device.parity_columns
    write_whole_stripe(stack, stripe)
    chunks = {device.member_slot(stripe, column): pattern(column, DATA_SECTORS) for column in range(data_columns)}
    written = device.member_slot(stripe, 0)
    chunks[written] = pattern("new", DATA_SECTORS)

    fail_writes(stack, device.member_slot(stripe, data_columns))
    try:
        stack.upper.write(device.logical(written), chunks[written])
        wait_for_write_back()
    finally:
        fail_writes(stack)
    assert stack.status()["resync_pending"] == 1
    assert parity_on_device(stack, stripe)[1] == parity_of(device, stripe, chunks)[1], "the second parity is not new"
    assert parity_on_device(stack, stripe)[0] != parity_of(device, stripe, chunks)[0], "the first parity is not stale"
    lost = device.member_slot(stripe, 1)
    damage(stack, lost, 3)

    before = stack.status()
    if by == "read":
        assert read_member(stack, lost) == chunks[lost]
    stack.upper.flush_settled()
    status = stack.status()
    assert grew(before, status, "rebuilt", "rebuild_failed", "stale_stripes") == (1, 0, 0), status
    assert status["resync_pending"] == 0, status
    assert stack.lower.read(device.slot_sector(lost), DATA_SECTORS) == chunks[lost], "not in place"
    assert parity_on_device(stack, stripe) == parity_of(device, stripe, chunks)


@pytest.mark.parametrize("trailing", ["read", "lost"])
def test_a_stripe_to_recompute_does_not_rebuild_a_chunk_with_a_copy_of_its_crc_lost(trailing):
    """D42, point 4: the stripe is marked as the writes of its last parity fail in dm-dust, and stays marked through the
    suspend that has the driver read the metadata again, its trailing copy of the chunk failing to read if lost. The
    member was written with the data it held, so its parity encodes it: with both copies it is rebuilt, with one the
    copy left cannot show that the other agrees, and the read fails until the scrub."""
    stack = FaultyStack()
    try:
        sectors = stack.lower_sectors
        device = layout(sectors)
        stripe = device.group_slots() + STRIPE
        data = {}
        for column in range(device.columns - device.parity_columns):
            member = device.member_slot(stripe, column)
            data[member] = pattern(f"marked {column}", DATA_SECTORS)
            stack.upper.write(device.logical(member), data[member])
        stack.upper.flush_settled()
        slot = device.member_slot(stripe, 0)
        stack.fail(device.slot_sector(device.member_slot(stripe, device.columns - 1)), writes=100)

        stack.upper.write(device.logical(slot), data[slot])
        wait_for_write_back()
        assert device_status()["resync_pending"] == 1
        if trailing == "lost":
            stack.fail(metadata_sectors(device.logical(slot), sectors)[1], writes=100)
        drop_metadata()
        assert device_status()["resync_pending"] == 1, "the resync of the suspend went through"
        lower = BlockDevice(stack.lower)
        try:
            lower.flip_bit(device.slot_sector(slot) + 3, byte=100, bit=3)

            before = device_status()
            if trailing == "read":
                assert stack.upper.read(device.logical(slot), DATA_SECTORS) == data[slot]
                assert grew(before, device_status(), "rebuilt", "rebuild_failed") == (1, 0)
                assert lower.read(device.slot_sector(slot), DATA_SECTORS) == data[slot], "not in place"
            else:
                with pytest.raises(OSError) as error:
                    stack.upper.read(device.logical(slot), DATA_SECTORS)
                assert error.value.errno == errno.EIO
                assert grew(before, device_status(), "rebuilt", "rebuild_failed") == (0, 1)
        finally:
            lower.close()
    finally:
        stack.remove()

# On the smallest pools the metadata areas are crowded, so the worker syncs before the rebuild, and the chunk is no
# longer written back since the last sync.
@pytest.mark.normal_pools
@pytest.mark.parametrize("trailing", ["kept", "lost"])
def test_a_member_written_back_since_the_sync_is_rebuilt_by_its_leading_copy(trailing):
    """D42, point 4: a member written with new data while the writes of the last parity of its stripe fail in dm-dust:
    the stripe is marked, and the first parity encodes the new data, which only the leading copy of the CRC accepts,
    the trailing one still the data before. The member was written back since the last sync, so the leading copy
    holds the CRC of what the device holds, and the member damaged is rebuilt by it. So too with the trailing copy
    lost, as its block failed to write at the sync before: the copy left is the leading one."""
    stack = FaultyStack()
    try:
        sectors = stack.lower_sectors
        device = layout(sectors)
        stripe = device.group_slots() + STRIPE
        data = {}
        for column in range(4):
            member = device.member_slot(stripe, column)
            data[member] = pattern(f"fresh {column}", DATA_SECTORS)
            stack.upper.write(device.logical(member), data[member])
        stack.upper.flush_settled()
        slot = device.member_slot(stripe, 0)
        if trailing == "lost":
            stack.fail(metadata_sectors(device.logical(slot), sectors)[1], writes=100)
            data[slot] = pattern("fresh before", DATA_SECTORS)
            stack.upper.write(device.logical(slot), data[slot])
            stack.upper.flush_settled()
            assert device_status()["trail_errors"] > 0, "the trailing copy did not fail to write"
        stack.fail(device.slot_sector(device.member_slot(stripe, device.columns - 1)), writes=100)

        data[slot] = pattern("fresh new", DATA_SECTORS)
        stack.upper.write(device.logical(slot), data[slot])
        wait_for_write_back()
        assert device_status()["resync_pending"] == 1
        lower = BlockDevice(stack.lower)
        try:
            assert lower.read(device.slot_sector(slot), DATA_SECTORS) == data[slot]
            lower.flip_bit(device.slot_sector(slot) + 3, byte=100, bit=3)

            before = device_status()
            assert stack.upper.read(device.logical(slot), DATA_SECTORS) == data[slot]
            assert grew(before, device_status(), "rebuilt", "rebuild_failed") == (1, 0)
            assert lower.read(device.slot_sector(slot), DATA_SECTORS) == data[slot], "not in place"
        finally:
            lower.close()
    finally:
        stack.remove()


def damage_deferred_stripe(held, columns):
    """Defers the members in column 0 of A and B, the catch-up of A held and that of B behind it, and damages sector
    3 of the members of B in columns; returns their slots and the data of the stripes as it is to be. The read that
    follows goes before the catch-up of B, as the worker serves the reads to rebuild first."""
    stack, device = held.stack, held.device
    new = held.defer_both()
    slots = [device.member_slot(held.b, column) for column in columns]
    for slot in slots:
        damage(stack, slot, 3)
    assert stack.status()["deferred_stripes"] == 2, "the catch-up was not held while the test damaged the members"
    return slots, new


@pytest.mark.parametrize("lost", [1, 2])
def test_a_member_not_deferred_has_the_deferred_ones_among_its_unknowns(held, lost):
    """D42, point 3: the parity on the device of a stripe with a deferred member encodes its old data, so a member
    not deferred is solved with it among the unknowns: alone at m = 2 it is rebuilt, with one more lost at its offset
    the three unknowns are more than the parities, the strict protection m - D."""
    stack, device = held.stack, held.device
    slots, new = damage_deferred_stripe(held, range(1, 1 + lost))

    before = stack.status()
    if lost == 1:
        assert read_member(stack, slots[0]) == new[slots[0]]
        assert grew(before, stack.status(), "rebuilt", "rebuild_failed") == (1, 0)
        assert stack.lower.read(device.slot_sector(slots[0]), DATA_SECTORS) == new[slots[0]], "not in place"
    else:
        with pytest.raises(OSError) as error:
            read_member(stack, slots[0])
        assert error.value.errno == errno.EIO
        assert grew(before, stack.status(), "rebuilt", "rebuild_failed") == (0, 1)


def test_a_deferred_member_is_rebuilt_from_the_parity_of_new_data(held):
    """D42, point 3: the parity of new data in RAM encodes the deferred members alone, so the deferred member of B is
    rebuilt from it with two members not deferred lost at its offset too, beyond the strict protection m - D, and
    written in place."""
    stack, device = held.stack, held.device
    slots, new = damage_deferred_stripe(held, range(3))

    before = stack.status()
    assert read_member(stack, slots[0]) == new[slots[0]]
    assert grew(before, stack.status(), "rebuilt", "rebuild_failed") == (1, 0)
    assert stack.lower.read(device.slot_sector(slots[0]), DATA_SECTORS) == new[slots[0]], "not in place"


@pytest.mark.parametrize("by", ["read", "resync"])
def test_a_member_is_rebuilt_once_a_deferred_one_of_its_stripe_is_discarded(held, by):
    """The deferred member of B is discarded while its catch-up waits, and another member is damaged: the parity on
    the device still encodes the data of the discarded one from before it was deferred, which the parity of new data,
    kept until the resync, tells. So the damaged one is solved with it among the unknowns, by a read that comes before
    the resync or by the resync itself, and B gets the parity of its data with zeros for the discarded one."""
    stack, device = held.stack, held.device
    before = stack.status()
    slots, new = damage_deferred_stripe(held, [1])
    gone = device.member_slot(held.b, 0)
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        # The worker waits in the catch-up of A, then takes the discard and, in the same pass, the read to rebuild
        discard = pool.submit(stack.upper.discard, device.logical(gone), DATA_SECTORS)
        while stack.status()["discards"] == before["discards"]:
            time.sleep(0.01)
        if by == "read":
            assert read_member(stack, slots[0]) == new[slots[0]]
        discard.result()
    new[gone] = bytes(DATA_SECTORS * SECTOR_SIZE)

    wait_for_catch_up()
    stack.upper.flush_settled()
    status = stack.status()
    assert grew(before, status, "rebuilt", "rebuild_failed", "stale_stripes") == (1, 0, 0), status
    assert status["resync_pending"] == 0, status
    assert stack.lower.read(device.slot_sector(slots[0]), DATA_SECTORS) == new[slots[0]], "not in place"
    assert read_member(stack, gone) == new[gone]
    assert parity_on_device(stack, held.b) == parity_of(device, held.b, new)


def test_a_catch_up_rebuilds_a_member_not_deferred_and_writes_it_in_place(held):
    """D42, point 4: the catch-up of B reads its members not deferred, and one fails its CRC: it is solved from the
    parity on the device with the deferred member among the unknowns, within the strict protection m - D, written in
    place before the parity is computed, and B is caught up, not stuck. Beyond m - D it is stuck, see test_defer."""
    stack, device = held.stack, held.device
    before = stack.status()
    slots, new = damage_deferred_stripe(held, [1])

    status = wait_for_catch_up()
    assert grew(before, status, "catch_ups", "rebuilt", "stale_stripes") == (2, 1, 0), status
    assert stack.lower.read(device.slot_sector(slots[0]), DATA_SECTORS) == new[slots[0]], "not in place"
    stack.upper.flush_settled()
    assert stack.status()["resync_pending"] == 0
    assert parity_on_device(stack, held.b) == parity_of(device, held.b, new)


# The members of a stripe of 4 + 2 the next test discards: one, damaged below too, so that only the second try, with
# it among the unknowns, rebuilds; two, three unknowns then, so that only the third try, with their data below, does;
# two, the first written again since the last flush, which only the leading copy of its CRC accepts. On the smallest
# pools the metadata areas are crowded, and the syncs before the rebuild put the tombstone in both copies of the CRCs
# of the discarded members, so their data below is taken unchecked: with two of them, one damaged below, the third try
# takes the wrong data, and the fourth has three unknowns for two parities, so the rebuild fails there (D44, its limits).
DISCARDS = {"one": 1, "two": 2, "rewritten": 2, "two-damaged": 2}


@pytest.mark.parametrize("discarded", [pytest.param(name, marks=pytest.mark.normal_pools) if name == "two-damaged"
                                       else name for name in DISCARDS])
@pytest.mark.parametrize("by", ["read", "resync"])
def test_a_member_is_rebuilt_with_the_discarded_ones_its_parity_still_encodes(make_stack, by, discarded):
    """D44: members of a stripe discarded and another damaged: until the resync the parity on the device encodes the
    data of the discarded ones, so the first try, with them as zeros, fails, and a later one rebuilds the damaged
    member, by a read before the resync or by the resync of the flush, which then gives the stripe the parity of its
    data with zeros for the discarded ones. Their data below is no error, read or not. With two discarded and one of
    them damaged below too, the third try has it among the unknowns and the other with its data below."""
    stack = make_stack(columns=6, parity_columns=2)
    device = stack.lower_layout
    stripe, chunks = whole_stripe(stack)
    slot = device.member_slot(stripe, 0)
    gone = [device.member_slot(stripe, column) for column in range(1, 1 + DISCARDS[discarded])]
    if discarded == "rewritten":
        stack.upper.write(device.logical(gone[0]), pattern("rewritten", DATA_SECTORS))
        wait_for_write_back()
    before = stack.status()
    for member in gone:
        stack.upper.discard(device.logical(member), DATA_SECTORS)
        chunks[member] = bytes(DATA_SECTORS * SECTOR_SIZE)
    if discarded in ("one", "two-damaged"):
        damage(stack, gone[0], 3)
    damage(stack, slot, 3)
    assert stack.status()["resync_pending"] == 1

    if by == "read":
        assert read_member(stack, slot) == chunks[slot]
    stack.upper.flush_settled()
    status = stack.status()
    assert grew(before, status, "rebuilt", "rebuild_failed", "stale_stripes", "read_errors") == (1, 0, 0, 0), status
    assert status["resync_pending"] == 0, status
    assert stack.lower.read(device.slot_sector(slot), DATA_SECTORS) == chunks[slot], "not in place"
    assert parity_on_device(stack, stripe) == parity_of(device, stripe, chunks)


@pytest.mark.parametrize("below", ["intact", "damaged", "unreadable"])
def test_a_discarded_member_is_read_quietly(below):
    """D44: a stripe of 30 + 2 with four members written, one damaged and one discarded: the second try has the 26
    never written among the unknowns too, so only the third one may rebuild, with their CRCs zeros as zeros and the
    discarded one by its entry: known with its data below, or an unknown where it is damaged or unreadable, as the
    two parities suffice for it and the member read. On the smallest pools a sync of crowded areas puts the tombstone
    there first: the discarded member is known unchecked then, and where it is damaged the fourth try has it among the
    unknowns. Either way the discarded member counts for no error: only the CRC of the member read failed."""
    stack = FaultyStack()
    try:
        device = layout(stack.lower_sectors)
        stripe = device.group_slots() + STRIPE
        data = {}
        for column in range(4):
            member = device.member_slot(stripe, column)
            data[member] = pattern(f"quiet {column}", DATA_SECTORS)
            stack.upper.write(device.logical(member), data[member])
        stack.upper.flush_settled()
        slot = device.member_slot(stripe, 0)
        gone = device.member_slot(stripe, 1)
        stack.upper.discard(device.logical(gone), DATA_SECTORS)
        lower = BlockDevice(stack.lower)
        try:
            lower.flip_bit(device.slot_sector(slot) + 3, byte=100, bit=3)
            if below == "damaged":
                lower.flip_bit(device.slot_sector(gone) + 3, byte=100, bit=3)
            if below == "unreadable":
                stack.fail(device.slot_sector(gone) + 3)

            before = device_status()
            assert stack.upper.read(device.logical(slot), DATA_SECTORS) == data[slot]
            assert lower.read(device.slot_sector(slot), DATA_SECTORS) == data[slot], "not in place"
            status = device_status()
            assert grew(before, status, "rebuilt", "rebuild_failed", "read_errors", "crc_mismatches") == (
                1, 0, 0, 1), status
        finally:
            lower.close()
    finally:
        stack.remove()


TOMB = [TOMBSTONE] * DATA_SECTORS
ZEROS = [0] * DATA_SECTORS


def barrier(stack):
    """Writes back a chunk of group 0 twice, the second time after the first: the worker syncs before the second
    write back, a barrier, or before either if the metadata areas are crowded."""
    before = device_status()
    for seed in ("barrier 1", "barrier 2"):
        stack.upper.write(0, pattern(seed, DATA_SECTORS))
        wait_for_write_back()
    assert grew(before, device_status(), "barriers", "crowded_flushes") != (0, 0), "no sync"


def crowd(stack, device):
    """Writes a chunk in each data region of group 0 at once, more regions than half the metadata areas: their write
    backs pin the areas, and the worker syncs once too many are busy."""
    before = device_status()["crowded_flushes"]
    for region in range(device.column_regions * (device.columns - device.parity_columns)):
        stack.upper.write(device.logical(region * device.region_chunks), pattern(f"crowd {region}", DATA_SECTORS))
    wait_for_write_back()
    assert device_status()["crowded_flushes"] > before, "no sync of crowded metadata areas"


def crash(stack):
    """Removes the driver while the writes of the lower device fail, so that nothing since the last sync lands, as at
    a crash, and puts it back: the stripes of the log are recomputed at its first resume."""
    stack.load(f"flakey {stack.lower} 0 0 1 1 error_writes")
    try:
        stack.upper.close()
        dmsetup_remove(UPPER_NAME)
    finally:
        stack.load(f"linear {stack.lower} 0")
    create_dcorr(f"/dev/mapper/{FAULTY_NAME}", stack.lower_sectors, format=False)
    stack.upper = BlockDevice(f"/dev/mapper/{UPPER_NAME}")


@pytest.mark.parametrize("discarded", ["two", "one-damaged"])
@pytest.mark.parametrize("sync", ["barrier", "crowded", "crash"])
def test_a_sync_before_the_resync_leaves_a_tombstone_the_rebuild_takes(sync, discarded):
    """D44: a stripe of 30 + 2 with four members written, members discarded and another damaged. A sync before the
    resync, a barrier or one of crowded metadata areas, makes the clear durable and puts the tombstone in both copies of
    the entries of the discarded members, not zeros, as the parity on the device still encodes their data; it stays
    there after a crash too. With two discarded, three unknowns for two parities unless their data below is taken, so
    the third try takes it unchecked; with one, damaged below too, the third try takes wrong data, and the fourth has
    it among the unknowns. The damaged member is rebuilt and written in place, by a read, or after the crash by the
    resync of the first resume. Once the stripe is recomputed, the next sync replaces the tombstones by zeros."""
    stack = FaultyStack()
    try:
        device = layout(stack.lower_sectors)
        stripe = device.group_slots() + STRIPE
        data = {}
        for column in range(4):
            member = device.member_slot(stripe, column)
            data[member] = pattern(f"tomb {column}", DATA_SECTORS)
            stack.upper.write(device.logical(member), data[member])
        stack.upper.flush_settled()
        slot = device.member_slot(stripe, 0)
        gone = [device.member_slot(stripe, column) for column in range(1, 3 if discarded == "two" else 2)]
        for member in gone:
            stack.upper.discard(device.logical(member), DATA_SECTORS)
        if sync == "crowded":
            crowd(stack, device)
        else:
            barrier(stack)
        lower = BlockDevice(stack.lower)
        try:
            for member in gone:
                assert slot_entries(lower, device, member) == (TOMB, TOMB), f"no tombstone in slot {member}"
            lower.flip_bit(device.slot_sector(slot) + 3, byte=100, bit=3)
            if discarded == "one-damaged":
                lower.flip_bit(device.slot_sector(gone[0]) + 3, byte=100, bit=3)

            before = device_status()
            if sync == "crash":
                crash(stack)
                status = wait_for_resync()
                assert (status["rebuilt"], status["rebuild_failed"]) == (1, 0), status
            else:
                assert stack.upper.read(device.logical(slot), DATA_SECTORS) == data[slot]
                assert grew(before, device_status(), "rebuilt", "rebuild_failed") == (1, 0)
            assert lower.read(device.slot_sector(slot), DATA_SECTORS) == data[slot], "not in place"

            stack.upper.flush_settled()
            status = device_status()
            assert (status["resync_pending"], status["stale_stripes"]) == (0, 0), status
            for member in gone:
                assert slot_entries(lower, device, member) == (ZEROS, ZEROS), f"the tombstone stayed in slot {member}"
        finally:
            lower.close()
    finally:
        stack.remove()


def test_the_tombstones_go_once_the_stripe_has_no_data_left(make_stack):
    """D44: three members of a stripe of 4 + 2 discarded and a barrier: their entries hold the tombstone, as the
    stripe is not recomputed. Then the last member is discarded too: the resync of the flush has nothing to read and
    only clears the bits of the parity slots, and its sync puts zeros in the entries of all four, as the parity of a
    stripe with no data left never rebuilds anything."""
    stack = make_stack(columns=6, parity_columns=2)
    device = stack.lower_layout
    stripe, _ = whole_stripe(stack)
    members = [device.member_slot(stripe, column) for column in range(4)]
    for member in members[1:]:
        stack.upper.discard(device.logical(member), DATA_SECTORS)
    barrier(stack)
    for member in members[1:]:
        assert slot_entries(stack.lower, device, member) == (TOMB, TOMB), f"slot {member}"

    stack.upper.discard(device.logical(members[0]), DATA_SECTORS)
    stack.upper.flush_settled()
    assert stack.status()["resync_pending"] == 0
    for member in members:
        assert slot_entries(stack.lower, device, member) == (ZEROS, ZEROS), f"slot {member}"


def test_a_deferred_member_has_a_deferred_one_discarded_among_its_unknowns(held):
    """D44: with D = 2 two members of B are deferred, and one of them discarded while the catch-up of A holds the
    worker: the parity of new data, kept until the resync, still encodes its data, so it is an unknown there, not
    zeros, and the other one, damaged, is rebuilt from it and written in place."""
    stack, device = held.stack, held.device
    message("defer_parity", 2)
    before = stack.status()
    new = dict(held.old)
    slot = device.member_slot(held.b, 0)
    gone = device.member_slot(held.b, 1)
    for member, seed in ((device.member_slot(held.a, 0), "new A"), (slot, "new B 0"), (gone, "new B 1")):
        new[member] = pattern(seed, DATA_SECTORS)
        write_member(stack, member, new[member])
    stack.upper.flush()
    assert stack.status()["deferred_stripes"] == 2, "the catch-up was not held while the test wrote"
    assert grew(before, stack.status(), "deferred_chunks") == (3,)

    damage(stack, slot, 3)
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        # The worker waits in the catch-up of A, then takes the discard and, in the same pass, the read to rebuild,
        # before the resync of B that the discard marks
        discard = pool.submit(stack.upper.discard, device.logical(gone), DATA_SECTORS)
        while stack.status()["discards"] == before["discards"]:
            time.sleep(0.01)
        assert read_member(stack, slot) == new[slot]
        discard.result()
    new[gone] = bytes(DATA_SECTORS * SECTOR_SIZE)
    assert grew(before, stack.status(), "rebuilt", "rebuild_failed") == (1, 0)
    assert stack.lower.read(device.slot_sector(slot), DATA_SECTORS) == new[slot], "not in place"

    stack.upper.flush_settled()
    wait_for_catch_up()
    status = stack.status()
    assert grew(before, status, "stale_stripes") == (0,), status
    assert status["resync_pending"] == 0, status
    assert parity_on_device(stack, held.b) == parity_of(device, held.b, new)
