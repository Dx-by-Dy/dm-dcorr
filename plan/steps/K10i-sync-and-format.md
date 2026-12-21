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
| HDD of the host | to be measured: the user to give a directory on it | | |

So on the NVMe A adds about 2.5 ms to every flush from above, doubling it; B adds none. To check before the choice: the HDD; whether the
count of flushes is what a file system waits for (a journal commit of XFS or ext4 is one flush from above, an fsync of a database too).
