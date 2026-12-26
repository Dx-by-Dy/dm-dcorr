# K10i, the protocol and the format finished

Under way, branch `sync-and-format` from `aadb00a` (2026-12-21).

## Agreed

2026-12-20, the user: every open finding is closed now, also those that change the format, with the same sync. A change of the format costs
nothing before the release. So the protocol and the format are finished, what is left is checked to be local, and the work goes on to
the first baseline, as the speed of the driver is the one serious thing nobody knows.

Turned down the same day: the new order now and the versions in the format only after the first baseline (proposed by me, as the choice of the
format was put into stage 2 by D46). The versions are weighed now, beside the orders, on equal terms.

The 17 findings open on that day, sorted by reading the documents, not on the models:

| What the fix changes | Findings |
| --- | --- |
| The format | 34 (the CRC is linear), 40 (the short last group) |
| The order of the sync, or the format by versions | 36, 37, 49, 60 |
| The sync and a refused flush, the protocol | 39, 51, 52, 53, 74 |
| Neither: local | 35, 44, 46, 47, 48, 75 |

## The steps, proposed

1. Krioukov et al., "Parity Lost and Parity Regained", FAST 2008
   ([USENIX](https://www.usenix.org/legacy/events/fast08/tech/krioukov.html)), read whole, not by its abstract, and put into RESEARCH.md. Agreed
   on 2026-12-20. They checked the protection of real RAID systems with a model checker, one error at a time, and found holes in every scheme;
   theirs that stands them joins checksums, the identity of a block and a version mirrored beside the parity. To find there: which errors
   they took, whether a crash is among them, how the version is kept and what it costs, and which of our findings they had.
2. On paper, three candidates on equal terms, what each closes, its flushes and writes (D47):
   - a new order of the sync;
   - versions in the blocks of the metadata and of the bitmaps;
   - **a copy of the version of each data member beside the parity** (the user, 2026-12-20: to be weighed for certain), alone or with either of the
     two. The idea: the parity slot says which version of each member it encodes, so data the drive kept old is told from the new by a place
     written apart from it. To answer: what it gives where the parity is deferred (D39) or still in RAM at the crash, as the version then comes no
     sooner than the parity; what it does beside the two CRC copies and the log; its room in the metadata of a parity slot.

   Beside it the latency of two and of four flushes in a row on an NVMe drive and on an HDD, without the driver.
3. The user's choice, the models, the outside review of it.
4. The format in one change: what the choice of 3 needs, 34, 40.
5. The driver: the sync, then the local ones. The enumeration of faults again, whole.

   **First, before a VM is started again** (the user, 2026-12-23): `deploy/vm.sh stop` removes the test disk where it is in RAM, and `deploy/farm.py stop` with
   it, on every host, also of a VM that is off already. Until then the disk stays in `/dev/shm` after its VM: the four of this host, 2 GiB each, off since
   2026-12-21, had filled its swap, 8 GB of 8, beside the runs of the checker, till the user removed them by hand. `start` makes a disk that is gone, so nothing
   else changes. `reset` leaves it, as it starts the VM again at once; and `stop` leaves a disk in a directory of a real drive (`CORRDM_TEST_DISK_DIR`).
6. Checked that what is left open changes neither the format nor the protocol.

## Questions

None. Answered by the user on 2026-12-20:

- The choices of the format made for speed (the place of the trailing copies, the unit of the log, the interleave unit, c and m by default,
  the size of a group) come after the first baseline, as D46 has it: they are the tuning of parameters and need its numbers.
- The first baseline (B1) comes before the scrub (K11), so before T6 and K12 too: what it shows is better known before the refactoring.

## Now

2026-12-21. The user, on the start: `fault-enumeration` and `models-cde` merged into `dev-correction` (a fast forward) and deleted; this
step in the branch `sync-and-format`, committed without review; the latency of the flushes measured on the drives of the host
(`plan/LOCAL.md`), a file in a file system, nothing written raw; the outside review of point 3 by the same reviewer as before.

1. Done: the paper read whole, a section of RESEARCH.md ("Parity Lost and Parity Regained, read whole"). What it gives the step: their
   version mirroring is the third candidate, worked out for one error and no crash; its rule, the higher version is the newer, answers a
   crash between a member and its parity in both directions, to be shown in our model; the version would live beside the CRC in the
   entries, not in the data; its width needs a rule for the wrap; their false alarm (a bad block of versions condemning every member) to
   be looked for; nothing on the crash, the refused flush or the linear CRC, as their model has none of them. Notes added to K11 (the
   scrub checks by the CRC) and to the faults of the recovery (a misdirected write for the alphabet).

## Step 2, the candidates on paper (a draft of 2026-12-21, for the user's choice)

Today's sync: flush (the data and the leading copies of the write backs durable); the first copies of the changed blocks of the bitmaps;
flush; **the flushes from above completed**; the trailing copies and the second copies of the blocks; flush. Two flushes of the lower
device before the ack, three in all. The four findings of the order: 36 (1: a data write lost, a crash in the ack window, the old data
passes by the trailing copy, and a resync takes it into the parity; 2: with D >= 1 the leading copy lost, the crash, both copies old, the
deferred parity rebuilds the old data over the new), 37 (a block of a bitmap whose newer copy is unreadable after a crash: the older one
taken), 49 with a second crash, 60 with a crash (both the ack window again).

**Apart from the candidates**, needed by any of them, known from the models (TODO, "Integrity and durability"): 53 and 74, what a refused
flush dropped, kept in RAM (the data and the parity written since the last good flush) until a flush covers it, written again after a
refused one; 51, the block of the bitmap dirty again after a failed last flush, the copy of unknown fate first; 52, a write to a stripe
waiting for both copies of its bit, one valid copy taken as all set; 39, the entries of a discard cleared where the bit is clear too.

**A. A new order** (the one of the second outside review of 2026-12-13 that passed its model whole, up to two writes and two crashes):
flush; the trailing copies; flush; the first copies of the bitmaps; flush; the second copies, the clears of entries and the first copies
of the log cleared; flush; the flushes from above; the second copies of the log with FUA. With it: a first write back accepted in RAM by
its leading copy alone until then, and a range whose bitmap has one valid copy failing its reads (D18 changes). Closes 36 (both), 37,
49, 60, in that model; the other three orders it tried failed. Format: none. Price: four flushes before the ack instead of two.

**B. Generations, with the trailing copies before the ack and no flush more.** Each copy of a block of the metadata carries the number of
the sync that wrote it, and each sync writes a record of its number (a block of its own, or the superblocks of groups 0 and 1, the
user's idea of 2026-12-15 for a drive that acknowledges and writes nothing). Order: flush; the first copies of the bitmaps, **the trailing
copies** and the record; flush; the flushes from above; the second copies and the log; flush. After a crash a copy with a number above
the last record durable is of a sync never acknowledged and is not taken; a leading copy at or below it is of data flushed, and alone
accepts where the copies differ. What it should close: 36 (1) and 60, as the leading copy alone counts once its sync was acknowledged;
36 (2), as the trailing copy is durable before the ack; 49 with a second crash, as the old entries are in no copy taken; the case the
second review found against the trailing copies before the second flush (a first write back's trailing copy written before its bit), as a
copy above the record is not taken. 37 not by itself: the one valid copy rule of A, or the first and second copies of the bitmaps both
before the ack, a flush more. Format: room for the number in a block of metadata, which has none today (64 entries of 64 bytes is
4 KiB): 63 slots a block, or a block of numbers for each area, or a shorter CRC, to weigh with 34; and the record. Price: the flushes of
today, the record one write more a sync. **Not checked by any model yet**: the first thing to model if chosen.

**C. A copy of the version of each member beside the parity** (the version mirroring of FAST'08, the user's idea). The entry of a parity
slot holds the version of each data member it encodes; a member whose copy taken is older than that is stale, and is rebuilt. Closes 36
(1) and 60 where the parity was written with the data, and tells a member from its parity after a crash in both directions. Does not
close: a deferred parity or one still in RAM at the crash (the version comes no sooner than the parity), so 36 (2) and 49 stay; 37 (the
bitmaps). Format: c versions in the entry of a parity slot, no room today either. Price: no I/O more, as the entry of the parity is
written with it; a compare at a rebuild and a resync, the entries in RAM. Against our design: they need it because a checksum in the
block is checked only on some paths; ours is checked on every path (D51), so C adds only what a crash takes, where the parity was not
deferred. Alone not enough; with A redundant; with B it would tell a member from its parity after a crash, which B leaves to the CRCs.

The latency, without the driver (k times a write of 4 KiB and fdatasync, a file of 256 MiB in a file system, 2000 rounds, 2026-12-21):

| Drive | k = 1 | k = 2 | k = 4 |
| --- | --- | --- | --- |
| NVMe of the host, XFS on LVM | 1.57 ms median, p99 3.4 | 2.47 ms, p99 5.6 | 4.94 ms, p99 11.2 |
| HDD of the host, XFS (run by the user as root) | 8.87 ms median, p99 14.2 | 16.70 ms, p99 26.5 | 33.49 ms, p99 49.9 |

So A adds to every flush from above about 2.5 ms on the NVMe and 17 ms on the HDD, doubling it; B adds none. To check before the choice: whether the
count of flushes is what a file system waits for (a journal commit of XFS or ext4 is one flush from above, an fsync of a database too).

The user's idea, 2026-12-21: the version, or what stands for it, put into the CRC, the versions from 0 to 3. Weighed in the next entry.

**The version in the CRC, weighed (2026-12-21).** The CRC of a sector is `crc64_be` seeded with the salt and the logical sector; the version
would go into the seed too. What it gives and what it asks:

- Room: none, as the version is not stored but bound to the data by its CRC: the "version in the block" of FAST'08 without a byte of it.
  The CRC is linear, so for one data and two seeds the two CRCs differ by a constant of the seeds and the length alone: four versions
  cost one CRC and four compares. With another function for 34 the version can be put on after it, the same way.
- The range is what makes it free: the version is found by trying each, so it must be small; a counter that never wraps would have to be
  stored. Two bits, as one bit tells only that two things differ, not which is newer (the write stamp of FAST'08); three states (behind,
  equal, ahead) and a fourth spare.
- Where it comes from: the driver cannot add one to the version of a chunk it has not read, so the number of the sync, modulo 4, of
  the write back, which it always knows.
- Where a range of 4 holds: where what is compared is never more than one or two syncs apart. The two copies of an entry are (the barrier
  lets one write back of a chunk a sync), and the copies differ in normal running only for the chunks of the last sync. Not where an old
  block is compared with the number of the last sync, as in B as written: that distance has no bound, so there the comparison has to be
  between the copies of an entry, or between a member and its parity. The case without a bound: a trailing copy whose write the drive
  lost keeps differing for many syncs, until its block is written again; with a second lost write of the same cause (D49, point 2) the
  wrap could make it silent. To find in the model, with versions modulo 4 exactly.
- What it could carry: B without the room in the blocks (the leading copy tells the sync of its write back); C without the room in the
  entry of a parity slot (the parity's CRC seeded with the versions of its members, so a parity of other versions does not match).

### The model of B, 2026-12-21 (the user: "start with the model of B with the version in the CRC")

On copies of `model/ChunkSlice.tla` in `~/.cache/dcorr-tla/syncB/` (`base`, `a1`, `b1` to `b6`), every configuration of the slice and
ten new ones (`X*`, `Y*`, made by `/tmp/mkcfg.py` and `/tmp/mkcfg2.py`, copied into each variant): two crashes with a lost write
(`XLostTwo*`), a discard (`XDiscardLost`, 49), a refused flush that drops anything with one or two crashes (`XDroppedCrash`,
`YDroppedTwoCrashes`), a restart (`YRestartLost`), a copy of a bitmap unread (`YUnreadLost`), two lost writes (`YTwoLost*`). All by
tlx, each in seconds.

The variants: **B1** the trailing copies and the zeroed entries beside the first copies of the bitmaps, before the ack: the zeroing
unordered with the clear of the bit breaks `Available` with no fault (a crash keeps the entries zeroed and the bit set), so **B2**: the
trailing copies before the ack, the zeroing after it as today. B2 fails the case of the second review (a trailing copy left by a sync a
crash cut, its bit never durable, a read gives zeros; the chunk written again, its data lost, the bit and the new trailing copy
unordered, a second crash: the old trailing copy accepts the old data), so **B3**: B2, and a first write back (its bit clear) zeroes the
trailing copy with FUA beside the leading one. **B4**: B3 and the second copy of the bitmap of written chunks before the ack, a flush
more. **B5**: B3 and a rule: a block of the bitmap of written chunks with one copy unread at a resume fails the reads of its range and
refuses its writes, rather than trusting the copy left. **B6**: B4 and that rule. **A**: the order of the second review alone
(flush, trailing copies, flush, first copies of the bitmaps, flush, the second, the zeroing, the first copies of the log, flush, ack),
without its other conditions.

| Configuration (finding) | today | A (4 flushes) | B3 (2) | B4 (3) | B5 (2, rule) | B6 (3, rule) |
| --- | --- | --- | --- | --- | --- | --- |
| `KnownLostData`, `KnownLostLead` (36) | fails | passes | passes | passes | passes | passes |
| `XDiscardLost` (49, two crashes) | fails | passes | passes | passes | passes | passes |
| `XDroppedCrash`, `YDroppedTwoCrashes` (60, 74 with crashes) | fail | pass | pass | pass | pass | pass |
| `XLostTwoNew`, `XLostTwoOld` (the case of the second review) | fail | pass | pass | pass | pass | pass |
| `YRestartLost` | fails | passes | passes | passes | passes | passes |
| `KnownLostWritten` (37, a copy of the bitmap lost) | fails | passes | fails | passes | fails | passes |
| `KnownOneWritten`, `YUnreadLost` (37, a copy unread) | fail | pass | fail | pass | pass | pass |
| `KnownOldWritten` (37, two crashes, no flush from above) | fails | fails | fails | fails | passes | passes |
| `KnownNoWritten` (both copies unread, D18) | fails | fails | fails | fails | fails | fails |
| `KnownLostLog`, `KnownOneLog` (the log, 52 and its kind) | fail | fail | fail | fail | fail | fail |
| `YTwoLostOld`, `YTwoLostNew` (the data and its leading copy both lost) | fail | fail | fail | fail | fail | fail |
| The 12 ordinary configurations | pass | pass | pass | pass | pass | pass |

Each part is its own control: B2 against today (36), B3 against B2 (the case of the review), B4 against B3 and B5 against B3 (37).

**The versions are not needed for any of it, and the version in the CRC cannot reach what is left.** Two limits, found on the way:
the version of a copy put into its CRC is read only through data that matches the copy, so of copies that differ the version of the one
the data does not match stays unknown, which is what the two lost writes would need; and modulo 4 it holds only where the distance is
bounded, which neither a trailing copy left by a cut sync (the case of the review) nor a block of the bitmap has. What closes the case
of the review is the zeroing of the trailing copy at a first write back, a FUA write of a block of metadata at the first write back of a
chunk, not on the path of a rewrite.

Left for any order: the log (the two rules of the review: one valid copy taken as all set, a write to a stripe waiting for both copies
of its bit); both copies of the bitmap unread (D18); the data lost with its leading copy (two lost writes of one cause, D49 point 2):
in no variant, today's included.

**Chosen by the user, 2026-12-21: B6**, to close the most: the trailing copies before the ack, the trailing copy zeroed at a first write
back, the second copy of the bitmap of written chunks before the ack (three flushes before the ack instead of two), and the reads of a
range refused where one copy of its block of that bitmap is unread at a resume. B5 (two flushes, the rule alone, `KnownLostWritten`
open) to be weighed again in the optimization, should the flushes have to be fewer. Next: B6 into the full models.

### B6 into the full models, 2026-12-21 (in progress, on `~/.cache/dcorr-tla/syncB/full`, not yet in `model/`)

- `ChunkSlice.tla`: the variant b6, with the ten new configurations.
- `Copies.tla`: the trailing copies before the ack in the batch of the bitmap, its flush may fail; the zeroing after the ack, in both
  copies; a first write back zeroes the trailing entries of its chunks with FUA first (`TrailZero`); a chunk stays fresh until its
  trailing copy is written, so one refused keeps the barrier: that closes `KnownOneCopy` (46), checked by clearing every trailing chunk,
  which brings it back. New `CopiesLostAck` (36) and `CopiesLostNew` (the case of the review): both fail on today's model, pass on B6.
- `Bitmaps.tla` (written): first copy, flush, second copy, flush, ack, the zeroing; a refused flush after the second copy has the block
  written again from that copy (51: `KnownDroppedWritten` passes); one valid copy at a resume: the range fails reads and writes
  (`doubt`; `KnownTornWritten` passes with it, fails without). `WrittenSound` skips a block in doubt. New `BitmapsWrittenUnread` fails on
  every version: a copy torn by the crash and the other unread, no valid copy, D18 reads the range as written and old entries pass (39);
  extending the doubt to no valid copy makes every bitmaps configuration pass (`fullnone`): a change of D18, asked of the user.
- `Sync.tla`: the trailing copies in the batch of the bits, before the ack; a first write back zeroes the trailing entry. All pass; 53
  (`KnownDropped*`) stays, for the part apart from the candidates.
- `Parity.tla`, `Table.tla`: unchanged; Table's configurations pass over the new Sync.
- Run of slice, copies, bitmaps, sync, table (85 configurations): passing now, to become ordinary configurations, the known faults
  `KnownLostData`, `KnownLostLead`, `KnownLostWritten`, `KnownOldWritten`, `KnownOneWritten` (slice), `KnownOneCopy` (copies),
  `KnownDroppedWritten`, `KnownTornWritten` (bitmaps); failing `YTwoLostOld`, `YTwoLostNew` (the data and its leading copy both lost,
  today's model too: two lost writes of one cause silent, against D49 point 2: a finding to write down) and `BitmapsWrittenUnread`.
- `--traces`: 86 of 97 as expected; the 11 of the bitmaps (`ok-bitmap*`, four `bad-bitmap*`) follow today's order, the second copy
  after the ack: to be written again in the new order, with `BitmapsTrace.tla`.
- Left: the answer on D18; into `model/`; the traces of the bitmaps; `model/MUTATIONS` (each part of B6 a mutation, all of them run);
  the docs (D54, PROTOCOL, the glossary: the sync and the ack window, FINDINGS: 36, 37, 46, 49, 51, 60 and the new one, TODO,
  DIAGRAMS); the commit; then the outside review.

### Entries under a clear bit, 2026-12-21

The user keeps D18 (data that can be read is read) and has the case of `BitmapsWrittenUnread` closed from the side of the
entries: a clear bit means empty entries. Its trace has no discard: a first write back cut by a crash (the leading entry durable,
the bit not), zeros read, then a crash tears one copy of the block and the other is unread, and D18 reads the old data. Modelled
in the copy `full`, each part with a control that fails without it:
- zeroing at the next sync is not enough (a crash before it, then D18): the resume zeroes the entries under a clear bit with FUA
  before the table serves (`ResumeZero` in `Bitmaps.tla` and `Sync.tla`); then reads need not wait.
- the resume finds them through the log of dirty stripes (a first write back and a discard both set the bit of the stripe first):
  so the bit of a stripe is cleared only by the sync after the one that zeroed the entries of its chunks (`Clearable` and
  `ram.zero`); a suspend takes that sync too (`Ended` in `Table.tla`); a first write back refused has its leading entry zeroed
  by the next sync. New invariant `StaleLogged` (sync, table): entries under a clear bit are empty or the stripe is in the log.
- a refused write of the second copy of the bitmap of written chunks fails the flush from above and has the block written again
  from that copy, as a refused flush after it does (51); found by a configuration of a refused write and an unread copy.
- The discard of a chunk whose bit is clear needs nothing more: its entries are empty already, so 39 closes too.
- All bitmaps, sync and table configurations pass.
Found on the way, in the B6 model of the bitmaps (scratch, not in `model/` yet; to FINDINGS at the commit): the doubt comes with
one valid copy, so also after a plain crash that tears the copy being written (discard, first copy, power lost): the range
then refuses reads and writes with no fault of the device. The slice has no torn copies of the bitmaps and does not show it. To
the user: doubt on a copy unread only, or a doubt ended at the resume by the bits rebuilt from the entries of the range.

### The bits rebuilt from the entries, 2026-12-21

The user chose to end the doubt at the resume by the bits rebuilt from the entries of the range. Modelled in `full`, first in
`Bitmaps.tla` (an oracle), then in `Sync.tla` and in the slice, which has both copies of the bitmap, the log, both entries, the data
and copies unread, so it judges the rules against the faults:
- Bits taken from the entries where both copies of a block read are wrong: a discard whose zeroing of the leading entry is lost,
  then acknowledged, looks like a first write back cut short (`KnownLostLead` silent). So with two copies read the bits come from
  them; from the entries only for a block without two copies read (one or both unread, or torn), and then: in a stripe of the log,
  a leading entry not empty and the data it accepts, or a trailing one not empty (a rewrite under way); elsewhere a leading entry
  not empty. Both copies unread: the range read only, as by D18, but read by those bits (`KnownNoWritten` still fails there).
- The zeroing of a discard: the leading entry with the first copy of the bitmap, before the ack; the trailing one after it.
- With two copies read, in a stripe of the log: a bit set is cleared where the leading entry is empty and the data is not what the
  trailing one accepts (a discard under way, not acknowledged); a bit set with the leading entry empty has it restored from the
  trailing one; the entries under a bit clear are zeroed.
- What a resume changed (the block, the zeroed or restored entries) is written before the table serves: the copy unread first,
  a flush, the other, a flush (`FixWrite` in the slice, every partial end of a crash in it); refused, the table is shut. Without
  it two resumes decide differently (data read, then zeros).
- Generations: the copy unread is written first, as its generation may be the larger.
- Slice: all ordinary configurations pass but `SliceFaults` (a refused flush at a resume and damage together, two faults of two
  causes: each alone passes); `KnownLostWritten`, `KnownOneWritten`, `KnownLostData`, `KnownLostLead`, `KnownOldWritten` pass;
  `YTwoLost*` (76), `KnownNoWritten`, `KnownLostLog`, `KnownOneLog` fail as before. `Bitmaps.tla` and `Sync.tla` still have an
  earlier version (bits taken from the entries also with two copies read, the first write back cut short taken as written) and
  are to follow the slice; then the controls of each part in the slice.

### The same rules in Bitmaps and Sync, and the controls, 2026-12-21

`Sync.tla` and `Bitmaps.tla` follow the rules of the slice now: with the copies read, a bit set cleared where the leading entry
is empty and the data is not what the trailing one accepts, the leading entry restored from the trailing one, the entries under a
bit clear zeroed, all written before the table serves (`ResumeFix`, in `Bitmaps.tla` the copy to be written first, a flush, the
other); the rebuild only in `Bitmaps.tla` (an oracle on `low`), as `Sync.tla` has one bitmap. The invariants of `Sync.tla` take the
bits a resume would take from what is durable (`DevBits`), and `StaleLogged` says that outside the log a bit is set where the
leading entry is not empty. `Table.tla`: a reload takes nothing the old table waits to zero, and joins its pin marks to its own.
A refused write of the second copy of the bitmap needs no error to the flush from above any more (one copy left is rebuilt from
the entries): the handling of B6 again. All configurations of the five models pass but `SliceFaults` (slice) and the scratch
`ZFail` (bitmaps), each two faults of two causes, each alone passing; and the known faults left: `YTwoLost*` (76),
`KnownNoWritten`, `KnownLostLog`, `KnownOneLog`, `KnownRestart`, `KnownTornLog`, `KnownDropped*` (sync).

Controls, each part taken out, against all the configurations of its model:
- Slice: the rebuild (copy trusted instead): `KnownOldWritten`, `ZStale`; the clear of a discard under way: `Available` in seven
  configurations and silent in four; the restore of the leading entry: `XLostTwoOld`, `YRestartLost`, `KnownOldWritten`; the
  zeroing under a bit clear: `ZStale`, `KnownOldWritten`; the fix written before serving: five; the leading entry zeroed before the
  ack: `KnownOneWritten`, `YUnreadLost`, `ZStale`; the rewrite under way in the rebuild (`dt # Empty`): `KnownOneWritten`,
  `YUnreadLost`; the data the leading entry accepts in the rebuild: `KnownOldWritten`, `ZStale`. The order of the copies in the fix:
  none (the slice tears no copy of a bitmap; a scratch `ZOrder` neither).
- Bitmaps: the rebuild: `Backed` in eight and `KnownTornWritten`; the clear: `Backed` in eight; the zeroing: `WrittenSound` in
  seven; the fix before serving: five; the zeroing before the ack: three; the order of the copies in the fix: only `ZLost`
  (an unread copy and a lost write, two faults).
- Sync and Table: the clear: `CrcKept` in eleven; the restore, the zeroing, the fix before serving, the leading entry zeroed before
  the ack: `StaleLogged` in twelve each; the zeroing of a first write back refused: `StaleLogged` in `TableFails`, `TableResumes`.
- Left, as the user wants (2026-12-21): this stays as it is until the outside review, which may bring other ideas; then
  into `model/`, the traces, the mutations, the docs (D54, findings), the commit of the models.

### Crashes and flushes, 2026-12-21

The user asked whether a theory bounds the syncs by the number of crashes. Written into RESEARCH (section "Crashes, flushes and
faults: is there a count?"): crashes add no flush where the invariants are of the durable state and a resume writes what it
decided before it serves; the flushes of a sync are the longest chain of its order (Mirsky); a chain is cut by detection (the
guess: the two copies of a block of the bitmap in one batch, now that a block with none valid is rebuilt, to be checked);
faults are what is counted. Into TODO, at the user's request: the bound of the crashes of the order chosen is to be justified
before the driver takes it (inductive invariants with Apalache, or more crashes on the slice).

### The outside review, 2026-12-21

Asked of an outside model, as an abstract storage program, with the scrubbed models; its answer, its runs and its copies of the
models are outside the repository (plan/LOCAL.md). Seven of its counterexamples run again here and confirmed, each of one fault
and crashes. Findings 80 to 84:
- the rebuild from the entries does not hold: a leading copy lost, or its zeroing, or a bit of the log lost, and a copy of the
  bitmap torn by the next change of its block (80); two behaviours of one lost write each give the same image of the device with
  the data wanted in one and zeros in the other, so no rule of a resume can serve (81); a refused flush of the fixes of a resume
  is enough for 79 (82); a lost trailing copy and a rewrite cut short leave acknowledged data unreadable, today too (83); our
  model of the change of the table had no step for the fixes of a resume (84);
- our models missed 80 to 82: the slice tears no copy of a bitmap, the model of the bitmaps has the entries as an oracle;
- known limits it restated, not findings: data lost with its parity deferred, and damage in that window, cannot be rebuilt
  (`LostDataRead`, `DamageRead`); a CRC does not give back bytes.
Its proposals: (1) the bit from the copies of the bitmap alone, each read back after its flush; the zeroing of a discard after
both read back clear; a resume that copies the newer copy over the other with the same generation, reads it back, and opens
again when no copy reads; (2) the copies written in turn, only the one not in use, read back and then taken: two flushes before
the ack; and, apart: the leading, data and trailing writes read back against lost writes (76, 83), both bits of the log waited
for before a write to a stripe and a doubtful block of the log taken as all dirty (52), a resume that serves nothing until its
writes are durable (79, 82), the data and parity sent kept in RAM until a flush succeeds (53, 74).
The user's choice: check (1) and (2) in our models first, then plan the rest (whether a read back reaches the medium, its cost).

### The two proposals of the review checked in our models, 2026-12-21

In copies `syncB/v1` (variant 1) and `syncB/v2` (variant 2) of the models, both from B6 without the rebuild from the entries
(the zeroing of a discard after the ack again, the sync and the change of the table as in B6). The slice first given what the
review found it lacked: a crash may tear a copy of the bitmap in flight, and a change of another chunk of the block (`Neighbor`)
tears the copy it writes, in a table that may write. New configurations of the review's cases, `VLost{L,W,W3,G}{New,Old}`,
`VUnread*`, `VRefused*`. On the old rules with the same tears (`syncB/fulltear`) they fail: `VLostL*` and `VRefused*`
(`CopiesSound`), `VLostG*` (`NoSilent`); `VLostW*` pass there even with three writes, so the review's `ImageSet` has no control
of ours; the lost copy is caught by `KnownLostWritten` and `VLostW*` once the read back is taken out (below).
- Variant 1: each copy of the bitmap of written chunks read back after its flush, written again if it differs; three flushes
  before the ack, two reads of a changed block per sync. The bit from the copies alone, the newer; a resume whose copies are not
  both read or not equal writes the one chosen, with its generation, over the other, flushes, reads it back, before it serves;
  no copy read, it opens again; its flush refused, it opens again; a table shut opens only if the copies agree.
- Variant 2: only the copy not in use is written, read back after its flush, then taken as the one in use; two flushes before
  the ack, one write and one read of a changed block per sync; the other copy is written by the next change. A resume takes the
  newer copy read, nothing to fix; a copy unread, it opens again, as it may be the newer; a table shut opens only with both read.
- Both pass every ordinary configuration of the slice, the bitmaps, the sync and the change of the table, the review's cases
  above, and `KnownLostWritten`, `KnownOneWritten`, `KnownOldWritten`, `KnownNoWritten`, `KnownTornWritten`,
  `KnownDroppedWritten`, `KnownLostData`, `KnownLostLead`; `SliceFaults` and `ZFail` (79) pass too. Left: `YTwoLost*` (76),
  the log (`KnownLostLog`, `KnownOneLog`, `KnownRestart`, `KnownTornLog`, 52), `KnownDropped*` of the sync (53, 74).
- Controls, each part taken out. Variant 1: the read back of the first copy (`KnownLostWritten`, `VLostW*`; in the bitmaps only
  `ZLost`), of the second, of the fix, the fix before serving and no open with no copy read are each caught; a table shut with
  copies that disagree, and a refused flush of the fix that serves, only by two faults (`ZFail`) or not at all in the slice.
  Variant 2: the read back (`KnownLostWritten`, `VLostW*`, `KnownTornWritten`), no open with a copy unread (`KnownNoWritten`,
  `KnownOneWritten`, `YUnreadLost`, `VUnread*`) and the switch to the copy written (most configurations) are caught; a table
  shut with a copy not read, only by two refusals (`BitmapsRestart`).
- Model errors met on the way, fixed in the copies: `Neighbor` tore a copy in a table read only, which writes nothing; `Before`
  of the slice took a generation of a torn copy, as in variant 2 a torn copy stays until the next change.
- What tells them apart: variant 2 has one flush and one write less per sync and nothing to do at a resume, but a copy that
  stays unreadable keeps the table from opening, as it may hide the newer one; variant 1 rewrites such a copy. Both rest on a
  read back that reaches the medium, not the cache of the drive, which is not checked yet; neither touches the lost writes of
  the entries and the data (76, 83), the log (52) or what a refused flush drops (53, 74).

### The read back, checked, 2026-12-21

The user chose variant 1 and asked whether a read with FUA exists and what a read back costs. Linux fails a read bio with
`REQ_FUA` in `submit_bio_noacct()` (mainline; a patch of 2025 to allow it not taken), though NVMe and `sd` would pass the bit.
Measured on the host (`/tmp/flushlat/readback.py`, the HDD run by the user as root): a read back after the flush costs 0.046 ms
on the NVMe (as a cold read) and 0.23 ms on the HDD, where a cold read takes 7.2 ms: the HDD answers it from its cache. So the
read back of variant 1 sees a write lost before the cache of the drive or dropped from it by a refused flush, not one lost
between the cache and the medium; written into RESEARCH ("A read back after a flush, measured"). Waits the user's decision.

### Stopped here, 2026-12-21

The user: stop here, write the limits down, come back to it later. Where things stand, to start again from:
- the order of the sync: variant 1 (the copies of the bitmap of written chunks read back after their flush, the bit from the
  copies alone, a resume that writes the copy chosen over the other before it serves), chosen; variant 2 (the copies in
  turn) checked too. Both in copies of the models, `~/.cache/dcorr-tla/syncB/v1` and `v2`, with `fulltear` (the old rules with
  the tears, the positive control); not in `model/`;
- the limit: a read back does not reach the medium (no FUA read in Linux; the HDD answers it from its cache), so a write the
  drive loses between its cache and its medium is not seen; in TODO with the three ways to choose from;
- left besides: findings 76 and 83 (lost writes of the entries and the data), the log (52, the review's proposals for it),
  53 and 74 (keep what a refused flush drops in RAM), 79 and 82 with variant 1 only by two faults; the bound of the crashes
  (TODO, Models of the protocols); then the models into `model/`, the traces, the mutations, D54, the docs, the driver.

### Taken up again: variant 1 into `model/`, the findings it leaves, 2026-12-21

The user: the read back stays as it is for now, its limit to be taken up later; the other open findings next; variant 1 moved
into `model/` and changed there, not in a copy. The findings left, in this order: the log (52); what a refused flush drops,
53 and 74; 83; 76 to be talked over first, as it may be a limit. On 53 and 74 the user: kept in RAM; with no room left, a
flush is tried; refused a few times, what is kept is let go and an error set.

Moved from `~/.cache/dcorr-tla/syncB/v1`: `Bitmaps.tla`, `ChunkSlice.tla`, `Copies.tla`, `Sync.tla` (not its `tools/tlc.py`, a
longer tail of the output only). Nine configurations the variant closes are ordinary now, their mark of a known fault gone:
`KnownLostData`, `KnownLostLead`, `KnownLostWritten`, `KnownNoWritten`, `KnownOldWritten`, `KnownOneWritten` (slice),
`KnownOneCopy` (copies), `KnownDroppedWritten`, `KnownTornWritten` (bitmaps). The configurations of the step renamed, at the
user's request:

| In the copies | In `model/cfg` |
| --- | --- |
| `VLost{G,L,W,W3}{New,Old}` | `SliceTornLost{Log,Lead,Bitmap,BitmapThree}{New,Old}` |
| `VRefused*`, `VUnread*` | `SliceTornRefused*`, `SliceTornUnread*` |
| `XLostTwo{New,Old,NewNoFlush}` | `SliceLostTwoCrashes{New,Old,NewNoFlush}` |
| `XDiscardLost`, `XDroppedCrash`, `YDroppedTwoCrashes` | `SliceDiscardLost`, `SliceDroppedCrash`, `SliceDroppedTwoCrashes` |
| `YRestartLost`, `YUnreadLost`, `ZStale` | `SliceRestartLost`, `SliceUnreadLost`, `SliceStaleEntries` |
| `YTwoLost{New,Old}` | `KnownTwoLost{New,Old}`, a known fault (76) |
| `ZFail`, `ZLost`, `ZWide` (bitmaps) | `BitmapsWrittenUnreadFails`, `BitmapsWrittenUnreadLost`, `BitmapsWrittenUnreadThree` |

Dropped: `ZOrder` (the same file as `ZStale`), `ZDamage` and `ZRefused` (`SliceFaults` with one of its two faults, and its
bounds are maxima), `ZSecond` (`ZFail` with one request of its four).

**76 shown a limit, 2026-12-21.** The user: shown in the model, and an exception written into D49. The slice gives
`NoSilent` for any two lost writes of the three of a write back, the data and the leading copy, the data and the trailing
one, the two copies (run with each pair; the finding had named the first only). `model/SliceImage.tla`, on the slice: an
image of the device after a crash, and two invariants whose breaking is the result, each a path to it: `NotMustFail`, two
writes lost, the flush from above acknowledged, nothing on the device the contract allows; `NotMustRead`, the same image
with no fault, a write back cut by a crash, the data to be read (`Available`). Four configurations, all reached:
`KnownSameImageLostDataTrail` and `KnownSameImageCutBeforeData` (the leading copy new, a chunk written before),
`KnownSameImageLostDataLead` and `KnownSameImageCutBeforeSync` (the trailing copy new, a chunk first written, the second
write back). The two copies lost leave data no copy accepts, as damage does (one fault, to be rebuilt): reasoned, as the
model tells `Bad` from a value. Controls, not kept: the paths with no fault never reach `MustFail`; the image with the
leading copy and the data old and the trailing copy new is not reached with no fault from a chunk written before; with the
copy swapped for a chunk first written it is, as the first pair with the values renamed, so no control. Written into D49
(point 2 and the list of the faults), TODO (the item is a limit now), FINDINGS (76 closed as a limit), REQUIREMENTS (a row
of the failures that come together). Left for the commit of the models: the tables of `DEPLOY.md` (the new module and the
configurations).

**The commit of the models, 2026-12-21.** The user: the documents finished, a commit, then the log. D54 written (the order,
what it closes, its limits, the open question of a block invalid for good in both copies, which D18 makes read only and so
brings 39 and 77 back), with notes in D51 and D52, the glossary (the sync, the ack window, a new term: read back), PROTOCOL,
TODO, DEPLOY, FINDINGS (85 and 86, errors of the slice met while the proposals of the review were checked). The leftovers of
B6 in the models taken out (the doubt, never set; the trailing copies of the last batch of `Sync.tla`, always none), and
`Before` of the slice made safe of a copy torn (86 was in both copies, reached in variant 1 only by a mutation).

The mutations, run on the models moved (`--mutations`, 139): 117 caught, 13 no longer applied to the text, 9 missed or caught
by another invariant, one an error of the checker (86). Gone over each, in a copy of the models in `/tmp`:
- 15 written again for the text of D54, or moved to a configuration or an invariant that catches them (`sync-takes-the-block`
  breaks `Kept` and `CopiesSound` at one depth, so either came first: moved to `CopiesUnread`, where `Kept` always does;
  `refused-trail-not-first` is caught for the log only now, `LogSound` on `BitmapsLogFails`);
- 6 dropped, as no configuration finds them any more, each run against every configuration of its model and of the change of
  the table: the rule of D51 in a read (`slice-fresh-read-by-either-copy`, `copies-fresh-by-either-copy`; in the model of
  the sync it is still caught, as a member of a stripe operation, by `AckedGiven`) and point 3 of D52, the pin marks kept to
  the last flush (`sync-`, `slice-`, `copies-pin-marks-before-the-last-flush`, `copies-pin-marks-lost-at-a-refused-last-flush`):
  with the trailing copies durable before the ack they guard nothing in the models. Written into D54, D51, D52; whether the
  driver keeps them is decided with the driver;
- 10 new, one for each part of D54. Two tried and not kept: the read back in `Bitmaps.tla` (`Backed` or `WrittenSound`
  first, as above, in the only configuration that catches it; the slice has two for it) and the trailing entry zeroed in
  `Sync.tla` (no configuration of the sync has a lost write and two crashes).
So 143 mutations.

The runs before the commit, 2026-12-21: `tools/tlc.py slice copies bitmaps sync table`, 105 configurations, all passed or
found their known fault; `--mutations`, 143, all caught (199 s of checking); after the nine known faults closed were renamed
as ordinary configurations (`git mv`, as at D53) they and the five mutations on them again, passed and caught; `--traces`,
86 of 97 as expected, the 11 of the bitmaps not, as said; `tools/check-docs.py`, the three problems of `docs/ru` of before
(it lags until after K10i). TLC not run on the models of D54. Not run on the farm: the driver did not change.

**The log (52) begun, 2026-12-21.** The plan, agreed with the user: the two rules of the outside review of 2026-12-16,
which passed then in a copy of the model of the bitmaps, the first alone not, now on top of D54. 1. A write back to a stripe
waits until both copies of the block of its bit of the log are written, not the first only. 2. A block of the log with one
valid copy or none is taken at the resume with every bit set, all its stripes marked for their resync, and a block with no
copy written with a generation above any either could hold. No read back for the log: both copies are written with FUA, and
by rule 1 one lost write leaves the other copy the newer. The models in turn: the bitmaps (the copies of the log torn and
unread), then the slice and the sync, a control for each part, the four known faults of the log (`KnownTornLog`,
`KnownRestart` of the bitmaps, `KnownOneLog`, `KnownLostLog` of the slice) to become ordinary configurations, a mutation for
each rule; then D55 and the documents; the driver later, with D54.

The costs, accepted by the user:
- Rule 1: the first write back to a clean stripe waits for a second write with FUA, about one write more of latency (by our
  flushes, 1.6 ms on the NVMe of the host, 8.9 ms on its HDD), once a stripe between two clears of the log.
- Rule 2: by default a group of 1 GiB has L = 7 and R = 991, about 7 000 stripes, and its log is one block, so the rule
  recomputes one group. The estimate asked for, in the assumptions of D49, good to an order at best. With rule 1 a crash
  in the middle of a write of the log harms nothing unless it leaves a copy torn or unreadable: before the write or between
  the copies both stay valid and the newer is taken. That needs a loss of power while the copy is written to the medium; at
  a panic the drive finishes the write it began. A year: the losses of power (1 to 5 of the 10 crashes of D49, at home with
  no UPS) times the share of the time a copy of the log is in flight (a desktop, a commit of ext4 every 5 s, 1 to 3 groups,
  4 writes of the log per group a sync: 0.1 to 0.4% of the time it writes on the NVMe, 0.7 to 2% on the HDD; under a load
  of fsync, tens of percent, as each sync clears the bit and the next write back sets it) times the chance the copy is torn
  then (on a good NVMe with LBA of 4 KiB nearly none, a write of one block is atomic at a loss of power by the
  specification; on an HDD or a bad SSD 1 to 10%, our guess). About 10⁻³ a year on a desktop with an HDD, next to none on
  a good NVMe, up to 10⁻¹ on a bad SSD under fsync. Its cost each time: one group recomputed, the data readable all along,
  seconds on an NVMe, from tens of seconds to tens of minutes on an HDD (not measured: up to about 200 000 random reads if
  the members of the stripes are read across the 32 columns in turn); and until the resync ends the whole group, not the
  few dirty stripes, takes the rule of a stripe marked in a rebuild. Narrowing it, by a generation telling which copy was
  being written, can come later if ever needed.

**The log in the model of the bitmaps, 2026-12-21.** `model/Bitmaps.tla`: `half` in RAM, the bits not yet written in both
copies, which `Known` no write back passes (rule 1); a block of the log with one valid copy taken with every bit set
(rule 2). What the model added to the plan, each by a run:
- The generation. Rule 1 with a block of no valid copy starting at 0 broke `Newest` (`KnownRestart`), and a copy unread with
  a write of the other lost broke `LogSound`, silently: the block taken at the next resume was the older, of the same
  generation. The same with one valid copy, as the copy not read may be the newer one: the resume took the generation of the
  copy read, the copy unread came back equal. So the generation of a block of the log with a copy invalid starts above any
  a copy not read could hold: in the model the largest of the copies held, in the driver to be taken from the clock (the
  real time in nanoseconds, far above any count of writes, and later at a second such resume), its limit a clock set back,
  which leaves things as they are today. No change of the format.
- A second copy refused. Tried first without (it seemed needless, as the refused copy is written first at the next change
  and a torn one is taken by rule 2): a write of the first copy lost and one of the second refused, two faults of a dying
  drive, left both copies old, the stripe written to and not marked after a crash. So a refused second copy makes the block
  dirty, and the write backs to its stripes wait for it to be written again.
- The parts of `half` for a block dirty (a resume with copies of two generations, a first copy refused, the sync after it)
  are caught by no configuration at these bounds, as the copy written first is the one that lacks the bits; kept, as the
  plain form of rule 1 the driver would take: a write back waits for both copies of each write of the block made for it.
- Two lost writes, of both copies of one change of the log, leave the device as if it was not written, as 76: the protection
  of the stripe lost, not wrong data (D32), a limit (run, a configuration not kept).
Configurations: `KnownRestart` and `KnownTornLog` made ordinary by `git mv` as `BitmapsLogUnread` and `BitmapsLogTorn`, with
`LogSound` and `Newest` both; new `BitmapsLogUnreadLost` (a copy unread and a write lost), `BitmapsLogUnreadTwice` (two reads
failed), `BitmapsLogLostRefused` (a write lost and one refused). Pairs of a dying drive run and not kept: a loss with a refused
flush that drops, a copy unread with a refusal, a loss and a refusal with a copy unread, all passed; wider bounds (four
writes, three crashes, a copy unread and a loss) passed. Mutations, all caught: `log-write-before-the-second-copy`
(`BitmapsLogTorn`, the review's finding that rule 2 alone does not pass), `log-refused-second-taken`
(`BitmapsLogLostRefused`), `log-one-copy-as-it-is` (`BitmapsLogTorn`), `log-none-from-zero` (`BitmapsLogUnread`, `Newest`),
`log-one-copy-its-generation` (`BitmapsLogUnreadLost`). All 19 configurations of the bitmaps pass.

**The log in the slice and the documents, 2026-12-21.** `model/ChunkSlice.tla`: `Known` waits for the second copy of the log
too (rule 1), `LogChosen` takes a block with a copy unread with the bit set and the larger generation of the two (rules 2 and
3); the slice tears no copy of the log, so only unread ones. `KnownLostLog` and `KnownOneLog` made ordinary by `git mv` as
`SliceLostLog` and `SliceOneLog`; rule 1 alone closes both, so rule 2 and the generation needed a configuration of their own,
`SliceLostUnreadLog` (a write of either copy lost and either unread, two crashes, damage; 15 s), on which their mutations are
caught and which passes. `model/Sync.tla` and `model/Table.tla` keep the log as one value: untouched. Three mutations of the
slice, all caught. The states of every configuration of the slice changed, as a write back now waits for the second copy.

The mutations of before, run whole (151 then): 143 caught, 8 missed. `resume-without-the-fix` gave `WrittenSound` once
for `CopiesSound`, two invariants at one depth (caught three times of three after). Of the log: `older-log-chosen` and
`older-copy-chosen` harm only with a write of the log lost since rule 1 (the older copy left by a crash between the two holds
every bit a write back needs), moved to `BitmapsLogTorn` and `SliceLostLog`; `write-before-the-log`, `refused-log-taken` and
`log-not-written-again` broke `dirty` only, which `half` covers as well, written again to break both; `refused-trail-not-first`
and `shut-log-opened-as-it-is` caught by no configuration of the log (each run against all nine), dropped, written into D55 as
guarding nothing in the models. So 149 mutations, all caught (208 s).

The runs: `tools/tlc.py slice copies bitmaps sync table`, 109 configurations, all passed or found their known fault; the eight
new mutations alone and then `--mutations` whole, 149 caught; `--traces`, 86 of 97 as expected, the same 11 of the bitmaps as
before D55 not; `tools/check-docs.py`, the three problems of `docs/ru` of before. TLC not run. Not run on the farm: the driver
did not change. Written: D55 (and notes in D49, D54), FINDINGS 87 to 89 with their counts, TODO, ARCHITECTURE (the glossary
and the log), PROTOCOL, REQUIREMENTS (a row of 89), DEPLOY (the tables of the slice and the bitmaps, the known faults, 149
mutations). Committed at the user's word.

**What a refused flush drops (53, 74) begun, 2026-12-21.** Open after D52 (trailing copies, zeroed entries), D54 (copies of
the bitmap), D55 (the log), and with leading copies written with FUA: the data and the parity written back, freed by
`cache_finish_entry` at once. The plan, agreed with the user: an entry of data or of parity written back since the last good
flush stays in the cache, clean, until a flush covers it (a new term, kept entry); after a refused flush the next sync first
writes every kept entry again, the same bytes, no parity computed anew (a write back would read old data the drive may hold
and make a wrong delta), and only then flushes; kept entries filling the cache make the worker sync by itself, as a crowded
flush; refused three times in a row (as `CACHE_OPEN_FLUSHES`), they are let go, with a counter and a warning in the kernel log
naming the chunks. The models first: a refused flush drops any subset of the cache of the drive, not one write (74, the data
with its parity, is out of their bounds today); the sync (`KnownDropped*` to pass), the change of the table with it, then the
slice and the copies if needed; a control and a mutation for each part; D56 and the documents; the driver later, with D54, D55.
The user's answers: three refusals; no flush from above failed on purpose when kept entries are let go, though it says some data
is not durable: into TODO, to think over; the cost accepted (about a flush more for each 32 MiB written back under a stream, as
crowded flushes, to be measured at the baseline), with a gain: the cache holds nearly clean data a read can use; a suspend whose
sync is refused, then a reload or a removal, loses the kept entries with the table: a limit for now.

**What a refused flush drops in the models, 2026-12-22.** `model/Sync.tla` (and `model/Table.tla` with it): `kept`, `pkept`
and `redo` in RAM; a write back keeps its data, a parity write its parity; a refused flush in a sync sets `redo` if anything is
kept; the next sync starts with `SyncRedo`, the kept data and parity written again, then its first flush; a good flush of a
sync lets them go; `LetGo`, a new constant, FALSE in every configuration but two, lets them go instead and marks the stripe.
A refused flush drops any subset of the cache of the kinds named (it dropped one write: 74 was out of the bounds). In the slice
the same (`kept`, `pkept`, `redo`, `SyncRedo`, a drop of any subset), with no let go.
What the model checker added, each by a run:
- The first form took a kept entry at a write from above over it, as one entry a chunk; `KnownDroppedData` still broke
  `AckedGiven`: the data written back dropped, nothing kept to write again, the next flush from above acknowledged it, a crash
  (90). So a write over a kept entry goes into an entry of its own until a flush covers the kept one.
- Let go: with the stripe not marked, a parity dropped leaves the bit to be cleared over a parity behind its data
  (`ClearAfterParity`, run as a control), so let go marks the stripe. `SyncLetGo` first broke `ClearAfterParity` with the
  stripe marked too: a deferred member taken from the parity of new data by the catch-up, its data on the device old, as a
  write lost; that invariant does not hold with a write lost, so `SyncLetGo` checks no wrong data only, as `SyncLost` does,
  and `SyncLetGoParity` (only the parity dropped) checks `ClearAfterParity`.
- In the slice no configuration finds the rewrite removed (each of the six with a drop run): with a drop it checks no wrong
  data only, which D51 and D54 keep. Kept for the driver it models. The model of the copies is left without kept entries: the
  rewrite gives back the device it would have had with nothing dropped, as the chunk is not written in between (the barrier;
  a discard drops the kept entry) (reasoned, not run).
Configurations: `KnownDroppedData`, `KnownDroppedParity` made ordinary by `git mv` as `SyncDroppedData`, `SyncDroppedParity`,
with `NoSilent`, `FlushKept`, `ClearAfterParity`, `AckedGiven`, `StatusKept`; new `SyncDroppedAll` (any of the cache, 74, a
crash), `SyncDroppedTwice` (two refusals), `SyncLetGo`, `SyncLetGoParity`, and `KnownLetGo` (`AckedGiven`, the limit of let
go). Five mutations of the sync, each caught three times of three. `tools/tlc.py sync table`: all 28 pass, `KnownLetGo`
finds its fault; `slice`: 42 pass, its six known faults found.
The runs: `--mutations` whole, 154: 152 caught, 2 caught by another invariant at one depth, of the parallel search:
`clear-before-bits` (`M1.cfg`, of `model/Parity.tla`, untouched, `CrcCovers` once in six, left so) and `resume-without-the-fix`
(`WrittenSound` for `CopiesSound`, twice in five since D55 and D56 changed the order of the search), moved to
`SliceStaleEntries.cfg`, which checks `NoSilent` alone (caught three times of three); `--traces`, 86 of 97, the same 11 of the
bitmaps; `tools/check-docs.py`, the three problems of `docs/ru`. TLC not run; the farm not, the driver did not change. Written:
D56 (notes in D49, D54), FINDINGS 90 and 53, 74 closed in the models, TODO (the item closed, two new: the let go that tells the
layer above nothing, to think over; a suspend refused then a reload or a removal, a limit), TODO_OPTIMIZATION (the flushes the
kept entries cost), ARCHITECTURE (a new term: kept entry), PROTOCOL, DEPLOY.

**83 checked against D54 to D56, 2026-12-22** (D56 committed as `d93ff9b` before). Not closed. In a copy of the slice in
`/tmp`, an invariant added for the check, not kept: with no damage, no copy unread and one write lost, a chunk below, idle,
with no parity entry, that a flush from above acknowledged (the seed gone from what the contract allows), passes or is
rebuilt. `Losses = {"T"}`, two writes, one or two crashes, the chunk written before: broken. v1 written back, a flush from
above acknowledged by the sync whose trailing copy the drive lost, v2 written back and cut by a crash after its leading copy:
data v1, leading copy v2, trailing copy v0, so no copy accepts the data, nor what the parity gives, and v1 reads as an error.
One lost write and a crash: against point 1 of D49. Without the condition of an ack the same image comes first. D54 reads back
the copies of the bitmap only; D56 writes again only after a refused flush; the RAM holds the trailing copy as written, so no
settle comes.

**A new check of the slice, 2026-12-22**, by the user's word (keep it, what it finds is good): `AckedAvailable`, once a flush
from above has acknowledged data of X (`n.acked`, a ghost in the counters), X passes or is rebuilt with one fault and any
crashes, point 1 of D49. Tried in a copy in `/tmp` on every configuration of the slice first. Two forms dropped on the way:
with damage counted, damage while the parity is deferred (D = m = 1, no protection by D39) and a crash broke it, rightly, so
damage is left to the checks of the rebuild (`OneFault`: one loss, unread copy or refusal, no damage); without the kept
entries, a read between a refused flush and the rewrite broke it, though the read takes the kept entry (D56). Then 10
configurations break it, also with no parity deferred (`DeferMax = 0`, run), each by one lost write and crashes, an error, never
wrong data:
- G1, 83: the trailing copy lost, then a rewrite cut after its leading copy (`SliceLostTrail`, `SliceLostTwoCrashesOld`, and with
  a restart of the host for the crash, `SliceRestartLost`).
- G2: the data lost, which the parity covers; a rewrite reads the old data, its CRC fails, the stripe is marked and the stripe
  operation writes the new leading copy, then a crash: in a stripe marked the leading copy must accept what is rebuilt (D42,
  point 4), and it is new (`SliceLostData`, `SliceDiscardLost`, `SliceUnreadLost`). A form of it with a discard: the data lost, the
  discard's resync makes the parity of zeros before the clear of the bit is durable, a crash.
- G3: the leading copy lost, the data and the parity written, a crash: both copies of the CRC old, the data new (`SliceLostLead`).
- G4: the same at a first write back after a discard, the leading copy left empty (`SliceLostTwoCrashesNew`,
  `SliceTornLostLeadNew`, `SliceTornLostLeadOld`).
Not in the tree yet; the user to be asked how to go on.

**The check of availability into the tree, 2026-12-22.** The user: commit what the new invariant found, findings 91 to 93
(G2 to G4; G1 is 83), the read back of D54 no finding but a decision to weigh again, and a research from sources only (no
bench: one drive or two, no conclusions). On the read back the user doubted it gives anything: right, a drive that lies about a
flush answers the read from its cache too; it sees a write lost before the cache, or dropped by a refused flush, which D56 now
writes again. `AckedAvailable` and `OneFault` in `model/ChunkSlice.tla`, `n.acked` in the counters (no `UNCHANGED` to touch, the
contract and the other models as they were); in every configuration of the slice but the ten that break it; four known faults,
one for each group, each reached by its shortest trace: `KnownAckedLostTrail` (83), `KnownAckedLostData` (91),
`KnownAckedLostLead` (92), `KnownAckedLostLeadNew` (93, the zeros of a discard acknowledged). `tools/tlc.py slice`: 42 pass, the
ten known faults found. Written: FINDINGS (a row for the new way, 91 to 93, 83 found again), TODO (an item of 91 to 93, the
research), D49 (a line), PROTOCOL, DEPLOY.

**The research on lost writes and lying drives, begun 2026-12-22.** The question: what can be checked of a drive whose
acknowledgements are not trusted, and what that leaves of 76, 83, 91 to 93 and the read back of D54. From sources, see the item
in TODO.
The runs before the commit: `--mutations` whole, 154: 153 caught, `opens-with-no-copy` caught by `AckedAvailable` before
`NoSilent` on `SliceNoWritten.cfg`, a shallower break, three times of three: its expected invariant changed to it.
`tools/check-docs.py`: the three problems of `docs/ru`. Traces not run: no model they check changed but the slice's counters.
Read: the field study of Bairavasundaram et al. (a drive that acknowledged flushes it did not make, saved by the identity
checked at a read and RAID), Krioukov et al. again for write-verify (their model has no cache), the abstracts of Zheng et al.
(the text did not extract: its fonts have no plain encoding), OpenZFS and btrfs (the checksum or the generation of a child kept
in its parent, a lost write found at the next read). Text of the PDFs taken out by a small extractor of our own in `/tmp/research`
(no poppler on the host). Written into RESEARCH.md, "What can be checked of a drive whose acknowledgements are not trusted".
Conclusion, for the user: nothing can be checked at the time; a lost write is found later, at a read, by something written
apart, and repaired from redundancy; our data has that (its CRC in the metadata), our metadata has no such parent, which is
76, 83, 91 to 93; versions as a second witness are the way of the sources, to be tried in the model.

**The read back of D54 weighed again: the device keeps a lost write in its cache, 2026-12-22.** The user: the read back does
not close what D54 said it closed; first make the models see it, a read back that cannot pass a lost write, then look at the
places, then seek one answer for the bitmap and the entries alike, perhaps with the reviewer. The read back is not in the
driver yet (D54 is not). The device of the four models with lost writes (slice, bitmaps, copies, sync) now keeps a lost write in
its cache for reads, a read back after a flush too, never on the medium; the cache may let it go at any time, a crash does, a
restart of the host does not: `n.cached`, read through `View` (`Held` in the bitmaps), so no `UNCHANGED` was touched. The loss
before the cache of before is the case of a cache that lets it go at once, so one kind of loss stands for both. The read backs
read through `View`, not `dev`. Scratch in `/tmp/d57`.
What breaks, made known faults (git mv, staged): of the slice `KnownLostWritten` (was `SliceLostWritten`, 37),
`KnownTornLostBitmapNew`, `Old`, `ThreeNew`, `ThreeOld` (80, 81, the cases of the review of 2026-12-21), `KnownRestartLost` (was
`SliceRestartLost`, a new finding, 94); of the bitmaps `KnownTornWritten` (was `BitmapsTornWritten`) and `KnownWrittenUnreadLost`
(was `BitmapsWrittenUnreadLost`, `Newest`: a copy unread and the fix of the resume lost, two faults of two causes). Each found
three times of three. The copies pass whole; the sync passes once a lost write let go beside a member deferred counts as beyond
the protection (`exposed`), as a write a refused flush drops already did: `SyncLost` and `SyncLostMember` broke `AckedGiven`
before, by a fault that came before the deferral and showed after it.
A control: every read back made to pass (`IF TRUE`), the slice and the bitmaps run whole. The slice: nothing more breaks, the
read back guards nothing there now. The bitmaps: `BitmapsRestart`, `BitmapsWrittenFails`, `BitmapsWrittenUnreadFails` break, as
the model lets a refused write of the second copy go on to its flush and leaves it to the read back; the driver sees that
error itself and can write the copy again without a read. The three mutations of the read back dropped
(`first-copy-not-read-back`, `second-copy-not-read-back`, `fix-not-read-back`), and one text of another brought to `View`.
`--mutations` whole, 151: 146 caught and 5 whose text did not apply; four of them (`bits-before-data`,
`sync-without-the-first-flush`, `sync-without-the-second-flush`, `trail-after-the-ack`) did not apply on the commit before
either, since D56 put `Released(ram)` in their lines, though the runs of D56 and of the check of availability were written down
as caught: finding 95. Their texts brought up to date, with `sync-let-go-unmarked`'s: all five caught.
The runs: the slice and the bitmaps whole (all pass but the known faults, the eight new ones found three times of three), the
copies whole (pass), the sync and the table whole after the fix of `exposed` (28 pass, `KnownLetGo` found), `--mutations` 151
caught (146 whole, the five fixed after), `--traces` 86 of 97 as expected, the same 11 of the bitmaps as before. Written: D54 (the
read backs weighed again), FINDINGS (94, 95), TODO (the item of the bitmap open again, 94, one way against a lost write of the
metadata in place of the research), PROTOCOL, DEPLOY (the known faults, the states of the new device, 151 mutations). Committed
at the user's word; next, a question to the outside reviewer on one way for the bitmap and the entries, describing an abstract
program, not the driver or the project.

**The answer of the outside reviewer to question 8, and what we take of it, 2026-12-22.** In
`~/dm-dcorr-review/8-lost-metadata-writes/answers/` (README, checks, its TLA+ modules and configurations, results, traces). It
proposes one shared page of 63 chunks, the bit, the eight CRCs and where the data is, with a header of 64 bytes and a
generation, replacing the bitmap, the log and the leading and trailing copies; a rule of publication for any page: the next
generation written whole into three places of the other of two groups, then a barrier, the group before left untouched; at an
open the largest valid generation taken, even of one copy, held in RAM and written into the missing places of its group before
anything is served; three copies so that two losses of one publication leave one; a place unread for long cancelled by two
writes with FUA in turn (`T`, then `End`); the data written out of place, in two blocks A and B of a pool, while its parity is
deferred, then home with a new parity Q (`Hot`, then `Clean`); no read back; no letting kept entries go. And a point on
counting: if a lying flush is one fault of its whole batch, the copies of one thing go under separate barriers. Checked in its
models with TLC: 10 configurations pass, 19 that each take out one rule break, and all 21 of our known faults reproduced; in its
models every place of question 8 closes, 76 too. No error of ours found. Its cost, checked here: 9.52% of the space for
metadata against 3.13%, 5 writes of 4 KiB before the ack and up to 11 in all for one written, up to 5 barriers, and an open
that reads every page, about 97.5 GiB for a TiB of data.
The user and I: too dear for home drives (D49, more than one fault only where cheap), but parts are worth taking. The user's
choices: (1) the rule of publication for the blocks of the bitmaps first, in the slice and the bitmaps, as they have a
generation already and are few (a block for 127 MiB), and it may cost a flush less before the ack than D54; (2) for the entries,
a generation in each block, 63 chunks a block, its copy in a table published by that rule (version mirroring), a stale block
taken as lost; (3) a lying flush counted as one fault of its whole batch, to see what breaks and how badly; and the misdirected
write of the threat model into the models; (4) its models run again here first, as cheap. 94 apart, by a resume that takes a
chunk whose copies differ for fresh until it is settled, or by what (2) gives.
Its models run again here (its `check.py`, read first, on a copy in `/tmp/d57/rev8`, TLC 1.8.0 of `~/.cache/dcorr-tla`, one
worker a run, four at once): 51 of 51 as it says, its 10 that pass, its 19 `Bad*` and `ReachPair` breaking what they say, our 21
known faults on the copies sent; the distinct states equal to its table in every row.

**The rule of publication for the bitmap of written chunks in the slice and the bitmaps, 2026-12-22.** Taken from the answer to
question 8: two groups of `Copies` places a block, a generation in the group its parity tells; a sync publishes the block with a
new generation into every place of the other group, in the batch of the trailing copies, then a flush, then the ack; no read
back, no second copy, one flush less before the ack than D54. The new generation is above any the device may hold (`wtop`), of
the other parity than the last published whole (`wgood`), so after a refusal it goes into the same group again. A resume takes
the largest generation among the copies read, even of one, and before serving writes that block, with its generation, into
every place of its group that does not read as it (a place unread may hide a refused publication of a larger generation in
the same group, as a retry here takes a new generation where the reviewer retries the same image), and a block that never
passes into every place of the other group that did not read (a cancel); then a flush; with any copy unread the next
generation comes from the clock. Steps on the way, each found by the checker: publishing the chosen block into the other group
at a resume, as first written, lost it when it had one copy and that one went unread (`SliceTornUnreadNew` and three more);
`Copies = 2` lets two copies unread at one resume, two faults of one cause, take the old group and cancel the new one, silent
(`SliceNoWritten`), so 3 as the reviewer has it, six places a block; `Newest` of the bitmaps now leaves out a table shut, which
writes nothing and opens again as a new one, as a refused publication may lie under the cache of the device there
(`BitmapsRestart`); `SliceImage` checks the copies of the group of its generation only. Closed: the five bitmap faults of the
slice and `KnownTornWritten` of the bitmaps, back to ordinary configurations (git mv, staged). Left: `KnownWrittenUnreadLost`, a
copy unread and its cancel lost, two faults of two causes, which the reviewer closes by two writes with FUA in turn.
The clock dropped from the rule: once a resume writes its block over the unread places of its group and cancels those of the
other, no larger generation is left hidden, and a mutation that takes the next generation above the chosen one only was
not found. The mutations gone over: dropped those of the second copy (`second-copy-before-the-flush`,
`second-copy-after-the-ack`, `second-copy-dropped-taken`) and of the choice of two copies, which for the log guard nothing
either since D55 takes a block with a copy invalid whole (`older-copy-left`, `newer-copy-first`, `torn-copy-not-first`), and
`opens-with-no-copy`, as no resume within the faults of the models finds none of six places valid; brought to the new text
`zeroed-before-the-clear`, `ack-after-a-refused-flush`, `generation-not-raised`, `trail-after-the-ack`,
`resume-without-the-fix`; new, each caught: `publish-in-place` (WrittenSound), `refused-into-the-other-group` (NoSilent, with a
refused flush that drops the copies), `resume-takes-any-copy` (Available), `mend-leaves-unread` and `no-cancel` (Newest of the
bitmaps), `mend-not-flushed` (WrittenSound).
The runs before the commit: the bitmaps and the slice whole (all pass but the known faults left: of the bitmaps
`KnownWrittenUnreadLost`, of the slice those of the entries, 76 and 94; `SliceLostUnreadLog` the longest, 126 million states in
195 s with three copies a group), `--mutations` 150 caught (287 s), `--traces` 86 of 97 as expected, the same 11 of the bitmaps
(the configuration of a trace of the bitmaps takes `Copies = 1`, two places as the two copies of the driver). The copies, the
sync and the table not run again: none of their modules changed. Written: D57, a line in D54, the glossary (group of copies,
publication, cancel), PROTOCOL, TODO, DEPLOY. Committed at the user's word; the user then says how the work goes on (the lying
flush as one fault, the entries by (b), the misdirected write, 94).

## The night of 2026-12-22 to 23: the plan

Done in the day, the state the night starts from: `3607f0b`, D57 in `model/` (the bitmap of written chunks published), the
known faults left: `KnownWrittenUnreadLost` (bitmaps), `KnownAckedLost*` (83, 91 to 93), `KnownRestartLost` (94),
`KnownTwoLost*` and `KnownSameImage*` (76, a limit), and those of the copies and the sync as before.

**How the night works** (as the night of 2026-12-18, `models-cde`): a branch `night-lost-metadata` from `3607f0b`; a commit for
each item, without the user's look at the diff; the user reads the branch in the morning, then `sync-and-format` is
fast-forwarded. Only `model/`, `docs/en`, `plan/` and `tools/tlc.py`; no driver, no tests, no VM, no farm; never `tools/tlc.py`
with no names (Parity's `Faults.cfg` takes hours): `slice copies bitmaps sync table` by name, `--mutations`, `--traces`. The
slice takes about 15 minutes whole now, the mutations about 5. A hole I decide myself, and each such decision goes into the
report. After each commit: this file, `plan/README.md` and the memory of the step brought up to date (a compaction may come).
At the end, a NIGHT REPORT below and in "Now" of `plan/README.md`.

**The items, in this order:**

1. **A lying flush as one fault of its whole batch** (the user: tighten it, see what breaks and how badly). In the slice: a flush
   that says it succeeded and made nothing durable (`MaxLies`, `n.lies`, counted in `OneFault` and `Sound`), its writes left in
   the cache of the device, to land at the next good flush or be dropped by a crash; at every flush of a sync and of a resume.
   In the sync: its `Lying` exists and no configuration has it; configurations with it. Expected: a first write back, the flush
   before the ack lies, a crash: all three copies of the publication gone with the trailing copy, zeros for acknowledged data.
   Each break written down with how critical it is and what would close it at what cost (the copies of one thing under
   separate barriers, the reviewer's point); no fix of the protocol at night unless it costs nothing, the choice is the user's.
   Findings as the rules of FINDINGS say (out of the bounds of the models of before).
2. **The entries by (b): a generation in each block of entries, its copy in a table published by the rule of D57** (version
   mirroring). First the design written here (what the generation counts, when the table is written, what a read does with a
   copy older than the table, the room: 63 chunks a block and a header, as the reviewer's page), then the slice: whether it
   closes 83, 91 to 93, 94 and what it does to 76; a positive control for each part. A decision only if it closes something;
   else the numbers and the counterexamples for the user.
3. **The misdirected write** of the threat model into the slice: a write that lands on another place, a lost write of its own
   place and a foreign block or data at the other; what the address in the seed of a CRC and a place in a header tell.
4. **94 alone, if (b) does not close it**: a resume that takes a chunk whose copies differ for fresh until it is settled.
5. **If time is left: `KnownWrittenUnreadLost`** by the reviewer's two writes with FUA in turn (a cancel, then an end).

Not at night: the driver, the format of the code, `docs/ru`, the slides.

**The user's answers before the night, 2026-12-22.** (1) A design of (b) dearer than D57 may be tried at night; its cost and
the counting go into the report. (2) If the lying flush breaks D57 badly, (b) is still built on the rule of D57, to see what
comes of it. (3) `MaxLies = 1` only in new configurations, not in all. The night is not bounded in time; 12:00 by the clock of
the host to aim at. Of most interest: how many findings the misdirected write gives in the models.

**Night, item 1: a lying flush as one fault of its batch, 2026-12-22.** In the slice: `Lies`, the flushes that may lie, by
name as in the sync (`flush1` to `flush3`, `open` the flush of a resume before it reads, `fix` the one after its writes),
`MaxLies`, `n.lies`, counted in `Sound` and `OneFault`; a flush that lies changes nothing of the device, its writes stay in the
cache to land when the device likes, at the next good flush, or to be dropped by a crash. A hole decided: a write with FUA
stays honest (Linux emulates FUA with a flush on a drive without it, which a lying drive would not honour; not in the
models). Run first by a configuration for each flush, each seed and each invariant (one lie, one crash, two writes, a restart
for `open` and `fix`; scratch in `/tmp/lie`): the flush before the ack breaks every invariant, `NoSilent` among them; the
first flush `LogSound` and `AckedAvailable`; that of a resume after a restart `AckedAvailable`; the last flush and `fix`
nothing, also with three writes and two crashes (run once, not kept: 90 million states for `fix`, minutes). In the sync, its
`Lying` given configurations: the same picture, the flush before the ack `NoSilent`, the first `Given`, that of a resume
`Given`, the last nothing, with every invariant of the sync. The breaks read trace by trace, six mechanisms:
- the publication of the bitmap of written chunks dropped whole with the trailing copy, as all its places go under the last
  flush before the ack: zeros for data acknowledged at a first write back, the old data after a discard acknowledged, and the
  zeros acknowledged failing where the entries zeroed after the ack land: 96, wrong data with one lie and a crash, the
  critical one;
- the trailing copy dropped, then a rewrite cut: 83 again;
- the data dropped under its bit published (the first flush): as a lost write of the data, 91 to 93, not counted again;
- the parity dropped under a clear of the log (the first flush, a sync with nothing to publish): 98, never wrong data;
- the settle at a resume after a restart writing the trailing copy for data only the cache holds: 97.
How critical, and what would close each, at what cost, in TODO ("A flush that lies"). Tried in a copy of the slice, not in the
tree (`/tmp/lie-fix`): the publication split in two batches, its first place with the trailing copy, a flush, then the other
two places, the flush before the ack: every break of the flush before the ack gone, of either flush of the two, but 83 in a
sync that publishes nothing; one flush more before the ack in a sync that publishes a block of the bitmap of written chunks.
Known faults: `KnownLieSilentNew`, `KnownLieSilentOld`, `KnownLieAckedOld`, `KnownLieData`, `KnownLieParity`, `KnownLieOpen` of
the slice, `KnownSyncLieSilent`, `KnownSyncLieData`, `KnownSyncLieOpen` of the sync; passing: `SliceLieLast`, `SyncLieLast`. The
positive control of these two is the known faults, the same code with another flush lying; no mutation of their own. Three
mutations whose texts the change touched brought up to date (`bits-before-data`, `resume-without-a-flush`,
`mend-not-flushed`), each caught. A hole decided: item 3, the misdirected write, before item 2, as the user is most curious of
it and (b) may take the rest of the night.
The runs before the commit: the slice and the sync whole, 63 pass and the 21 known faults found (15 min 25 s), `--mutations` 150
caught (297 s), `tools/check-docs.py --no-mermaid` the three problems of `docs/ru`; the bitmaps, the copies, the table and the
traces not run, as no module of theirs changed. Written: FINDINGS (96 to 98, a row for the new way), TODO (the item of a flush
that lies), a line of D49, PROTOCOL, DEPLOY.

**Night, item 3: the misdirected write in the models, 2026-12-22.** A write the device lost may, when its cache lets it go,
land on another place instead of vanishing (`Misdirect`, the places it may land on); a crash before drops it, so the plain
lost write is the case where it never lands. What it is where it lands: a block of entries has no header, so it is the block
at the other copy and the entry of another chunk elsewhere (`Foreign` in the slice, accepting nothing); a block of a bitmap
tells its role (D18), so it is invalid at the other bitmap, and at another place of its own if it tells its place too
(`Placed`, the open choice of the format for the six places of D57); data or metadata on the data or the parity fail their
CRC, damage, counted so. In the slice, the copies, the bitmaps and the sync (holes decided: landing below what the cache holds
for that place or over it, both; in the sync, landing on another member of the stripe is two erasures of one cause, point 2
of D49). Two fixes of the slice on the way, each found by the checker as an error of the model, not of the protocol: an
invalid copy of the log, which no fault made before, is taken as one unread (D55 sets every bit of such a block), as the
choice read its generation; and a parity that fails its CRC takes no delta, the stripe is marked instead, as the driver checks
the CRC of the old parity (the slice made a wrong parity of it: `LogSound` broke). A new mutation, `delta-on-damaged-parity`.
How it was counted, as the lost write itself breaks `AckedAvailable` and `LogSound` already: a matrix of each place whose
write is lost, each seed, without the misdirected write and with it, the place told or not (scratch in `/tmp/mis`); only what
breaks with it and not without it is of it. The results:
- the slice: no wrong data, `NoSilent`, `CopiesSound`, `WrittenSound` passing with any write lost landing on any place, a
  crash (`SliceMisdirectedOld`, `SliceMisdirectedNew`), and with two crashes, run once (four runs of about 100 million
  states, five minutes each, not kept); what breaks only with it: a block of the log landing on the trailing copy after the
  ack, a rewrite cut, 83 again (`KnownMisdirectedTrail`), and a block of the bitmap of written chunks landing on the leading
  copy of a first write back after a discard, 93 again (`KnownMisdirectedLead`); a block of a bitmap landing on another
  block of a bitmap, the data or the parity breaks nothing, also with two crashes (`SliceMisdirectedBitmaps`);
- the copies: 99, wrong data, both ways (`KnownCopiesMisdirectedTrail`, `KnownCopiesMisdirectedLead`): a block of entries
  landing on its other copy carries the entries of the neighbours as the other copy held them; the data landing elsewhere
  breaks nothing (`CopiesMisdirectedData`). Tried in a copy (`/tmp/mis-fix`): a header telling the copy, so that such a
  block accepts nothing at the other place, closes both;
- the bitmaps: nothing, with the place told or not (`BitmapsMisdirected`, `BitmapsLogMisdirected`); no positive control
  found: even the role of a copy of the log left unchecked breaks nothing, as a copy that lands on the other carries the
  block that place would get, or an older one;
- the sync: no wrong data and the status kept (`SyncMisdirected`); a read failing only where the lost write fails one
  already, or where it lands on the other member of the stripe, two erasures at m = 1.
So one new finding, 99, of the format; 83 and 93 found again by another way. What it says for the format: the blocks of
entries want a header (the copy, the region, and with item 2 a generation), the room of one entry; the bitmaps need no
place among the six in theirs.

**Night, item 2: the entries by (b), the design, 2026-12-22.** Written before the slice, then tried there in a copy
(`/tmp/eb`), as the tree was under the runs of item 3.
- *What the generation counts.* Each block of entries, in each copy, gets a generation in a header (the header 99 wants too:
  the copy, the region, the generation, under a CRC), raised by every write of that copy of the block: the leading copy at a
  write back (and the trailing one zeroed beside it at a first write back), the trailing copy in a sync, at a settle and when
  entries are zeroed. The room: one entry of the 64 of a block, so 63 chunks a block, as the reviewer's page has it.
- *The table.* The generations of the blocks of entries of an area, as RAM has them, in a block published by the rule of D57
  in the batch of the sync before the ack, beside the bitmap of written chunks, in every sync that wrote a block of entries
  since the last publication (the bitmap of written chunks alone publishes only when a bit changed). In the slice, the
  block of that bitmap carries the table, as both go by one rule in one batch; in the format a block of its own (508 blocks of
  entries of 4 bytes for a block of the bitmap, 2 KiB), so 3 writes of 4 KiB more in a sync that wrote entries in that area,
  and nothing more of flushes.
- *A read of a copy older than the table.* A copy whose generation is below what the table published, or whose header says it
  is another copy or another block, is stale: it accepts nothing and does not vote. A copy above the table is newer than the
  last publication, as a write back since, and counts as before.
- *What then accepts the data.* The other copy as before; with a copy stale and neither accepting the data, the agreement of
  the data with what the parity gives, in the slice `View("data") = Solved`, the second witness; in a stripe marked a value
  rebuilt is taken by the leading copy alone where the trailing one is stale (D42, point 4, asks both). A settle writes a
  stale trailing copy again with the CRC of the data so taken.
- *Expected.* 83 closed, also by a lie or a misdirected write; 92 and 93 not, as the table learns the generation of a
  leading copy only at the next sync, and the crash comes before it; 91 and 94 not, as there the data is lost, not the
  metadata; 76 told apart in its images (the copy lost is stale after the sync) but not closed, and with deferred parity the
  agreement takes the old data, which 76 gives already.

**Night, item 4: 94 alone, 2026-12-22.** (b) does not touch it: there the data is lost, not the metadata. Tried in copies
(`/tmp/i4`, `/tmp/i4c`), nothing in the tree:
- A read of a chunk whose settle is due (the data matches the leading copy, the copies differ) waits for the settle before it
  returns the data, in a table that may write. It closes the path where a read gave the new data and the cache then let it
  go: the old data matches neither copy after the settle and is rebuilt or fails. Its cost is small, a write with FUA before
  the first read of such a chunk after a resume, a chunk a write back was writing at the crash or the restart.
- It does not close 94: the cache may let the lost write go before any read, and the old data then passes the trailing copy,
  while the contract has fixed at the resume the value the device gave then, its cache included, though no read saw it
  (`RamLost`, the choice of 2026-12-17). Taking a chunk whose copies differ for fresh until it is settled, the way first
  named, fails acknowledged data after a plain crash that cut a write back (the old data passes only the trailing copy
  then), so it is no way. What is left is of the contract: whether, over a restart of the host, the value below a write the
  drive lost and still holds in its cache stays allowed until a sync, as it is with no restart (`lost`). Keeping `lost` over
  `RamLost` is not enough either: a write from above over the lost one clears `lost` (`Stored`), and after the restart the
  cache may still fall back below both. The user's choice; no decision at night.
The runs before the commit of item 3: the slice, the copies, the bitmaps and the sync whole, 132 pass or find their known fault
(34 min 17 s); the table whole after its configurations were given `Misdirect` (it extends the sync), 8 pass; `--mutations`
151 caught, of them 12 run again after the fix of the table and of the text of `slice-log-one-copy-its-generation`, which
the reading of an invalid copy of the log changed; `--traces` 86 of 97 as expected, the same 11 of the bitmaps as on the commit
before (run on both); `tools/check-docs.py --no-mermaid` the three problems of `docs/ru`. Written: FINDINGS (99, a row for the
new way), TODO (the item of 99 in place of that of the misdirected write in no model), the threat model in ARCHITECTURE, a line
of D49, PROTOCOL, DEPLOY.

**Night, item 5: `KnownWrittenUnreadLost` by two writes with FUA in turn, D58, 2026-12-22.** Taken before item 2, as it was
quick and item 2 wants long runs. The rule of the outside reviewer (its `Unread.tla`): a cancel writes the mark T with FUA and
waits, then the mark End with FUA and waits, two blocks that read as empty; a resume that reads T in the other group cancels
that place again, as T may be a write lost in the cache, a restart of the host having come between the two. In the model of the
bitmaps first (`/tmp/i5`): `TMark`, `EndMark`, `Valid`, `Cancels`, the steps `openT` and `openE` between the writes of the resume
and its flush, writes from above waiting for them; then in the slice, the same with `fixT` and `fixE`, as the models do one
protocol. A hole decided: where the write of a mark is lost, what the cache of the device held for that place before stays and
may still land, the worse case; where it lands, the cache holds nothing more for that place. `KnownWrittenUnreadLost.cfg`
passes, renamed `BitmapsWrittenUnreadLost.cfg` (git mv, staged); `BitmapsWrittenUnreadRestart.cfg` new, with a restart of the
host in place of a crash. Mutations: `cancel-without-the-end` (Newest, on `BitmapsWrittenUnreadLost`) and
`cancel-mark-not-redone` (Newest, on `BitmapsWrittenUnreadRestart`), each caught; `no-cancel` brought to `Cancels`. The cost:
two writes of 4 KiB with FUA one after the other for each place of the other group that did not read or shows T, at a resume
only. Written: D58, the glossary (cancel), PROTOCOL, TODO, DEPLOY.
The runs before the commit of item 5: the bitmaps and the slice whole, 86 pass or find their known fault (25 min 48 s);
`--mutations` 153 caught (313 s); `--traces` 86 of 97 as expected, the same 11 of the bitmaps; `tools/check-docs.py
--no-mermaid` the three problems of `docs/ru`. The copies, the sync and the table not run again: no module of theirs changed.

**Night, item 2: what came of the entries by (b), 2026-12-22.** Tried in the slice in copies, the design above first
(`/tmp/eb`, then on the slice of D58, `/tmp/eb2`):
- With the agreement of the data with the parity as the second witness and the easing of D42 point 4, 83 closes
  (`KnownAckedLostTrail` passes, also 83 by a misdirected write onto the trailing copy, without parity deferred; with it
  deferred the parity holds the old data, D39), and nothing else of 91 to 94, of the lying flush or of 93 by a misdirected
  write closes, as expected. But the whole slice found wrong data, `SliceDiscardLost`: a crash keeps the table and drops the
  trailing copy of its batch, so that copy reads stale with no loss at all, and the data and the parity, both from before a
  discard whose resync has not run, agree on the old data: the old data after the zeros read. Finding 100, of the design,
  never committed. The agreement is no witness: a parity in a stripe marked, or behind a discard, can match stale data.
- Without the agreement (`/tmp/eb3`): 83 is back, and 76 closes: `KnownTwoLostNew` and `KnownTwoLostOld` pass, the copy lost
  seen stale by the table once the sync publishes it, a read error in place of the old data or zeros. `SliceDiscardLost`
  passes, at 154 million states in 415 s against 29 million in 35 s.
- Without the easing of D42 point 4 too (`/tmp/eb4`): 76 closes the same, so the easing guards nothing and was left out, and
  the flags of a stale copy in RAM with it, as a stale copy is `Foreign` in RAM and nothing else reads them.
So D59 is the last: the generations and the table, a stale copy accepting nothing. It closes what the user tied to versions
in the format, 76's silence, and nothing of 83, 91 to 94. Committed last, so that the morning may take the branch without it.
The mutations whose texts it changed brought to it (`data-before-lead`, `trail-before-data`, `first-write-back-keeps-the-trail`,
`zeroed-before-the-clear`, `marked-takes-the-trailing-copy`, `slice-fresh-rebuilt-by-either-copy`, `trail-after-the-ack`,
`publish-in-place`); new, each caught: `stale-copy-trusted` (NoSilent, `SliceTwoLostNew`) and `table-not-published`
(NoSilent, `SliceTwoLostOld`). `KnownTwoLost*.cfg` renamed `SliceTwoLost*.cfg` (git mv, staged). `SliceImage.tla` compares the
values of the copies only, so its four known faults still find the images of the values; its comment says that the
generations tell them apart now. Written: D59, a line of D49, FINDINGS (100), TODO, the glossary (metadata block, table of
generations), PROTOCOL, DEPLOY.
The runs before the commit of item 2: the slice whole on the same modules in `/tmp/eb4` (46 min; 60 pass or find their known
fault, the two of 76 pass; the comments of `ChunkSlice.tla` and `SliceImage.tla` changed under the run, nothing else), then in
the tree `SliceTwoLostNew` and `SliceTwoLostOld` (pass), and `SliceStaleEntries`, killed by the kernel for want of memory at 57
million states with 25 GB taken, twice, so it and `SliceLostUnreadLog` are marked `\* Simulated:` and `tools/tlc.py`
simulates them in a check (2,000,004 behaviours each passed; a mutation still checks them whole); `--mutations` 151 caught of
155, then: `marked-takes-the-trailing-copy` and `slice-fresh-rebuilt-by-either-copy` had been brought to the easing of D42
point 4, which was left out, so back to their text, caught; `bit-not-written` and `first-write-back-keeps-the-trail` caught by
no configuration of the slice with D59 (tried on six more for the second), dropped and said so in D59 and PROTOCOL: 153 caught.
The traces not run: no module of theirs changed. `tools/check-docs.py --no-mermaid` the three problems of `docs/ru`.

## NIGHT REPORT, the night of 2026-12-22 to 23

Branch `night-lost-metadata` from `3607f0b`, commits without the user's look at the diff; `sync-and-format` not touched. Only
`model/`, `docs/en`, `plan/` and `tools/tlc.py`; no driver, no tests, no VM, no farm. The clock of the host, which the user said
differs from the real one, from 05:16 to about 09:30.

**The commits.**

| Commit | Item | What |
| --- | --- | --- |
| `de81526` | 1 | A lying flush as one fault of its batch, in the slice and the sync: 96 to 98 |
| `74b0a79` | 3 | The misdirected write in the slice, the copies, the bitmaps and the sync: 99; 83 and 93 found again |
| `136dfa5` | 5 | D58, a cancel in two writes with FUA in turn: `KnownWrittenUnreadLost` closed; item 4 written, no fix |
| `f1b85b2` | 2 | D59, the generations of the entries in the slice: 76 no longer silent; 100 found in the design and left out |

**The findings: 5 new, 96 to 100.**

- 96 (wrong data, critical): the flush before the ack lying drops the whole publication of the bitmap of written chunks with the
  trailing copy, as all go under that one flush: zeros for data acknowledged at a first write back, the old data after a
  discard acknowledged. One lie and a crash. Tried in a copy: the publication split in two batches under two flushes closes
  it, at one flush more before the ack, only in a sync that publishes a block of that bitmap (a first write or a discard).
- 97 (a read fails): the flush of a resume after a restart of the host lying, the settle writes the trailing copy for data only
  the cache holds, then a crash.
- 98 (a read fails only with a second fault): the first flush of a sync lying over the parity, the clear of the log kept.
- 99 (wrong data, the format): a block of entries has no header, so a write of one copy that lands on the other, misdirected,
  is taken there as its own and brings the entries of the neighbours as that copy held them; a rebuild then gives a version the
  reads did not give. One fault and a crash, both ways. Tried in a copy: a header telling the copy closes it.
- 100 (wrong data, in the design of the night, never committed): the agreement of the data with the parity as a second witness
  for a stale copy, as first written for item 2, gave the old data after a discard.
- Found again by the new ways: 83 (by a lie, and by a misdirected write onto the trailing copy), 93 (by a misdirected write onto
  the leading copy), 91 to 93 as a class (the first flush lying drops the data under its bit).

How many the misdirected write gave, as the user asked: one new finding, 99, of wrong data, in the model of the copies; in the
slice none new, two found again; in the bitmaps and the sync none. And what it says for the format: the blocks of entries want
a header; the blocks of the bitmaps need no place among the six in theirs.

**What closed, in the models.** `KnownWrittenUnreadLost` by D58 (the bitmaps and the slice). 76 is no longer silent by D59
(the slice only), a read error in its place: what the user tied to versions in the format. With D59, in the slice, the
zeroing of the trailing copy at a first write back (D54, point 2) guards nothing, a write with FUA the driver might save.

**What stays open, with what would close it and at what cost**, for the user to decide:
1. 96: the publication split under two flushes (one flush more before the ack in a sync that publishes a block of the bitmap of
   written chunks), tried in a copy; or the reviewer's separate barriers for the copies of one thing in general.
2. 99: a header in each block of entries (the copy, the block, and with D59 the generation), the room of one entry of 64.
3. 97: a resume that settles nothing before a second flush; 98: a flush between the parity and the clear in every sync, or the
   clear left to the next sync. Not tried.
4. 94: a question of the contract, whether over a restart of the host the value below a write the drive lost and still holds
   in its cache stays allowed until a sync; the read that waits for a due settle closes one path of it, at a write with FUA.
5. 83 with D59: nothing found yet that tells which data is right once the trailing copy is seen stale.
6. 91 to 93, and the faults of the lying flush other than 96: as before.
7. D59 itself, committed last so that the branch can be taken without it: its cost is the header of the blocks of entries
   (63 chunks a block), three writes of 4 KiB more before the ack in a sync that wrote entries (on an HDD, in a rewrite with
   no change of a bit, up to three more seeks a sync, an estimate, not measured), and in checking the slice 46 minutes whole
   against 15, two of its configurations simulated as they no longer fit the memory of this host.

**Holes I decided** (each in the file of the step with its item): a write with FUA stays honest when a flush lies; item 3 before
item 2, then item 5 before item 2; a misdirected write lands below what the cache holds for the place or over it, both; an
invalid copy of the log read as unread; a damaged parity takes no delta, the stripe marked; in the sync a misdirected write on
the other member of a stripe counted as two erasures; where the write of a mark of a cancel is lost, what the cache held for
that place before may still land; for (b) the table carried by the block of the bitmap in the slice, published in the batch of
the trailing copies; the agreement rule and the eased D42 point 4 left out; SliceImage compares values only.

**Runs.** Each commit: the models it changed whole, the mutations whole, the traces where a module of theirs changed (86 of 97
as expected each time, the same 11 of the bitmaps as on `3607f0b`), `tools/check-docs.py --no-mermaid` (the three problems of
`docs/ru` each time; once a fourth, an excerpt of PROTOCOL behind D58, found after the commit of item 5 and amended into it).
The slice with D59: two configurations simulated, not checked whole (memory). Mutations at the end: 153, all caught. Not run: Parity's whole configurations (as agreed), `tools/tlc.py` with no names, TLC itself.

**For the morning**: read the branch; `sync-and-format` is to be fast-forwarded at the user's word, to any of the commits.

## After the night, 2026-12-22

**The cost of D59 counted again**, at the user's question, by the layout of `src/dcorr-format.h` replayed for 64 and 63 chunks
a block (scratch in `/tmp/d59cost`). The night's count was wrong three times: the header of a block of entries costs nothing
for groups up to 1 GiB, as the last block of an area is padded already, not 1.6% of the metadata; the table holds two
generations a block of entries, of each copy, so 32 KiB for a group of 1 GiB in 9 blocks of six places each, not 2 KiB a
block of the bitmap; and it does not fit the header of 1 MiB at groups of 4 GiB. Left out at night: the table in RAM, 32 MiB
per TiB as much as the bitmap, and the larger read of a header at a resume. Written into D59.

**Two flushes in a row against 96: not taken**, the user's word: a drive that ignored a flush may well ignore the next one, so
more flushes raise the reliability on paper only. They would pass the model of the lie, as the split does, at its cost; the
split stands on the same ground, one lie and not two in a row (TODO, "A flush that lies").

**D59 against a write torn by sectors**, at the user's word: a header with the generation lies in one sector of eight, and
the threat model has writes torn at 512 bytes, so a block whose header sector landed and whose sector of a chunk did not
looks current with an old entry. Reasoned first: 76 with a crash tearing a later write of the same block is silent again.
To be checked in the slice with the copies of the entries by sectors, a generation per sector against one per block.

**D59 by sectors, 2026-12-22, at the user's word ("a version a sector").** The slice gets the copies of the entries by sectors:
a copy is the CRC of X and the generation in its sector, `g`, with the generation in the other sectors of the block, the
header among them, `h` (`E`, `Torn`, `Top`, `Low`); `TornEntries`, false in every configuration of before, lets a crash tear a
write of a copy in flight at the border of the sector of X, and a new action, `NeighborEntries`, rewrites a copy from RAM for
another chunk of the block, the leading one at its write back or the trailing one in a sync or at a settle, with a crash amid
it, whole or torn. A resume judges the sector of X by its own generation, as D59 by sectors would.
- `SliceTornEntriesNew`, `SliceTornEntriesOld` (76 with such a crash): pass. The generation in the header only, as at night
  (`generation-per-block`, NoSilent): wrong data, the trailing copy lost with the data, the table published, then a rewrite
  of that copy torn, the header above the table over the old sector of X: 101, reproduced.
- `SliceTornCrashesNew`, `SliceTornCrashesOld` (crashes alone, three writes, two crashes): first `Available` broken. A resume
  took for a copy the largest generation its sectors showed, which a later publication put into the table, so the sector a
  torn write did not reach was stale with nothing lost: a read failed after a plain crash. Fixed, on the way: RAM writes a copy
  next above the largest generation of its sectors (`lg`, `tg`) and publishes the least of those not stale (`lp`, `tp`); a
  write that completes gives all its sectors one generation. Then both pass; `table-of-the-largest-sector` (Available)
  breaks it.
- The cost by sectors: the room of one entry in each sector, 56 chunks a block, 0.4% of the slots at every size of a group;
  the table 36 KiB a group of 1 GiB in 10 blocks, 36 MiB of RAM per TiB; the header 111 blocks of 256 at 1 GiB, 417 at 4 GiB,
  which does not fit. Written into D59.

**Levels of reliability, D60, 2026-12-22, the user's choice.** Asked whether the split of the publication is needed once a
generation is in every sector: yes, D59 does not close 96 (`KnownLieSilent*` still break `NoSilent` with it), as a lie of the
last flush and a crash drop the publication, the table and the trailing copies together, and leave an older state whole on the
medium, which no format tells; but the split stands on the ground the user turned down two flushes in a row for. The user then
chose settings of reliability in the driver: three levels, `strict`, `balanced` by default, `optimize`, over one format, above a
floor (no wrong data without an error with one fault and crashes), the defences sorted by what they guard against and what they
cost; the split of 96 for `strict` only. The table of D60 is a draft, settled again at the end of K10i; the levels go into the
models and the driver in a step of their own before the first baseline, [K10j](K10j-reliability-levels.md). Written: D60, the
glossary (reliability level), TODO, the plan.
The runs before the commit of D59 by sectors and D60: the slice whole, 52 pass (two of them simulated) and the 17 known faults
found, the states of every configuration of before unchanged (60 min 9 s); `--mutations` 155 caught (397 s), with
`publish-in-place` brought to the text of `Publish`; `tools/check-docs.py --no-mermaid` the three problems of `docs/ru`. The
copies, the bitmaps, the sync, the table and the traces not run: no module of theirs changed.

## The findings with no fix known: 83, 92, 93, 2026-12-22

**The user's word.** 94 as proposed: a read of a chunk whose settle is due waits for the settle before it returns, so the old data
never follows the new; what nobody has read the contract leaves open. And another order: first the findings with no fix known,
83, 92 and 93, ways to close each with its price, for the user's choice; the models checked for errors on the way.

**How it was tried.** Copies of `ChunkSlice.tla` and `Contract.tla`, nothing in `model/` changed: patches as scripts, the
configurations and the two last forms in `~/.cache/dcorr-tla/variants-83-92-93`. Each way on the known fault it is for, with that
fault found on the model as it is as the control; the two whole candidates on configurations of their own, one lost write of each
place, two crashes, a restart, a refused flush, sectors torn, two lost writes, no fault.

**One bound for 92.** The write of the leading copy is lost and the data goes over the old in place: whatever a resume does, the
new data is told right only by something written apart before it. So its CRC has to be durable in two places before the data, or
92 stays. The agreement of the data with the parity is no such thing: it fails where another member of the stripe was under
write back at the crash, and gave wrong data after a discard (100).

**The ways, each by itself:**

| Finding | Way | Writes | Waits before the ack | Room | Run |
| --- | --- | --- | --- | --- | --- |
| 83 | the CRC in force before, short, beside the new one in the leading copy; taken while the trailing copy is stale and the leading one above the table | none | none | 16 to 32 bits a sector of data, see below | closed, over the way for 93 |
| 83 | the trailing copy written again after the ack, in the last batch of the sync | one of 4 KiB a block of entries a sync, 3 for one chunk at 30+2 | none | none | closed |
| 92 | the leading copy written twice with FUA, in turn, before the data | one of 4 KiB a street rewritten, and one for each parity | one more a street and one more for the parity: 3.6 ms each on the NVMe, 8 to 9 ms on the HDD | none | closed |
| 93 | at a first write back the trailing copy gets the new CRC before the first flush of the sync, with no FUA, in place of the zeroing of D54 point 2 | none; one more of a trailing block that has first writes and rewrites in one sync | none | none | closed |

**Both copies before the data**, one way for the three. At a rewrite the leading and the trailing copy are written at once with
FUA, before the data, each with the new CRC and, short, the one in force before; the data goes once both are durable. The pair
has one generation; at a resume the newer copy not stale decides alone, and the CRC before counts until the table of generations
of D59 is published with that generation, which each sync that wrote entries does before the ack. A first write back needs no FUA
at all: its bit is clear, so both copies and the data go in one batch before the first flush, and the bit is published after
it. The trailing copy leaves the sync, and with it the pin of an area until its trailing copy is written.

Its price, against D54 to D59:

- *Writes*: none more, the trailing copy moves from the sync to the write back: one chunk of a quiet stripe rewritten and flushed at
  30+2 is 17 writes of 4 KiB before the ack in both, 8 of them with FUA against 5; with the ways for 83 and 92 each by itself, 20,
  and two waits more. A block of entries written back several times
  between two syncs writes its trailing copy each time, not once.
- *Waits*: as many as before at a rewrite, each of two writes at once, four for the two parities. On the NVMe of the host, a
  write of 4 KiB with `RWF_DSYNC` on a file, medians of 1000 rounds with nothing beside: one 3.68 ms, two at once 3.85, four at
  once 3.95, two in turn 7.33; two runs beside the checker gave the same ratios. On an HDD up to one
  short seek more a street before the data, not measured, and the sync shorter by its trailing copies. One wait less a street at a
  first write.
- *Room*: a sector of a block of entries has 504 bytes for 7 chunks with the generation of D59, 9 bytes a sector of data: a new
  CRC of 48 bits with 24 of the old, nothing more than D59; or 64 with 16, 48 chunks a block, 4.17% of the space against
  3.57%; or 64 with 32, 40 chunks, 5.0%. To be settled with 34, which changes the function anyway. One bit an entry, that both
  CRCs still count, for a neighbour written before a chunk is settled.
- *The table* halves: one generation a block of entries, 18 KiB a group of 1 GiB, 18 MiB of RAM per TiB. But it is what takes the
  old CRC out of force, so no level may leave it out, `optimize` neither, where the draft of D60 would write it only with a
  change of a bit: the control gives the old data after the ack.
- *After a crash* a settle writes three times, not once: the data again in place, then both copies (102).
- *The risk*: both copies of a block are in flight at once, where today one is at rest. The threat model has a sector written
  whole or not at all, so the model sees nothing in it; a drive that spoils what it was writing as the power went could spoil
  both, and with them the CRCs of the neighbours, 56 chunks. In turn rather than at once: twice the wait on an NVMe, little more
  on an HDD. A candidate for `strict`.

What leaving 92 as a limit costs, by the odds of D49: about 10^-10 a year for a lost write and a crash apart, 10^-4 to 10^-2 on
a bad SSD, whose power fault loses the write itself; there both copies, sent at once, may go together too, and the read fails.

It closes 99 too, by reasoning: the two copies hold the same, so one landing on the other brings what belongs there, and the
header needs to tell the block, not the copy.

**What both candidates need besides**, each found by a counterexample and each with a control:

1. A read settles what it finds both ways, also the old data, before it returns it (94).
2. A settle writes the data again in place with FUA before the copies (102, and 97 with it).
3. A sync leaves a chunk whose parity is only in RAM fresh, its bit and its copies as they were (103).
4. The parity of a stripe operation goes once the copies of the chunk are durable (104).
5. The resync of a discard waits until the clear of the bit is durable (91).

**The contract of 94**, as agreed, first written as "the old value until the next sync": wrong, as a sync inside the driver promises
nothing to anybody. It reads: until the chunk is read or written, whatever flushes come between; a flush from above in that
time covers neither value.

**The two candidates whole**, first with point 4 of D42 eased, a value rebuilt in a stripe marked taken by either CRC in force, as a
chunk not settled was never read: that closed 91 too, and was refuted the same day, below. *Both copies before the data* with the
five rules passes its 22 configurations so, 60,399,162 states the largest: the four known faults of availability, one lost write of the data, of either copy and of the bitmap of written chunks with two
crashes, a restart of the host, a refused flush that drops anything, sectors torn, two lost writes (never wrong data), no fault
with three writes. Thirteen of its parts broken one at a time are each found: the old CRC never out of force and the table
published only with a change of a bit, both the old data after the ack (`NoSilent`); the pair with no FUA, with no old CRC, with no
mark that both count, its generation published at a resume (`Available`); the leading copy only, the first copies not written
again after a refused flush, and each of the five rules (`AckedAvailable`). Two rules tried on the way guard nothing once the parity of
an operation goes after the copies, and are left out: old data that fails rebuilt in place before a write back, and FUA for what a
rebuild writes in place.

**Point 4 of D42 stays as it is.** The ordinary configurations of the slice, run on that form after the report to the user, broke
`CopiesSound` twice (105): a table read only or shut gives a read the new data and can settle nothing, and a restart of the host loses no
write of the drive; in both the parity may still encode the old data, which the CRC in force before accepts, so damage of
the data then would give the old data after the new without an error. The rule of 2026-12-11, both CRCs or a fresh chunk, refuses it. With it
back, and old data that fails rebuilt in place with FUA before a write back: 83, 92 and 93 closed (`KnownAckedLost*.cfg` but `Data`, run
whole), 102, 103 and 104 closed, each by an invariant of its own image, run whole; 91 stays open where the drive still gave the lost
data from its cache as the rewrite began, so nothing showed that it was lost. Its regression, the evening of the same day: 78 runs, all
passed, its own configurations and every ordinary one of the slice, the two that broke the eased form among them, two simulated as in
`model/` (200,007 behaviours each), 346,276,140 states the largest; and 97, `KnownLieOpen.cfg`, closed. Not closed: 91 in the part
above, 96 and 98. Its parts broken again one at a time, fourteen with point 4 of D42 eased as one of them: all found, the order of the parity of a stripe
operation only with a restart of the host, as without one the old data rebuilt in place first covers it.

*The separate ways put together* (the old CRC in the leading copy, that copy twice, the trailing copy first at a first write
back, the five rules) needed three rules more on the way, each from a counterexample, one of them the old data read after the
new: a trailing copy equal to neither CRC of the leading one is stale; the generation of the leading copy not published after a resume
while the old CRC counts; the settle both ways writes either copy. Stopped there: not run whole.

**What it shows of 91.** A configuration of a known fault stops at its first counterexample, so 91 hid two paths of other causes,
103 and 104, both in the driver too (`cache_crowded_flush`, `cache_write_back_op`). `AckedAvailable` leaves damage out for the
sake of a parity deferred; asked with D = 0, a bad sector and a crash that cuts its rewrite read as an error in the slice as it is, a
limit REQUIREMENTS.md states. Both copies before the data narrow it: such a chunk is rebuilt where the damage came before the crash;
after it, before the resync, a stripe marked has no protection, as before.

**The models, read on the way.** The two writes with FUA of a first write back landed as one step in the slice; a crash
between them added: nothing new breaks, 18 configurations pass, 256,213,443 states the largest, and the known faults stay. A change of a neighbour in the slice may publish the table while the chunk is fresh and waits to be
written again after a refused flush, which no sync does: harmless with the protocol as it is, a false counterexample with
the pair, so the step is bounded there. No step for a write of the block for a neighbour that goes to its end, with its sync: added in
a copy, `SliceLostLead.cfg` passes. The model of the copies has no crash amid the zeroing of a trailing copy, and zeroes it before
the leading one where the slice and D54 have the two beside each other. The model of the sync has the parity of an operation
after its write back always, so it cannot show 104. The bitmaps read whole: nothing.

## The port of D61 to the models, 2026-12-22 and 23

Ported to the slice, the copies, the sync and the change of the table; `Bitmaps.tla` and `Contract.tla` followed the contract, whose
restart of the host may leave either of two values. `CopiesDriver.tla` keeps the copies as the driver has them, for its traces.
`Parity.tla`, `ParityContract.tla` and `Trace.tla` are not changed.

- *Found on the way*: 106 to 109 in the design and the models, 110 (the settle of the sync could not lose its write, so nothing there
  needed the flush of a resume), 111 (what a table shut gave a read went into the block written for a neighbour, and took the CRC of what
  the drive held out of it: two refused flushes, a chunk lost for nothing, never wrong data).
- *Closed*: thirteen known faults, renamed as ordinary configurations; the names are in `docs/en/DEPLOY.md`.
- *Mutations*: every one of the slice, the copies, the sync, the table, the bitmaps and the contract is caught. Two went, as they proved
  nothing where they were: `table-resumed-without-a-flush`, the same change of the same line as `resume-without-a-flush-sync`; and
  `resume-without-a-flush-copies`, not caught in an hour after the fix of 111. Four were moved to a configuration that has the fault they
  are for: `pins-lost-after-a-failed-flush`, `pinned-area-dropped`, `sync-pins-lost`, `resume-without-a-flush`.
- *New configurations beside the thirteen*: `SliceAckedLostOld`, `SliceAckedLostNew`, `SliceStrandedCrash`, `SliceStrandedRestart`,
  `SliceLieOpenThree`, `CopiesLostCopy`, `CopiesShutDamage`, `CopiesLostFails`, `SyncLostFails`, `SyncLostRestart`.
- *Runs*: the numbers are in `docs/en/DEPLOY.md`. Every configuration of the slice, the sync, the table, the bitmaps and the contract passed, or
  gave its known fault; so did those of the copies.
  `CopiesNew.cfg` ran out of memory in tlx three times, the last with symmetry at 265,818,156 states, see [the traps](../TRAPS.md); it was
  then checked whole by TLC with the symmetry of the values: 384,069,445 states, 98 min, nothing broken.
- *The runs before the commit*, 2026-12-23, on the tree committed: `--mutations` whole, those of `Parity.tla` too: 163 caught, 820 s added
  up. `sync-no-barrier` and `sync-without-the-second-flush` break `CrcKept` at the same depth as the invariant they are for, so they are
  sure to name theirs only with `--workers 1` (three times of three). No configuration of today is a better place: each that checks
  `OutAfterData` checks `CrcKept` too, and of the five with `FlushKept` alone two pass and three gave nothing in 100 s.
  `--traces` 86 of 97 as expected, the same 11 of the bitmaps. The farm not: the driver did not change.

## The order of what is left, 2026-12-22

The user: every finding is closed in the models first; then [the matrix of faults of the models](K10i-fault-matrix.md), every single fault
and every pair; only then the driver, step 5 above, once there is some confidence in the models. Left to close after D61: 91 in part, 34,
35 and 75, for which no way is known or a choice is open; 40 with the format; 39 and 44 in the driver; 96 and 98 by the levels of D60.

### Before the matrix: the FUA of a drive that has none, and the price of D61 (the user, 2026-12-22)

Both may change the protocol, so they come before the matrix, which is not to be run twice.

**1. The FUA in the models.** They take a write with FUA as durable once it completes, whatever the flushes do (`Send` in
`ChunkSlice.tla`, "A write with FUA is honest"), while a flush may lie or be refused. The user: a FUA is mostly carried out by a
flush, which we do not trust. So it is wherever the drive reports no FUA: Linux sends the write and then a flush. libata has FUA off by
default, so on SATA always; on this host `queue/fua` is 0 for the HDD, 1 for the NVMe drive. `docs/en/TODO.md` had it as a note, "not
in the models". An emulated FUA differs in three ways:

| The flush after the write | What it does | Against the models of today |
| --- | --- | --- |
| succeeds | all that completed before is durable too, not this write alone | fewer states: nothing to fear |
| lies | the write stays in the cache of the drive, reported durable; the data after it may reach the medium first | not there |
| is refused | the write fails, and the drive may drop its cache: other writes that completed before it, with no FUA, are gone, though no flush of ours failed | not there: a failed write takes nothing else with it |

D61 stands on the pair being durable before the data, so the second row takes away its order, and the third may lose first write backs,
sent with no FUA, with nobody writing them again. Reasoned, not run.

- A constant of the models, the FUA native or emulated, the lie and the refusal within the bounds they have for flushes; the slice
  first, then `Copies.tla` and `Sync.tla`; `Bitmaps.tla` and `Table.tla` for the log and for a cancel (D58).
- Each place written with FUA is a cell: the pair, the data of a settle and of a repair, the log, a cancel.
- One likely rule: a write with FUA refused is taken as a flush refused, all written since the last good flush written again. For the
  lie none is seen yet; what it breaks is judged by point 1 of D49, as one fault.
- What fails goes into `docs/en/FINDINGS.md` with its number. The matrix then has the FUA emulated as an axis.

**2. A drive that loses its cache while the host runs** (agreed the same day). The drive restarts by itself, by its power, its firmware or a
bad cable, over USB above all; all it held in its cache is gone, and the next flush succeeds, as nothing is left to flush. The models have
the cache dropped only with a refused flush, which tells of it, or with a crash, after which there is no table to go on in the wrong belief.
Reasoned, not run.

- A step of the models: any of `vol` dropped while the table runs, nothing told; one fault for the whole cache. The slice first.
- In danger: what goes with no FUA and is not written again: the first write backs with their pairs, the data and the parity of a
  rewrite, a block of a bitmap before its flush.
- What the driver could see: whether Linux tells it of the reset, to be looked up; a canary, a sector written with no FUA before
  the others of a batch and read after the flush: the old value there means the cache was lost between. A drive that destaged the
  canary alone hides it, so it catches many of these, not all. A read back does not find a lie (D54), but this is no lie: the cache
  is empty, so the read comes from the medium.
- Kept entries (D56) hold the data and the parity till a flush covers them: the same canary may tell when to write them again.

**3. The price of D61 on the drives**, with no driver: a load with the same order of writes, a file in a file system on the NVMe drive
and on the HDD of the host, as the measurements of 2026-12-21.

- A rewrite of 4 KiB: the data alone; one copy with FUA, then the data (as the driver today); both copies with FUA at once, then the
  data (D61). Alone and with several in flight; the medians and the 99th percentile.
- The copies near each other and far apart, as the format places them: two seeks on an HDD.
- The read back of D63 (added on 2026-12-23): one place of each block published, at once, after the flush; with one block, with 16 and with 256, as a sync
  after writes far apart publishes one for each 77 MiB of slots it wrote to (D64); the three writes of each in the batch before.
- With the FUA emulated each copy costs a flush of the whole drive. So also: both copies with no FUA and one flush after them, in place of
  two FUAs; and one flush for many write backs at once.
- A control: the same with no FUA and no flush must be much faster, else the drive or the file system hides the cost.
- Nothing else heavy runs on the host meanwhile: after the runs of the checker.
- If it is too dear, the protocol is thought over again before the matrix.

*What came of it*, 2026-12-23 ([the numbers](../../docs/en/RESEARCH.md#the-price-of-d61-and-of-the-read-back-measured-2026-12-23)):

- *On the NVMe drive* nearly nothing: two copies at once cost no more than one; the ack of a rewrite comes 26 to 38% later, as the publication goes before it, and the
  sync ends as before; that of a first write comes in less than half the time.
- *On the HDD* the ack of one rewrite takes 33 ms in place of 17, about 6 of them the second copy and 10 the publication; with 32 at once 486 in place of 311. To its end
  the sync takes a fifth longer than today's alone, 33 against 28, and as long with 32, 486 against 482, as the driver of today writes its second copies after the ack.
- *The read back* is 1% of an ack on both. *The pair in turn*, for `strict` alone, takes twice as long on the NVMe drive, where it is of no use.
- *The three places of a publication* in the headers of three groups cost the HDD 2 to 13 times what they do in one header: a price for the open question where they lie.
- Not looked for: a write with FUA takes three times as long on the NVMe drive as a write and a flush of the whole cache, so one flush for a batch of pairs in place of
  their FUAs would be faster for small write backs. By the user's word it is in [the list of optimisations](../../docs/en/TODO_OPTIMIZATION.md#write-back-and-flushes), with its
  price: 114 on a drive that has not that limit today.

The user, the same day: accepted, the HDD too.

**4. 96, its half with a first write back, closed with no flush more?** (from the night, agreed on 2026-12-23; tried the same day: [no](#96-with-a-first-write-back-no-way-without-a-flush-more-2026-12-23)) The flush before the ack lies, a
crash drops the publication, and zeros are read for data a flush acknowledged (`KnownLieSilentNew.cfg`). By then the data and the pair of CRCs are
durable by the first flush, and their generation is above the table, so the image still tells of them. The rule to try: a resume takes such a
chunk as written, in place of giving zeros.

- In a copy of the slice, before the matrix. `KnownLieSilentNew.cfg` has to pass, and every configuration that passes today still has to.
- It may well fail: the rule is near the one 80 refuted, and a block written for a neighbour while the entries of a discarded chunk wait to be
  zeroed may carry the old CRC of that chunk under a new generation. The configurations with a discard and a neighbour decide.
- If it holds, it goes to the user as a change of D60 and D61. If not, the counterexample is written down, and 96 stays as it is.
- The other half, with a discard, is not tried: by a pair of histories found by hand and not run (`K10i-lower-bounds.md`), no rule and no format
  closes it with the whole publication under one flush, so the second flush of `strict` stays.

## What is left open before the matrix, 2026-12-23

The user, after the price of D61: what is left of the findings is closed first, then the matrix. By [FINDINGS.md](../../docs/en/FINDINGS.md), without what the models have
closed and only the driver has yet to take:

| Finding | What happens | What is known of a way |
| --- | --- | --- |
| 75, the change of the table | one write or flush refused at the suspend of a reload: the next table gives the old data, or zeros, and its flush succeeds, silent | the chunks that failed handed over, as the bitmap and the pin marks are, or failed by the next table; a choice. **Closed in the models the same day**, handed over, see [below](#75-and-120-closed-in-the-models-2026-12-23) |
| 120, the resync, found with 75 | a write of data and a flush refused: a parity of no data in a stripe clean in the log; a rebuild fails, never wrong data | a stripe operation waits for a sync after a write back that failed. **Closed in the models the same day**, agreed by the user |
| 35, the rebuild | a tombstone left from a resync before, the stripe marked again: a rebuild fails that could be made | RAM knows of it where no crash came between; each member with a tombstone tried both ways would do after one too. **Closed in the models the same day**, tried both ways, see [below](#35-closed-in-the-models-2026-12-23) |
| 91, what is left of it | the lost data still given by the cache of the drive as its rewrite begins, then a crash: a read error | none: the rule that closed it gave old data after new (105). A way, or two histories that show there is none, as for 96 |
| 34, the format | the CRC is linear | another function, with the widths D61 needs for the CRC and the one before it. The width decides on the rebuild too: with 48 bits no rebuild keeps a chance of 10⁻¹⁵ a chunk of a wrong value, not even with one value a sector ([D67](../../docs/en/DECISIONS.md#d67-a-rebuild-tries-each-discarded-member-both-ways)) |
| 40, the format | the last group may be short, and a burst then takes more than m members of a stripe | no short group, the last full one made longer, up to twice |
| 39 and 77, with the format | a block of the bitmap with no good place left: its range reads as written, so old data in place of zeros | goes with where the six places lie, whose price on the two drives is measured |

Not among them: 96, 98, 114 and the read error of 115, which the level `strict` closes ([K10j](K10j-reliability-levels.md)); 44, of the tests of the driver; 119, decided in D64.

The order: 75 first, as it is silent and takes one fault, agreed by the user the same day; then, as proposed, 35, then 91; then the format in one change, 34, 40 and the six places with 39 and 77.

## 75 and 120 closed in the models, 2026-12-23

The user's choice: the entries that failed go to the next table, data and all, where the bitmap and the pin marks are taken over already ([D65](../../docs/en/DECISIONS.md#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write)).

- `model/Table.tla`: a reload no longer counts the chunks that failed as lost but leaves the history of the contract as it was, so whatever the next table does not take breaks
  NoSilent. It takes over all the old one owes (`Owes`): the entries that failed, the kept ones with the mark that a flush was refused, the CRC of a first write back from its
  kept entry. The parity in RAM is not handed over: the log marks the stripe, and no invariant asks for more.
- A reload as a table read only is new there. By reading, the driver gives such a table the pin marks but not the bitmap (`written_take_over` asks for a table that may write),
  so the chunks first written since the last good sync read as zeros under it, without an error. TODO said it takes the bitmap; put right. By D65 it takes all, and fails a flush
  from above while it holds any of it; confirmed by the user the same evening.
- New configurations: `TableHandedOver.cfg`, `TableReadOnly.cfg`, `TableShut.cfg`, `TableThreeRefused.cfg`; `Clean` says now that a good suspend leaves nothing to take over. Seven new
  mutations, each part of the rule left out; five older ones brought to the new text. One of them, `table-suspend-forgets-the-failed`, was caught by a read that failed; now the data is in RAM, and it takes three refusals, the write and both syncs of the suspend since D66, and the next write back to show it, OutAfterData.
- `Copies.tla` has no kept entries, so its next table lets go of what was written since the last good flush: more than the driver may do, what holds there holds. A comment only.

**120, found on the way**, by the last of these with two refusals, with no change of the table in its history; one write is enough to show it in the model of the sync.
A write of the data is refused though the drive took it into its cache; the resync reads it there and computes the parity; a refused flush drops it. The chunk goes back to its old data,
the parity does not, the next write back adds its difference to it, and the stripe leaves the log. Two faults of one cause, no wrong data (run, with damage on top), so within D49; the
protection is lost unseen. It was in the bounds of the model, but no configuration had a refused write of data beside a flush that drops: one more pair for the matrix.

*Closed*, agreed by the user the same evening, [D66](../../docs/en/DECISIONS.md#d66-a-stripe-operation-waits-for-a-sync-after-a-write-back-that-failed): a stripe operation that reads the members,
the resync among them, waits for a sync while a write back of one of them has failed since the last one; after the sync the member is settled in place, as D61 has it, and the parity is
computed from that. It was tried in a copy of the model first. It only takes steps away, so what passed still holds; a sync comes anyway, as its pin mark asks for one, so nothing waits
for good (reasoned). It costs a sync after a write that failed. New: `SyncParityDropped.cfg`, `SyncFailsDropped.cfg`, the pair no configuration had, and two mutations.

**For the driver**, from reading `src/`, when it takes D56, D65 and D66:

- the entries go where `dcorr_take_bitmap` takes the bitmap and the marks, under the lock of the list, before anything of the first resume can fail: device mapper destroys the old table also if it does;
- `CACHE_ENTRIES` is fixed when the module is built, so there is room for all; the pages are swapped, as those of the bitmap are;
- `written_take_over` drops its condition that the table may write; `dcorr_map` passes a flush of a table read only down only while the table holds nothing of another;
- D66 goes by `write_failed` of a metadata area, in `cache_resync_marked` and where a write back in a stripe marked picks its members;
- the tests: the enumeration of faults, which found 75, with a reload; and one for a table read only between two others.

## 35 closed in the models, 2026-12-23

Agreed by the user: every choice of the discarded members tried, and then each tombstone an unknown by itself ([D67](../../docs/en/DECISIONS.md#d67-a-rebuild-tries-each-discarded-member-both-ways)). The user's remark: it is the search
the four tries of D44 are a part of. The bound of eight members, proposed first, was dropped at the user's word: it depends on the CRC, which is still to change, and is counted and
measured with the driver.

- `model/Parity.tla`: DiscardRebuild first without its exception of an old tombstone, which the tries of before break in 10 s; then the search; then the exception of a tombstone that hides
  damage taken out too, which only the single unknowns stand. What is left out is a discard a crash undid after its resync: D61, point 8, closes that, and this model stays as the driver is.
- 35 is wider than it was written down: with no tombstone and no sync, two discards with a resync between them do.
- `InitFull` is a second start of that model, a full stripe at rest: a history of discards takes K writes more from an empty one. New: `R3t.cfg`, `R3u.cfg`, two mutations; four older ones
  brought to the new text.
- *For the driver*: the search goes in `cache_rebuild_chunk` after the first tries, one member changed at a time, so each step is one addition of its data and one CRC of the sector
  (reasoned). To be counted there: the bound on the values, by the width of the CRC, and what it says of the width of a stripe
  ([TODO_OPTIMIZATION](../../docs/en/TODO_OPTIMIZATION.md)).

## The runs of 75, 120 and 35, 2026-12-23 and 24

On the models as they are committed, counted by what has a result, not by the lack of a failure:

- **The sync and the change of the table**, 49 configurations, whole, each as it should. Thirteen have fewer states than before, all of them with a write or a flush refused, as D66 only takes
  steps away or as the next table takes over what failed; the others have the same.
- **The parity**: `M1`, `M1d`, `R2d`, `R3`, `R3t` and `R3u` whole, and the six of the contract. Where the count of the model of 2026-12-17 was known it is the same to the last state, so the search of D67 adds
  no behaviour there. `R2d.cfg` had not been run whole since: 492,159,882 states in place of 351,847,711. `M2`, `S2`, `S2d`, `Faults`, `Faultsd`, `M2d`, `Lived` and `Sim`
  simulated, 200,000 behaviours each.
- `Live.cfg`, the liveness, whole: 199,835,891 states, about twice those of `M1.cfg`, as a check of liveness cannot take the two values for one another. It went over its memory at first and was run again alone.
- **The 190 mutations**, each caught, on the files as they are; five take more than a minute.
- **The traces of the driver**: 86 of the 97 as they say, the 11 of the bitmaps refused since D54, as before.
- *Not run*: `CopiesNew.cfg`, 98 minutes of TLC and nearly all the memory of the host, whose model D65 to D67 do not touch but for a comment. The farm, as the driver did not change.

On the way `tools/tlc.py` was put right: its queue took the memory of the host once, as it started, so one begun while others held it cut its runs short for good and gave none of them more.
It is measured at every step now.

## What was decided on 2026-12-23

In the night another session, in a worktree of its own, sorted the 42 findings of the protocol by kind and read the sources on what cannot be
better: `K10i-findings-by-kind.md`, `K10i-lower-bounds.md` and `K10i-night-questions.md`, in this directory by a commit of their own. In the
morning the counts were checked against FINDINGS.md, the same 42, and what it says of the models where it was looked up; the sorting itself and
the summaries of the papers were not gone through again by their sources.

| Question of the night | Decided by the user |
| --- | --- |
| The form "publication" has the name of a term of the glossary | The form is called *claim* |
| A fourth kind, progress, for 2, 3, 4 and 11 | Taken, checked apart from the outcomes of a read |
| The cache of the drive as a fifth thing shared, a column for the witness of a choice | Both taken |
| 81 says a little more than its pair proves | Narrowed, in FINDINGS, D54 and RESEARCH: shown for the rules of choice, not for every order of the writes of a resume |
| 96, its half with a first write back | Tried in a copy of the model before the matrix, item 4 above |

The first three are in [the plan of the matrix](K10i-fault-matrix.md). Beside them, for [D60](../../docs/en/DECISIONS.md#d60-three-levels-of-reliability-over-one-format-above-a-floor-of-guarantees):
the table of generations is published at `optimize` too, in every sync that wrote entries, as D61 takes the CRC before out of force by it.

## More checks of the documents, 2026-12-23

The user asked what `tools/check-docs.py` checks and what is missing. Six checks more, of what goes out of date unseen as the models change: the
configurations named in the English documents; the row of each in DEPLOY, a known fault with its invariant; the configuration and the invariant of each
mutation; the counts of FINDINGS; the invariants PROTOCOL explains; the decisions named. The first found five old names in TODO at once.

Controls: a copy of the tree broken in one place at a time, ten ways, each check by one at least: each named, and the tree itself gives the three
problems of `docs/ru` alone. It compares no numbers: that DEPLOY still had 155 mutations was seen by hand, see
[T7](T7-site.md#the-numbers-of-the-models-kept-by-the-tool-the-user-2026-12-23-not-urgent).

## The two faults added: an emulated FUA, a cache lost, 2026-12-23

Items 1 and 2 of [before the matrix](#before-the-matrix-the-fua-of-a-drive-that-has-none-and-the-price-of-d61-the-user-2026-12-22), in the slice, the sync, the
copies and the change of the table.

**How they are in the models.** No constant more: a configuration has them by names in `Failing`, `Lies` and `Lying`, so those of before kept
their states.

- The flush of an emulated FUA, by the place written: the pair, the data in place, the log, a cancel; and of another chunk, stripe or block
  (`other`), of which only what the drive drops is seen. Good, it makes all that ended before durable; lying, it leaves the write in the cache;
  refused, it fails the write and may drop any of the cache.
- The cache lost: all of it gone at once, what had gone to the medium before being the step there was already (`Destage`). In the slice also between
  a write with FUA and its flush, which then succeeds with nothing left ("gone"): no configuration has it yet, as 115 comes first; the ways to
  close 115 were run with it.
- `Bitmaps.tla` has the cache lost, as it has the publication, not the emulated FUA: beside a write of the log or a cancel nothing of its block is in the cache,
  and the slice has both.

**What was read first**, in Linux 6.18: [RESEARCH.md](../../docs/en/RESEARCH.md#what-linux-does-with-fua-and-with-a-drive-that-restarts-2026-12-23). Two things there changed the
rule as the plan had it: a device of LVM or md always says it has FUA, so the driver cannot ask; and each of the two copies of a pair may have a
flush of its own.

**What came of it**, findings 112 to 116:

| Finding | One fault | What it does | State in the models |
| --- | --- | --- | --- |
| 112 | the flush of an emulated FUA refused, of any chunk | data a later flush acknowledges is nowhere, a read fails, no crash | closed: any write with FUA that fails counts as a refused flush |
| 113 | the same, of one copy of a pair | the other copy, said to be written, is gone too: a read fails after a crash | closed: that copy is written again alone before it counts |
| 114 | that flush lies after the pair | a read of data acknowledged fails after a crash | a limit below `strict` |
| 115 | the cache lost with nothing told | before the first flush of a sync a read fails, no crash; before the publication's zeros or old data, silent, after a crash | the wrong data closed, the read error a limit below `strict` |
| 116 | an ordinary refused flush, D59 and D61 as committed | a chunk nobody touched reads no more after a crash, as its neighbour's block was dropped and its generation published | closed: a block last written with no FUA is written again first |

116 is no fault of the two: the copies had it since D61, and no configuration that drops both copies checked `Kept`. The first form of its fix had a
hole of the same kind, found by reading the diff: the next table after a refused suspend was not told that the block has to be written again. `Kept`
cannot be asked there, as what was written since the last flush goes with the table (D56, a limit), so `KeptOld` asks it of the chunks nobody wrote
(`CopiesReload.cfg`).

**The ways to close 114 and 115**, each in a copy of the slice (`~/.cache/dcorr-tla/variants-114-115`), two writes or discards and a crash, the first for the
pair alone, the last two with all five invariants:

| Way | Closes | Price |
| --- | --- | --- |
| The pair in turn, each copy with a flush of its own | 114, one lie, not two in a row | a flush of the whole drive more for each street rewritten, on a drive with no FUA |
| One place of the publication read back after its flush, before the ack | the silent half of 115 | a read of 4 KiB for each block a sync publishes, one about 3% of a write and a flush ([measured](../../docs/en/RESEARCH.md#a-read-back-after-a-flush-measured-2026-12-21)) |
| And what was written since the last good flush read back after the first flush of the sync | 115 whole | a read of as much as was written; small for a sync after a few writes, dear for a stream |
| All three at once, with the cache lost before the flush of an emulated FUA too | 114 and 115 | their sum |

A canary, one sector read back for all of a batch, closes nothing in a model, as the drive may have written it to the medium alone; it lowers the
odds. Linux tells of a restart of the drive in the log, by an event to user space and, for SCSI and USB, by a counter in the kernel: of use to the
program beside the driver of [K10j](K10j-reliability-levels.md), not to a sync.

**Decided by the user, 2026-12-23:**

1. The rules of 112, 113 and 116: [D62](../../docs/en/DECISIONS.md#d62-a-write-with-fua-that-fails-counts-as-a-refused-flush-and-a-block-it-may-have-dropped-is-written-again).
2. 115: the publication read back at every level, what was written since the last good flush at `strict` only:
   [D63](../../docs/en/DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack). The first is in the slice, the bitmaps and the sync since; the second comes with the levels,
   so `KnownCacheLost.cfg` and `KnownSyncCacheLost.cfg` stay. The price of a read back goes into item 3, measured with that of D61.
   Its first form had no end (117): "not there, published again" goes on for ever over a place that never shows the block. A mutation showed it, whose run
   did not end at 131 million states. Now another place of the group is asked, the block is published again once, and then the sync fails as by a refused flush;
   checked with the cache lost twice.
3. 114: the pair in turn at `strict` only, a limit below it. To be asked in [the matrix](K10i-fault-matrix.md) first: whether it takes a flush more at all.

**Found in checking it: the cache lost twice, 118.** After a discard, one block for the bits and another for the table of generations:

1. the sync of the discard is acknowledged; the cache is lost with the zeroed entries in it, so the medium keeps the CRC of before the discard;
2. the first write after the discard, its pair and its data, with no FUA, are lost with the cache too;
3. the sync of that write publishes the bit and the table in one batch, and a crash keeps the block of the bits and drops that of the table.

The CRC of before the discard is in force again and accepts the data of before it, where zeros were acknowledged: the old data, silent. Two lying flushes do the same, the last of the
first sync and the first of the second. Two faults of one cause, which point 2 of D49 does not allow. The slice cannot show it, as it keeps the bit and the table in one block. The mutation of 117 hid it for a while: its configuration broke the
same invariant by itself, so the mutation was "caught" for nothing.

| Way, each in a copy of the model of the sync | The cache lost twice | Two lies | Price |
| --- | --- | --- | --- |
| The bits and the generations of the same chunks in one block | closed, 2,057,480 states | closed, 896,891 | no write and no flush more at a discard; the same room, 13 blocks a group of 1 GiB against 8 of bits and 5 of the table; a sync after rewrites far apart publishes up to 2.6 times as many blocks, one for 77 MiB of slots against 216; one after first writes close together one block for two, far apart as many |
| The zeroed entries read back after the last flush | closed, 3,327,276 | not, as the cache answers the read | a read of 4 KiB for each block of entries zeroed: 1.8 GiB for a TRIM of 100 GiB |

**Decided by the user on 2026-12-23: the first**, [D64](../../docs/en/DECISIONS.md#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header), with the block written out byte by byte at the user's word. It only takes
behaviours away from the model, a crash or the drive no longer parting the two. Writing the bytes out showed 119: the generations of 4 bytes had no rule for the
end of their count.

**What was run, 2026-12-23**, on the models as they are committed, counted by what has a result in the record of the checks, not by what failed:

- 168 of the 178 configurations of the slice, the copies, the bitmaps, the sync and the change of the table, whole but for the two simulated
  (200,000 behaviours each): every one with the result it should have, the 16 known faults among them. The counts are in [DEPLOY.md](../../docs/en/DEPLOY.md#checking-the-model).
- Not run again: `SliceAckedLostOld.cfg`, `SliceDiscardLost.cfg`, `SliceDroppedTwoCrashes.cfg`, `SliceFaults.cfg`, `SliceRestart.cfg`,
  `SliceTornCrashesNew.cfg`, `SliceTornCrashesOld.cfg`, `SliceTornEntriesOne.cfg`, `CopiesMisdirectedData.cfg` and `CopiesNew.cfg`. In the last two
  nothing is refused, and every other configuration of the copies of which that is true gave the count of states of before D62. Of the slice every
  other one of before D62 and D63 gave the same count, those with the same faults and fewer writes or crashes among them. No mutation rests on one of
  the ten. **In the evening of the same day** nine of the ten were run whole, each passed, each with the count of states DEPLOY has of before; only
  `CopiesNew.cfg` is left, 98 minutes of TLC.
- The 179 mutations of `model/MUTATIONS`, each caught, each on a configuration that passes without it.
- The 97 traces of `model/traces`: 86 as they say, the other 11, those of the bitmaps, refused as before, till the driver takes D54.
- Not run: `model/Parity.tla` and its contract, whose code did not change; the farm, as the driver did not change.

## 96 with a first write back: no way without a flush more, 2026-12-23

Item 4 of [before the matrix](#before-the-matrix-the-fua-of-a-drive-that-has-none-and-the-price-of-d61-the-user-2026-12-22), tried in a copy of the slice
(`~/.cache/dcorr-tla/variants-96`). **It fails, and so does any other rule.**

- *The rule*, a resume that takes a chunk with its bit clear for written where its pair is above the table and its data passes, gave the data of a chunk after its
  discard was acknowledged, where today a resume rightly gives zeros.
- *Why no rule does*: two histories leave one image, the log, the generations and the parity included. A chunk is written for the first time, the first flush is
  good, the one before the ack lies, the write is acknowledged, a crash drops the publication: the read must give the data. The same with a discard after the write
  back, and the flush from above after it: the read must give zeros. Each has one lie and one crash. Asked of the slice as it is, as two invariants that say an image with
  its one obligation is not reached: both are broken, with the parity deferred and without.
- So the other half of 96, with a chunk written before, for which the night had a pair by hand, and this one stand alike: with the whole publication under one flush nothing closes them,
  and the second flush of `strict` stays, or something durable by a write of its own before the ack, which is a flush too on a drive with no FUA.

## R4: a rewrite in one batch, 2026-12-24

The other session, in its tree `research-open`, looked for what a third CRC in the entry would give (91) and found on the way that with two parities the pair of a rewrite needs no FUA: the old data is on the device twice more. The user took it as the
basis at midnight, and at 01:35 left its rules to the two sessions for the night, to be described in the report: "you may choose the rules you think the best, but describe them in the report; make a finished version". So
what is below was chosen, not confirmed, and it was dropped the same noon for [every pair before any data](#every-pair-before-any-data-in-place-of-r4-2026-12-24), which the user took. It is kept, as the findings 122 to 142 are of it; till then its first half had the number D68, its second D69.

**Chosen.**

1. The first half: the pair, the data and the pairs of the parities in one batch with no FUA, a flush, one copy of each block of entries read
   back, the parities, a flush, the publication, a flush. Three waits in place of four, nothing in the format.
2. At `strict` the same with its batch in two parts, a flush after each, in place of the pair in turn: five waits in place of seven, with the publication split.
3. The second half, the parities beside the publication: two waits, one bit a chunk in the format, seven rules more. An option for `optimize`, never in `model/`.

**The rules of the first half**, in short: (1) at m ≥ 2, for one chunk of a stripe at rest whose old data both parities give; (2) the batch; (3) until a flush has covered it neither a parity nor another chunk of the stripe is written; (4) the read back; (5) then the parities, and no generation published
while they are in RAM only, the entries of the parities of a stripe that waits for its resync with both CRCs in force (138), the CRC before in a pair written again that of the parity on the device (141); (6) after a crash a chunk with no CRC is written again in place before another of its stripe is (124), and a discard
waits for the resync (137); (7) a rebuild tries chunks that pass their CRC as unknowns too.

**The rules of the second half**, on top of them: (1) the parities in one batch with the publication, with a mark in the entry of the chunk; (2) they are read back after the second flush (129); (3) a chunk is in doubt after a crash if its stripe is in the log, its entry has the mark and the last publication took its CRC before out
of force, and then stands by the new CRC, by a parity that gives the new data, or by every parity giving the old (126); (4) such a chunk is settled before anything writes over what tells the doubt, all those of one block of entries together (127, 132, 136); (5) a parity counts for a rebuild by its CRC before too (130); (6) the
bit of the stripe leaves the log after two flushes (128); (7) a discard drops the parities held back with their mark (131).

**Why so.** The yardstick for the second half was set before the measurement: worth its rules if the ack comes a fifth sooner for one rewrite or for 32 on either drive. On the NVMe drive it does, 30% and 21%; on the HDD it gives nothing
([the price](../../docs/en/RESEARCH.md#the-price-of-a-rewrite-in-one-batch-measured-2026-12-24)). But it gives up what the first half has against a lying flush: one lie costs a whole block of entries, and two of one sync give the old
data with no error. That is what `optimize` is for, and no more than that.

**It answers the first link of [the matrix](K10i-fault-matrix.md)**, whether 114 can be closed with no flush more, by the way named there: the parities held back until a flush has covered the pair. Where they are, a lie of the
flush of the pair costs nothing. The lie of the flush that covers the batch takes its place, so `strict` still needs one flush more, but two fewer than before.

**98 needs no flush of its own.** Asked again with the entries of the parities in the model of the sync, a first flush that lies leaves no clean stripe with an old parity: a sync that wrote a parity publishes its entry, and the flush of that
publication is the second one before the clear. In the order of D61 too, with one parity (1,436,987 states) and with two (5,744,975); with no entry it breaks at once. The slice showed it only because its parity has none. So `strict` has a
flush fewer. Point 8 of [D68](../../docs/en/DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush) keeps the bit where the block of the entry was held back.

**Found on the way**: 121 to 125 of [FINDINGS](../../docs/en/FINDINGS.md), by day 137 to 141, and in the second half 126 to 132 and 136. 121 is not of R4: it is in the design of D59 and D61 as committed, one loss of the cache and a whole block of entries stale, those at
rest among them; the read back, taken over by D68, closes it at every level.

126 to 132 and 136 are of the second half, found in copies of the models before it was written down here: each is one of the seven rules of it, and what a reader would have seen is in FINDINGS. 133 is of the model of the copies.

**Asked again.** A control that passed showed that the invariants of the sync for a run with one fault do not ask of a member whose rewrite the crash cut (135). So the five configurations with no write of the data lost ask `Given`, and
`model/SyncGiven.tla` asks the rest of every member, with no change to a module and so with no result lost.

**Asked more widely, by day.** By six in the morning all 107 configurations of the first half had passed whole, and it was called checked. It was not: the other session counted that none had more than two writes or discards, where 21 of the older ones have three. The first runs with three found 137: a
chunk a crash had cut, discarded before its repair. Looking for what else takes from RAM what the design waits for, it then found 138 by reading, in the one place that rule 5 had marked as reasoned: the block of the entries of parities is of 56 stripes, and published for another it takes the CRC out of force that still gives the data
of the cut chunk. That is acknowledged data lost by one write and one crash, with no fault of the drive. The same way of reading, which writes the model takes for sure, gave 141: a repair in place could not be lost there. All three were closed; the shared block, a lost repair, a refused write of a parity and the
publication of `strict` in two halves are in the model of the sync now.

What was asked since: the constants of all configurations of the slice laid out by pairs of a situation and a fault, most pairs in none of them, the committed ones included; so a grid with every situation (three writes, two crashes, both, a restart, a torn entry, a chunk never written, tables read only, no flush from above, a parity deferred, the block shared) and
every single fault, in the slice, the sync and the copies, in the order of D61, with two parities and at `strict`; and every older configuration again with rewrites in one batch. The generators are kept beside the runs, not in the tree. The grid found 140, of tables read only, in the design of before; it was looked at in part when R4 was dropped, and goes on with the order in its place. The other breaks were questions too strong or a model too free, so far fifteen: in the model of the copies five of a refused flush that drops data, for which it has no kept entries, four of its bits and its table chosen apart at a crash, which one block rules out (D64), and two of a restart of the host beside a copy lost, where the contract
leaves the value open, all eleven read by both sessions; in the sync three of one parity and a write lost in a stripe written at a crash, a limit of REQUIREMENTS, and one of FlushKept beside a repair in place refused.

**Tried and not taken, for the matrix**: three rules that give a chunk at rest after a crash in more cases, in the list of open things ([TODO](../../docs/en/TODO.md#integrity-and-durability)); the copies are in `~/.cache/dcorr-tla/variants-r4-sweep/b`.

**Proposed for the rules of checking**: a new order of the protocol is run on every configuration there is, not only on its own; a place marked "reasoned" because a model leaves something out is modelled before the decision is called checked.
Two ways to break a text sooner than the look in breadth of a minute, tried on 2026-12-24 with one rule taken out at a time. Walks at random (`tools/tlc.py --simulate --behaviours 150000 --depth 45 --workers 1`): of four histories known to break, 18 to 24 steps deep, they found one in 4 s that the
breadth had not in 60, a second in 59 s, and two not in 100 s, so with nothing found they say little, and come beside the look in breadth, not in its place. And fewer steps for a history that can be named, by an ACTION_CONSTRAINT of the configuration: what breaks then breaks without it too, and `SyncSharedLost.cfg` so ends whole in a minute and a half.

**Left for the next change of a module**, as each makes every run of it anew: the split of the publication at `strict` is in the model of the sync alone, not in the slice; and the model of the copies chooses the bits and the table apart at a crash, which `model/CopiesGiven.tla` over it does not.

**Run.** The first half, before 137 was found: 107 configurations whole, 770 million states, two of them known faults; 196 of the 205 older ones whole on the same modules, and all 210 mutations caught. By day, with the block shared and three writes: four more whole (`SyncShared.cfg` 690,918, `SliceBatchThree.cfg` 11,991,587,
`SliceGivenBatchLostThree.cfg` 36,190,952, `SliceGivenBatchLostReadOnly.cfg` 20,850,754). The second half, in copies: 40 of its 68 configurations whole, the largest of 39,690,877 states, and 13 of its 14 controls caught.

## Every pair before any data: in place of R4, 2026-12-24

**Where it comes from.** Four holes of R4 in one morning, 137, 138, 141, 142, two of them acknowledged data lost by one crash with no fault of the drive, have one root, as 123 and 124 of the night before: a crash may leave a chunk with no CRC of its data, and from then on it hangs on both parities, their entries, the CRC before in them, the
generation of their block, their bits, and on a repair. So the question was what R4 gets for that, and whether it can be had without.

**What was not asked.** In R4 the data goes with its pair because it was drawn for two waits, the parities beside the publication. Cut down to its first half, three waits, nobody asked whether the data still has to. It does not: D61 has four waits only because the pairs of the parities go after the data, and with
the new parities computed before the first write, as R4 has them too, their pairs can go before it. That gives three waits, the same writes as R4, and a CRC in force on the device before any data, always. The rules, and what is not taken, are in [D68](../../docs/en/DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush).

**Taken** by the user on 2026-12-24 in place of the first half; the second half is set aside, with its price in [TODO_OPTIMIZATION](../../docs/en/TODO_OPTIMIZATION.md).

**What is of any order.** Looked at in the same way, by what each rests on, three rules are owed by any order with a parity that has an entry, D61 with them, and each was found with one lost write and one crash that lose acknowledged data: both CRCs of a parity in force while its stripe waits for its resync (138, found in R4 with
no fault at all), the bits of parity slots by slot (143), and every other chunk of a stripe marked tried as an unknown (144, with two parities). In the order of D61 with two parities they break at 846,581, 255,028 and 1,574,317 states. With the last of them the rule of 137 is not needed: `SyncGivenThreeWrites.cfg`, which
broke without it at 1,053,296 states, was not broken at 3,672,560.

**Compared with D61** by the other session, both orders made from one text and walked at random: nine kinds of faults by nine questions, 79 of 81 the same. The two others are a chunk damaged, `AckedGiven`, found in this order sooner, and in a smaller model in both (the limit of REQUIREMENTS, damage in a stripe written at a crash);
and a misdirected write, found in D61 alone. Three chunks of a stripe, with nine faults: no difference.

**Run.** Whole on the last text by 2026-12-26, 16:09, on both hosts: 468 of the 503 configurations of all the models, 25 that break by a limit as they should, nine simulated only as before, and `SyncGivenThreeWritesDamage.cfg` not whole; each of the 306 mutations caught ([D68](../../docs/en/DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), "Checked"; the log at the end of this file).

**The price.** [Measured](../../docs/en/RESEARCH.md#the-price-of-a-rewrite-in-one-batch-measured-2026-12-24) on the NVMe drive: with one flush the time of R4, 7.7 ms to the ack of one rewrite against 15.0 in the order of D61, and with one parity half the time of D61 as well.

## Where it stopped, 2026-12-24, 14:30

Stopped at the user's word, to go on when they say so; until then what comes up is only written down here. Nothing of ours runs on either machine, nothing is committed. All times by the clock of the host. The other session was stopped a few minutes earlier, its own list is in `plan/steps/K10i-open-findings.md` of its tree.

**In the tree**: D68 in all four models, `Copies.tla` with its configurations and controls from the other session, 361 configurations, 228 mutations, each of which applies; the documents rewritten but for what is listed below.

**Two errors of `model/Sync.tla`, found by reading minutes before the stop.** They are put right in the tree and not checked: nine configurations were looked at for less than a minute, none broke. Not in FINDINGS yet, their numbers are 145 and 146:

- *The flush over the pairs could be refused only where a FUA could* (`"fua"` in `Failing`), which 33 of the 35 configurations of the sync and of the change of the table that refuse a flush do not allow. So the refusal of the one flush D68 adds was asked almost nowhere there. The slice and the copies had it right.
- *A sync that holds back the block of the entries of the parities and has nothing else to publish flushed a second time all the same*, which the driver will not do. So point 8 of D68, the bit of a stripe leaves the log only with the generation of its parities, could be taken out unseen: not broken at 5.5 and 5.1 million states. With the step put right it breaks `ClearAfterParity` at 133,772 states with
  one parity, after a crash and a resync, by one flush that lies. What D68 says of point 8, that it was run in the order of D61 and breaks there, is to be run again or taken back.

So every result of the sync and of the change of the table is of the text before, kept as `~/.cache/dcorr-tla/variants-r4-orderA2/before-copies/Sync-before-145.tla`, and has to be made again.

**To run**, in this order:

1. The sync and the table on the new text: first the 33 and those with `Shared`, a minute each, then all with their mutations, then whole (`finalA.sh` on the second machine, after the models are copied there again).
2. The slice, whose text has not changed (`run-final-slice/final.sh` on this host): of the quick look 27 were still waiting, nothing broke; then all of it whole.
3. The copies, whole: nine large ones on the second machine (`copiesA.sh`: Two, Damage, Fails, FuaRefusedOld, MisdirectedData, Opening, Refused, Restart, New; FuaRefusedNew and LostCopy are whole), and those left of the queue of the other session, named in its list. Who runs these is open, as it was stopped with them.
4. The pairs of faults for 134, anew on the new text (`pairs3.sh`): 24 of 316 were whole, and two lies, over the data and over the publication, give wrong data, as known.
5. The grid of situations and single faults, and the older configurations with two parities and at `strict`, made anew on the new text and walked at random (`run-grid`: `mk_grid.py`, `mk_rest.py`, `walk.sh`): 81 of 492 walked on the old one, nothing found but three questions that were too strong, damage in a stripe a crash caught and a lost write of a member deferred, put right in `mk_rest.py`. To add there:
   the flush over the pairs lying, in the sync, and the shared block with a restart of the host.
6. The price of D68 at `strict` and on the HDD, once no checker runs on this host (`price-r4/price8.c`, `quiet8.sh`, written, not measured).

**Controls.** To add: point 8, `Clearable` without `ram.fp = ram.ft`, on `SyncSharedLie.cfg` with one parity. Two look empty in the new order and wait for their whole runs, to be taken out if nothing catches them: `table-pair-of-a-rewrite-not-handed-over`, as a member written again is never left without a flush (asked as an invariant, 68,943 states and random walks over the 18
configurations of the table, not broken), and `batch-pair-not-written-again` in the slice, as a refused flush gives the write back up before any data. Every rule of the new order was to be tried without its guard; done for the stripe at rest, the pairs with FUA, the read back and the held block, which gave eleven new controls today. Left in the copies: seven conditions, in the list of the other session.

**Documents.** The markers `@@...@@` in DECISIONS, FINDINGS, TODO, DEPLOY and above, by the results; the rows of the new configurations (`tools-of-runs/deploy_rows.py --write`) and the count and time of the mutations in DEPLOY; the excerpt of `SyncBits` in PROTOCOL, whose indentation has changed, and the names of the two controls above; 145 and 146 with the counts of FINDINGS;
the note in the memory of the session. Then `tools/check-docs.py`, what is ours off the second machine, and one report to the user: the rules and why, what was not taken, the findings since 121, the price, what ran whole and what did not, the limits, and the commit, which is theirs to decide.

**What came up since, by 17:02 of the same day.** At 16:55 the user told the other session to go on and to write to this one. On the record of that session four files were changed here, then the harness let neither a run nor a further edit through, as the stop had not been lifted in this session. So nothing was run, and all of this is not checked:

- *The correction of 146 asked too much.* It took the second flush for needed where the bits of the slots of the parities differ from those on the device, which the driver does not know: a publication lost after a lie would have been written again by the model alone. `model/Sync.tla` now compares them with `ram.pt`, the bits as the table has them as far as RAM knows, beside `ram.ft`. With it the
  narrowing `OthersAfterTheCrash` of `model/SyncGiven.tla`, which else let a block be held back before the crash where nothing was to be published, the mutation `sync-parity-bits-held-back`, and the excerpt of `SyncBits` in PROTOCOL. The text of 14:30 is kept as `before-copies/Sync-1430.tla` and `MUTATIONS-1430` there, that of `SyncGiven.tla` is not: its last condition was one line,
  `ram.pc = "bits" /\ ram'.pc = "flush2" /\ n.crashes = 0 /\ ~ram.again /\ ~ram.half => ram'.fq = ram.fp`. The control of point 8 is not in yet.
- *The copies have an error of the kind of 146*, found by the other session: their sync always flushed three times, where the driver leaves the second flush out if nothing was to be published and the last one if nothing was sent, so a first flush that lied was put right by the next before anything else happened. By its word so since D48. It looks at a corrected text; if that stands, every result
  of the copies is to be made again, `CopiesFuaRefusedNew` and `CopiesLostCopy` of the second machine too, which are not to be merged, and `Copies.tla` in this tree is the old one. By its word the slice and the bitmaps have it right.
- *Who runs what*, agreed with the other session: the copies all of them, the nine large ones too, and the grid of item 5 once the text of the sync stands; the sync, the table, the slice and the pairs stay here.

## Gone on, 2026-12-24, 17:05

At the user's word, on both machines; no commit. The text of the models changed several times that evening, each time for an error; no whole run counts from before 18:10.

- *Point 8 of D68 run again.* Without it, one flush that lies and a crash: with one parity `ClearAfterParity` breaks at 135,363 states in the order of D68 and at 149,324 in that of D61, where with it `SyncOneSharedLie.cfg` is whole, 246,771 and 285,901 states. So the statement of D68 stands, for one parity. Its control: `sync-log-cleared-while-the-generation-waits`.
- *Faults no configuration of the sync allowed*, counted by the other session from the files: at `strict` no refused request, no restart, no second crash and no shared block; the shared block with no restart and no lie over the publication; two crashes with no refusal and no lie; a parity refused in one configuration alone. Twelve small ones for them, with one parity: `SyncSplitOneRefused`, `RefusedNew`, `Restart`, `Crashes`, `Shared` and `SharedLie`, `SyncOneSharedRestart`, `SharedLieAck`, `RefusedCrashes`, `LieCrashes` and `LieRestart`, `SyncParityRefused`.
- *A lie over the pair, then a refused flush that drops it*, asked by the other session: no configuration of the slice had a lie and a refusal together, `SliceBatchLieRefused.cfg` does, for wrong data.
- *Errors found, 147 to 153*, the numbers are those of [FINDINGS](../../docs/en/FINDINGS.md). Of the protocol three, all in the order of D61 as well: 150, a parity computed from an old one after a sync that held its block back; 151, the pair of a parity with the CRC of one that never came to the device, which with two parities, a lost write, a restart of the host and a crash loses acknowledged data; 152, a
  neighbour in the block of a write back that failed settled in RAM alone, which with a lost write gives the old data with no error. Rules: points 10 and 11 of D68, point 10 of D61. Of the models four: the copies always flushed three times (147); a FUA refused elsewhere was not allowed amid a write back (148); the change of the table had no damage (149); a resume saw what the cache of the drive held (153).
- *How they were found*: by the count of faults for each situation, by reading each other's model with four questions, now in [TRAPS](../TRAPS.md), and by an invariant, what RAM holds for settled is settled on the device. `ParityOfData`, `ParityRight`, `MembersBelow` and `ParitiesBelow` are asked in every configuration of the sync and the change of the table that is no known fault, but for those where they would
  break before what a control is to show.
- *Controls out*: `batch-pair-not-written-again`, whole without it, 9,539,361 states; `table-pair-of-a-rewrite-not-handed-over`, as by the text of the model an entry not read back is one of a first write or a zeroed one, for which the two forms are the same; `refused-pair-published`, as since 152 a newer generation is published in any case, with `refused-block-without-the-mark` in its place.
  Three dead definitions out, which no configuration asked: `StaleLogged`, untrue since D59, `Readable`, `CopiesAllowed`.
- *A rebuild never has two values to choose from*: asked as an invariant of 105 configurations of the sync, 25 s each, none broken.

## Where it stands, 2026-12-24, 19:20: to stop once the runs end

The user, about 19:15: write down the state, and stop once the runs are over; the other session is told the same by them. Half an hour before, to both: go on closing the current protocol, take up nothing new, so no witness of a loss, no format (34, 40, 39, 77) and nothing on what is left of 91.
So what runs goes to its end, nothing more is started, and what the runs show is written at the end of this section and not acted on. Nothing is committed, 259 paths over `87af09f`. Times by the clock of the host.

**In the tree.** The text of the models since 18:41, by sha1: `Sync.tla` 7ad521ff, `SyncGiven.tla` cd7394d7, `Table.tla` 6a28b819, `ChunkSlice.tla` d493d18f, `SliceGiven.tla` de90656a. 392 configurations, 231 mutations, each of which applies; findings to 153. What waits for a run has its marker `@@...@@` in FINDINGS, DECISIONS, TODO, DEPLOY and above.
`Copies.tla` (ea6ee1cb) with its 60 configurations and 24 controls is the old text, without 147, 148 and 152, and none of its results counts. The new one, 69 configurations and 32 controls, is the other session's, in `~/.cache/dcorr-tla/variants-91/bu/CF`, with the pieces for the documents in its `NOTES.md`; it comes into the tree when that session hands it over.

**What has run on this text.**

- *The sync and the change of the table, all 136, a minute each* (second machine, to 18:41): 27 whole, 4 known faults as they should, 105 not broken and not whole. Of their 80 controls 65 caught, 6 not broken in that time, 9 caught by another question than the one they name.
- *Those nine*: the four new questions break before. Taken out where they do: `ParityRight` of `SyncParityDropped` and `SyncLostFails`, `MembersBelow` of `SyncCacheLost` and `SyncCacheLostTwice`, `TParityRight` of `TableFails`, `TMembersBelow` of `TableThreeRefused`, `ParityOfData` and `TParityRight` of `TableForgotten`. Run again, seven are caught by the question they name;
  `table-log-not-read` (608,357 states, depth 13) and `table-suspend-forgets-the-failed` (695,694, depth 19) are not broken in 100 s, which only their whole run settles.
- *The slice*, looked at to 18:23: 49 as they should, 30 not broken and not whole. It runs whole now.

**What runs.**

- *Second machine*, `~/.cache/dcorr-tla/wholeG.sh`, since 18:41, one after the other: the slice whole, 152 configurations with their 50 controls (`run-slice-g/out/whole.txt`; at 19:20 the largest by itself, `SliceMisdirectedBitmaps.cfg`, 201 waiting, 208 minutes by the queue); the 46 older configurations of the slice with no parity deferred, asked of the data there before the run too, 135
  (`out/asked.txt`); the 316 pairs of faults in the sync for 134, five minutes each at most (`run-pairs3/out/pairs.txt`). What has ended has its `.done` beside it.
- *This host*, `~/.cache/dcorr-tla/sweep/both.sh`: the sweep of the sync, each condition, branch, choice, set and update of `Sync.tla` changed by itself, 966 changes. The first pass asks 27 small configurations, the second, of what the first leaves, 23 of those the controls name, 4 to 12 s each. At 19:21 the first had 106: 33 caught, 68 left, 5 not valid. At 2 to 3 a minute it takes some five
  hours more, and the second about as long. It can be cut at any time and goes on from its files (`sweep/out/sync.PASS.SHARE`) when started again.
- *Its own control*, the 62 known mutations of the sync: the first pass catches 35, the second 40, both together 48. Neither catches `bits-and-table-in-two-blocks`, `sync-clear-bit-taken-for-known`, `sync-clear-read-trusted`, `sync-entries-ahead-kept-for-another-parity`, `sync-given-up-hidden-by-a-rewrite`, `sync-kept-taken-by-a-write`, `sync-let-go-unmarked`,
  `sync-member-not-mended-first`, `sync-operation-after-a-failed-write-back`, `sync-resync-after-a-failed-write-back`, `sync-rewrite-hides-the-failure`, `sync-stripe-waiting-keeps-one-crc`, `sync-zeroed-without-a-barrier`; `sync-publication-lost-twice-acknowledged` ends there in an error not looked into. So a change left by the sweep is a reason to read that condition, not a sign that it is needless.
- *Read by hand so far*, by their ids, nothing alarming: 3, 4 (the read back makes them needless), 7, 8 (one try more at most), 9 (needs a configuration with a shut table), 14, 19, 20, 23, 24, 33 (implied by another condition), 18 (each half is caught by the other), 27 (stricter only).

**Not started, and not to be before the user says so.**

- The sync and the change of the table whole, 136 configurations with their 80 controls: `~/.cache/dcorr-tla/wholeH.sh`, in `run-sync-h`, a copy of the tree. 13 core hours by the results kept from before, and 31 that were never whole on any text; six hours on seven cores is a guess. Till then nothing of them is checked but the 27.
- The price of D68 at `strict` and on the HDD (`price-r4/price8.c`, `quiet8.sh`), which needs the host with no checker on it.

**To go on**, in this order:

1. What the runs of now have shown, below. An error gets its row in FINDINGS, from 154, and its correction before anything of its model runs whole.
2. What both passes of the sweep leave, read by hand: implied by another condition, or a control is missing.
3. The sync and the change of the table whole.
4. The copies taken over: module, configurations, controls, the pieces of the notes; with them what the other session found in its sweeps and in the grid of situations and single faults. Its grid runs on the snapshot `bu/T1`, whose steps are those of this tree: it differs in three definitions no configuration asks and in the form of `SettledBelow`.
   At 19:25 that text had stood since 17:39 (`Copies.tla`, sha256 185e1c84), its sweep was at 194 of 519 in the first pass, and the handover was not made; what computes there and what is owed to this tree is in `plan/steps/K10i-open-findings.md` of the other tree, "Where it stands, 2026-12-24, 19:25".
   For the report, what the comparison with D61 above can say of the flush over the pairs refused: the table of nine faults by nine questions had it, all nine configurations with a request refused name `"fua"`; the 98 walks with one more write and one more crash hardly, 35 refuse a flush and 4 of them that one.
5. The price.
6. The documents: the markers; the rows of DEPLOY (`tools-of-runs/deploy_rows.py --write`), the number and the time of the mutations there, and what the models leave out, where the steps of the drive in `Table.tla` and the failure of a neighbour in the slice are in since; PROTOCOL of the copies; then `tools/check-docs.py`, which names nothing now but the Russian documents and configurations with no row yet.
7. The results of the second machine joined to those here (`tools-of-runs/merge.py`), then what is ours there and the scratch here removed.
8. One report to the user, in Russian: the rules of D68 and why, points 10 and 11 of it and point 10 of D61 with what was not taken, the findings since 121, the price, what ran whole and what did not, the limits (91, 96, 114, 115, 134, 140, 143), what to add to the rules of checking (the four questions, the count of faults for each situation, the sweep). Then the commit, which is theirs to decide.

9. After that commit, one of its own (the user, 2026-12-24): **`tools/tlc.py` checks the syntax before it runs anything.** It has gone wrong four times that are known: `Fresh` of the slice, taken in `SliceImage.tla`, and four configurations did not parse, unseen (2026-12-23); on 2026-12-24 `\cup UNION {...} \cup` in `Sync.tla`, which tlx reads and the reference parser refuses,
   `Same`, taken in `Table.tla`, seen only as nine configurations of a look ended in an error, and a line of the copies. So before a queue starts: every module in `model/` read by SANY of `tla2tools`, those that extend the ones changed among them, the modules of the traces with an empty `TraceData`; every name a configuration uses, of an invariant, a property, a constraint or a definition put in place of another, is in its module; and nothing is run if one of these
   fails, with the file and the line told. It takes seconds. To settle then: whether the text of each mutation is read so too, 236 of them, some minutes, by an option or with `--mutations`; and what the tool does on a machine with no Java.

**What the runs have shown**, written down and not acted on. The counts are those of the outputs named above.

- 19:53, the slice: the control `resume-without-a-flush` on `SliceStrandedRestart.cfg` breaks `OneGiven` before the `NotStranded` it names, 5 s. It is caught; `OneGiven` is asked there since this evening and comes first, as with the nine of the sync. The same for `resync-before-the-clear`, 99 s, and `sync-takes-a-held-chunk`, 11 s, on `SliceStrandedCrash.cfg`, and `operation-parity-before-the-pair`, 62 s, and `settle-trusts-the-cache`, 8 s, on `SliceStrandedRestart.cfg`: all five that name `NotStranded` there. And `old-data-not-rebuilt-first` on `SliceStrandedCrash.cfg`, 64 s, which names `AckedUnlessBlind`: so every control of these two. And `one-copy-before-the-data` on `SliceAckedLostLead.cfg`, 5 s, which names `AckedAvailable`. Left: `OneGiven` out of those three configurations, or the controls to name it, then the three and their controls again.

## Gone on, 2026-12-24, 21:25

At the user's word, as usual: the list "To go on" above, in its order, on both machines, no commit. What ran since 18:41 was not touched by the stop.

- *What the sweep of the sync leaves, read by hand* (from 21:30). Its first pass told of 926 of the 966 changes: 273 caught, some 600 left, 33 not valid. Read beside the model, most of those left cannot break a question of safety: the model does less, waits longer or tries once more, two conditions say the same, or the change is of how the device fails or of the history. 142 look like a rule; each is asked of the configurations
  its rule is about (`sweep/aimed.py`, in place of the second pass, which would have asked 23 configurations of every one of the 600). The 40 not told of are to be run on the present text.
- *154, of the protocol*: one of those changes, a pass that ends at its first sync, breaks only with a lost write, one parity, a flush and a crash together, which no configuration had; the first one made for it broke with no change at all. A member written, its parity too, then another of its stripe: the sync of a barrier published the first, though the parity on the device was of the stripe no more. Point 6 of D61 holds back every member of the stripe now.
- *155, of the model*: with one value to write the changes of two members cancel in the XOR, so 154 did not show with two parities and three members. Each member writes a turn of values of its own now, in the 61 configurations that had one; the 77 with two values keep them (`OneOrTwo`).
- *The reference parser refused `Sync.tla`* for brackets that tlx does not ask for; put in.
- *A deferred member whose write the drive lost* has neither its new data nor the data before after a crash: a limit of D39 the documents did not say in full, seen by the other session too; `KnownSyncDeferLost.cfg`.
- *Situations with no configuration*, from a table of the faults by the situation and by whether data given is asked: ten more, all whole: the level `strict` with the cache lost, with a lie at the resume and with a lost write; the flush over the pairs lying at the ordinary level; damage with no crash; a misdirected write with two parities.
- *Two questions more, of every configuration they fit*: `PublishedGiven`, a publication takes no member away that what is durable gives (154 at 692 states, with no crash), and whether the sync comes to rest and a suspend ends (`model/SyncLive.tla`, `model/TableLive.tla`), which no invariant can see. The other session asked the second of the copies at once: 156, a block that waited to be written again made no sync due.
- *Two lines of the model say what another says*, and are out: the CRC of a parity never written forgotten when another member is written after a batch, since 151 reads the parity before its pair (its control, `sync-entries-ahead-kept-for-another-parity`, had become empty by that), and the CRC before of a parity dropped at the publication, since 150 drops it at the flush before. The states are the same without them.
- *Rules that nothing had checked in the sync*, each right, each with a small configuration and a control now: a parity keeps a CRC in force after any crash, not the first alone (`ParityKept` widened, `SyncOneSharedCrashes.cfg`); a table shut keeps in RAM which version it gave (94, `SyncOneShutLost.cfg`); a deferred member is taken from the parity of new data (`SyncDeferDamageGiven.cfg`); a refused member of a batch is not taken for written; a discarded member is tried by its data too (D67);
  the bit of a first write waits with the generation (103); a block written for another stripe is read back (121). And a question: a stripe is given up only while a member of it cannot be had (`StuckForCause`).
- *Only written down, for 91*: with a rebuild in a marked stripe taken by the newest CRC alone, in place of by both in force (point 4 of D42), none of 67 small configurations of the sync breaks. 105 refuted either CRC, not this. Not asked of the slice; whether it narrows 91 is for the day 91 is taken up.
- *The seven controls of the slice* that `OneGiven` was taken to shadow (above, 19:53): not so for six of them. `SliceStrandedCrash.cfg` breaks `OneGiven` with no change at all, 556,536 states, by what is left of 91 (a write lost that the cache still gives as the next write back begins), so that its controls broke it too said nothing: the trap of 118, not looked at that evening. The question there is `OneGivenBut91`, asked now of it and of `SliceStrandedRestart.cfg` among the older ones; it is out of the three configurations, and they and their controls are run again.
- *157, of the protocol, and 158, of the model of the copies* (the other session, 00:55): a table shut gave a read what the drive had only in its cache, and the next table completed a flush before that chunk was settled; a sync completes no flush while such a chunk waits (point 5 of D61). In the copies alone: the slice and the sync open a table after a shut one as after a restart of the host, so what the shut one gave is not handed on there.
- *159, of the protocol*, three histories of the question `StuckForCause` in the last look at the text (01:03 to 01:15): a stripe given up and never tried again though every chunk of it can be had, by a flush refused, by a cache lost, or by the parity of new data of a chunk discarded since. First closed by a wait of the stripe operation for the next sync, which left two of the three open; now by the resync alone giving a stripe up, after one more try without the parity of new data, and by a new try once a sync has written kept data (point 7 of D37). No wait, no write and no sync more. The look began anew at 01:20 on that text, and at 01:34 found a fourth history, in `TableDropped.cfg`: a resume of the same table reads the CRCs anew and tried no stripe given up. Closed in `Table.tla` alone, so the look of the sync stands, and that of the table was made again. A fifth by reading, at 01:42: a write back refused that the drive had taken. A stripe marked again is always one to be tried now, which took two special cases out of the text; so the text of `Sync.tla` is of 01:46, and got a look of its own.
- *161, of a question*: `PublishedGiven` judged the new table by the old bitmap, seen by the other session's grid (02:00) with a discard beside a lost write; each image is taken with its own bitmap now. Only the question changed, the steps did not.
- *162, of the protocol, by that corrected question* (the other session, 02:07): a write back whose old data is damaged marked the stripe and dropped the parity of its neighbour from RAM, which was all that gave that data, so one damage and a crash lost what a flush had acknowledged. The parity entry is written first now (point 9 of D61), in no write more. So the text of `Sync.tla` is of 02:09, and every configuration was looked at once more with the question as it is now.
- *163, of the protocol, by the grid with two parities* (the other session, 02:20): one parity found damaged took the change from the good one too, and with a write gone astray onto it a chunk could not be read any more. A change goes on every parity that is good now, then the stripe is marked (point 6 of D37). What RAM keeps for the next sync is noted for each parity by itself with it (`pkept`), as else a refused flush would have had a parity written that RAM has only the CRC of. The text of `Sync.tla` is of 02:25. With no parity bad nothing has changed: six configurations have the states of before.
- *The copies are taken over* from the other session (02:05): `Copies.tla` bfa19126 with `CopiesLive.tla` and `CopiesAsk.tla`, 109 configurations in place of 60, 59 controls in place of 24, all 290 of the models named in PROTOCOL. 60 of the 109 were whole on that text then, the other 49 not broken in a minute; the rest is run by the other session on this host.
- *One question more*, `NoFalseError` in `model/SyncLive.tla`: with no fault no flush from above ends with an error and no stripe is given up, through crashes and restarts too. It found nothing; asked since, as nothing else sees a needless error.
- *160, of the device in the slice and the copies* (the other session, 01:33): a write lost, which the cache still gives, hid a newer one of the same place that was under way as the host restarted. More histories than a true device has, none fewer, so the whole run of the slice stands and its text is not touched now. *To do with the next change of* `ChunkSlice.tla`: in `HostRestart`, what is `taken` puts the lost one of its place out of `n.cached`, as `Sync.tla` does. And a stripe given up tried again as in the sync (159): `Marked` puts `stuck` back, a sync that has written kept data too, with the question `StuckForCause` in `SliceGiven.tla`. And two more since 04:24 of 2026-12-25: at `Split` what is kept read back after the first flush, `ram.kept # None => View("data") = ram.kept` and the parities by `ram.pkept` (165); and `Moved` with `y \in Entries -> IF x \in Entries THEN v ELSE One(Foreign, 0)` (166).
- So every result of the sync and of the table from before 01:20 of 2026-12-25 is of an older text, and none of the whole runs was lost by it, as they had not begun.

## Where it stands, 2026-12-25, 02:28: to wait for the runs

The user, 02:27: the mode of the evening before again, for both sessions. What runs goes to its end, what it shows is written down here, nothing is decided and neither the protocol nor the models nor their questions are changed. On only at the user's word.

*Lifted at 02:51 by the user's word: on as usual, both sessions.* The list below is the order.

**The text.** Not committed, on `87af09f`. `Sync.tla` 9ffc0c5a (the rules of 159, 162 and 163, the last at 02:25), `SyncGiven.tla` 1409add7, `SyncLive.tla` 2b976576, `Table.tla` d6d459ed, `TableLive.tla` e44d2557, `Copies.tla` bfa19126 with `CopiesLive.tla` and `CopiesAsk.tla`, `ChunkSlice.tla` d493d18f. 292 mutations, all applied and named in PROTOCOL; findings to 163. (*05:30*: `Sync.tla` 889df3aa by 165, 293 mutations, findings to 166.) Every configuration of the sync and the table was looked at for 20 to 40 seconds on it or on the text one rule before; whole on it are only the small ones run by themselves.

**What runs, and ends by itself.**

- Here: the last look, the configurations with two parities, 20 s each (`~/.cache/dcorr-tla/run-sync-h/out/look5.txt`), over about 02:30. Then, once no checker runs on this host, the price of the level `strict` on the NVMe drive (`price-r4/quiet8.out`, `s-2-*.txt`, `s-1-*.txt`), and with its first quiet moment that on the HDD, started by the user (`price-r4/hdd8-2.txt`, `hdd8-1.txt`, `hdd8.done`), about 16 minutes.
- On the second machine `wholeJ.sh`, one after the other: the slice whole (`run-slice-g/out/whole.txt`, 4 configurations left), three of its configurations and their seven controls (`run-slice-j/out/three.txt`), the 48 older ones asked what 135 asks (`run-slice-g/out/asked.txt`), the sync and the table whole with their controls on the text above (`run-sync-j/out/whole.txt`), the 316 pairs of faults, 300 s each at most (`run-pairs3/out/pairs.txt`). To about nine in the morning by the times of before.
- The other session, by its own word to the user: the rest of its grid, the configurations with two parities once more, the copies whole on this host, `CopiesNew.cfg` last.

**To do when it goes on**, in this order.

1. Read what the runs have shown, below. What broke is decided first; a change of `Sync.tla` or `Table.tla` makes the whole run of the sync and the table anew.
2. What the whole runs name as not whole.
3. *Is a stripe given up for cause with two faults* (`run-pairs-stuck`, `pairs_all.txt`): 123 of 330 pairs asked, 30 s each, nothing broke; stopped at 02:09 for the look at 162. The rest, on the text above.
4. The results of the second machine joined with those here (`tools-of-runs/merge.py`), the rows of DEPLOY by them (`deploy_rows.py --write`, words for all new ones are in), the markers `@@CHECKED-145@@`, `147` to `149`, `152` to `163`, `@@CHECKED-D68@@`, `@@PAIRS@@`, `@@PAIRS-STRICT@@`, `@@PAIRS-TODO@@`, `@@ORDER-A@@`, `@@MUTS@@`, the number of configurations.
5. The price at `strict` and on the HDD into RESEARCH and D68.
6. The handover of the copies once more, with the results of its whole runs.
7. `check-docs.py`, and what is ours removed from the second machine and from `~/.cache/dcorr-tla`, but for `price-r4`, which [B1](B1-baseline.md) needs, and the copies of the repository on the second machine, which stay.
8. The report to the user in Russian, once (draft: `~/.cache/dcorr-tla/report-draft.md`); the commit is the user's word; after it the check of the syntax in `tools/tlc.py`, item 9 of "To go on", of the text of each mutation too: two of the sync did not parse at 04:55, though all of them applied (`tools-of-runs/muts_parse.py` reads all with SANY, 107 of the sync and the table in twenty seconds).

   Into the commit with it (the user, 2026-12-25): `K10i-open-findings.md`, the research of the other session, from `~/dm-dcorr-research/plan/steps`, where no git has it, in the form that session gives it at the end; tried in a copy of this tree, its links are whole. Until then a copy goes to the second machine with every copy of the repository.

9. After the commit (the user, 2026-12-25): what is kept in `~/.cache/dcorr-tla` and worth keeping, the results of the runs, the scripts to them, the programs that measure, moves into the repository, outside git, into one directory named in `.git/info/exclude`; the scripts and `tools/tlc.py` take their paths from there, once nothing runs. What is large and made anew by a run, the states of the checker, stays in `~/.cache`.

**Written down, for later.** With the next change of `ChunkSlice.tla`: 160 and the new tries of 159 (above). For 91: the newest CRC alone in a marked stripe. For the driver: 157, 159, 162 and 163, in TODO.

**What the runs have shown.**

- The slice, by 02:27: 133 of its configurations whole and as they should, the 14 known faults broken as known, two that broke `OneGiven`, the known rest of 91 and a question taken out of them since.
- The last look, 02:29: the 65 configurations with two parities on the text of 02:25, 7 whole, 58 not broken in 20 s.
- *The slice whole*, over at 02:35 on the second machine: of its 152 configurations 136 passed and the 14 known faults broke as known; `SliceStrandedCrash.cfg` and `SliceStrandedRestart.cfg` broke `OneGiven`, the known rest of 91, a question that is out of them in the tree. Of its 50 controls 43 caught; the other seven broke `OneGiven` first for the same reason, and run again without it (`three.txt`, begun).
- *The price of the level `strict` on the NVMe drive*, 02:30 to 02:34, no checker beside it, `price8`, 55 s a run, each twice. To the ack of a flush from above, median in ms, rewrites of 4 KiB at random:

  | Parities | Rewrites a flush | D61, below `strict` | `strict`, D61 in turn | `strict`, D68 |
  | --- | --- | --- | --- | --- |
  | 2 | 1 | 14.9, 14.9 | 27.3, 27.3 | 15.3, 15.2 |
  | 2 | 32 | 20.7, 20.8 | 34.9, 35.0 | 18.0, 18.1 |
  | 2 | 512 | 143, 148 | 264, 272 | 50.9, 53.6 |
  | 1 | 1 | 14.5, 15.0 | 26.6, 27.5 | 14.7, 15.2 |
  | 1 | 32 | 16.3, 20.3 | 29.6, 34.5 | 16.8, 17.4 |
  | 1 | 512 | 132, 127 | 229, 252 | 38.3, 41.9 |

  So D68 at `strict` takes as long as D61 below it for one rewrite, 1.8 times less than D61 at `strict`, and five to six times less for 512. Six flushes of the drive a sync in place of three. The outputs: `price-r4/s-[12]-[12].txt`. The program had hung in its first trial, a batch of nine requests a stripe in room for seven; corrected before this, with a check of the room.
- *The same on the HDD*, 02:30 to 02:47, once, 9 rounds with two parities and 16 with one: in RESEARCH beside the numbers above, and in D68. The order of D68 below `strict` 02:55 to 03:13, by the user's word again: 9 to 15% less than D61 for 32 rewrites and 512, in the same two places. So the price of D68 is measured on both drives at both levels.
- *Three of the slice again* with their seven controls, 02:35 to 02:50: all ten as they should. So the slice is whole on the text of the tree, 152 configurations and 50 controls, by `tools/tlc.py --status`.
- *The grid of the other session over the sync and the table*, through at about 03:00 on the text of 02:25: 354 configurations, every situation with every single fault, with the questions of this night among them; none breaks. Most are random walks of 20 s, so not broken, not whole; of the 132 with two parities, all asked again on that text, three with three members are whole in breadth (58,310 states). It takes the pairs of faults with one parity, with a restart of the host and with two writes next, and `StatusKept`; the 316 of the second machine have two parities, one write and one crash.
- *164, open*, 03:35, at the user's question which assumptions about a drive are left: a place spoiled as it was written, by a power loss or by a refused write, loses acknowledged data, in a copy of the model of the sync (`variants-assume`: `cut`, `cutpar`, `refuse`). Nothing changed for it. The user, 03:40: with what is left of 91, right after the commit, before the format and the matrix; and after it three simplifications of the models closed before the driver, in an order of their own: [K10i, the gaps of the models](K10i-model-gaps.md).
- *165 and 166, of the models* (the other session, 04:24, every question of the slice at once with every single fault, 112 configurations, two writes): `strict` had no read back of the data in the models, put into the sync at 04:33, before its whole run began, so its text is 889df3aa; and the slice's device was too strict with a misdirected block of entries. No new error of the protocol below `strict`.
- *The sync and the table whole* began on the second machine at 04:54 (`syncK.sh`, `run-sync-j/out/first.txt`), beside the last four of the older slice. Two controls did not parse, broken by the lines of 165; put right at 04:55, they are run again with what is left (`whole.txt`).
- *Two lies at `strict`* (the other session, 05:45, 21 pairs of the cache lost and the flushes that lie, one parity, one write or discard, with a restart of the host and without: 40 of 42 whole): wrong data only where both halves of one publication lie, one after the other. Run again here at 05:48 on 889df3aa: a discard 9,173 states, a first write 42,795, with two parities 27,116; a rewrite holds, 96,925;
  any two of the others hold, 345,463 and 330,283; a lost write of the data beside one lie 252,448, with two parities 1,874,632. So 134 is closed at `strict`, and the pair is a limit of it, two lies in a row: `KnownSyncSplitLieTwice.cfg`, 146 configurations of the sync, in D49, D60, TODO and PROTOCOL; `@@PAIRS-STRICT@@` is filled in.
- *Pairs of faults of the sync below `strict`*, by the other session, corrected at 05:49: one parity and one write, 169 configurations, 127 whole, 32 not broken in 120 s, 10 broken, five pairs in both settings, all with a flush that lies: with the data lost, a write astray, the cache lost, a second lie of the sync (134). Two parities with a restart of the host: 91, 2 whole, 84 not broken in 120 s, 5 broken, the same five pairs. Those not whole are asked again with more time after the copies.
- *164 is no fault of D68* (05:55): the same probe in the order of D61 breaks `Given` at 100 states with one parity and 119 with two; with no place spoiled it is whole (7,711). Now also in REQUIREMENTS, as the driver of today loses it as well by reading: FR10, the table of what fails together, and where data is lost all the same.
- *The whole run of the sync stopped at 06:18, by a break*: `SyncDropped.cfg`, `StuckForCause` at 2,436,758 states, 159 a fifth way: a refused flush drops the parity alone, a member is damaged, the stripe is given up, and the sync that writes the kept parity again does not have it tried again. One condition more in `SyncRedo`; `SyncOneGivenUpParity.cfg`, whole in 1,910,834 states, with a control of its own. Every other
  configuration through by then was as it should be: 13 passed on 889df3aa, among them `SyncBatchLie.cfg`, 42,877,034 states. Before the run is begun anew every other way is looked for with a stricter question, that a stripe is given up only while a member of it cannot be had at all (`run-stuck2`, 460 configurations, 40 s each, the 330 pairs of faults among them).
- *167, of the protocol* (the other session, 06:20, pairs of faults over the slice): a resume that mends a publication reads nothing back. Point 3 of D63, at every level. With it the text of the slice changes, and all that waited for that goes in: 160 (`HostRestart`), 163 (`BadPars`), 165 (the read back at `Split`), 166 (`Moved`), a block torn over the same one is that block, and a resume that fails settles no history. The rule of 159 for kept entries cannot be reached in the slice, so it is not there
  (its configuration was whole without it, 806,554 states). New: `SliceMendCacheLostNew.cfg` (whole, 507,941), `SliceMendCacheLostOld.cfg`, `SliceRestartMisdirected.cfg`, `SliceGivenBatchMisdirected.cfg`, `SliceGivenSplitCacheLost.cfg`, three controls, each broken by its question. So the slice goes whole again: 157 configurations and 53 controls, on 0455d0fe.
- *167 in the bitmaps* (the other session, 06:33): the same rule at `ResumeFix`, a resume that fails tells the next one's reads anew, and 160 in its `HostRestart`; `BitmapsRestartCacheLost.cfg` (22,859 whole, 20,623 without the rule) and `BitmapsRestartCacheLostAgain.cfg` (41,517), two controls. The log needs no such rule, nor the copies, whose resume takes the publication as durable. Bitmaps.tla whole anew here, 06:34 to 06:59: 25 configurations and 26 controls as they should be, by `tools/tlc.py --status`; `--traces` 86 of 97 as expected, the same 11 of the bitmaps as before, which follow the driver's order of today.
- *For the format* (the other session): a block of the bitmap of written chunks should say which block it is, not where it lies; in TODO.
- *The older ones of the slice, asked what 135 asks*, stopped at 07:02, on the text of before 167: 45 of the 48 whole, none broken; `SliceFaults.cfg`, `SliceMisdirectedBitmaps.cfg` (more than 12.7 GB) and `SliceTornUnreadOld.cfg` have no answer to it. They held a third of the second machine for a text that is no more. To be asked again of the text as it is, at the end.
- *The look at the sync and the table on the new text* (e1562f04), 06:36 to 07:19, 45 s each: 178 configurations, 54 whole, the 5 known faults that broke as known, 119 not broken; of 108 controls 94 caught, 14 not in 45 s, the slow ones of every look. The whole run since 07:19 (`run-k/out/wholesync.txt`).
- *167 in its exact form, and 168* (the other session, 07:15; run here at 07:18): what a resume reads back is one of the places it has written, and at `strict` two places of a publication go before the first of its two flushes and one after it. `SliceMendCacheLostUnread.cfg`, whole in 983,980 states, broken without either; `SliceSplitLieLostPlace.cfg`, 20,404, broken at 7,046 with one place first. The first is in `Bitmaps.tla` too, so its whole run is to be done again. Below `strict` a lost cache with a place
  then unread stays the limit of D63, in the sync itself. And in the slice a restart of the host amid the writes of a resume may leave any of them not sent, as in the bitmaps. The whole run of the slice waits for the list of the other session at 08:20, all pairs with one write at `strict`.
- *169, at `strict` alone* (the other session, 07:38; run here at 07:40): each copy of a pair is read back after its own flush, as one read after both finds the second given by the cache alone where the first went with it. `SliceSplitLostCopyCacheLost.cfg`, 1,408,904 states whole, 99,651 without the rule. No price: the program that measured `strict` reads both copies. In the slice now, in the copies by the other session, whose twenty configurations at `strict` go again; the sync has the two copies as one entry. The slice has 160 configurations and 56 controls then.
- *169 in the copies* (the other session, 07:49, taken over at 07:51, `Copies.tla` 6646855a): the same rule, a copy refused or unread left out; `CopiesSplitCacheLostRestart.cfg`, 103,500 states whole, 4,136 without it. The step is there at `Split` alone, so of the 109 the 88 below `strict` that are whole on the text of before stand, by reading: without `Split` the changed lines are the former ones. The 18 at `strict` and the new one go whole again there; `CopiesNew.cfg` has not run whole. All of them once more on this text, if the hosts have the time after the slice.
- *What breaks at `strict` with two faults and one write*, by the other session, 08:07, 318 of 392 pairs through: two lies over the halves of one publication (`KnownSyncSplitLieTwice.cfg`), and both copies of a pair lost with a restart of the host before the publication, which D49 has since 2026-12-24 under 76, now a configuration of the slice too, `KnownTwoLostRestart.cfg`. 169 closes a second way as well, a refused FUA of another chunk that drops the leading copy. The slice has 161 configurations.
- *The pairs of the slice through* (the other session, 08:22): at `strict` 392, 304 whole, 80 not broken, 8 broken, two lies over one publication; below it 338 without a lying flush, 270 whole, 60 not broken, one over its memory, 7 broken by the limit of D63. In D49. Nothing more for the text of the slice, so it goes: `ChunkSlice.tla` 00918101, a look at all 161 configurations and 56 controls here since 08:34 (`run-here/out/look.txt`), then whole, 48 small ones here (`small.txt`), 7 large ones here once some 20 GB are free (`large.txt`), 106 on the second machine after the sync (`run-k/out/wholeslice.txt`).
- *The copies at `strict` on 6646855a*: 15 of 19 whole by 08:30, none broken. Not whole till the large ones of the slice are done: `CopiesNew.cfg` and `CopiesSplitRestartMisdirected.cfg` (past 63 million states on the text before).
- *What the pairs do not say yet* (the other session, 08:38): the fourteen kinds have no lie of a flush of a resume (`open`, `fix`) and none of that of an emulated FUA (`pair`, `data`, `log`, `cancel`) beside another fault; asked now with every kind, 240 in the slice at both levels and 63 in the sync, and 112 pairs in the bitmaps, which had none. Of the 80 at `strict` not broken 39 had run beside the look here at the lowest priority with a limit by the clock, a third of the states of the others; all 80 go again by the time of the processor.
  Until then D49 speaks of the fourteen kinds alone; `@@PAIRS-OPEN@@` there. The text of the slice stands.
- *Bitmaps.tla whole again* with the exact form of 167, 08:20 to 09:05: 25 configurations and 26 controls as they should be.
- *The copies through* (the other session, 09:10): of 110 configurations 106 whole, 18 of them at `strict` on 6646855a and 88 below it on the text before, which is the same for them; the two known faults broke as known; left are `CopiesNew.cfg` and `CopiesSplitRestartMisdirected.cfg`, for want of memory, after the large ones of the slice.
- *`SyncLetGo.cfg` broke `StuckForCause`* at 3,738,179 states, 09:28, in the whole run of the sync: two refused flushes, the kept entries let go, the data of a member and the parity dropped; the resync gives the stripe up, and once the next sync has ended well the CRC before of the parity counts again (138), the parity of before gives the member, and nobody tries. With one parity it takes two members written with the same data over the same data, so that the change cancels in the parity: a CRC would take the two for one,
  the model, which keeps a parity as what it encodes, does not. With two parities it is real, after three refusals and a damage besides. No rule for it now, as a change of `Sync.tla` would make the whole run anew: the question is out of that configuration, which is run again without it, the limit in D37, and the simpler rule that covers it with the next change of the module.
- *Sixteen kinds, and two contracts* (the other session, 10:00): a flush of a resume that lies and that of an emulated FUA beside each kind at `strict`, 120 pairs, 101 answered, 95 whole, 4 not broken, 2 broken by one history that no reader can see. By what a reader can see `strict` stands any two of the sixteen, by one write or discard, but for two lies over one publication. In D49, with the second contract in the step of the matrix. No text of a model changes.
- *170, for a block of the bitmap that says which one it is and not where it lies* (the other session, 10:12, taken over at 10:40): a block counts only at a place of the group its generation tells. In `Bitmaps.tla`, with a block torn over the same one left as it is; `BitmapsStrayPublication.cfg`, 2,143,824 states whole, 1,951,344 without the rule; its whole run anew since 10:41, 26 configurations and 27 controls. In the slice with its next change ([the gaps of the models](K10i-model-gaps.md)): only `SliceMisdirectedBitmaps.cfg` and `SliceMisdirectedNew.cfg` have such blocks, with one fault each.
- *A control that nothing caught*, 10:29: `sync-stripe-waiting-keeps-one-crc` (138) passed `SyncSharedLost.cfg` whole, 2,468,593 states, where it had been caught until the evening before. In the night a line of `SyncFlush2` had gone as needless, by which RAM stops to count the CRC before of a parity once a publication has taken it out of force: with the rule it is needless, without the rule it alone showed the loss in the same table. A second crash shows it at once: on `SyncOneSharedCrashes.cfg` `ParityKept` breaks at 3,464 states, and the control is there now.
  A line of a model may be needless for the right protocol and still be what a control stands on. And the question this left, whether RAM takes for good only what is good by what is durable (`KnownParity`, `KnownMember`, `model/SyncKnown.tla`), had been asked of nothing: whole on that configuration, 172,054 states, broken at 8,036 without the rule; asked of 138 configurations since 11:09, 40 s each (`run-known`).
- *The time, counted by what is through*: 24 configurations of the sync have 3.6 times the states of 2026-12-24. The eleven heaviest that had not begun there run on this host after the first part of the slice (`here-next.lst`); on the second machine they are stubs in `run-k/model/cfg` (`stub.py`, "STUB" in their second line), kept under the key of the stub.
- *RAM trusts only what is durable*, 11:09 to 11:24: `KnownParity` and `KnownMember` asked of 138 configurations of the sync, 40 s each, 17 whole, 121 not broken, none broken. The question stays, in `model/SyncKnown.tla`, asked by four small configurations, `SyncTrust*.cfg`, with two controls. The sync has 151 configurations then and 89 controls.
- *Bitmaps.tla with 170 whole*, 11:20: 26 configurations and 27 controls as they should be.
- *The copies, their controls and their pairs with a restart* (the other session, 11:45): all 60 controls whole on 6646855a, each by the question it names. 66 pairs with a restart of the host, a write astray among the kinds: 29 whole, 29 not broken, 8 broken by two histories: one more case of 76, which no rule tells from a crash (D49), and 171, the answer of a read that changes with no write, whose rule waits for the next change of the models.
- *The slice, its first part whole*, 09:35 to 11:57: 55 configurations on 00918101, 53 whole and two only simulated, as since 2026-12-22 (`SliceStaleEntries.cfg`, `SliceLostUnreadLog.cfg`, a line `Simulated` in each, for which the tool says passed too), all as they should be, among them `SliceTornCrashesOld.cfg` with 299,756,720 states, `SliceOpening.cfg` with 185,298,301 and `SliceTornLostBitmapThreeOld.cfg` with 160,783,098. The sixteen heaviest left, five of the slice and eleven of the sync, since then (`run-here/out/large.txt`).
- *`SyncGivenThreeWrites.cfg` broke `GivenBut91`*, 14:08, at 17,081,786 states, the first time it ran to the end: it asked more than the protocol promises. Two histories: a lost write that a sync has published, then its chunk discarded beside a write, or rewritten with another of its stripe, and a crash amid the two parities. Nothing gives the chunk then: what is left of 91, wider with two parities than was written.
  No text of a module has changed. The configuration asks it now with the crash before the end of the sync after the lost write (`CrashInWindow`, as 154); `SyncThreeWritesLost.cfg` asks the rest of all histories; `KnownLostBeside.cfg` and `KnownLostBesideDiscard.cfg` have the known fault in 10 s (`model/SyncLostBeside.tla`). The sync has 154 configurations, 503 in all. In TODO, REQUIREMENTS, FINDINGS (91) and the gaps of the models.
- *The five largest of the slice whole*, 13:30: `SliceMisdirectedBitmaps.cfg` 376,845,082 states, `SliceFaults.cfg` 231,007,867, `SliceDiscardLost.cfg` 207,367,892, `SliceLieOpenThree.cfg` 156,513,572, `SliceAckedLostOld.cfg` 128,160,060.
- *Pairs of faults over a change of the table* (the other session, 14:30): thirteen kinds, one parity, one write or discard, a resume, a reload, a table read only or a removal: 182 configurations, 177 whole, 5 broken, all below `strict` with the last flush lying (134); at `strict` all 91 whole. One fault of the slice with a block of entries torn by sectors, every question: 112, 99 whole, 13 not broken, none broken.
- *The second machine out since 14:11*: its btrfs went read only after a warning of the kernel (`btrfs_unpin_extent_cache`), and the queue of the sync died with it, 80 of 133 done; its results to 14:08 are joined with those here. The user's machine, so nothing done to it. The monitor had said nothing, as it knew only a queue that ends; it now tells of one that is silent for five minutes and of a disk that takes no writes (`watch.sh`).
  All that was left ran on this host at first (`run-rest`, `nextR.sh`): first what has never run whole, as only such ones broke today, with the rest of the sync, the table and the slice (89 configurations, 8 controls), then eight heavy ones of the sync that were whole on the text of 2026-12-24, then the 90 of the copies.
- *What the second machine had, and back again*, 15:50: its kernel, 7.3.4, had a known fault of btrfs with compression, a race of a reflink and a compressed write (CVE-2026-143728, mended in 7.3.8 by the data of OpenCVE): the same warning at the same line, though the log ended before the line that names the cause. The user has it on 7.3.10 now, a scrub of 307 GB found no error, and lets it be loaded fully, with its state watched:
  the monitor looks at the NVMe drives too now, 75 C by Composite, as its system drive had 76 C and 92 at its hottest sensor after the scrub. There run the 28 left of the slice and the 90 of the copies (`run-l`, `wholeL.sh`); here the rest of the sync and the table, then the heavy ones (`nextR.sh`).
- *`SliceTornUnreadOld.cfg` over 18.5 GB on the second machine*, 18:08, at 23,164,400 states, where 2.1 GB were enough for 28,337,156 the evening before: not the rule of 167, as `SliceTornUnreadNew.cfg`, of the same kind, went whole beside it, 10,956,141 states for 10,600,091. The search is very broad there, and the disk of that machine, btrfs with compression, does not keep up with the states, which stay in memory (reasoned). It runs on this host.
- *The pairs of faults, the whole list* (the other session, 19:51): in D49 as one table, 2,370 configurations of pairs, with the time and the states of each that has not broken; what was hardly asked or not at all stands under it. New: 172, a limit below `strict`, the flush of a resume lying after a restart of the host, then what was published before it lost. Its research of the open findings, [K10i-open-findings.md](K10i-open-findings.md), is in `plan/steps/` as it wrote it, sha256 8bf848552ad12be4.
- *A control never caught*, 22:22: `suspend-waits-for-a-catch-up-for-ever` ran out of memory at 55,569,967 states and depth 1,030. It let a catch-up go again and again, a generation more each time, so no state came twice and the question of an end had no end; it had been "not caught in 45 s" since the night, and counted among the slow ones. In its place the catch-up does not go at all while a suspend waits for it. The five other controls of such questions are caught in 5 to 16 s.
- *Why the last ones took so long*, 22:07: a run of many workers on a host with no free thread does not get its states to the disk, and they grow in memory: five of the sync were stopped over their memory two to four times each, `SyncSharedCrashes.cfg` at 12 GB, where runs of one worker stay near 2 GB for an hour and a half. The last eleven run with three workers and 6 GB each (`nextU.sh`, `run-rest2`).
- *Four configurations of three writes made smaller*, 22:52: `SyncBatchThreeWrites.cfg`, `SyncGivenThreeWrites.cfg`, `SyncThreeWritesLost.cfg` and `SyncGivenThreeWritesDamage.cfg`, new since 2026-12-24 and never whole, wrote either of two values at each write; `SyncThreeWritesLost.cfg` had not broken at 65,253,214 states and was over 6 GB. They write a turn of values now (155): each write another value than the one before, no two changes that cancel, the third one the value of the start again. The choice of two stays with the configurations of two writes.
- *`CopiesNew.cfg` by TLC*, the user asked of it, 23:00: it had been put down as too large for the memory, which is so for tlx alone; TLC keeps its states on the disk and had it whole on 2026-12-23, 384,069,445 states with symmetry in 98 min, on the text of D61, and it has not run whole on any text since (D62 to D68). It goes on the second machine after what has never run whole, eight workers and 16 GB, and `CopiesSplitRestartMisdirected.cfg` after it with 14 GB, which had been stopped over 3; then the heavy ones there and the copies (`wholeO.sh`).
- *Why so many runs went over their memory*, 2026-12-26, 01:00: not tlx, which writes to the disk by itself once its budget is used up, but our tool, which left it a quarter of the limit for what it holds beside the budget ([the numbers](K10i-model-gaps.md); a fixed 30 bytes a state, as first written here, was wrong: it was counted from the runs that stopped alone, and others with more states stayed under the limit). The guess of 22:07, a busy host that does not get its states to the disk, is still open. In the copies of the tool that run now (`run-rest2`, `run-l`) the budget is half the limit, 8 GB at most; `tools/tlc.py` itself with its next change.
  `SyncGivenThreeWrites.cfg` whole, 56,834,987 states, with the crash before the end of the sync after the lost write.
- *Many answers of the pairs of faults are of an earlier text* (the other session, 2026-12-26, 01:09), found by looking each up under the key of its text, which nobody had done before the table went into D49: 259 of the 392 of the slice at `strict`, most of the sync, 123 of the slice below. No answer known to be wrong. Asked again on the text of now in the night, those that were whole or broken first; D49 says so, under the marker `@@PAIRS-TEXT@@`, to be counted anew before the commit.
  A result without the key of its text is not a result of the text: the generator of the matrix keeps them as `tools/tlc.py` does.
- *The monitor of both hosts was half blind from 23:33 on 2026-12-25 to 02:31 on 2026-12-26*: its halves on the second machine outlived it and took the lines away ([the trap](../TRAPS.md)). The journals of every queue since were read through: nothing broke, four runs stopped over their memory, each back in a queue. One line of this host was lost as well (`SliceTornUnreadOld.cfg`, 02:04), and not by that: the cause is not found. `watch-both.sh` in its place, tried with a made-up failure on each host.
- *The pairs asked again*, 03:24: 746, each last answer before the night beside the one of the night, counted from the log of the other session by its mark: none another verdict, 690 whole and 40 broken as before, 9 whole now, 2 out of memory now. Left: 113 of the sync that had not broken on the earlier text, to about 05:30; and 22 of the slice that ran out of 1 GB, with 2.
  At the end the rows of the table in D49 are made anew from `d49_list.py`, and its last file `K10i-open-findings.md` is taken by the hash it then gives, not 8bf848552ad12be4.
- *`CopiesNew.cfg` whole on the text of now*, 04:02: 173,434,875 states with symmetry, by TLC on the second machine with 12 GB of heap, 125 min; 384,069,445 on the text of D61. Its queue goes on with `CopiesSplitRestartMisdirected.cfg`, seven large ones of the sync and the 90 of the copies.
- *`TableFails.cfg` whole*, 03:43: 337,501,507 states, 4,711 s, 17.9 GB at the most; 34.9 million on the text of the night before, stopped at 54 million the evening before. The configurations of the sync have grown some 4 times since then, those of the table some 3, by the rules that came in between.
- *A pair of the slice below `strict` broke that had only not broken before*, 04:32 (the other session, `BOneOldRAstrayRefusedFua.cfg`, `NoSilent` at 5,681,115 states with 2 GB, 0.9 million until then): a write astray and a refused FUA of another chunk, with a restart of the host. The history read through state by state here: the limit of 76 by a third road, neither copy of the pair on the medium at the crash, a flush acknowledged after the restart with nothing to publish, and nobody who has read the new value, as a read waits for the settle. No rule, no number; into D49, whose row becomes 9 broken of 338.
  By 04:56 it was run and not only reasoned: that road asked by itself breaks in 209,830 states by the contract of the models, and is whole by what a reader can see, 1,377,441, and at `strict` by both, 1,195,916 and 1,340,736 (`Road76One.cfg`, `Road76Str.cfg` of `variants-91/bu/SQx` and `SOx`). It is also why "not broken in its time" is no "passed": 313 of the 2,370 stand so at 04:40, 1,911 are whole and 146 broke as D49 names them.
- *`CopiesSplitRestartMisdirected.cfg` whole for the first time*, 04:39: 137,719,853 states, 2,176 s on the second machine, stopped at 27 million until then for want of memory. So of the copies none is left that was never whole. `TableResumes.cfg` whole, 04:46: 273,738,097 states, 3,648 s.
- *The user, 04:50: every limit accepted so far is to be looked at again*, as some may be out of date since D61: [the limits taken anew](K10i-limits.md), after the commit, before the format.
- *`SyncRestart.cfg` narrowed to the values in turn*, 06:10, as the four of three writes on 2026-12-25: with either of two values at each write it was stopped over its memory at 324,129,294 states, not broken, with 37 million on its queue and growing. The large ones that ended had at most 4 to 7% of their states there, and past their half it fell; so some 800 million, more than either host holds. 62.7 million on the text of 2026-12-24. No mutation rests on it. The wide one is for [a larger host](K10i-fault-matrix.md).
- *`SyncOrder.cfg` narrowed the same way*, 06:18: 105,541,727 states, not broken, with 20.1 million on its queue, where `SyncRestart.cfg` had 19.2 at that point. Its eight mutations run again on the narrow one: all caught, `sync-no-barrier` now by `CrcKept`. With the values in turn the first history is the plain one, a chunk written back twice with no flush between: the entry has the two new CRCs and the medium the data before, which neither accepts. With either value at each write it was the same value twice, and `OutAfterData`.
- *The pairs through on the text of now*, 06:45 (the other session): each of its 2,633 configurations has a result under the key of the text as it is. Counted from its log here too: of some 890 asked again 734 passed or broke as before, 61 whole that had not ended, one broken, by 76. Of the 2,370 of D49 there are 1,933 whole, 146 broken as named, 291 not ended. The table is made anew, the marker gone, and its last `K10i-open-findings.md` is in the tree, sha256 463e3b87b6af60ea.
  Two of the slice that had run out of their time had more at 06:50 and are whole: `BStrNewRAstrayCacheLost`, 7,774,934 states, and `BOneNewCAstrayAstray`, 17,685,252, which had broken on 2026-12-25 by a choice of the format, a block of the bitmap that tells its place, and by an error of the model, both put right that night. So 1,935 whole and 289 not ended.
- *The list of the limits read by the other session*, 07:00: one added (25), one put in its own row (26, `KnownCopiesLieFirst` is 121 and not 114), one that looks gone (1).
- *Until the commit nothing is mended that wants a change of the models and a large run again* (the user, 2026-12-26, 07:00): such a finding is written down, with its counts, in FINDINGS as open and in [the gaps](K10i-model-gaps.md) or [the limits](K10i-limits.md), and the message of the commit names it. A configuration, the question a mutation expects and the documents are still put right.
- *Two more stopped over their memory*, 07:07 and 07:17: `TableBatchRefusedTwice.cfg` on the second machine at 143,845,974 states, given 9 GB, and the narrowed `SyncRestart.cfg` here at 304,518,991, given 21.1, its queue down from 15.6 million to 7.7, so near its end. Again with a smaller budget: `SyncRestart.cfg` alone on the second machine before the copies (`wholeP.sh`), the other here after the large ones.
- *Whole since then*: `SyncOrder.cfg` narrowed, 07:37, 179,696,353 states, so its eight mutations rest on a configuration that passes; `SyncBatchThreeWrites.cfg`, 08:32, 73,293,548, for the first time; on the second machine `SyncGivenFails.cfg`, 96,594,639, and `SyncBatchDropped.cfg`, 91,635,937. *Stopped again*: `TableBatchHandedOver.cfg`, 08:22, at 237,256,134 with 21.5 GB, its queue down from 13.6 million to 5.0. It goes once more here with a budget of 8, `SyncRestart.cfg` by TLC on the second machine before the copies.
- *`SyncGivenThreeWritesDamage.cfg` is left not whole*, 09:07: 220,537,658 states in 35 min, not broken, its queue at 56.3 million and growing, more than a quarter of all it had found, where the others had 4 to 7%. A second crash allowed only while the stripe waits for its resync did not make it smaller (7.4 million states, 2.7 on the queue, where the wide one had 2.8), nor did that catch the rule of point 9 of D68 taken out, by 7.6 million.
  It is there for 137, a hole of the order that was not taken, where a crash left data with no CRC, and showed it at 788,380 states. In D68 every chunk passes a CRC after a crash, so a damaged parity alone costs no read (reasoned). It stays for a change of the order, to be run with `--limit`; whole on a larger host.
- *`TableBatchRefusedTwice.cfg` narrowed*, 11:39: with its two refused flushes anywhere it had 343,278,484 states, not broken, and 21 million on its queue, which had fallen once and grew again; 30.0 million on the text of 2026-12-24. Now both are refused while a suspend writes back, which is what it is there for (123, D65), by `RefusedAsItEnds` of a module of its own, `model/TableEnding.tla`, so that no other result changes its key. One refused before the suspend is asked by `TableBatchHandedOver.cfg`, two with no change of the table by `SyncDroppedTwice.cfg`. Whole at 11:50, 55,040,722 states in 655 s. It can fail: on the model of `table-suspend-forgets-the-written-back` it breaks `TParityRight` at 29,150 states; `table-suspend-forgets-the-failed`, which takes three refusals since D66, it does not catch, as it should not.
- *Whole since then*: `SyncDroppedTwice.cfg`, 86,789,242 states, `SyncBatchParityRefused.cfg`, 65,474,206, for the first time, and on the second machine `TableHandedOver.cfg`, 63,456,934, `SyncFails.cfg`, 198,159,368, and `SyncLieOpen.cfg`, 166,830,933. *Over their memory once more*: `SyncThreeWritesLost.cfg` at 205,807,454, `SyncSharedCrashes.cfg` at 191,707,585, `TableBatchHandedOver.cfg` at 246,796,383, 12:35. These three go by TLC since 12:35, after `SliceTornUnreadOld.cfg`.
- *By TLC, whole and not broken*: `SliceTornUnreadOld.cfg`, 29,159,698 states in 247 s, `SyncSharedCrashes.cfg`, 209,053,707 in 56 min, for the first time, both here; `SyncRestart.cfg` narrowed, 365,162,063 in 199 min, on the second machine. At 13:40 `SyncThreeWritesLost.cfg` and after it `TableBatchHandedOver.cfg` go by TLC here, the 90 configurations of the copies again on the second machine.
- *`SyncThreeWritesLost.cfg` whole for the first time*, 14:36: 269,676,112 states by TLC in 55 min, nothing broken. tlx had been stopped over its memory in it three times, the last at 205,807,454. With it every configuration of the sync has ended but `SyncGivenThreeWritesDamage.cfg`.
- *TLC beside tlx on the text of now*, 13:50 to 14:10: the same distinct states, to the state, on nine small configurations of nine, of the slice, the sync, the copies, the bitmaps and the change of the table. Of the checks that something comes to an end it did not finish the two tried, `SyncRestsDamage.cfg` and `TableEndsTwo.cfg`, in 15 minutes each, so those rest on tlx and on the mutations that expect `temporal`.
What closes it now, and what that costs, at which level: a rule alone, a read, a wait, a write at a resum
- *`TableBatchHandedOver.cfg` whole*, 15:38: 268,249,896 states by TLC in 62 min. With it every configuration but `SyncGivenThreeWritesDamage.cfg` has ended, but for the copies again, which both hosts do since then, this one from the short end of what is left.
- *The runs are through*, 16:09: the 90 configurations of the copies again on the text with 169, 88 whole and two that break as they should, each with the states it had before, by both hosts. The last three were `CopiesFails.cfg`, `CopiesOpening.cfg` and `CopiesTwo.cfg`. In all: 468 whole, 25 known limits, nine simulated only (seven of the parity, `SliceStaleEntries.cfg`, `SliceLostUnreadLog.cfg`), one not whole. The markers of FINDINGS, DECISIONS and DEPLOY are filled.
