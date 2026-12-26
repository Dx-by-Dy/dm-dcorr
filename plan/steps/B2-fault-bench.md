# B2. A bench of faults, and what exists beside it

To come. The user, 2026-12-25: an extensive bench over our emulated drive, with losses and several faults at once, and the behaviour compared
with the systems that exist. Only written down; its plan and its open questions are presented before its start.

## What it is to show

What each system gives back when the drive under it loses, damages and refuses, by the same histories for all: the data, an error, or wrong data with
no error, and whether its protection comes back by itself, after what, and at which price. [RESEARCH](../../docs/en/RESEARCH.md#comparison-of-the-ways-on-one-drive)
compares them by what their documents say; this is by what they do.

## What is there for it

- The [emulated drive](../../docs/en/TESTS.md#how-a-test-runs), `tests/drive.py`: a block device of the kernel served by the test, so any system can lie on it, with its partitions too. It loses a write, refuses one that lands or not, drops the cache at a refused flush, loses its power at any
  request and keeps its cache over a restart of the host. To add: a write that lands elsewhere, a flush that lies, the whole cache lost with nothing told, a sector that does not read, damage at rest; the models have them all.
- The [enumeration of faults](K10i-fault-enumeration.md), every outcome of an alphabet at every request of a short scenario, with a checker of what was promised; and what [faults in the recovery and under load](K10i-enumeration-more.md) adds to it. The engine knows the driver today: what it needs of a system is to be set up, written, read, repaired and started again after a crash.

## The systems

On one drive, by default as their documents say, and as strict as they can be set:

- `dm-integrity` alone, with its journal, its bitmap and neither;
- md RAID 1, 5 and 6 over partitions with `dm-integrity` under each image, with a journal or a write-intent bitmap and without, and LVM RAID with `--raidintegrity`;
- btrfs with data and metadata in `DUP`, ZFS with `copies=2` and RAID-Z over partitions, bcachefs with two replicas;
- the driver at 30 + 2, at each of [its levels](K10j-reliability-levels.md); and a bare file system, as the floor.

## The faults

By the table of [the faults by the path of a request](K10i-fault-matrix.md#agreed). One, two of one cause, two of two causes, and more, each with a crash and without, by the kinds of [D49](../../docs/en/DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands); at the writes, amid the recovery and under load; short scenarios whole, long ones at random with the seed kept.

## Open questions

- What is alike between a block device and a file system: proposed, a block or a file a flush has acknowledged is read back right, or gives an error; never wrong without one. A file system that does not mount any more counts as everything lost.
- Whether each system is judged by its own promises too, beside ours: one that promises nothing at a lying flush breaks no promise there.
- RAID over several drives protects from the loss of a whole one, which the driver does not: beside it or left out.
- The order: after the driver has the protocol and the [faults in the recovery](K10i-enumeration-more.md), as it uses their engine; before or after the [first baseline](B1-baseline.md), which sets up the same systems for their speed. Proposed: the two together, the setups once.
- How much of it, on which machine: every system in a VM, on the farm; not estimated yet.

## Its result

A table by system and by fault, with what each gave, its version, and a script for each cell that shows it again: into RESEARCH, and for the [site and the outside experts](T7-site.md), where it says more than the models do. Written as it came out, also where another system does better.
