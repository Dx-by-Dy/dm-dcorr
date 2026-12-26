# Requirements

What the driver gives its user, each requirement in one place. A requirement says what the user gets, not how the
driver does it; how is in its mechanisms, which it links to with its decisions and its tests. The terms are in the
[glossary](ARCHITECTURE.md#glossary).

A requirement keeps its number for good: FR for what the driver does, Q for a quality of how it does it. One taken
back keeps its number, marked as such. The state is one of:

- **Done**: it holds, within its limits, and its tests check it;
- **Partly**: it holds in part, the rest named in its limits with the stage that does it;
- **Planned**: the stage of [TODO.md](TODO.md#stages) that does it.

| Number | Requirement | State |
| --- | --- | --- |
| [FR1](#fr1-damaged-data-is-never-given-as-good) | Damaged data is never given as good | Done |
| [FR2](#fr2-data-from-another-place-is-caught) | Data from another place is caught | Done |
| [FR3](#fr3-a-lost-write-is-caught) | A lost write is caught | Partly |
| [FR4](#fr4-a-place-never-written-reads-as-zeros) | A place never written reads as zeros | Done |
| [FR5](#fr5-damaged-data-is-rebuilt) | Damaged data is rebuilt | Done |
| [FR6](#fr6-a-chunk-is-rebuilt-whenever-what-the-driver-trusts-determines-it) | A chunk is rebuilt whenever what the driver trusts determines it | Partly |
| [FR7](#fr7-what-cannot-be-rebuilt-fails-only-where-it-lies) | What cannot be rebuilt fails only where it lies | Done |
| [FR8](#fr8-damage-nobody-reads-is-found) | Damage nobody reads is found | Planned: correction |
| [FR9](#fr9-damaged-metadata-is-repaired-from-a-copy) | Damaged metadata is repaired from a copy | Partly |
| [FR10](#fr10-after-a-crash-each-sector-reads-old-or-new) | After a crash each sector reads old or new | Partly |
| [FR11](#fr11-a-crash-leaves-no-protection-wrong) | A crash leaves no protection wrong | Done |
| [FR12](#fr12-a-failure-in-one-place-does-not-stop-the-device) | A failure in one place does not stop the device | Done |
| [FR13](#fr13-a-write-the-drive-refuses-is-not-lost-while-the-device-runs) | A write the drive refuses is not lost while the device runs | Partly |
| [FR14](#fr14-what-a-filesystem-relies-on-holds) | What a filesystem relies on holds | Done |
| [FR15](#fr15-the-capacity-grows-with-the-lower-device) | The capacity grows with the lower device | Planned: 2 |
| [FR16](#fr16-lower-devices-with-logical-blocks-of-512-bytes-and-of-4-kib) | Lower devices with logical blocks of 512 bytes and of 4 KiB | Done |
| [FR17](#fr17-ssds-and-hdds-each-as-suits-it) | SSDs and HDDs, each as suits it | Partly |
| [FR18](#fr18-the-user-chooses-between-capacity-protection-and-speed) | The user chooses between capacity, protection and speed | Done |
| [FR19](#fr19-no-work-done-twice) | No work done twice | Planned: 2 |
| [FR20](#fr20-the-driver-is-observable) | The driver is observable | Partly |
| [FR21](#fr21-the-user-learns-of-a-failing-drive-and-why) | The user learns of a failing drive, and why | Planned: 6, 7 |
| [FR22](#fr22-the-configuration-is-measured-for-attestation) | The configuration is measured for attestation | Planned: 6 |
| [FR23](#fr23-no-user-data-is-destroyed-without-consent) | No user data is destroyed without consent | Partly |
| [FR24](#fr24-the-device-survives-a-reboot-and-an-update-of-the-kernel) | The device survives a reboot and an update of the kernel | Planned: 7 |
| [FR25](#fr25-a-filesystem-in-use-moves-onto-the-driver-and-back) | A filesystem in use moves onto the driver and back | Planned: 7 |
| [FR26](#fr26-the-data-reads-without-the-module) | The data reads without the module | Planned: 7 |
| [Q1](#q1-speed) | Speed | Partly |
| [Q2](#q2-memory-known-in-advance) | Memory known in advance | Done |
| [Q3](#q3-every-request-completes) | Every request completes | Done |
| [Q4](#q4-the-promises-hold-whatever-happens) | The promises hold whatever happens | Partly |

What the driver does not protect from is [below](#what-the-driver-does-not-protect-from), and so are [what becomes of
each failure](#what-becomes-of-each-failure) and [the states in which data is lost all the
same](#where-data-is-lost-all-the-same).

## Detection

### FR1. Damaged data is never given as good

Nothing that changed on the drive after the driver wrote it is given to a read as good data: everything read from
the drive is checked first, and what fails is rebuilt or fails the read.

- **State:** Done.
- **Limits:** data changed in the memory of the host, see [below](#what-the-driver-does-not-protect-from); two
  values with one CRC64, about one chance in 2⁶⁴.
- **Mechanisms:** [Read path](ARCHITECTURE.md#read-path), [Rebuild](ARCHITECTURE.md#rebuild).
- **Decisions:** [D5](DECISIONS.md#d5-a-write-cut-short-by-a-crash-two-crcs),
  [D14](DECISIONS.md#d14-the-crc-stays-per-512-byte-sector).
- **Tests:** [`test_corruption.py`](../../tests/test_corruption.py), [`test_data.py`](../../tests/test_data.py).

### FR2. Data from another place is caught

Data that is not that of its place on this device, as written to another place by the drive, copied from another
device or read back as zeros, is caught as damage.

- **State:** Done.
- **Limits:** a write that lands on another sector passes there if its data equals that of the sector hit.
- **Mechanisms:** [Read path](ARCHITECTURE.md#read-path).
- **Decisions:** [D19](DECISIONS.md#d19-the-seed-salt-logical-sector-data).
- **Tests:** [`test_corruption.py`](../../tests/test_corruption.py).

### FR3. A lost write is caught

A write the drive acknowledged and did not keep is caught when its place is read, and rebuilt.

- **State:** Partly.
- **Limits:** not when both copies of its metadata are lost with it; not after a crash between its write back and the
  sync after it, which leaves the old CRC in the trailing copy and forgets that the leading one is the newer, see
  [Integrity and durability](TODO.md#integrity-and-durability). Those found by nobody's read wait for [FR8](#fr8-damage-nobody-reads-is-found).
- **Mechanisms:** [Synchronization](ARCHITECTURE.md#synchronization), [Rebuild](ARCHITECTURE.md#rebuild).
- **Decisions:** [D10](DECISIONS.md#d10-the-two-copies-of-the-metadata-are-the-two-crcs),
  [D42](DECISIONS.md#d42-the-rebuild-at-a-read), [D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only).
- **Tests:** [`test_lost_writes.py`](../../tests/test_lost_writes.py), [`test_fresh.py`](../../tests/test_fresh.py).

### FR4. A place never written reads as zeros

A place never written since the format, or discarded since, reads as zeros, without a read of the drive.

- **State:** Done.
- **Mechanisms:** [Bitmap of written chunks](ARCHITECTURE.md#bitmap-of-written-chunks),
  [Discard](ARCHITECTURE.md#discard).
- **Decisions:** [D18](DECISIONS.md#d18-a-bitmap-of-written-chunks),
  [D20](DECISIONS.md#d20-discard-through-the-bitmap).
- **Tests:** [`test_bitmap.py`](../../tests/test_bitmap.py), [`test_discard.py`](../../tests/test_discard.py).

## Correction

### FR5. Damaged data is rebuilt

Data damaged or unreadable on the drive is rebuilt from the redundancy of the device and given to the read, as long
as the damage stays within what the redundancy chosen at the format corrects. What is rebuilt is checked before it
is given, and put back in its place.

- **State:** Done.
- **Limits:** the places of [FR6](#fr6-a-chunk-is-rebuilt-whenever-what-the-driver-trusts-determines-it) where a
  rebuild fails though it could succeed.
- **Mechanisms:** [Parity](ARCHITECTURE.md#parity), [Rebuild](ARCHITECTURE.md#rebuild).
- **Decisions:** [D29](DECISIONS.md#d29-the-redundancy-is-chosen-at-the-format-k--m-both-per-device),
  [D38](DECISIONS.md#d38-the-code-reed-solomon-over-gf2⁸-with-a-cauchy-matrix),
  [D42](DECISIONS.md#d42-the-rebuild-at-a-read).
- **Tests:** [`test_rebuild.py`](../../tests/test_rebuild.py).

### FR6. A chunk is rebuilt whenever what the driver trusts determines it

A chunk is rebuilt whenever its data is determined by what the driver can trust: what reads and passes its CRC, the
parity of a stripe that the log of dirty stripes does not mark as possibly behind its data, and what the bitmap of
written chunks says holds no data. Each place where the rebuild fails all the same is named, with its reason.

- **State:** Partly.
- **Limits:** the places named in [Correction](TODO.md#correction), "A rebuild fails in places where the
  information it can trust is enough".
- **Mechanisms:** [Rebuild](ARCHITECTURE.md#rebuild).
- **Decisions:** [D42](DECISIONS.md#d42-the-rebuild-at-a-read),
  [D44](DECISIONS.md#d44-the-rebuild-with-a-discarded-member).
- **Tests:** [`test_rebuild.py`](../../tests/test_rebuild.py).

### FR7. What cannot be rebuilt fails only where it lies

Data that cannot be rebuilt fails only the reads that cover it, with an I/O error; every other place of the device
reads and writes on.

- **State:** Done.
- **Mechanisms:** [Read path](ARCHITECTURE.md#read-path), [Errors](ARCHITECTURE.md#errors).
- **Decisions:** [D22](DECISIONS.md#d22-errors-as-a-signal-counters-one-event-the-name-of-the-device).
- **Tests:** [`test_corruption.py`](../../tests/test_corruption.py),
  [`test_rebuild.py`](../../tests/test_rebuild.py).

### FR8. Damage nobody reads is found

Damage and lost writes are found and repaired where nothing reads them, before a second failure in the same
stripe makes them lost.

- **State:** Planned: the scrub, in the correction stage, see [Correction](TODO.md#correction).

### FR9. Damaged metadata is repaired from a copy

Metadata damaged in one copy is repaired from the other, as long as one lives.

- **State:** Partly.
- **Limits:** a damaged copy of the superblock is not repaired (stage 2); a copy of a block of the bitmap of written
  chunks or of a metadata block that failed to write is put right only by the next change of that block, see
  [Integrity and durability](TODO.md#integrity-and-durability).
- **Mechanisms:** [Regions and metadata](ARCHITECTURE.md#regions-and-metadata),
  [Metadata in RAM](ARCHITECTURE.md#metadata-in-ram), [Superblock](ARCHITECTURE.md#superblock).
- **Decisions:** [D10](DECISIONS.md#d10-the-two-copies-of-the-metadata-are-the-two-crcs),
  [D34](DECISIONS.md#d34-metadata-in-blocks-of-4-kib).
- **Tests:** [`test_metadata.py`](../../tests/test_metadata.py), [`test_bitmap.py`](../../tests/test_bitmap.py),
  [`test_superblock.py`](../../tests/test_superblock.py).

## Crash and power loss

### FR10. After a crash each sector reads old or new

After a crash or a power loss each sector reads back its old or its new data, never an error the driver made.

- **State:** Partly.
- **Limits:** a crash together with a lost metadata block of the other copy fails the chunks that were in flight; a
  crash in the ack window leaves a stale CRC accepted, see [Integrity and
  durability](TODO.md#integrity-and-durability). A chunk written for the first time, its write lost by the drive, may read
  an error after a crash before the ack of a flush ([143](FINDINGS.md)). A sector the drive was writing as the power went,
  or as it refused the write, and left neither old nor new, reads an error after the crash, though its parity is whole
  ([164](FINDINGS.md)).
- **Mechanisms:** [Contract with the layer above](ARCHITECTURE.md#contract-with-the-layer-above),
  [Flushes](ARCHITECTURE.md#flushes), [Synchronization](ARCHITECTURE.md#synchronization).
- **Decisions:** [D5](DECISIONS.md#d5-a-write-cut-short-by-a-crash-two-crcs),
  [D10](DECISIONS.md#d10-the-two-copies-of-the-metadata-are-the-two-crcs).
- **Tests:** [`test_crash.py`](../../tests/test_crash.py).

### FR11. A crash leaves no protection wrong

After a crash the protection of the device is whole again as soon as it starts: every stripe whose parity may not
match its data is known, and recomputed at once; until it is, a rebuild in it takes only a value the CRCs accept.

- **State:** Done.
- **Limits:** a stripe that cannot be recomputed, as more members fail than it has parity, stays stale until one of
  them is written; a rebuild in it fails with an I/O error, as with any damage beyond the redundancy.
- **Mechanisms:** [Log of dirty stripes](ARCHITECTURE.md#log-of-dirty-stripes), [Parity](ARCHITECTURE.md#parity),
  [Rebuild](ARCHITECTURE.md#rebuild).
- **Decisions:** [D32](DECISIONS.md#d32-the-write-hole-a-log-of-dirty-stripes),
  [D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log), [D42](DECISIONS.md#d42-the-rebuild-at-a-read).
- **Tests:** [`test_log.py`](../../tests/test_log.py), [`test_crash.py`](../../tests/test_crash.py).

## A failing drive

### FR12. A failure in one place does not stop the device

A drive that fails in one place leaves the rest of the device in use: everything else reads and writes on.

- **State:** Done.
- **Limits:** a metadata block that fails in both copies fails the chunks it describes; a block of the bitmap of
  written chunks invalid in both copies makes its range read only; a drive that hangs, see
  [below](#what-the-driver-does-not-protect-from).
- **Mechanisms:** [Errors](ARCHITECTURE.md#errors).
- **Decisions:** [D6](DECISIONS.md#d6-a-failed-write-back-stays-in-ram),
  [D22](DECISIONS.md#d22-errors-as-a-signal-counters-one-event-the-name-of-the-device).
- **Tests:** [`test_lower_errors.py`](../../tests/test_lower_errors.py),
  [`test_stress.py`](../../tests/test_stress.py).

### FR13. A write the drive refuses is not lost while the device runs

A write the drive refuses is kept and tried again while the device runs, and the layer above learns of the failure
no later than when that write should have become durable.

- **State:** Partly.
- **Limits:** a power loss before it is written loses it, as any write not yet durable; so does a reload whose suspend
  fails to write it, and the flushes of the next table succeed, see [Integrity and
  durability](TODO.md#integrity-and-durability).
- **Mechanisms:** [Errors](ARCHITECTURE.md#errors), [Cache](ARCHITECTURE.md#cache).
- **Decisions:** [D6](DECISIONS.md#d6-a-failed-write-back-stays-in-ram).
- **Tests:** [`test_lower_errors.py`](../../tests/test_lower_errors.py).

## An ordinary block device

### FR14. What a filesystem relies on holds

Everything a filesystem relies on in a block device holds, with the same guarantees: the order and the durability
of writes, discard and write zeroes. Filesystems run on the driver unchanged.

- **State:** Done.
- **Limits:** write zeroes only over a lower device that has it, see [Integrity and
  durability](TODO.md#integrity-and-durability).
- **Mechanisms:** [Contract with the layer above](ARCHITECTURE.md#contract-with-the-layer-above),
  [Write path](ARCHITECTURE.md#write-path), [Flushes](ARCHITECTURE.md#flushes), [Discard](ARCHITECTURE.md#discard).
- **Decisions:** [D2](DECISIONS.md#d2-device-mapper-splits-requests-at-chunk-boundaries),
  [D23](DECISIONS.md#d23-the-limits-of-the-lower-device-and-write-zeroes),
  [D43](DECISIONS.md#d43-discard-and-write-zeroes-with-parity).
- **Tests:** [`test_durability.py`](../../tests/test_durability.py), [`test_cache.py`](../../tests/test_cache.py),
  [`test_discard.py`](../../tests/test_discard.py), [`test_filesystem.py`](../../tests/test_filesystem.py),
  [`test_crash.py`](../../tests/test_crash.py).

### FR15. The capacity grows with the lower device

The capacity of the device can be made larger when its lower device grows.

- **State:** Planned: stage 2. Today the lower device must keep the size it had at the format, see [Integrity and
  durability](TODO.md#integrity-and-durability).

## Drives

### FR16. Lower devices with logical blocks of 512 bytes and of 4 KiB

Lower devices with logical blocks of 512 bytes and of 4 KiB are supported.

- **State:** Done.
- **Limits:** the whole suite runs over logical blocks of 512 bytes, `test_4k.py` alone over 4 KiB.
- **Decisions:** [D34](DECISIONS.md#d34-metadata-in-blocks-of-4-kib).
- **Tests:** [`test_4k.py`](../../tests/test_4k.py).

### FR17. SSDs and HDDs, each as suits it

SSDs and HDDs are supported: the driver knows which kind lies below and works as suits it. Drive-managed SMR disks
are supported, without a policy of their own.

- **State:** Partly: the driver works on both kinds alike; telling them apart is in stage 2, their policies in
  stage 4, see [Kinds of drives](TODO.md#kinds-of-drives).

## Settings

### FR18. The user chooses between capacity, protection and speed

The user chooses how much of the drive goes to the protection and how the driver trades it for speed: at the
format what fixes the layout, at run time the rest. Every setting has a safe default.

- **State:** Done.
- **Limits:** what the format fixes changes only with a new format.
- **Mechanisms:** [Interface](ARCHITECTURE.md#interface), [On-disk format](ARCHITECTURE.md#on-disk-format).
- **Decisions:** [D29](DECISIONS.md#d29-the-redundancy-is-chosen-at-the-format-k--m-both-per-device),
  [D39](DECISIONS.md#d39-deferred-parity), [D45](DECISIONS.md#d45-the-logical-chunks-interleaved-by-stripes).
- **Tests:** [`test_superblock.py`](../../tests/test_superblock.py), [`test_target.py`](../../tests/test_target.py).

### FR19. No work done twice

What the stack already does above or below the driver, the driver can be told not to do again.

- **State:** Planned: stage 2, see [Device Mapper integration](TODO.md#device-mapper-integration).

## Observation

### FR20. The driver is observable

Every error, damage found and rebuild is visible as it happens, and so is the state of the protection of the
device.

- **State:** Partly: counted, raised as an event at the first error, and named with its device and its sector in
  the kernel log; the state in words is in stage 6.
- **Mechanisms:** [Errors](ARCHITECTURE.md#errors), [Interface](ARCHITECTURE.md#interface).
- **Decisions:** [D22](DECISIONS.md#d22-errors-as-a-signal-counters-one-event-the-name-of-the-device).
- **Tests:** [`test_lower_errors.py`](../../tests/test_lower_errors.py),
  [`test_corruption.py`](../../tests/test_corruption.py).

### FR21. The user learns of a failing drive, and why

The user learns in person that a drive is failing, and can tell from it what failed, where, what the driver did and
what to do next.

- **State:** Planned: stages 6 and 7, see [Around the driver](TODO.md#around-the-driver).

### FR22. The configuration is measured for attestation

The configuration of a device can be measured for attestation of the system, by IMA.

- **State:** Planned: stage 6, see [Device Mapper integration](TODO.md#device-mapper-integration).

## The data of the user kept

### FR23. No user data is destroyed without consent

No data of the user is destroyed without their consent: not by the format, nor by the move of data onto the driver
or off it.

- **State:** Partly: the format refuses a device in use and one that holds a superblock of the driver; it does not
  ask before it overwrites a filesystem (stage 7), see [Around the driver](TODO.md#around-the-driver).
- **Mechanisms:** [Interface](ARCHITECTURE.md#interface).
- **Decisions:** [D16](DECISIONS.md#d16-a-superblock-written-by-a-utility-in-userspace),
  [D25](DECISIONS.md#d25-one-device-of-the-driver-per-format).
- **Tests:** [`test_superblock.py`](../../tests/test_superblock.py).

### FR24. The device survives a reboot and an update of the kernel

The device comes back after a reboot and after an update of the kernel, without work by hand.

- **State:** Planned: stage 7, see [Around the driver](TODO.md#around-the-driver).

### FR25. A filesystem in use moves onto the driver and back

A filesystem in use can be put on the driver, and taken off it, without a second drive.

- **State:** Planned: stage 7, see [Around the driver](TODO.md#around-the-driver).

### FR26. The data reads without the module

The data of the device can be read without the module, when it does not build or the drive is moved to another
system.

- **State:** Planned: stage 7, see [Around the driver](TODO.md#around-the-driver).

## Qualities

### Q1. Speed

Large sequential I/O is not much slower than on the lower device, and each mechanism costs below what its design
says.

- **State:** Partly: what each mechanism costs is tested (D47); the budget of the cost is set at the baseline of
  stage 3, see [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md).
- **Mechanisms:** [Parity](ARCHITECTURE.md#parity).
- **Decisions:** [D45](DECISIONS.md#d45-the-logical-chunks-interleaved-by-stripes),
  [D47](DECISIONS.md#d47-what-a-mechanism-costs-is-tested-the-benchmark-only-measures).
- **Tests:** [`test_cost.py`](../../tests/test_cost.py), [`test_streets.py`](../../tests/test_streets.py).

### Q2. Memory known in advance

The memory the driver takes is known in advance from the size of the device and the build, and does not grow with
the load.

- **State:** Done.
- **Mechanisms:** [Memory](ARCHITECTURE.md#memory).
- **Decisions:** [D3](DECISIONS.md#d3-nothing-on-the-io-path-can-fail-to-allocate),
  [D11](DECISIONS.md#d11-metadata-in-ram).
- **Tests:** [`test_memory.py`](../../tests/test_memory.py).

### Q3. Every request completes

Every request completes, with its data or with an error, whatever the load and whatever the drive fails, unless the
drive itself hangs: the driver never waits for something only it could free.

- **State:** Done.
- **Mechanisms:** [Synchronization](ARCHITECTURE.md#synchronization), [Memory](ARCHITECTURE.md#memory).
- **Decisions:** [D3](DECISIONS.md#d3-nothing-on-the-io-path-can-fail-to-allocate),
  [D36](DECISIONS.md#d36-tools-against-deadlocks), [D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log).
- **Tests:** [`test_stress.py`](../../tests/test_stress.py), [`test_memory.py`](../../tests/test_memory.py),
  [`test_fio.py`](../../tests/test_fio.py), [`test_lifecycle.py`](../../tests/test_lifecycle.py), the whole suite on
  the smallest pools.

### Q4. The promises hold whatever happens

Reliability: every requirement above holds in whatever order the requests, the failures of the drive and the crashes
come, not only in the runs somebody tried, and it comes before speed where the two meet.

- **State:** Partly.
- **Limits:** the states [below](#where-data-is-lost-all-the-same) and the faults known and open in
  [Integrity and durability](TODO.md#integrity-and-durability) and [Correction](TODO.md#correction); the model of the
  protocol is checked whole only for small devices, which is no proof for a large one.
- **Mechanisms:** the rules and the invariants of [PROTOCOL.md](PROTOCOL.md).
- **Decisions:** [D1](DECISIONS.md#d1-tests-run-in-a-vm-crashes-are-replayed-from-a-log),
  [D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log).
- **Tests:** [`test_crash.py`](../../tests/test_crash.py), [`test_lower_errors.py`](../../tests/test_lower_errors.py),
  [`test_stress.py`](../../tests/test_stress.py); the model, its mutations and the traces of the driver checked against
  it, see [TESTS.md](TESTS.md).

## What the driver does not protect from

- **Deliberate modification.** CRC64 is not a cryptographic hash. That is the task of `dm-verity` or of
  `dm-integrity` with an HMAC.
- **Loss of the whole device.** That takes redundancy across devices, as in RAID.
- **Loss of a head or a surface of an HDD.** A surface holds ranges of LBAs all over the disk, in the serpentine
  layout of the drive ([to check](RESEARCH.md#claimed-by-an-outside-review-to-be-checked)), so it may take up to ⌈c /
  N⌉ members of a stripe, N the surfaces; at the default redundancy, m = c / 16, that is more than m unless the drive
  has 16 surfaces or more, which few have. Like the loss of the device, it takes redundancy across devices. From an
  outside review of 2026-12-13.
- **Errors of the memory of the host.** The driver checks data only on its way between the driver and the drive. A
  bit that flips in RAM before the driver writes the data, in the page cache or in the cache of the driver before
  its write back, is written with a CRC that matches it, and reads back later as good data; one that flips after a
  read is checked is not seen either. Memory with ECC is the answer.
- **A drive that ignores flushes**, as 8 of 15 SSDs and 1 of 2 HDDs seemed to under [power
  faults](RESEARCH.md#power-faults). No layer above it can make data durable. The driver detects what it can as lost
  writes.
- **A drive that acknowledges writes and makes none of them.** It keeps a state of before, consistent in itself, and
  after a restart nothing on the drive tells it from a good one: the old data reads as good, and what was first written
  since as zeros. The driver may find it while it runs, not for certain. A single write lost is another matter, see
  [FR3](#fr3-a-lost-write-is-caught); an idea against the whole case is in
  [TODO.md](TODO.md#integrity-and-durability).
- **A drive that hangs** on access to a range, as one SSD did after [power faults](RESEARCH.md#power-faults). Timeouts are the business of the
  block layer.
- **A drive that deduplicates** could keep the two equal copies of the metadata once ([btrfs warns of
  it](RESEARCH.md#what-follows)). Rare today; mixing the number of the copy into its contents would answer it.

## What becomes of each failure

With D = 0 one failure at a time costs no data that was flushed. What the user sees is a counter of `dmsetup status`, see
[Interface](ARCHITECTURE.md#interface); a line in the kernel log and, for the first error of a table, a device mapper
event come with it ([FR20](#fr20-the-driver-is-observable)). What each threat is and how common is in the [threat
model](ARCHITECTURE.md#threat-model).

| What fails | Found by | What the user sees | The data | Tests |
| --- | --- | --- | --- | --- |
| A sector of data does not read | The error of the drive | `read_errors`, `rebuilt` | Whole: rebuilt, given to the read, written in place | [`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_a_failed_data_sector_is_rebuilt_and_written_in_place` |
| Data damaged, or that of another place | Its CRC, at a read | `crc_mismatches`, `rebuilt` | Whole, as above | [`test_corruption.py`](../../tests/test_corruption.py): `test_data_corruption_is_rebuilt_and_written_in_place`, `test_a_region_shifted_whole_with_its_metadata_is_rebuilt` |
| A write of data lost by the drive | Its CRC, at the first read after its write back: of a rewrite by the leading copy alone until the sync (D51), of a first write by both | `crc_mismatches`, `rebuilt` | Whole, as above | [`test_lost_writes.py`](../../tests/test_lost_writes.py): `test_lost_data_of_a_rewrite_is_rebuilt_at_once`, `test_lost_data_of_a_first_write_is_rebuilt_at_once` |
| A parity slot damaged | Its CRC, at the next write of its stripe or rebuild in it | `crc_mismatches`, `stale_stripes` | Whole: the parity recomputed | [`test_parity.py`](../../tests/test_parity.py): `test_old_parity_that_fails_its_crc_has_its_stripe_recomputed` |
| A metadata block does not read in one copy | The error of the drive | `metadata_read_errors`, a warning for each chunk read so | Whole: checked by the other copy | [`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_metadata_block_failed_in_one_copy_fails_nothing_and_warns` |
| A block of the bitmap of written chunks invalid in one copy | Its CRC, at the first resume | `single_blocks` | Whole: repaired by the next flush | [`test_bitmap.py`](../../tests/test_bitmap.py): `test_one_damaged_copy_is_covered_and_repaired` |
| A block of the log invalid in one copy | Its CRC, at the first resume | `log_errors` | Whole: repaired by the next sync | [`test_log.py`](../../tests/test_log.py): `test_a_block_of_the_log_with_a_copy_invalid` |
| A superblock damaged | Its CRC, as the device is created | A warning; `bad_superblocks` for the groups after the first two | Whole: another copy taken, the damaged one not repaired | [`test_superblock.py`](../../tests/test_superblock.py): `test_one_damaged_copy_is_covered_by_the_other`; [`test_bitmap.py`](../../tests/test_bitmap.py): `test_the_superblock_of_every_other_group_is_checked` |
| The drive refuses a write of data or of its leading metadata | The error of the drive | `write_errors`, `failed`; the flushes fail | In RAM, tried again at each flush | [`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_failed_write_is_reported`, `test_writes_fail_while_reads_go_on` |
| It refuses a write of parity | The error of the drive | `write_errors`, `stale_stripes`, `resync_pending` | Whole, without protection until its stripe is recomputed | [`test_parity.py`](../../tests/test_parity.py): `test_a_failed_write_of_parity_has_its_stripe_recomputed_at_a_flush` |
| It refuses a write of the trailing metadata | The error of the drive | `trail_errors` | Whole, its metadata in one copy until the chunk is written again | [`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_failed_trailing_write_is_counted_and_warned` |
| It refuses a write of a bitmap or of the log | The error of the drive | `bitmap_write_errors` or `log_errors`; for a first copy the flushes fail | Whole, tried again at the next flush | [`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_flush_fails_when_the_first_copy_of_a_block_fails_to_write`; [`test_log.py`](../../tests/test_log.py): `test_a_failed_write_of_the_log_keeps_the_write_back_in_ram` |
| It refuses a flush | The error of the drive | `flush_errors`, every group under guard; the flushes fail | In RAM or in the cache of the drive, not yet durable | [`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_a_failed_flush_is_counted`, `test_a_chunk_whose_barrier_fails_is_not_written_back` |
| It refuses the three flushes of a resume | The error of the drive | `flush_errors`, `shut`; the kernel log | Whole, read only until the next resume | [`test_resume.py`](../../tests/test_resume.py): `test_a_table_whose_flushes_are_refused_is_shut`, `test_a_table_shut_keeps_the_data_it_could_not_write` |
| A crash or a power loss | The log, at the first resume | The stripes to recompute in the kernel log | Each sector old or new, what was flushed kept | [`test_crash.py`](../../tests/test_crash.py) (all) |
| A restart of the host with the drive powered, or a suspend whose flush was refused, then a power loss | Not needed: the next resume flushes before it reads | None | Each sector old or new, what was flushed kept | [`test_resume.py`](../../tests/test_resume.py): `test_a_discard_in_the_cache_at_a_restart`, `test_the_same_table_after_a_suspend_that_failed`, `test_a_flush_refused_drops_what_the_table_read` |

Failures that come together, those the driver passes over without a word in bold; which of them it is to stand is in
[D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands):

| What fails | What the user sees | The data | Tests |
| --- | --- | --- | --- |
| At most m members of a stripe damaged at one offset, parity included | Rebuilt | Whole | [`test_rebuild.py`](../../tests/test_rebuild.py): `test_up_to_m_data_members_lost_at_one_offset_are_rebuilt`, `test_a_lost_parity_is_an_erasure_too` |
| More than m of them | The reads over those sectors fail, `rebuild_failed` | Lost there | [`test_rebuild.py`](../../tests/test_rebuild.py): `test_more_erasures_at_one_offset_than_parities_fail_only_that_sector` |
| Damage in a stripe with deferred members, D above 0 | Rebuilt up to m − D members not deferred, and any deferred one; beyond that the reads fail | Whole, or lost | [`test_rebuild.py`](../../tests/test_rebuild.py): `test_a_member_not_deferred_has_the_deferred_ones_among_its_unknowns`, `test_a_deferred_member_is_rebuilt_from_the_parity_of_new_data`; [`test_defer.py`](../../tests/test_defer.py): `test_members_that_fail_their_crc_at_the_catch_up_beyond_m_minus_d_leave_the_stripe_stuck` |
| A crash, and damage in a stripe written at it | Rebuilt only if both copies of the CRC accept the value; else the reads fail | Whole, or lost | [`test_rebuild.py`](../../tests/test_rebuild.py): `test_a_resync_rebuilds_a_member_only_where_both_copies_of_the_crc_accept` |
| The place the drive was writing left neither old nor new, as the power goes, or by a write it refuses and then a crash | `crc_mismatches`; the reads over it fail, `rebuild_failed` | **Lost there, also what a flush acknowledged before**, though its parity is whole | Not tested, see [TODO.md](TODO.md#integrity-and-durability) |
| A crash, and a metadata block that then fails in one copy | The reads of a chunk in flight at the crash fail if its data matches only that copy | Kept below: it reads again once the block does | [`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_a_block_rebuilt_from_one_copy_keeps_its_neighbours_readable` |
| A metadata block that fails in both copies | The reads and the write backs of its 64 chunks fail | Below, with nothing to check it, until the block reads again | [`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_failed_metadata_sector_fails_only_the_chunks_of_its_block`, `test_write_fails_when_its_metadata_block_does_not_read` |
| A block of the bitmap of written chunks invalid in both copies | `read_only_blocks`; the writes there fail, `refused_writes` | Whole, its range read only | [`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_block_invalid_in_both_copies_makes_its_range_read_only` |
| A block of the log invalid in both copies | `log_errors`; all its stripes recomputed | Whole | [`test_log.py`](../../tests/test_log.py): `test_a_block_of_the_log_with_a_copy_invalid` |
| The superblocks of groups 0 and 1 | The device is refused | Below, out of reach | [`test_superblock.py`](../../tests/test_superblock.py): `test_both_damaged_copies_are_refused` |
| The drive refuses every write | New writes fail once the cache is full of them, reads go on | On the device as it was; the new in RAM | [`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_a_cache_full_of_failed_chunks_refuses_writes` |
| The drive acknowledges every write and makes none | `crc_mismatches` and failed reads at most, while the device runs; **nothing** once the table is replaced | **As it was before: old data as good, what was first written since as zeros** | Not tested, see [TODO.md](TODO.md#integrity-and-durability) |
| A write refused, then a power loss or a removal | The flushes had failed; a removal names the chunks in the kernel log | That write lost | Not tested |
| A flush refused at a suspend, then a removal | The kernel log says how many blocks of the bitmap are lost | The chunks first written since the last good flush read as zeros | [`test_lower_errors.py`](../../tests/test_lower_errors.py): `test_a_removal_after_a_failed_suspend_says_the_bits_are_lost` |
| A write lost with both copies of its metadata | **Nothing** | **The old data reads as good** | [`test_lost_writes.py`](../../tests/test_lost_writes.py): `test_data_lost_with_both_copies_of_its_metadata_passes_as_old` |
| Two writes of one write back lost, of its data and its copies, any two, then a crash | **Nothing** | **The old data reads as good, or a chunk first written as zeros**: the device holds what a write back cut by a crash leaves, a limit of [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands) | Not tested, see [TODO.md](TODO.md#integrity-and-durability) |
| Both writes of one change of a block of the log lost, then a crash | **Nothing** | Whole; **a stripe written to may be left without protection**: the device holds the log as before the change, a limit of [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands) by [D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block) | Not tested, see [TODO.md](TODO.md#integrity-and-durability) |
| A write lost, and another place of its stripe discarded before the next sync | `crc_mismatches`, `rebuilt` | Rebuilt from the parity | [`test_fresh.py`](../../tests/test_fresh.py): `test_a_lost_write_beside_a_discard_of_another_member`, `test_a_lost_deferred_write_beside_a_discard_of_another_member` |
| A write refused, a write to the same chunk while a flush waits, then a crash | `write_errors`; the flush fails | In RAM, tried again at each flush | [`test_flush_errors.py`](../../tests/test_flush_errors.py): `test_a_flush_fails_when_a_write_back_failed_and_was_written_over` |
| A write or a flush refused at the suspend of a reload | `write_errors` or `flush_errors` of the old table, the kernel log; **nothing** of the new one, whose flushes succeed | **What was written since the last flush is lost: the old data reads as good** | Found by the [enumeration of faults](TESTS.md#the-enumeration-of-faults), see [TODO.md](TODO.md#integrity-and-durability) |
| A flush refused, with the data of the drive's cache lost, in part or whole | `flush_errors`; nothing more if the next flush succeeds | Data is rebuilt; its reads fail if its parity was lost with it, or if a crash comes before its parity is written; **after a crash in the ack window, or later if the trailing copy of its metadata is not written either, the old data may read as good; a parity so lost leaves its stripe without protection** | [`test_fresh.py`](../../tests/test_fresh.py): `test_a_parity_dropped_does_not_rebuild_the_old_data`; the rest found by the [enumeration of faults](TESTS.md#the-enumeration-of-faults), see [TODO.md](TODO.md#integrity-and-durability) |
| A flush refused at a suspend with the data of the drive's cache lost, then the same table resumed or another in its place | `flush_errors` at the suspend | Rebuilt from the parity; its reads fail if that was lost with it | [`test_pin_marks.py`](../../tests/test_pin_marks.py): `test_a_suspend_whose_sync_dropped_the_data_keeps_the_marks` |
| A write lost, and a crash in the ack window | **Nothing** | **Data older than the last flush may read as good** | Not tested, see [TODO.md](TODO.md#integrity-and-durability) |
| The last flush of a sync refused, then a crash in the next write back of a chunk | `flush_errors` | Each sector old or new, what was flushed kept | [`test_pin_marks.py`](../../tests/test_pin_marks.py): `test_a_write_back_after_a_refused_last_flush_takes_a_barrier` |
| A write of a metadata block refused, or a copy of it unread, then a crash in the next write back of a chunk of it | `trail_errors` or `metadata_read_errors`; then the reads of that chunk fail | Lost, also what a flush acknowledged | Not tested, see [TODO.md](TODO.md#integrity-and-durability) |
| A crash, then a write of a metadata block refused | `trail_errors` or `write_errors`; the reads of a chunk in flight at the crash fail if its data matches only that copy | Kept below: it reads again once the driver reads the block again | Not tested, see [TODO.md](TODO.md#integrity-and-durability) |
| Both copies of a metadata block refused | `write_errors`, `trail_errors`; the reads and the write backs of its 64 chunks fail | Kept below, as before; **but for a chunk in flight at a crash before, whose CRC may be replaced by a wrong one** | Not tested, see [TODO.md](TODO.md#integrity-and-durability) |
| A crash just after a discard, then the next write of data there lost and a second crash before the sync | **Nothing** | **The data discarded may read as good** | Not tested, see [TODO.md](TODO.md#integrity-and-durability) |
| A crash between the two copies of a block of the bitmap of written chunks, the newer then unreadable | `single_blocks` alone | **Data flushed may read as zeros, data discarded as it was** | Not tested, see [TODO.md](TODO.md#integrity-and-durability) |
| The second copy of such a block lost, or dropped by the drive at a refused last flush of a sync, then a crash that tears the first at its next write | `flush_errors` for the flush, `single_blocks` | **The same** | Not tested, see [TODO.md](TODO.md#integrity-and-durability) |
| A block of the log torn by a crash in one copy and unread for a while in the other, then another crash | `log_errors` | Whole; **a stripe written to may be left without protection** | Not tested, see [TODO.md](TODO.md#integrity-and-durability) |
| The drive refuses a copy of a block of a bitmap for good | `bitmap_write_errors` or `log_errors`; the flushes fail, reads go on | Whole while the device runs, to be moved off; the chunks first written since the last good flush read as zeros under the next table but one that takes over the bitmap | [`test_bitmap.py`](../../tests/test_bitmap.py): `test_a_flush_fails_when_the_first_copy_of_a_block_fails_to_write` |

## Where data is lost all the same

Within what the driver protects from, the states in which data is lost, or reads as an error, all the same:

- **More damage in a stripe than it has parity**: more than m members lost at one offset. See
  [FR5](#fr5-damaged-data-is-rebuilt).
- **A stripe with deferred members before its catch-up** (D39): its other members are protected against m − D
  members lost, not m, as its parity on the device still encodes the old data of the deferred ones; and the new data
  of those is protected by the parity of new data while RAM lives, after a crash only detected by its CRC until the
  resync recomputes the stripe. So if the drive has lost the write of a deferred member and a crash comes, neither its new
  data nor the data before is given, though that is still on the device. See [D39](DECISIONS.md#d39-deferred-parity), point 4.
- **Both copies of a piece of metadata**: a metadata block failed in both copies fails the chunks it describes; a
  block of the bitmap of written chunks invalid in both copies makes its range read only; the superblocks of groups 0
  and 1 both lost leave the device unable to start. See [Integrity and
  durability](TODO.md#integrity-and-durability).
- **A crash together with a lost metadata block of the other copy** fails the chunks that were in flight.
- **A crash in a write back of a chunk with one copy of its metadata on the device**, after a refused write of the other,
  or while the other does not read: the chunk is left with no CRC of its data. See
  [Integrity and durability](TODO.md#integrity-and-durability).
- **Damage in a stripe written at a crash, before its resync**: its parity may be behind its data, so a member lost
  then is rebuilt only if a value both copies of its CRC accept comes out, which a parity behind does not give; the
  resync runs at once at the first resume to keep that time short. A write the drive has lost and still gives from its
  cache is such damage too, which nobody sees before the crash: with two parities it is lost where the crash catches its
  chunk and another of its stripe being written ([91](FINDINGS.md)). See
  [FR11](#fr11-a-crash-leaves-no-protection-wrong) and [the story of one chunk](DIAGRAMS.md#the-story-of-one-chunk).
- **A sector the drive leaves neither old nor new**, as the power goes amid a write or by a write it refuses, before a
  crash: a read of it fails, and what was there is lost, also what a flush acknowledged, with two parities too. See
  [Integrity and durability](TODO.md#integrity-and-durability).
- **A table read only after a crash that cut a sync** gives what the last write of the bitmap says, though it may be in one place of three, which it cannot write again: if that place stops reading later, a chunk discarded or first written just before
  the crash may read otherwise under the next table. See [Integrity and durability](TODO.md#integrity-and-durability).
- **A lost write**, after a crash between its write back and the sync after it, or lost together with both copies of
  its metadata, passes as the old data; after two crashes, one just after a discard and one after the next write back,
  as the data discarded. See [FR3](#fr3-a-lost-write-is-caught).
- **A write not flushed yet that the suspend of a reload fails to write**, for one write or flush the drive refuses then:
  the next table reads what was there before, and its flushes succeed; the kernel log says so. See [Integrity and
  durability](TODO.md#integrity-and-durability).
- **A drive that refuses every flush at a resume** takes no write until the next one, though it may have recovered: the
  table reads on, see [Flushes](ARCHITECTURE.md#flushes).
- **A flush the drive refuses with its cache lost, in part or whole**, as the next one may succeed. See [Integrity and
  durability](TODO.md#integrity-and-durability).
- **A crash between the two copies of a block of the bitmap of written chunks, the newer then unreadable**: the older
  is taken, so a chunk written and flushed may read as zeros, and one discarded as its old data. So it goes when the
  second copy never reached the device, unseen or at a refused flush, and a crash tears the first. See [Integrity and
  durability](TODO.md#integrity-and-durability).
- **A removal after a suspend whose flush failed**: the chunks first written since the last good flush read as zeros
  under the next table, though their data is below; the flush had failed, and the kernel log says so.
- **A write the drive refuses**, if the power goes before it is written. See
  [FR13](#fr13-a-write-the-drive-refuses-is-not-lost-while-the-device-runs).
- **The places where a rebuild fails though what the driver trusts is enough**, until they are closed. See
  [FR6](#fr6-a-chunk-is-rebuilt-whenever-what-the-driver-trusts-determines-it).
