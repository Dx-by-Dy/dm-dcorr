# TODO

What is not done yet: problems, missing features and the order of work, in [Stages](#stages) at the end. How
the driver works is in [ARCHITECTURE.md](ARCHITECTURE.md), why in [DECISIONS.md](DECISIONS.md); what was left
simple for the optimization stage is in [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md); how to build and run it is
in [DEPLOY.md](DEPLOY.md); the tests are described in [TESTS.md](TESTS.md).

How to keep this file:

- Remove an item once it is done; the history is in git. How the driver works belongs in `ARCHITECTURE.md`, not
  here; an item that is only about speed belongs in `TODO_OPTIMIZATION.md`.
- Group items by topic under `##` headings. Start an item with a short bold statement of the problem,
  then give the cause, the consequence and a way to fix it, if known.
- Say how a problem is known, as below. Do not promote an item to **Confirmed** without a run.
- `## Stages` stays the last section and gives the order of work. Update it when items are added or
  finished.

Problems below were found at commit `086ef3c`, on Fedora 45 with kernel
`7.2.15+debug`, a virtio disk as `/dev/vdb`. **Confirmed** means it was observed
in a run, **From reading** means it was only found in the code.

## Integrity and durability

- **A damaged copy of the superblock stays damaged.** By decision, for now: the driver never writes a
  superblock; it warns about a copy that is not valid each time the device is created, and counts those of
  groups 2 and on in `dmsetup status`. Fix: write it from another copy, with a command of `dcorrsetup`.
- **A block of the bitmap invalid in both copies makes its range read only.** By decision on 2026-11-15: its
  chunks are read as written, so the CRC decides, and writes there fail, for the life of the device: the driver
  never writes such a block, as it does not know which chunks were written. Counted in `dmsetup status`. Fix:
  rebuild the block from the CRCs of its chunks, with `dcorrsetup` or in the correction stage.
- **A copy of a block of the bitmap that failed to write is put right only with the next change of the block.**
  By decision, as for the trailing metadata: until then the block has one copy, and the next change writes the
  failed copy first. Counted. A block found with one copy when the device is created is repaired by the next
  flush, unless the table is read only.
- **A removal after a failed suspend loses the new bits of the bitmap.** By decision on 2026-11-30 (D27): a
  reload takes the bitmap the old table failed to write, but after `dmsetup remove` no table is left to take it,
  so the chunks first written since the last good sync read as zeros under the next table, and those discarded
  since then read their old data. The destructor says how many blocks are lost. Fix, if it matters: keep the
  bitmap in the module by UUID for the next table, with a check that the device did not change in between. A reload as a
  table read only loses them too, from reading on 2026-12-23: `written_take_over` gives the bitmap only to a table that may write, so
  the others read as said, without an error. Closed in the models by [D65](DECISIONS.md#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write): every table takes it. The pin marks
  go with them by [D52](DECISIONS.md#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds): the chunks written back since the last flush before the suspend are then not fresh, their
  trailing copies are not written and the entries of the chunks discarded are not zeroed, as the destructor says too.
- **The device cannot grow.** By decision on 2026-11-15: the size of the lower device must be the one it was
  formatted for. Fix: a feature of its own, adding groups of the same size, as `xfs_growfs` does, rewriting
  every superblock and one trailing copy of the bitmap.
- **A crash together with a lost metadata block of the other copy fails the chunks that were in flight.** By
  decision: between the write back of a chunk and the flush after it, only the trailing copy has the CRC of the
  old data and only the leading one that of the new. Fix, if the threat model asks for it: a third copy, or ECC.
- **A lost write passes as the old contents after a crash before the sync, or with both copies of its metadata.**
  Confirmed by `test_lost_writes.py`, by decision of the threat model. A write back lost fails its CRC at its first read,
  as the chunk is fresh until the sync after it and only its leading copy counts ([D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only)), and the new data is rebuilt
  from the parity. A crash between the write back and that sync forgets which chunks were fresh, and the trailing copy
  accepts the old data again, see the item on a crash in the ack window below. A write lost together with both copies of
  its metadata passes for ever, which a test pins; read before the table is replaced, it is rebuilt in place from the CRC
  the driver holds in RAM, and the old CRCs on the device then fail it. Fix, for the correction stage: parity computed
  from the data in RAM, not from what is read back, would make such a stripe disagree, and P+Q can tell which member is
  wrong, so a scrub could find the chunk and rebuild it.
- **A drive that acknowledges every write and makes none is not found out.** From reading, 2026-12-15; not run. Such a
  drive keeps a state of before, whole and consistent: the old data, CRCs, parity and bitmaps. While the device runs, a
  read finds it only where the driver still holds in RAM what it wrote: the new CRCs of a region whose area was not
  dropped, after the sync, or the set bit of a chunk first written. The parity is not written either, so nothing is
  rebuilt and the read fails. Once the table is replaced, nothing tells that state from a good one: what was rewritten
  reads old, what was first written reads as zeros. An idea of the user: a generation written to the superblock once
  in a while, or at a flush from above. What it gives depends on what it is compared with:
  - read back, against the one in RAM: finds the drive while the device runs, unless the drive answers from its own
    cache; reading the one written before, not the one just written, gives that cache time to lose it;
  - at the next start, against the rest of the device: finds a drive that lost only a part of its writes, if the blocks
    of the bitmaps and of the log say at which generation they were written; not one that lost them all, as the
    generation is old too;
  - at the next start, against a copy off the drive, in the kernel log, a file on another drive or a TPM, given to the
    table: the only one that finds a drive gone back whole.

  To decide: the driver never writes a superblock today, and refuses a copy of another generation in any other group
  (`superblock_verify`), so either the copies of groups 0 and 1 alone carry a counter of their own, or it gets a block of
  its own in the header, a change of the format; how often, as each write at a flush moves the head of an HDD to the
  header; and what follows a mismatch: an event and a counter, writes refused, or a table refused. Its test: `dm-flakey`
  dropping every write of the lower device.
- **The members of a stripe of the short last group lie closer.** By design (D31), counted by an outside review on
  2026-12-13: the last group, cut into c columns of fewer regions, may hold one region in each, so its members lie
  about 4 MiB apart instead of 32 MiB in a group of 1 GiB, and a burst of bad sectors over about 8 MiB, not 64 MiB,
  takes more than m of them at m = 2. Fix, if a single bound is wanted: tell the bound of the last group, or leave
  it out of the data, or, as the outside review of 2026-12-14 proposes with its layouts B and C (D46), no short group:
  the last full group made longer, up to twice, so that the distance of its members stays G / c or more.
- **A chunk is written back with one copy of its CRC on the device.** Found on 2026-12-16 in the model of the copies
  (`model/cfg/copies/CopiesOneCopy.cfg`, `model/cfg/copies/CopiesUnreadLead.cfg`), confirmed by reading; not run in the VM. The write back
  puts the new CRC over the leading copy and relies on the trailing one for the data below until it is replaced. When
  the drive refused the write of the trailing block, RAM takes its new contents and marks it failed
  (`metadata_trail_done`), `metadata_settle` counts it as equal to the leading one, and the write back goes on: a
  crash in it leaves the data of before with a newer CRC in the leading copy and an older one in the trailing. The
  reads fail, also of data a flush acknowledged. So it goes when, after a crash, the leading copy alone accepts a
  chunk and does not read: a write that covers the chunk goes over it, as the check of the block leaves that chunk out
  (`metadata_may_write`). Each needs a fault of a metadata block and a crash in the next write back. Fix: a settle
  that writes the trailing block again first, and a write back that waits, or fails, while it cannot have the CRC of
  the data below on the device in a copy it does not write. Closed in the models by [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back), not in the driver yet.
- **A refused write of a metadata block takes its copy in RAM out of use.** Found on 2026-12-16 in the model of the
  copies (`model/cfg/copies/CopiesRefusedCopy.cfg`), confirmed by reading; not run in the VM. `bad` means both that a block did
  not read, when RAM lacks it, and that it failed to write, when RAM holds the right entries. Reads take the other
  copy for both (`metadata_entries_locked`), so after a crash a chunk whose data matches only the copy refused fails,
  though that CRC is in RAM and below, until the area is dropped and read again. With both copies refused, the leading
  one by a sync that zeroes entries, every read and write back of the 64 chunks of the block fails until then. Fix:
  two marks, reads going on with RAM after a refused write. With that the model keeps `Served` (run). Closed in the models by [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it)
  with no rule of its own, as both copies hold the same; not in the driver yet.
- **A settle of a block failed in both copies takes the copies swapped.** Found on 2026-12-16 in the model of the
  copies (`model/cfg/copies/CopiesRefusedBoth.cfg`), confirmed by reading; not run in the VM. `metadata_entries_locked` gives for a
  failed copy the other one, without asking whether that failed too, and `cache_prepare_street` settles before
  `cache_submit_job` refuses the block: the data that matches the trailing copy seems to match the leading one, whose
  CRC then goes into the trailing copy on the device. No copy accepts the data below any more; a rebuild may give the
  value of a write cut by the crash instead, after a read had given the one before it. Needs a crash and two refused
  writes. Fix: no settle of such a block; with that the model passes (run). Closed in the models by [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it)
  with no rule of its own, as both copies hold the same; not in the driver yet.
- **Two crashes, one just after a discard, give back the data discarded.** Found on 2026-12-16 in the model of the
  copies and in the slice, confirmed by reading; not run in the VM. A sync makes the clear of the bit durable and zeroes
  the entries after it (D26); a crash between the two leaves both copies with the CRC of the data discarded, and no
  resume zeroes them. The chunk reads as zeros, as it should. If the drive loses the data of its next write back, the
  leading copy rejects the data discarded while the chunk is fresh ([D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only), `model/cfg/copies/CopiesOldEntries.cfg`, run);
  but a second crash before the sync after that write back leaves the trailing copy, which accepts it, and the read
  gives it without an error, as the item on the ack window below. Fix: with that of the entries a discard leaves, below,
  or with that of the ack window. Closed in the models by [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back), not in the driver yet.
- **The order of the sync of D54 is in the models only.** By the choice of the user on 2026-12-21, see
  [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back):
  the trailing copies and both copies of the changed blocks of the bitmap of written chunks before the flushes from above
  complete, each copy read back after its flush (closing nothing, as weighed again on 2026-12-22), a first write back that zeroes its trailing copy, and a resume that takes
  the bit from the copies alone and writes the copy chosen over the other before it serves. Three flushes before a flush
  from above completes, one more than today. In the models it closes the ack window (36, 60), one valid copy (37), a write
  back with one copy of its CRC (46), two crashes after a discard (49), the second copy dropped (51), and a resume whose
  writes are refused (79, 82); the rules of a resume weighed before it, the bits rebuilt from the entries, were refuted by
  an outside review (80, 81). What a refused flush drops (53, 74) closed in the models by [D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them). The log (52) closed in the models by [D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block), the item below. Left: a lost
  trailing copy and a rewrite cut short (83), with 91 to 94 found since, all closed in the models by D61 but a part of 91 (the items below); a block of the bitmap invalid for good in both copies,
  which the models leave out and D18 makes read only, bringing back 39 and 77 (open in D54); one copy of the bitmap lost and
  the other torn, open again as the read back does not reach the medium (the item below); 76 is a limit. With it a part of D51 and one of D52 guard nothing in the models (see D54); whether the
  driver keeps them is decided with it. Then the driver and its tracepoints, the traces of the bitmaps written again in that order,
  and the bound of its crashes justified, see [Models of the protocols](#models-of-the-protocols). The reasoning on the
  flushes: [Crashes, flushes and faults](RESEARCH.md#crashes-flushes-and-faults-is-there-a-count).
- **The rules of the log of D55 are in the models only.** By the choice of the user on 2026-12-21, see [D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block): a
  write back to a stripe waits for both copies of the write of its bit, a second copy refused writes the block again, and a
  resume takes a block of the log with a copy invalid with every bit set and a generation above any a copy not read could
  hold, from the clock. In the models it closes 52, 37 for the log, and two faults of a dying drive found while it was
  checked (87, 88). To go into the driver with D54 (`stripe_log_set`, `bitmap_blocks_choose`), with its tracepoints, and
  the traces of the log written again.
- **The kept entries of D56 are in the models only.** By the choice of the user on 2026-12-21, see
  [D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them): the data
  and the parity written back stay in the cache until a flush covers them, the next sync after a refused flush writes them
  again first, and three refused in a row let them go. In the models it closes 53 and 74. To go into the driver with D54
  and D55 (`cache_finish_entry`, the parity pool, `cache_sync`), with a test that drops the data and its parity at one
  refused flush on the emulated drive, as the enumeration of faults found 74.
- **Two lost writes of one write back passed in silence; in the models since D59 they fail a read instead.** By decision on 2026-12-21, an exception to point 2 of
  [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands); found in the slice the same day, not run. The drive
  loses two of the three writes of a write back, its data, its leading copy and its trailing copy, the flush from above is
  acknowledged, then a crash: the old data is read, or a chunk first written reads as zeros, without an error, with every
  order of the sync weighed, today's too (`model/cfg/slice/SliceTwoLostOld.cfg`, `SliceTwoLostNew.cfg`, known faults until
  [D59](DECISIONS.md#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks)). With the data
  lost and one copy, what the device holds is what a write back cut by a crash leaves with no fault, where the data must
  be read (`model/SliceImage.tla`, both shown by the model checker); with both copies lost, data no copy accepts, as
  damage leaves it, which is to be rebuilt. So no rule of a resume tells them apart: that needs a version of the copies,
  which the format does not have. D59 is such a version, in the models since 2026-12-22: the copy lost reads stale by the
  table of generations, and the read fails instead; to go into the format with 34 and 40, then the driver. The same for both writes of one change of a block of the log (89): the device holds
  what it held before, so a stripe written to is not marked, its protection lost, not wrong data; a limit too, by [D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block).
- **A resume whose writes are refused serves by bits the drive does not hold.** Found on 2026-12-21 in the slice and the
  model of the bitmaps, in a copy of the models of K10i, with the rules of the resume chosen there; not run. Shut, it
  reads by what it decided; a second fault of another cause then lets a later resume decide otherwise: a refused flush and
  damage, or a refused write and a copy unread, give the old data or zeros without an error. Two faults of two causes,
  beyond point 1 of D49; each alone passes. The outside review of 2026-12-21 found it with one fault, a refused flush of the
  writes of the resume and a crash that tears the copy of the bitmap among them (82). Fix, from that review: a resume that
  fails to make its writes durable serves nothing it decided, and opens again, the writes sent again from RAM. Closed so
  in the models by [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back), not in the driver yet.
- **The publication of the bitmap of written chunks of D57 is in the models only.** The read backs of
  [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back)
  close nothing where the drive answers a read from its cache, so with two copies one lost and the other torn gave zeros or the
  old data for data a flush acknowledged (37, 80, 81 again). Closed in the models on 2026-12-22 by
  [D57](DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups):
  six places a block in two groups of three, a new generation published into the other group, a resume that writes its block
  over the places of its group that do not read as it and cancels the unread ones of the other; not in the format (a change of
  the layout, with 34 and 40) nor in the driver. A copy unread at a resume and its cancel lost, two faults of two causes, closed
  in the models by [D58](DECISIONS.md#d58-a-cancel-is-two-writes-with-fua-in-turn-the-mark-t-then-end) on 2026-12-22, a cancel
  in two writes with FUA in turn; not in the driver. *Whether a block tells where it lies* is open, for the format (2026-12-25, pairs of faults over a copy of the slice): it should say which block it is, not at which of its six places it lies,
  and the seed of its CRC should have no address of the place. A write gone astray onto another place of its group then takes one of the three, its own, as the block there counts; where a block tells its place it takes two, and a second such write, or a place unread, leaves none: zeros for a first write acknowledged
  (`Placed`: TRUE 2,192,394 and 1,902,979 states; FALSE whole with a place unread, 4,057,774, and with two such writes not broken at 7,349,487). It needs one rule of the resume with it, a block counts only at a place of the group its generation tells (170, point 3 of [D57](DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups)). Most configurations of the models have TRUE, the stricter one.
- **Both copies of the CRC before the data, the order of D61, are in the models only.** The driver writes the leading copy before
  the data and the trailing one in the sync, so between the two only one copy accepts what the device holds. Found on 2026-12-21
  and 22 by an outside review and by the models, not run in the VM; each is one fault, against point 1 of [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands):
  - a read of data a flush acknowledged fails after one lost write and a crash: the trailing copy lost, then a rewrite cut after its
    leading copy (83); the leading copy lost and a crash before the sync (92), also at the first write back after a discard (93); a
    sync that acknowledges nothing writing the trailing copy of a chunk whose parity is only in RAM (103); the parity of a stripe
    operation landing before the leading copy of its chunk (104);
  - the same after a restart of the host, as the settle trusts data only the cache of the drive holds: a lost write the cache then
    lets go (102), or a flush of the resume that lied and a crash (97);
  - the old data after the new: a lost write kept in the cache of the drive, a restart of the host, the cache lets it go before the
    settle (94);
  - wrong data: a block of entries landing on its other copy, misdirected, is taken there as its own, with the entries of the
    neighbours as the other copy held them (99).

  Closed in the models on 2026-12-22 by [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it): both copies written at once with FUA before the data, the same, each with the CRC in
  force before; a chunk with two in force settled before a read of it returns, its data written again in place first. To go into
  the format with 34 and 40, then into the driver; its price on a drive is to be measured before (`plan/steps/K10i-sync-and-format.md`).
  Not in the enumeration of faults on the emulated drive: a misdirected write.
- **A lost write of data the drive still gives from its cache, and a rewrite cut by a crash, make data a flush acknowledged
  unreadable.** What is left of 91 since [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it), also in the models (`model/cfg/slice/KnownAckedLostData.cfg`); not run in the VM. The
  rewrite reads the lost data from the cache of the drive, so nothing shows the loss; a crash after its pair leaves two CRCs in force
  in a stripe marked, where point 4 of [D42](DECISIONS.md#d42-the-rebuild-at-a-read) takes neither from the parity: a read error,
  never wrong data, one lost write against point 1 of [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands). That point eased closes it and was refuted (105), as it may give the
  old data after the new. The rest of 91 is closed in the models: the resync of a discard after its clear is durable, and old data
  that fails rebuilt in place before a write back. A way for what is left is to be looked for.
  With two parities it is wider, seen on 2026-12-25 as a configuration of three writes was first run to its end: the lost write is in force, by a sync, and the parities alone give the chunk; then the chunk is rewritten with another of its stripe, or discarded beside a write, and a crash leaves one parity from before and one from after. There are more unknowns than parities then,
  so no rule of a rebuild gives it, point 4 of D42 eased or not (`model/cfg/sync/KnownLostBeside.cfg`, `KnownLostBesideDiscard.cfg`). What could: the parities durable before the data goes over the old (reasoned: then one of the two states is whole), or the loss seen before the rewrite.
- **A flush that lies, one fault of its batch, gives zeros or old data for data a flush acknowledged.** Found on 2026-12-22
  by the slice and the model of the sync, with a flush that says it succeeded and made nothing durable, its writes left in the
  cache of the drive till it destages them, the next good flush or a crash; a write with FUA stays honest there (that of a drive
  without FUA, emulated by Linux with a flush: the next item). One lie
  and one crash, against point 1 of [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands); not run in the VM.
  The last flush before the ack lying: the publication of the bitmap of written chunks, all three places, is dropped with
  the table of the generations, zeros for data acknowledged at a first write back, the old data after a discard acknowledged (96,
  `model/cfg/slice/KnownLieSilentNew.cfg`, `KnownLieSilentOld.cfg`, `KnownLieAckedOld.cfg`, `model/cfg/sync/KnownSyncLieSilent.cfg`).
  The flush of a resume lying after a restart of the host, and then the cache lost or the next flush lying or refused, drops what was published before the restart, with nothing left to publish at the next ack (172, two faults, a limit below `strict`; run in copies of the slice, 51,455 to 206,589 states). To weigh with the matrix of faults: the first sync after a resume publishes the bitmap once more (reasoned).
  The first flush lying: the data written back dropped under its bit published, a
  read failing as with a lost write of the data (as in 91, `KnownLieData.cfg`, `KnownSyncLieData.cfg`), and the parity
  dropped under a clear of the log (98, `KnownLieParity.cfg`). The flush of a resume lying after a restart of the host failed a
  read (97) until [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) (`SliceLieOpen.cfg`, `SyncLieOpen.cfg`). The last flush of a sync and the one after the writes of a resume lie harmlessly
  (`SliceLieLast.cfg`, `SyncLieLast.cfg`, and with three writes and two crashes, run once). Weighed in a copy of the slice,
  not in the tree: the publication split in two batches under two flushes, its first place with the trailing copy, then a
  flush, then the two other places, then the flush before the ack: one lie leaves one batch, and every break of the last
  flush is gone but 83 in a sync that publishes nothing. Its cost: one flush more before the ack, only in a sync that
  publishes a block of the bitmap of written chunks, a first write to a chunk or a discard of one written; nothing in a
  rewrite, but with D59, which publishes in every sync after a write back, nearly every sync. Two flushes in a row after one
  batch would pass the model of the lie as well, at the same cost, and are not taken, by the user's word of 2026-12-22: a drive
  that ignored a flush may well ignore the next one, so more flushes raise the reliability on paper, not in practice. The split
  stands on the same ground, one lie and not two in a row, which is to be weighed with it: at `strict`, which has it, both halves lying give the same as the one lie below it (run, 2026-12-25, `model/cfg/sync/KnownSyncSplitLieTwice.cfg`). 98 needs no flush of its own, as was thought until 2026-12-24: a sync that wrote a parity publishes its entry, and that flush is the second one before the clear ([D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), point 8). By [D60](DECISIONS.md#d60-three-levels-of-reliability-over-one-format-above-a-floor-of-guarantees)
  the split is for the level `strict` only, 96 a limit at the others. No rule of a resume closes it with the publication under one flush: a first write, and the same with a discard after it, each acknowledged under the lie, leave one image of the device where the first asks for the data and the second for zeros (run on 2026-12-23). Generations in the entries do not close 96: the lie drops the publication, the table and the trailing copies together.
- **A drive with no FUA, and one that loses its cache with nothing told.** Found on 2026-12-23 by the slice, the sync and the
  copies, not run in the VM. Most drives of home users have no FUA, or Linux does not use it: a write with FUA is then the write and
  a flush of the whole cache; and a drive may restart by itself, or drop its cache at a flush of another user of it, with the next
  flush good (what Linux does then is in [RESEARCH.md](RESEARCH.md#what-linux-does-with-fua-and-with-a-drive-that-restarts-2026-12-23)).
  - That flush refused may drop writes of other chunks that had ended well (112), or the other copy of the pair (113), and any refused
    flush a block of entries whose generation is published next (116). Closed in the models by [D62](DECISIONS.md#d62-a-write-with-fua-that-fails-counts-as-a-refused-flush-and-a-block-it-may-have-dropped-is-written-again), to go into the driver with
    [D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them), [D59](DECISIONS.md#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks) and [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it).
  - The cache lost before the flush of the publication gave zeros or old data without an error after a crash (115): closed in the models by
    [D63](DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack), one place of each block published read back before the ack; not in the driver. So is the block a resume had to mend, since 2026-12-25 (167, its point 3): a write of one place lost before a restart of the host, and the cache lost after the resume, left the table on a publication that was nowhere.
  - The cache lost before the first flush of a sync loses data the sync acknowledges, a read of it failing (115,
    `model/cfg/slice/KnownCacheLost.cfg`, `model/cfg/sync/KnownSyncCacheLost.cfg`): a limit below the level `strict`, which reads back what was
    written since the last good flush too (D63, point 2; in the models of the slice and the sync since 2026-12-25, 165).
  - The cache lost twice, or two flushes that lie, gave the data of before a discard, silent (118): closed in the models by [D64](DECISIONS.md#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header), the bits and the table of
    generations in one block of the header, with its layout; to go into the format with 34 and 40. The generations there have 4 bytes and are to be compared by
    their difference (119), which no model has.
  - That flush lying after the pair fails a read after a crash (114, `model/cfg/slice/KnownFuaLiePair.cfg`), never wrong data. With
    [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush) the pairs of all that goes have one flush on every drive, so it is no more a limit of drives with no FUA alone. A limit below
    `strict`, which has a flush after each copy.
  - The cache lost, or the first flush of a sync lying, over a block of entries that went with no FUA, for a first write back or to zero entries: the table makes it stale with every chunk in it, those at rest
    among them (121). The first is closed in the models by [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), points 2 and 5, one copy of the block read back; the second for a first write back in a stripe at rest, as its pair has a flush of its own there (`model/cfg/copies/CopiesLieFirst.cfg`), and is left for the entries zeroed and for a stripe marked (`model/cfg/copies/KnownCopiesLieFirst.cfg`), a limit below `strict`. A rule of the resume that would
    keep the chunks at rest there, by the table of the publication before and a parity that gives the same, costs nothing in ordinary work. It passed two configurations of a copy of the slice; the five that could
    refute it, those with discards among them, were not run. It puts entries behind the table in force again, and that is how 118 gave the data of before a discard: to be thought through, not decided.
- **With the last flush of a sync lying, a second fault gives the old data of a rewrite after its ack, with no error (134).** In the order of D61 and in that of D68; the second fault is the write of the data lost or gone astray, the cache lost, or another flush that lies. Found on 2026-12-24 by a search over every pair of faults, with one write and a crash. Two faults of one cause, against point 2 of
  [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands): a limit below the level `strict`, whose publication split under two flushes stands it (run, 2026-12-25; [D60](DECISIONS.md#d60-three-levels-of-reliability-over-one-format-above-a-floor-of-guarantees)).
- **A chunk at rest is not always given after a crash, at m ≥ 2 too.** The limit of [REQUIREMENTS](REQUIREMENTS.md), damage in a stripe written at a crash, before its resync: a chunk nobody has touched is damaged, and a crash catches another of its stripe between its data and the
  parities. Point 9 of [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush) gives it while that is all. Asked by `RestGiven` of `model/SyncGiven.tla` on 2026-12-24, in copies of the model with one damage, it is lost in five ways more, each found once the ones before were closed: the other chunk discarded before the resync, closed with 137; a stripe operation that
  writes the parity over before the clear of a discarded chunk is durable, where the resync waits for that; a rebuild that does not try as an unknown a chunk whose bit is clear, discarded and written again, closed with 144; the pair of a parity written again with the wrong CRC before, closed with 141 in R4 and since with 151; and a write back between the resync and the flush that makes its parities durable. Two rules would close the rest: a write back waits in a stripe left by a crash until the parities of its resync are durable, and in any stripe marked until the clears are. Neither is taken yet, as they do not end the limit: where a crash catches two chunks of one stripe, a third is one unknown too many for two parities. For the matrix of faults to weigh: these rules, or chunks of one stripe written one at a time, or the limit as it is.
- **What a table read only gave may change after it (140).** A crash leaves the newest publication of a block of the header in one of its three places; a table read only goes by it and may not write the other two; once that place stops reading, the next table goes by the publication before, and gives the data of before a discard
  after zeros were read, or zeros after a first write was, with no error (`model/cfg/slice/KnownReadOnlyUnread.cfg`). No rule of a table that writes nothing helps: with one place new, one old and one that does not read it cannot be told whether one or two were new, and in one of the two cases the table before had taken the other. A limit
  of a table read only; a table that may write writes all three at its resume.
- **A first write no flush has acknowledged may read as an error after a crash (143).** The bit of a chunk and those of its parities are in different blocks of the header, so a crash amid the publication may keep the first and not the others. The drive has lost the data of that write: the chunk fails its CRC, and its parities, there and good, are taken for zeros by their
  bits. A rebuild in a stripe marked could take such a parity by its entry too, where that is of a generation above the table and accepts what is on the device, as [D67](DECISIONS.md#d67-a-rebuild-tries-each-discarded-member-both-ways) does with a discarded chunk: no write more, a try more for a parity. For the matrix of faults to weigh.
- **What waits for a write in place that the drive refuses every time is not said.** Seen on 2026-12-24 by reading. With [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) a write back and a stripe operation wait for the settle of a chunk with two CRCs in
  force, and a stripe operation for the repair of another member ([D42](DECISIONS.md#d42-the-rebuild-at-a-read), point 4). The models try that write again, and their refusals run out, so
  there the wait always ends. By [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands), the user's word of 2026-12-24, no guarantee is owed past two refusals: what is owed then is only that the wait ends. Proposed for the
  driver, reasoned, with no count of the refusals: at each of them what waits fails as if it had been refused itself, a write back stays in RAM as a failed one
  ([D6](DECISIONS.md#d6-a-failed-write-back-stays-in-ram)), a sync fails, the flush from above gets its error, and the next one tries again. So the first two refusals are within D49 too, as nothing is acknowledged. A read of the
  chunk goes on, given as a table shut gives it ([D50](DECISIONS.md#d50-a-table-flushes-the-lower-device-before-it-reads-anything), 111): the value that passes, kept in RAM as the one given.
  Since 2026-12-25 a flush from above waits too, for the settle of a chunk whose version a table shut or read only gave (157, point 5 of [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it)): past two refusals it has to end with its error, not wait.
- **A write back waits less in the models than in the driver.** [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), every pair before any data under one flush, in the models since 2026-12-24, goes into the driver with D54 to D67, in place of a part of D61.
- **A lost write of the metadata, the bitmaps and the entries.** The research of 2026-12-22, from sources only ([What can be
  checked of a drive whose acknowledgements are not
  trusted](RESEARCH.md#what-can-be-checked-of-a-drive-whose-acknowledgements-are-not-trusted-2026-12-22)): nothing can be
  checked at the time of a write; a lost write is found later, at a read, by something written apart from the block, and
  repaired from redundancy. The data has that, its CRC in the metadata; the metadata has no such parent, so a lost write of
  it leaves a valid old block a copy accepts: one copy of the bitmap lost and the other torn (the item above), 83, 91 to 94
  and 76. The outside reviewer, asked for one way for both on 2026-12-22, proposed a page of 63 chunks holding the
  bits, the CRCs and where the data is, published by a new generation into three places of the other of two groups of
  copies, the larger generation taken at an open and written into its group before serving, the data written out of place
  while its parity is deferred, and no read back: checked in its models, it closes all of them and 76 too, at 9.5% of the
  space for metadata against 3.1%, up to 11 writes of 4 KiB for one, and an open that reads every page (about 97 GiB a TiB).
  Too dear for the drives of home users; taken in parts, by the user's choice of the same day: the rule of publication for the
  blocks of the bitmaps, which have a generation already and are few (the bitmap of written chunks in the models since
  [D57](DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups)); for the entries a generation in each block (in every
  sector since 101, 56 chunks a block) with a copy of it in a table published by that rule, version mirroring, a stale block taken as lost; a lying flush
  counted as one fault of its whole batch, to see what breaks (done on 2026-12-22, the item above). The entries
  by a generation, D59, in the slice since that night: 76 no longer silent, also with a later write of the copy torn by
  sectors once the generation is in every sector (101); 83 and 92 to 94 closed by [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) on top of it, the agreement of
  the data with the parity as a second witness having given wrong data (100). Then the format (34, 40) and the driver.
- **A crash in the ack window leaves a stale CRC accepted for ever.** From reading, by an outside review on
  2026-12-13, with a replay in TLC against a model changed for it; not run in the VM. A sync completes the flushes
  from above before it writes the trailing copies (`cache_sync`), and a read, and a stripe operation, take a sector
  that either copy accepts. So with one more fault the driver returns data older than a write acknowledged by a
  flush, without an error: (1) a write of data lost, then a crash in the ack window: the old data matches the
  trailing copy, is read as good, and the resync of its stripe, marked by the log, recomputes the parity from it,
  though the parity on the device held the new data; (2) with D ≥ 1, the write of the leading copy lost, then a
  crash in the ack window: both copies hold the old CRC, the new data fails it, and the resync rebuilds the old
  data from the parity, deferred, and writes it over the new; both copies accept it, so even the rule of a marked
  stripe (D42, point 4) does. And the first copies of the blocks of the log cleared go with the trailing copies,
  unordered with them, so a crash may leave a trailing copy old and its stripe clean in the log; the old data
  then passes if it comes back before a read settles the chunk, as when an FTL loses the mapping of the new.
  Fix, to decide with a model of the copies (see [Models of the protocols](#models-of-the-protocols)). A second
  review of the same day checked, in a model of one chunk with the copies and one lost write, four orders of the
  sync: today's; the trailing copies before the second flush, beside the first copies of the bitmap, with or without
  the clear of the log after a flush that follows them; and the flushes from above completed after the second copies
  of the bitmap. Each fails: the last closes both cases above and a lost or unreadable newer copy of the bitmap after
  the ack, but not two first write backs of a chunk with a crash after each, the data of the second lost, where the
  trailing copy of the first, written before its bit, accepts its data, which a read had already returned as zeros.
  One order passed that model whole, up to two writes and two crashes: flush, the trailing copies, flush, the first
  copies of the bitmap, flush, the second copies of the bitmap, the clears of entries and the first copies of the
  log cleared, flush, the flushes from above, the second copies of the log with FUA; with a first write back
  accepted in RAM by its leading copy alone until then, the entries of a discard cleared even where the bit is
  clear, a write back waiting for both copies of the bit of the log, and a range whose bitmap has one valid copy
  failing its reads rather than trusting it, which changes D18. Its price: four flushes of the lower device before
  a flush from above completes, where today there are two. To weigh against it: versions in the format, a
  generation in the metadata blocks and the blocks of the bitmaps that tells the newer copy without ordering the
  writes, a choice of the format of stage 2 (D46). Closed in the models by [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back), not in the driver yet.
- **A block of a bitmap with one valid copy is taken as it is, though it may be the older one.** From reading, by
  the same review: after a crash between the writes of the two copies of a block, the newer unreadable at the next
  resume, `bitmap_blocks_choose` takes the older alone. For the bitmap of written chunks a chunk written back and
  flushed reads as zeros, or one discarded and flushed reads its old data; for the bitmap of dirty stripes a stripe
  whose parity may not match its data is not marked, and a rebuild in it takes what either copy of the CRC accepts,
  where an exact mix of old and new data passes. The second review adds: with no lost write and no ack, two crashes
  and a newer copy unreadable only for a while let a read return the new data, then the old; and a lost write of the
  first copy of a bit of the log, with the second not yet written, leaves both copies valid and old, with nothing
  unreadable. The limit of a crash with a lost block of the other copy is written
  down for the copies of the metadata, not for the bitmaps. Fix: a block of the log with one valid copy taken as all set, which only recomputes its
  stripes; for the bitmap of written chunks to find, as a bit set wrongly reads data and one clear wrongly zeros.
  Another way, from a second review of the same day: the flushes from above completed only once both copies of the
  changed blocks are durable, at the price of one flush more before them, as the two copies go in order. It changes
  the same order of `cache_sync` as the fix of the ack window, so both are decided together. The model of the bitmaps adds
  a case with every copy readable (`model/cfg/bitmaps/BitmapsTornWritten.cfg`, `model/cfg/bitmaps/BitmapsLogTorn.cfg`): the write of the trailing copy
  lost, unseen, and a crash that tears the leading one at the next change of the block. For the log it passed with a fix of
  two parts (run on a copy of the model): one valid copy taken as all set, and a write to a stripe that waits for both
  copies of its bit; the first part alone did not. Closed in the models by [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back) for the bitmap of written chunks until its read back was found blind on 2026-12-22 (the item of the read back below), by [D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block) for the log, not in
  the driver yet.
- **The second copy of the bitmap of written chunks is taken as written though the flush after it failed.** From
  reading on 2026-12-16, reproduced in the model of the bitmaps (`model/cfg/bitmaps/BitmapsDroppedWritten.cfg`); not run in the VM.
  When the last flush of a sync fails, `cache_sync` has the blocks of the log written again (`stripe_log_abort`), not
  those of this bitmap. A drive that drops what it failed to flush then holds an old second copy, and the next change
  of the block goes over the first, the only good one: a crash that tears it leaves the old copy alone, and a chunk
  whose data a flush acknowledged reads as zeros, without an error. Fix: the block dirty again, with the copy of
  unknown fate written first; with that the model passes, with any two requests refused; with the block dirty alone,
  or the trailing copy always first, it does not (run). Closed in the models by [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back), not in the driver yet.
- **A block of the log invalid in both copies starts its generation again.** A doubt of the slice, reproduced on
  2026-12-16 in the model of the bitmaps (`model/cfg/bitmaps/BitmapsLogUnread.cfg`), confirmed by reading; not run in the VM.
  `bitmap_blocks_choose` takes all its bits as set and generation 0. If a copy only did not read for a while, it comes
  back with a larger generation than the new one, and after a crash before the second copy is written the next resume
  takes it: a stripe written to since is not marked, and has lost its protection, unseen. One copy unread is enough
  where a crash tore the other. Fix: a write to a stripe that waits for both copies of its bit, as in the item before,
  or a generation that starts far above any other; with either, and one valid copy taken as all set, the model passes
  with one or two copies unread (run). A copy unread with a write lost needs the generation too, also with one valid copy
  (87). Closed in the models by [D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block), not in the driver yet.
- **A failed flush is taken to leave its writes in the cache of the drive.** From reading on 2026-12-16; not run.
  Manuals of drives say otherwise: on an unrecoverable error FLUSH CACHE drops the sector from the cache, and the next
  one goes on without it ([Fujitsu
  MPG3xxxAH](https://www.manualsdir.com/manuals/101166/fujitsu-mpg3xxxah.html?page=123),
  [MHV2160BT](https://www.manualsdir.com/manuals/102359/fujitsu-mhv2160bt.html?page=178); the text of ACS not
  checked). The driver has dropped the data from RAM by then, so after the next flush that succeeds it counts as
  durable: a lost write the drive did tell of. After the next sync a sector of data is found by its CRC and rebuilt, if
  its parity is on the device: where the refused flush was amid a pass, the flush from above may be acknowledged with the parity still
  in RAM, and a crash then loses the data (`model/cfg/sync/SyncDroppedData.cfg`). A sector of parity leaves its stripe clean
  in the log with a parity behind its data, the protection lost unseen (`model/cfg/sync/SyncDroppedParity.cfg`). Both were
  reproduced in the model of the sync, not in the VM. Until that sync the trailing copy still accepts the value before, so
  the old data also reads as good, found on 2026-12-17 in the slice, not run in the VM: the data dropped, a read in the ack
  window gives the old data after a flush covered the new; the parity dropped and the data
  then damaged, the rebuild gives the old data, with no flush from above needed. A chunk
  written back since the last sync accepted by its leading copy only closes both while there is no crash, but not with
  one ([D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only), in the code since 2026-12-18, `test_a_parity_dropped_does_not_rebuild_the_old_data`; the models pass with it:
  `model/cfg/slice/SliceDroppedOld.cfg`, `model/cfg/slice/SliceDroppedRebuild.cfg` and `model/cfg/sync/SyncDropped.cfg`, run): after a crash in the ack window the old data passes by the trailing copy, and in a stripe resynced after a crash,
  whose chunk is not settled yet, the rebuild takes the old data by it (run). Fix, to weigh with the order of the sync, which
  has to put the trailing copies before the flushes from above, and a resync to settle what it reads. Marking for a resync
  the stripes written back since the last good flush closes the second but not the first, and drops the parity entries
  that alone may have the data: a loss without a crash (run). So the data and the parity have to be read back, the
  fresh ones by their leading copy, or kept in RAM until a flush succeeds. Found on the driver by the [enumeration of
  faults](TESTS.md#the-enumeration-of-faults) on 2026-12-20: a drive that drops the data and both its parities at one refused
  flush leaves nothing to rebuild from, so a chunk the next flush acknowledges reads as an error until it is written
  again, with no crash; either way of the two closes it. And the old data that passes after a crash, above, is found there too: a second
  fault that keeps the trailing copy old, its write refused or lost or the last flush of the sync refused, leaves that window open for long.
  Closed in the models by [D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them): the data and the parity written back kept in RAM until a flush covers them,
  written again by the next sync after a refused flush (`model/cfg/sync/SyncDroppedAll.cfg`); not in the driver yet.
- **Kept entries let go say nothing to the layer above.** By the user's choice on 2026-12-21 in [D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them), to think
  over. After three refused flushes in a row the kept entries are let go with a counter and a warning in the kernel log;
  the flushes from above that covered them failed, but a later one succeeds, though data it covers may not be durable
  (`model/cfg/sync/KnownLetGo.cfg`): a read of it fails, never wrong. Failing the next flush from above once would tell a
  file system that data was lost, as its semantics ask; whether that is worth it, and for how long, is to decide.
- **A suspend whose sync is refused loses the kept entries at a removal.** A limit of [D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them): they go
  with the table, as the entries that failed do, which the kernel log tells. At a reload the next table takes them over, by
  [D65](DECISIONS.md#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write), in the models only.
- **A reload loses the chunks its suspend failed to write.** By decision
  ([D6](DECISIONS.md#d6-a-failed-write-back-stays-in-ram)) until 2026-12-23, found on the driver by the [enumeration
  of faults](TESTS.md#the-enumeration-of-faults) on 2026-12-20. One write or flush refused at the suspend of a reload is enough: the next table takes
  over the bitmap and the pin marks of the old one (D27, D52), not the chunks that failed, so they read as before the write, and
  its flushes succeed. Only the kernel log tells. That is against point 1 of
  [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands). The same table resumed keeps them in RAM and writes them. Closed in the models by
  [D65](DECISIONS.md#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write): the next table takes over the entries too, those that failed and the
  kept ones, also one read only or shut, whose flushes from above fail while it holds any. To go into the driver with D56.
- **A parity may be that of data the drive has dropped, with its stripe clean in the log.** Found by the model checker on 2026-12-23 (120,
  `model/cfg/sync/SyncParityDropped.cfg`). A write of the data is refused, though the drive has taken it into its cache; the resync
  of the stripe computes the parity from it; a refused flush drops it, and no kept entry has it, as its write back failed. The next write back
  adds to that parity a difference from the old data, and the sync takes the stripe out of the log. A rebuild there fails, never wrong data
  (run): two faults of one cause, so within [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands), but the protection is lost
  unseen. Closed in the models by [D66](DECISIONS.md#d66-a-stripe-operation-waits-for-a-sync-after-a-write-back-that-failed): a stripe operation that reads the
  members, the resync among them, waits for a sync while a write back of one of them has failed since the last one. To go into the driver with
  D56, by the mark it has already (`write_failed` of a metadata area).
- **What the models take for granted of a place being written.** Finding 164, 2026-12-25, open: to be taken up with what is left of 91 right after the commit of D68, before the format and the matrix of faults (the user, the same day). After a crash every sector is old or new, and a refused write lands or does not: a drive may also leave neither. Then the data that was there is lost, though the parity on the device gives it, as in a marked
  stripe both CRCs have to accept what is rebuilt (point 4 of [D42](DECISIONS.md#d42-the-rebuild-at-a-read)); of one kind with what is left of 91. And both copies of a block of entries are in flight at once since [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it), below `strict`: a drive that spoils both leaves 56 chunks without a CRC (reasoned).
  To weigh, none of it tried: the parities durable before the data goes over the old, and the second copies of the pairs with them, under one flush more a sync, about 2.5 ms on the NVMe drive measured; then the parity gives the new data at a spoiled place, and the newest CRC alone could judge a rebuild there. First the models get such a place, in the sync, the slice and the copies.
  Not to be mended by an order of writes: on an SSD what is written together lands together ([RESEARCH](RESEARCH.md#where-an-ssd-puts-the-data)), the data of a chunk with its parity and both copies of its CRC, so one bad block of flash may take them all; a limit to be said in REQUIREMENTS.
- **A chunk known by one copy of its entry alone may change its answer with no write between.** Finding 171, 2026-12-25, open, in the models as in the driver: a write of one copy is lost and goes astray onto the data, and at a resume the other copy does not read for a while. A read gives the old data, which the older copy accepts; once the other copy reads again it is the newer, and the next read gives the version after it,
  which no flush has acknowledged. Two faults of two causes, and nothing acknowledged is lost. To be closed with the next change of the models, that of 164: in a stripe marked such a chunk is in doubt as one with two CRCs in force (point 5 of [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it)), so its first read waits for the settle; a mark in RAM, no write but at such a read (tried in a copy, not broken at 8.4 million states).
  With it go, tried in copies too: in the slice the rule of 170, a block of the bitmap that counts only at a place of its group; and a resume that cannot read a place of the other group cancels every place of that group, once its own flush and read back are done (the limit named in [D57](DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups)).
- **A parity dropped with the mark of its stripe may be all that gives a chunk.** Two findings in the models on 2026-12-25; the driver drops every parity entry of a stripe it marks (`cache_mark_resync`), so both are to be expected there. (162)
  A write back finds the old data of its chunk damaged and marks the stripe, while the parity of another chunk written since waits in RAM: with one damage and a crash the old data, acknowledged, is lost. Closed in the models by point 9 of [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it): those entries are written first,
  then the old data is rebuilt, then written over. (163) With two parities one that fails its CRC takes the change of the stripe from the good one too: a write gone astray onto a parity then leaves a chunk nothing gives. Closed in the models by point 6 of [D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log): the change goes on the good ones first, then the stripe is
  marked. To go into the driver with D61 and D68.
- **A stripe is given up too soon, and not tried again.** Finding 159, seen in the models on 2026-12-25, not looked for in the driver yet. A stripe operation that meets a chunk whose data a refused flush, or a drive that lost its cache, has
  dropped gives the stripe up, though RAM has kept that data and the next sync writes it again; and the resync gives it up while the parity of new data of a chunk discarded since makes that one an unknown too.
  Closed in the models by point 7 of [D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log): the resync alone gives a stripe up, after one more try without the parity of new data, `cache_mark_resync` always clears `stuck`, and so do a sync that has written kept data or a kept parity, for its stripes, and a resume of the same table. To go into the driver with
  [D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them).
- **A copy of a block of a bitmap the drive refuses for good stops the flushes.** By decision on 2026-12-16: the copy
  to be written first is the one not known to be good, so when the drive never takes it, every sync that changes the
  block fails, and the flushes from above with it. Writing the other copy instead would risk the only good one.
  Nothing is lost: the reads go on, which is what counts, as the data is to be moved off such a drive, while the
  device runs, since the bits of the chunks first written meanwhile are only in RAM.
- **A discard leaves the entries of a chunk whose bit is clear.** From reading, by the same review:
  `cache_zero_cleared` takes such entries as matching no data, but after a crash before the first copy of the bitmap
  of a first write back, or a write back that failed and still landed, the leading copy holds the CRC of data on the
  device. Once both copies of its block of the bitmap are invalid, the range read only reads that data instead of
  the zeros of the discard, or of the write zeroes, acknowledged. Fix: zero the entries of every chunk discarded
  whose first write back was tried, or a limit written down with that of D18. Not earlier than today: the second
  review shows that entries cleared before the bit of the discard is durable fail a chunk after a single crash, as
  its old bit is still set and neither copy accepts its data any more. Closed in the models by [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back) where a copy of the block reads again; for good, open with D18 (see D54).
- **No write zeroes over a lower device without it.** By decision (D23): device mapper offers write zeroes only
  where every device below has it, so over such a device `blkdev_issue_zeroout` writes zero pages through the
  cache. Correct, only slower. Fix, if it matters: device mapper has no flag for a target that zeroes by itself.
- **A discard is not durable until the next flush.** By decision on 2026-11-16, as for writes: the cleared bits
  reach the device with the next sync, so after a crash before it the chunks may hold their old data.
- **A metadata block failed in both copies fails 64 chunks.** By design of the layout (D34): a metadata block
  holds the entries of 64 chunks, so when neither copy reads, the reads of all of them fail, and so do the write
  backs, which need the other entries. Fix: the scrub of the correction stage rebuilds them, as the 64 chunks lie in
  one column (D33); not the rebuild at a read, which has no CRC left to check it (D42).
- **The trailing copy of the metadata of a region lies in the next region.** By decision (D10, D31): about 4 MiB
  from the leading copy in a group of 1 GiB, so a burst of errors longer than a region can take both copies of a
  metadata block, and with them 64 chunks. An idea of the user on 2026-12-01, to think over: put the trailing copy
  into the region of the same number in the next column, G / c from the leading one whatever the size of a region;
  it changes D10 and the layout. Counted by an outside review on 2026-12-13: for the first slot of a region of a
  group of 1 GiB, 3.94 MiB from the start of the leading copy to the end of the trailing one; a range of zeros over
  it fails the chunk though the other members of its stripe could rebuild it, as no CRC is left to check the value
  (D42, point 6). Its idea: the trailing copy of region i in region (i + 128) mod 256 of a full group, about 511 MiB
  away, with the cost of the seeks measured; a short group keeps its own limit. The bound, reasoned on 2026-12-14
  and corrected by an outside review the same day (D46): the copies no closer than m × G / c, 64 MiB by default, as
  only a longer range takes more than m members of a stripe; three layouts for stage 2 in D46.
- **A failed copy of a metadata block is put right only by the next write of that block.** By decision, for
  simplicity: until a chunk of the block is written back, it stays with one copy, and a warning is logged at
  every access, rate-limited. That write reads the failed copy again first, and while it fails writes the
  block only if the chunks there match the copy that reads. A trailing block that failed to write is counted,
  not retried. Fix: rewrite the failed copy from the other once it is found, in the worker.

## Device Mapper integration

- **The functions of the driver cannot be turned off where the stack already has them.** By decision of the user on
  2026-12-03: under btrfs, ZFS or bcachefs with their own checksums and redundancy, or over a device that has them,
  as md RAID over dm-integrity, the driver repeats their work: a second CRC, a second parity, more writes on every
  write. Its place is a filesystem without CRCs of data (ext4, XFS, exFAT), images of VMs or raw devices, on one
  drive, a hard disk first; on an SSD the LBA tells nothing of where the data lies (D29), so a parity may share the
  fate of its data. Fix: choose at the format what is on, a parity of m = 0 at least, which `dcorr_columns_valid`
  refuses today, leaving detection only; and say in `README.md` for whom the driver is and for whom it is not. Open:
  a parity without CRCs, for a filesystem that detects damage itself: without them the driver does not know which
  member is damaged, so it would have to correct errors at unknown places, two parity members for each, instead of
  erasures.

- **A copy of a device cannot be used beside its original.** By decision on 2026-11-30: the constructor refuses a
  device whose superblock has the UUID of another device of the driver (D25), as two devices on one format would
  overwrite each other's bitmap; a copy of the lower device, made with `dd`, holds the same UUID, so it is refused
  while the original is in use. Fix, if it matters: a command of `dcorrsetup` that gives a copy a UUID of its own,
  rewriting the superblock of every group; the bitmap and the CRCs of data take the salt, not the UUID.
- **The pool of the parity of new data is sized only by the table.** By decision of the user on 2026-12-05:
  `new_parity_mb` is an argument of the table, so a new size takes a reload (D39). Fix, later: a `dmsetup message`
  for it too, the pool grown in the message and shrunk once the stripes over the new size are caught up.
- **Nothing is measured by IMA.** By decision on 2026-11-16: `STATUSTYPE_IMA` gives nothing, so a table of the
  driver is measured without its fields. Fix, if IMA is used: the keys and values of the target, as other
  targets give them.
- **`dmsetup status` gives the counters as 43 bare numbers.** Their meaning is only their place in the line,
  described in [the interface](ARCHITECTURE.md#interface). An idea of the user on 2026-11-17: a command of
  `dcorrsetup`, as `dcorrsetup status NAME`, that reads the status of the device and prints each counter with
  its name, grouped (waits, cache, metadata, bitmap, errors), the errors that are not zero first. Until then
  [DEMO.md](../../DEMO.md) does it with a shell function. The order of the counters is then kept in the driver,
  the utility and the tests, so a test has to check that they agree.
- **A read with a sector across two segments of its bio is not tested.** From reading, at `867f221`: the driver
  takes `dma_alignment` from the lower device, so over one that allows buffers aligned to 4 bytes, as NVMe does
  (`dma_alignment` 3, not checked against the sources of v7.2), an `O_DIRECT` read may put a boundary of its
  segments inside a sector, and `data_crc_bio` carries the CRC of that sector over to the next segment. `vdb` in
  the VM has `dma_alignment` 511 and the tests read into page-aligned buffers, so that path never runs. Fix: an
  emulated NVMe below the driver in the VM and a read into a buffer 4 bytes into a page; or `dma_alignment`
  raised to 511 in `dcorr_io_hints`, which makes such a read fail with `EINVAL`.
- **The suite runs over a lower device with logical blocks of 4 KiB only in `test_4k.py`.** By decision on
  2026-12-01 (D34): its tests check what differs over such a device, the logical block on top, the metadata blocks
  read again, a block failed in one copy and in both, ext4; the rest of the suite writes and reads single sectors
  of 512 bytes from above, which a device with logical blocks of 4 KiB refuses. Fix: a run of the whole suite over
  such a lower device, as `deploy/vm.sh test -s` runs it on the smallest pools, with the tests of single sectors
  skipped by a marker, as `normal_pools` does.
- **A suspend and a resume of one table keep the bitmap in RAM but read the metadata again.** From reading, at
  `03922db`: `dcorr_postsuspend` drops the metadata areas, so that the next resume reads what the device holds, but
  keeps the bitmap, which after a failed sync holds bits the device does not (D27). The two disagree only if the
  lower device changes under a suspended table by another path than the driver, as an image written back with
  `dd`: then chunks written there whose bit is clear in RAM read as zeros, and those whose bit is set in RAM only
  are checked against the CRCs of the device, which may fail them. Fix, if it matters: read the bitmap again at a
  resume after a suspend that wrote all of it, as the first resume does; or say in the contract that the lower
  device must not change under a suspended table.

## Correction

The goal of the project; today the driver detects damage, writes the parity of each stripe and rebuilds a damaged
data member at a read and in a stripe operation.

- **The levels of reliability are decided, not built.** By decision on 2026-12-22 ([D60](DECISIONS.md#d60-three-levels-of-reliability-over-one-format-above-a-floor-of-guarantees)):
  `strict`, `balanced` by default and `optimize` choose which defences are on, over one format, above the floor of point 1 of D49.
  The table of D60 is a draft: what `optimize` leaves off of D55 and D56, and its D, are open, and the table is settled again at
  the end of K10i. Then the levels go into the models as constants, each checked whole, and into the driver with the defences
  of D54 to D59, before the first baseline ([plan](../../plan/steps/K10j-reliability-levels.md)).
- **The design is settled on paper** in [ECC.md](ECC.md), and partly in the code: an erasure code between chunks, our
  own Reed-Solomon (D38), k + m per stripe, the redundancy and the width chosen per device at the format (D29), the format
  still version 1 (D30); the layout, the write hole, the metadata of parity, the cache and the stripe cache, and the
  tools against deadlocks in D31 to D36, the protocol of parity and of the log in D37 and deferred parity in D39,
  checked by a TLA+ model; of
  them the metadata in blocks of 4 KiB (D34), the columns of whole regions with c and m chosen per device at the
  format (D31), the cache keyed by the slot number (D35), the parity kept by read-modify-write with deltas, parity
  entries in a pool of their own, the CRC of a parity slot, a stripe marked after a failure or a discard recomputed
  by a stripe operation at the next write back of a member and at each flush or suspend, a stripe that cannot be
  recomputed left stuck until a member is written (D33, D37, D38), and the log of dirty stripes, set before a write
  back to a clean stripe, cleared by the sync and read at the first resume of a table, which recomputes the dirty
  stripes at once (D32, D37), are in the code, and so is deferred parity: up to D members of a stripe written back
  without its parity, the parity of their new data in a pool of its own, the catch-up by a stripe operation, a group
  under guard at D = 0 after its first error until the table is replaced, the stripes over a lowered D caught up
  first (D39), and so is the rebuild at a read of a stripe with nothing pending, the recovery path below (D42).
  What a write costs below is counted (`tools/write-cost.py`): a write in a row filled no stripe, so the logical chunks
  are interleaved by stripes (D45), and what each mechanism costs is tested against its design (D47). Next: the rest
  of the rebuild; the stripe cache waits for more counts, as a write in a row at 30 + 2 came to 1.13 times without
  it (2026-12-13).
- **A rebuild takes a discarded member as zeros while the parity still encodes its old data.** Confirmed by
  `test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again`: with a member X discarded and another, Y,
  damaged, the parity on the device encodes the data of X from before until the resync, but X, its bit clear, counts
  as zeros (D42, D43), so the value solved for Y fails its CRC, and the resync leaves the stripe stuck: Y is lost
  though the parity holds it. Only a deferred X is an unknown, as the parity of new data kept until the resync tells
  (D43). Fix, chosen in [D44](DECISIONS.md#d44-the-rebuild-with-a-discarded-member) and in the model: in a marked stripe,
  the CRC of Y deciding each time, the members cleared tried as zeros, among the unknowns, and with their data below; and a
  tombstone in place of the zeroed CRCs of X while its stripe is not recomputed. The tries are in the driver since
  2026-12-11, and the three tests get their stuck stripe with m + 1 members damaged at one offset; so is the
  tombstone, with a fourth try that has it among the unknowns. Left, as D44 says in its limits: a tombstone hides damage
  below, so with two members discarded, one damaged below, and a third damaged, the fourth try has three unknowns for
  two parities, which the test of it on the smallest pools meets, so it is skipped there.
- **A rebuild fails in places where the information it can trust is enough.** The requirement, chosen by the user on
  2026-12-11, to go into the requirements of the documentation: a chunk is rebuilt whenever what the driver can trust,
  on the device and in RAM, determines its data, and each exception is named with its reason. From reading
  `src/rebuild.c` and `Rebuilds` of the model, where it does not hold yet. Done: every choice of the parities is
  tried; in a marked stripe the leading copy of the CRC decides for a sector written back since the last sync in this
  table, also with the trailing copy lost (D42, point 4; the parity members left out, as a stale one is passed over
  already and the model has no CRCs of parity); a cleared member whose CRC accepts nothing is an unknown of the third
  try, and one with a tombstone known unchecked there and an unknown of the fourth (D44), all on 2026-12-11, the model
  first.
  1. **A chunk whose metadata is lost in both copies** is not rebuilt (D42, point 6), and another member of its stripe
     with its metadata lost counts as an erasure though its data may be whole: with parities to spare, two choices of
     them that agree, and the data on the device, would check the value. In the scrub, as planned before it.
  2. **A failed lower read erases the whole range of its chunk**, read in one bio: a read of each sector again would
     find the one that fails, which matters only on drives of 512-byte physical sectors, as on the others a medium
     error covers the 4 KiB of the chunk anyway.
  3. **After a crash nothing tells the deferred members** (D44, its limits): until the resync, a damaged member of a
     stripe that had deferred members fails, though only a search of the subsets of its members, each try checked by
     the CRC, could find them; the model fails it too.
  4. **A tombstone left from a resync before** (D44, its limits): the stripe settled, marked again by a discard of
     another member before the sync that replaces the tombstone, as `cache_zero_tombs` passes over a stripe not
     settled. The third try then takes the data below for X, which the parity no longer encodes, and the rebuild fails.
     Found by an outside review on 2026-12-12 (35). It needs no tombstone: with the CRCs of X not zeroed yet it is the same (run in the model on
     2026-12-23). Closed in the models by [D67](DECISIONS.md#d67-a-rebuild-tries-each-discarded-member-both-ways): each discarded member tried as zeros and by
     its data, in every choice of them, and one with a tombstone as an unknown by itself, which closes the case of the item above of two members
     discarded, one damaged below, and a third damaged. How many values a rebuild may try is counted and measured with the driver, once the CRC
     and its width are chosen: with 48 bits one value a sector is already too many for a chance of 10⁻¹⁵ a chunk.
- **The code of parity against its model:** trace validation, D40: tracepoints in every build, off by default, are
  to emit the events of the protocol of D37 and D39, and the model checker to check that the trace of each test of parity is a
  behaviour of `model/Parity.tla`, each stripe apart, so that the code cannot drift from the model unseen. The
  model side is done: `model/Trace.tla`, the projection in `tools/tlc.py --trace`, and the traces of
  `model/traces`, written by hand, as its positive control; so are the tracepoints of `src/trace.h`, the fixture
  of the tests, `--trace-dir`, and `deploy/farm.py trace`, which runs the tests of parity and of the rebuild with
  the trace and checks each. The blocks of the bitmaps are checked the same way against `model/Bitmaps.tla` since
  2026-12-16, and the copies of the metadata against `model/Copies.tla` since 2026-12-17 (D48). Left out: the tests marked
  `untraced`, which change the log on the lower device behind the driver.
- **Recovery path:** the rebuild at a read is in `src/rebuild.c` (D42): a read with an erasure goes to the worker,
  which rebuilds it from the other members of its stripe and its parity, writes it in place and counts it in `rebuilt`
  and `rebuild_failed`; in a stripe with deferred members a member not deferred has them as extra unknowns, and a
  deferred one is solved from the parity of new data; in a stripe marked for its resync a value is taken only if both
  copies of its CRC accept it, D42, point 4, and a chunk with a copy lost fails until the scrub; a resync or a
  catch-up rebuilds a member it reads the same way, and writes it in place before it computes the parity, leaving the
  stripe stuck only if it cannot. A retry of a failed
  read is not decided: the bio of a read is ours until `bio_endio`, with its iterator saved in `saved_iter`, so it
  could be sent again.

## Kinds of drives

By decision of the user on 2026-12-03, from a discussion of HDDs and SSDs; each item is to be weighed again at the
start of stage 2. Device mapper refuses a zoned lower device already, see `dcorr_io_hints`. What is only about speed is
in [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md#kinds-of-drives).

- **The driver does not know what kind of drive is below.** The limits of the lower device tell it: rotational or
  not, discard, the optimal size of a request, atomic writes, an integrity profile. Nothing reads them. Fix: read
  them in the constructor and give them in the status, and let `dcorrsetup format` choose its defaults by them, the
  size of a group above all: on an HDD a smaller group keeps the seeks between the data, its metadata and its parity
  short.
- **A failing HDD answers a bad sector after seconds of retries of its own.** For the goal of keeping data readable
  long enough to move it, that is slow where parity could rebuild the chunk at once. Fix: read with
  `REQ_FAILFAST_DEV` and rebuild from parity on a failure, as the option `failfast` of md raid1 and raid10 does, now
  that the rebuild at a read exists (D42).
- **Drive-managed SMR disks are not named.** They pass for ordinary HDDs, and the metadata blocks and the parity
  regions rewritten in many places are what they do worst: writes may stall for seconds. Fix: a warning in
  `README.md`; they cannot be told apart from the limits.
- **CRCs cannot go into the metadata of the sector itself.** NVMe and SAS drives formatted with 8 bytes of metadata
  per logical block, or with T10 PI, could hold the CRC of each sector beside it: no separate metadata writes, and
  no order between the leading copy and the data. Home drives seldom have such a format. Fix, if it matters: a
  second format that keeps the CRCs there, through the integrity profile of the lower device.

## Documentation

By decision of the user on 2026-12-03, for stage 2; the site by decision of 2026-12-10 in the correction stage (D41).

- **Numbers repeated in the documents are checked by hand.** The counters (in `README.md`, `ARCHITECTURE.md` and
  `conftest.py`), the tests of each section of `TESTS.md` and of a run, the skips on the smallest pools: a step that
  changes them must find every place, and misses some. Fix: `tools/check-docs.py` compares them with the code: the
  table of counters with `dcorr_status` and `STATUS_FIELDS`, in order and number; the count of counters in the
  READMEs; the count of tests of each section with `pytest --collect-only`, which needs no driver; the parameters of
  the module with `src/pools.h`.
- **The two languages may drift inside a table or a paragraph.** `tools/check-docs.py` checks that each document has
  its pair and that the anchors match, not what the pair says. Fix: it compares the identifiers in backquotes of
  matching rows of tables, and of matching paragraphs, and names those found in one language only.
- **`TESTS.md` grows with the history of the breakages**, about 930 lines. Fix, if it reads better: the tables of
  "Do the tests catch bugs?" in a document of their own, `TESTS.md` keeping the tests as they are.
- **The messages have no reference.** A user who finds a line of the driver in the kernel log cannot look up whether the
  data is whole and what to do; [What becomes of each failure](REQUIREMENTS.md#what-becomes-of-each-failure) goes by
  the failure, not by the message. Fix, with the site: a page of the messages, checked against `src/`.
- **The commands in the documents are not run.** They go out of date unseen. Fix, with the site: a test runs those of
  the quick start in the VM and compares their output; the guides as they are written.
- **No site of the documentation.** Fix: the Markdown of `docs/` stays the only source, read on GitHub as now; a
  script, `tools/build-site.py`, makes the pages of the site from it outside the tree: the long documents cut into a
  page per decision or mechanism, the decisions, tests, mutations, invariants and functions named in the text turned
  into links, a reference of the tests, the mutations and the invariants made from the code and the model, the
  functions linked to their lines at the commit the site is built from, and on each page where it is mentioned. The
  site shows its own structure, from a requirement to the code, on a page of its own and on each page its place there.
  A generator gives the look, the search and the menu: Zensical, the successor of Material for MkDocs, after a trial,
  else Starlight; the two languages as two sites with a switch between them. Nothing generated is committed. An action
  publishes it on GitHub Pages from `main`, once correction is merged there, as until then `main` holds the driver
  without parity; before that it is built locally. Two traps: the anchors are written for the slugs of GitHub, with
  Cyrillic, `⁸` and double hyphens, which a generator may build otherwise, so the site needs the same scheme and
  `tools/check-docs.py` a check that both agree; and the links out of `docs/`, to `README.md` and to the tests, need
  to become links to the repository on the site.

## Models of the protocols

- **Two configurations of the slice are simulated, not checked whole, since D59.** The generations of the entries made the
  slice three to five times larger: `SliceStaleEntries.cfg` ran out of the 30 GB of this host at 57 million states, and
  `SliceLostUnreadLog.cfg`, 126 million before, would too. Both carry `\* Simulated:`, so `tools/tlc.py` simulates them
  (2,000,004 behaviours each passed on 2026-12-22). To be checked whole on a host with more memory, or with TLC, whose states
  go to the disk, at the end of the correction stage with `M2d.cfg` and `Lived.cfg`.
- **The models of the sync and of the change of the table are not checked against the driver yet, and the scrub has none.** `model/Parity.tla`
  (D37, D39, with the rebuild at a read of D42 and discard of D43) is checked whole by the model checker within small
  bounds, and the traces of the tests of parity against it (D40); of the others where the order of the writes to the
  device and a crash meet, the copies of the metadata and the bitmaps have theirs since 2026-12-16, `model/Copies.tla`
  and `model/Bitmaps.tla`, and so have the sync and the change of the table, `model/Sync.tla` and `model/Table.tla`.
  What `model/Parity.tla` assumes of its neighbours is too coarse, "a read checked by its CRCs tells damaged data from
  good": two outside reviews of 2026-12-13 found faults between the mechanisms that no model alone could see (see
  [Integrity and durability](#integrity-and-durability)); its other assumptions hide them too: no write is lost, the
  CRCs of a chunk are one set, not two copies written apart, a sync writes the trailing copies at once, and
  `Recover` takes the one bitmap on the device, with no choice between copies. Since 2026-12-16 the contract monitor
  of the second review is over the model, with a read from above (`model/Contract.tla`, `model/ParityContract.tla`),
  and holds, as those faults are outside it. A slice model of one chunk, after that of the second review,
  `model/ChunkSlice.tla`, has the copies, the bitmaps in two copies with generations, the order of the sync and lost
  writes, and reproduces them, each by a configuration `model/cfg/*/Known*.cfg` (see
  [DEPLOY](DEPLOY.md#checking-the-model)). Fix, chosen in
  [D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them), a step of its own
  after the documentation and before the fixes of those faults: a model per mechanism, its neighbours as their
  interface guarantees over the history of the contract: the protocol of parity and of the log, the copies of the
  metadata, the two bitmaps with their copies and generations, the sync, the change of the table, all built by
  2026-12-16, and the traces of the bitmaps and of the copies, by 2026-12-17; those of the sync and of the change of the
  table wait for the order of the sync that the fixes choose. That order, D54, is in the models since 2026-12-21 and not in
  the driver: 11 traces of the bitmaps of `model/traces`, written for the order of today, fail against it (`tools/tlc.py
  --traces`), and the traces of the driver, in that order too, are not run against it; they are written again with the
  tracepoints of the new steps, when the driver takes it. The configurations of the known faults fail until the step that fixes them.
  The scrub gets its model in its own step, on the same frame.
- **Two configurations are only simulated.** Since D40 lets more steps interleave, `M2d.cfg` takes hours whole: TLC did
  not end it in 10 h (see [DEPLOY](DEPLOY.md#checking-the-model)); the other three simulated until then, `M2.cfg`,
  `Live.cfg` and `Lived.cfg`, are checked whole by tlx since 2026-12-08. `M2d.cfg` is checked whole once, at the end of
  the correction stage, when its changes to the model are in (the user's choice of 2026-12-07), and so is every
  configuration by TLC, the reference (the user's choice of 2026-12-08). Since D44 `Lived.cfg` does not fit in the
  memory of the host of the checks, 32 GB: it is simulated until a host with more memory checks it whole (the user's
  choice of 2026-12-11). The model of 2026-12-11, the leading copy (D42) and the tries by the entries (D44), is checked
  whole on `M1.cfg`, `M1d.cfg`, `R2d.cfg`, `R3.cfg` and `Live.cfg`, the others simulated. The device that writes its
  cache when it likes and drops a write at a refused flush (D48) is checked whole on `M1.cfg`, `M1d.cfg` and `R3.cfg`, the
  others simulated: whole again after the fixes of the known faults (the user's choice of 2026-12-17).
- **The models are proven only to the bounds of a check.** D48 joins them under the contract monitor, by their
  interface guarantees and by slices, all checked by the model checker within bounds. For a guarantee at any length
  of a behaviour and any size: an inductive invariant, `LogCovers` first, checked by the model checker or Apalache,
  and the second review's outline of one for the contract, the largest set of safe states closed under the steps;
  TLAPS only if ever. After the optimization stage, which may change the protocols (the user's choice of
  2026-12-06).
- **That the order of the sync and the rules of the resume of D54 hold at any number of crashes is not shown.**
  The models of D54, in `model/` since 2026-12-21, are checked up to two or three crashes (`MaxCrashes`). Each fault of that step that needed two crashes came from a resume that served before what it decided
  was durable, and closed by writing it first; an argument by induction extends that to any number of crashes (see
  [Crashes, flushes and faults](RESEARCH.md#crashes-flushes-and-faults-is-there-a-count)), but it is an argument, not a
  check. Fix: before the driver takes those rules, justify the bound: the invariants of the durable state
  (`OutAfterData`, `CrcKept`, `ClearAfterParity`, and the copies of the bitmap a resume reads and writes before it serves) checked as inductive, with Apalache, or the slice
  checked with more crashes as far as it fits, and the argument written into the decision. Known by reasoning,
  2026-12-21 (the user's request).

## Optimization

Moved to [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md).

## Testing

Where the tests fall short of what is usual for block drivers of the kernel, by decision of the user on 2026-12-10. What
the tests we have leave out is in [TESTS.md](TESTS.md#what-is-not-tested-yet).

- **The patches of the positive controls of the driver are not kept.** Those of the model are, in `model/MUTATIONS`;
  those of the driver stay in the runs of the farm, and the tables of `TESTS.md` cannot be run again, after the
  refactoring least of all, when a test may lose what it catches. Fix: the patches in the repository, by step, run
  all together with `deploy/farm.py mutate` at the full runs; a patch that no longer applies is a sign that its code
  is gone. In T6.
- **Which actions of the model the traces reach is not known.** A trace shows that what a test did is a behaviour of
  the model, not which steps of the model no test makes. Fix: `tools/tlc.py --trace` gathers the actions seen over
  all the traces of a run and names those never seen, each a test to write or a reason in `TESTS.md`. In T6.
- **Lockdep does not see that a wait for an entry under write back waits for the worker.** From reading, on
  2026-12-15, while drawing [Who waits for whom](DIAGRAMS.md#who-waits-for-whom): the worker marks every entry it
  picks as under write back before it sends the first, so a write to such an entry, or a read of its clean sectors, waits in
  `dcorr_map` for the worker as well as for the jobs, but takes only the map `dcorr_completion` (`cache_take_entry`,
  `cache_read`). No deadlock is known: `dcorr_map` holds no lock of the driver there. But one held across that wait and taken
  by the worker would not be reported. Fix: these two waits take `dcorr_worker` too, as the wait for a free entry
  does, with a positive control.
- **Data races are not looked for.** KASAN finds memory used wrongly and lockdep locks taken wrongly, neither a field
  read without the lock that another CPU writes. Fix: KCSAN, in a debug kernel of its own, as it does not go together with
  KASAN, and the tests run on it, the load first; each report either fixed or annotated with its reason.
- **Nobody knows which code the tests run.** A branch of an error that no test reaches looks like one that passes.
  Fix: gcov of the kernel for the driver, the lines and branches never run gone through by hand: a test, or the reason why
  there is none in `TESTS.md`. No threshold to reach.
- **A crash is replayed only in the order the writes completed.** `dm-log-writes` logs them so, but between two flushes a
  drive may keep any of the writes not FUA, whatever their order. The model has this, the tests do not. Fix: in
  `tests/logwrites.py`, replay the log up to a flush, then a chosen or random part of the writes after it, the FUA ones
  as they must be; with a broken order in the driver that only this finds as the positive control.
- **xfstests is not run on the driver.** The tests of filesystems are a file that survives a remount, on ext4 and XFS,
  and the crashes of ext4. Fix: xfstests on ext4 and XFS over the driver, and the same over the lower device alone, as
  only the difference counts.
- **blktests is not run on the driver.** Fix: its group `block`, which takes a device of device mapper, and `dm` as far as
  it applies, compared with the lower device alone.
- **The driver has run on x86-64 only.** ARM orders memory accesses more weakly, so a barrier missing in the driver may
  never show here; the format is little endian by its types, checked by sparse. Fix, after the release: the tests in
  an emulated ARM VM, slow, or on an ARM machine.
- **No developer of the kernel has reviewed the code.** Tests do not replace it. Fix, after the release: send it to
  the list of device mapper for a review, whether or not it is ever to be merged.

## Around the driver

What a user of a home drive needs beside the driver itself. By decision of the user on 2026-12-10, after the
optimization and before the release (D41), but the root filesystem, after it; from reading, at `5ed93cb`.

- **`dcorrsetup format` overwrites a filesystem without asking.** It refuses a device in use and one that holds a
  valid superblock of ours, but looks for nothing else, so an ext4 not mounted is lost without `--force`. Fix: look
  for the signatures of others with libblkid, name what was found, and refuse without `--force`.
- **The device is gone after a reboot.** It exists only once someone gives `dmsetup` its table again. Fix: a file of
  the devices, by the UUID of their format, and a unit or a generator of systemd that creates them before `fstab`
  mounts what is on them, and removes them after it is unmounted.
- **The root filesystem cannot lie on the driver.** By decision of the user on 2026-12-10, not in 1.0.0, which is for
  the data of the user: a `/home` of its own, a second or an external drive. The root needs the driver and `dcorrsetup` in
  the initramfs, of dracut and of initramfs-tools; a module that does not build for a new kernel would leave a system that
  does not boot; `/boot` and the EFI partition stay outside, as no boot loader knows the format; and most of what it
  holds can be installed again. But where `/home` lies on the root filesystem, the data of the user is left out with
  it. Fix: for 1.0.0, a tested guide to move `/home` from the root filesystem to a partition of its own on the driver; the
  root itself after the release, once the driver has run on real drives and the data can be read without the module.
- **The driver is installed by hand.** `make` and `insmod`, again after each update of the kernel. Fix: DKMS, signing
  the module for Secure Boot described, a file `LICENSE`, a man page of `dcorrsetup`, a package for one distribution at
  least.
- **A filesystem in use cannot be put on the driver.** The format takes the start of each group, room for the metadata
  and for the parity, so the device on top is smaller than the lower one and every chunk lies elsewhere. Fix, in two
  steps: a tested guide for a move through another drive: copy, format, copy back; then a command of `dcorrsetup` that
  converts in place, with nothing mounted: the filesystem shrunk first to the capacity of the device on top, where it
  can be, as ext4 and btrfs, hardly XFS; then the groups from the last to the first, as each chunk moves
  towards the end of the device or stays, its CRCs and the parity computed on the way. It must go on after a crash
  at any point, so it keeps its progress on the device and a copy of what it overwrites, as source and target overlap in
  the first groups; and stop at a sector that does not read, with the data still whole. A backup is asked for either way:
  damage from before the conversion gets a CRC that matches it.
- **There is no way back from the driver.** A user who no longer wants it has to copy the data to another drive, format
  and copy it back. Fix, by decision of the user on 2026-12-10: a command of `dcorrsetup` that converts in place to the
  filesystem alone, with the device removed: the groups from the first to the last, as each chunk moves towards the
  start of the device or stays; each chunk checked by its CRCs and rebuilt if damaged before it moves, one never written
  or discarded written as zeros; the filesystem may be grown then to the whole lower device. It goes on after a crash as the
  conversion to the driver does, with its progress where the move has not come yet, as it overwrites the superblock of
  group 0 first. It checks the whole device before it changes anything, and refuses if a chunk cannot be rebuilt, or the
  drive has begun to fail: then the data is to be copied to another drive. It shares the reading of the format in
  userspace with the commands that check a device and copy its data out, below.
- **Nothing tells the user in person of a failing drive.** By decision (D22): the driver counts the errors and
  raises a device mapper event at the first one, but something has to wait for it, and the counters start again with
  each table. Fix: a service that waits for the event, warns the user and keeps the history of the counters across
  tables; then, an idea of the user, SMART read beside them.
- **Nothing says what to do once a drive begins to fail.** Fix: a guide: what the message means, what to do first, how
  to move the data off, what is lost if a file fails to read; its steps run by a test.
- **The data cannot be read without the module.** If it does not build for a new kernel, or the drive is moved to
  another computer, the data waits for it. Fix: commands of `dcorrsetup` that check a device and copy its data out,
  rebuilding what is damaged, in userspace; a second implementation of the format, to check the first against.
- **Nobody starts the scrub.** Once there is one, it runs when it is asked to. Fix: a timer of systemd, with a limit of
  its load.
- **The kernels supported are those it was tried on**, 7.1 and 7.2. Fix: a list of the versions supported, the driver
  built on each by an action, and the tests run on each before a release.
- **Headers damaged at random are not tested.** The tests damage chosen fields and whole blocks. Fix: a fuzzer of the
  superblock, the bitmaps and the log, with CRCs made valid too, for the driver and `dcorrsetup`: nothing on a drive
  may crash the kernel.
- **It has never run on a real drive for long, nor its tests on an ordinary kernel.** The VM only imitates the cache of a
  drive, and the debug kernel changes the timing. Fix: the tests on a kernel without debugging; a long run on an HDD and on
  an SSD, with the power cut under load and the data checked after it.
- **Nothing holds the format of a release to the next one.** Fix: images written by 1.0.0, small ones with each kind of
  state, after a clean suspend and after a crash, which every later version must read.
- **The format has no specification of its own.** It is in `src/dcorr-format.h` and in
  [On-disk format](ARCHITECTURE.md#on-disk-format), among how the driver works. Fix, once the format stands still: a
  document from which a reader of the format can be written without the sources of the driver.
- **Nobody new has read the documentation.** Fix: before the release, someone who does not know the driver reads it and
  answers 5 to 10 questions, such as what reads after a crash at a given step; what they get wrong is written again.

## Stages

A functional requirement that changes the format, a protocol or a hot path comes before the numbers, the others
may come after the optimization (D41); the choices of the format are taken with them (D46); the format stays version 1
until the release (D30).

1. **Correction.** The erasure code of [ECC.md](ECC.md), in steps, each its own commit: the format on paper; tools
   against deadlocks (Clang context analysis, lockdep annotations on the waits lockdep cannot see, a debug build with
   the smallest pools under stress); the metadata in blocks of 4 KiB and lower devices with 4 KiB logical blocks; the
   layout of stripes; the cache keyed by the physical slot; a TLA+ model of the protocol of parity, of the stripe
   cache and of the log of dirty stripes; parity at write back; the log and the resync after a crash; the stripe cache
   (D35), replaced by deferred parity (D39); the rebuild at a read; discard with parity; what a write costs in bytes
   below, counted, and on it the logical chunks interleaved by stripes (D45), the cost tests (D47), the stripe
   cache left until more counts, see [Parity](TODO_OPTIMIZATION.md#parity); the models of the mechanisms under the contract
   monitor (D48), see [Models of the protocols](#models-of-the-protocols); on them the ack window and the copies
   taken alone, with every other open finding, also where the format changes, see [Integrity and durability](#integrity-and-durability),
   and the bound of the crashes of the order chosen justified before the driver takes it, see [Models of the protocols](#models-of-the-protocols);
   the levels of reliability (D60) settled and put into the models and the driver, see [Correction](#correction);
   the benchmarks written and a first baseline, to know where the driver stands: no thresholds yet; the scrub, with its model; every
   configuration of the models checked whole; KCSAN, the coverage of the code, crashes with the writes reordered, xfstests and blktests, see [Testing](#testing); the refactoring of the
   structure of the code, as parity has settled: the worker, the long functions (`cache_write_back_parity`,
   `cache_write_back_rmw`, `cache_worker`, `dcorr_ctr`), `src/cache.c`; the new requirements go into these places;
   with its full run, xfstests and blktests again; at its end, the site of the documentation, see
   [Documentation](#documentation), published once the stage is merged.
2. **The requirements that change the format, a protocol or a hot path, and the choices of the format made for speed.** Growth; the
   functions turned off where the stack has them; the kinds of drives told apart, with a place for their policies; a
   choice on the metadata of the sector of NVMe and SAS drives for the CRCs, if only no; the repair of a superblock.
   With them the choices of the format, guided by the first baseline and by the bytes counted below (D46): the
   proportions of the metadata, the unit of the log and how long its bits stay set, the copies of the metadata of
   parity, the size of a group by default, the interleave unit (D45), the place of the log, and c and m by default,
   30 + 2 against 60 + 4 at the same redundancy and 28 + 4 at twice it, as an outside review of 2026-12-13 proposed,
   and 29 + 2 or a multiple of 31 columns, whose regions hold whole interleave units at 1 GiB (D46).
3. **Baseline.** The benchmarks of the first baseline again, on what stage 2 left, and the budget of the cost set; on
   a non-debug kernel, with the memory a load takes through the driver against the lower device: on the debug kernel
   KASAN and kmemleak hold freed bios back, 100 to 535 MiB under `fio` with 1 MiB requests, as device mapper makes a
   clone per 4 KiB.
4. **Optimization.** The items of [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md), guided by the baseline, local changes
   before those of a protocol; the tuning for the kinds of drives; no change of the format unless the baseline asks
   for it, by a decision of its own (D46); and what a driver does
   with a flag of the superblock it does not know, go on, read only or refuse, as all flags must be 0 now and the
   conversion in place and later versions need some.
5. **The models proven at any bounds**, as their protocols have settled: inductive invariants, see [Models of the
   protocols](#models-of-the-protocols); they are joined under the contract monitor in the correction stage (D48).
6. **The other functional requirements**, which touch no hot path, after the optimization or beside it: the status
   in words and `dcorrsetup status`, IMA, a new UUID for a copy, the checks of the documentation.
7. **Around the driver.** What a user needs beside it, see [Around the driver](#around-the-driver): the format that
   asks before it overwrites, the device after a reboot, the installation, the move of a filesystem in use and the way
   back, the guide to move `/home` off the root filesystem, the warning of a failing drive and the guide for it; then
   reading without the module, the timer of the scrub, the kernels supported, the fuzzer, real drives, the images of
   the format and its specification, a new reader of the documentation.
8. **Release 1.0.0.**
9. **After the release.** The root filesystem on the driver, see [Around the driver](#around-the-driver); a review by the
   developers of device mapper, then the tests on ARM, see [Testing](#testing).
