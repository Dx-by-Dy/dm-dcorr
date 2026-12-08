"""The rebuild at a read (D42): a data member that fails its CRC is rebuilt from the other members of its stripe and
its parity, given to the read and written in place.

A read with an erasure goes to the worker, which reads every member of the stripe again once nothing is in flight on
it, solves the code for the sectors of the read that fail, at each offset in the chunk apart, and takes a value only
if a copy of the CRC of the chunk accepts it. Up to m members may be lost at each offset, a lost parity counted among
them. In a stripe with deferred members a member not deferred has them among its unknowns, and a deferred one is solved
from the parity of new data. A stripe marked for its resync is not rebuilt yet: its parity may be behind its data.

The stripes are in group 1, which udev does not read when the device comes, so that only the tests read them. The
members are damaged on the lower device behind the driver; the reads of dm-dust that fail are in test_lower_errors.
"""

import errno

import pytest

from conftest import wait_for_write_back
from harness import DATA_SECTORS, SECTOR_SIZE, pattern
from test_defer import held, write_stripe  # noqa: F401 - held is a fixture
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


# On the smallest pools the metadata areas are crowded, so the worker syncs before it reads the old data, and that
# sync fails through dm-flakey before any parity is written.
@pytest.mark.normal_pools
def test_a_stripe_whose_parity_is_behind_its_data_is_not_rebuilt(faulty_stack):
    """A member written back while the writes of the parity of its stripe fail: the stripe is marked for its resync,
    its parity encodes the old data, and until the next flush the trailing copy of the CRC still accepts the old data.
    A value rebuilt from that parity would be the old data and pass (D42, point 4): the read of the member damaged
    then fails."""
    stack = faulty_stack
    device = stack.lower_layout
    stripe = device.slot(3 * DATA_SECTORS)
    write_whole_stripe(stack, stripe)
    slot = device.member_slot(stripe, 0)
    new = pattern("new", DATA_SECTORS)

    fail_writes(stack, *(device.member_slot(stripe, column) for column in range(device.columns - device.parity_columns, device.columns)))
    try:
        stack.upper.write(device.logical(slot), new)
        wait_for_write_back()
    finally:
        fail_writes(stack)
    assert stack.status()["resync_pending"] == 1
    assert stack.lower.read(device.slot_sector(slot), DATA_SECTORS) == new
    damage(stack, slot, 0)

    before = stack.status()
    with pytest.raises(OSError) as error:
        read_member(stack, slot)
    assert error.value.errno == errno.EIO
    assert grew(before, stack.status(), "rebuilt", "rebuild_failed") == (0, 1)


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
