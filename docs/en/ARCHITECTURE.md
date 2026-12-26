# Architecture

How dm-dcorr works today: what it protects against, what it promises to the layer above, the on-disk format and
the I/O path; [DIAGRAMS.md](DIAGRAMS.md) shows its situations as pictures, with the tests that cover them. Why it
is built this way is in [DECISIONS.md](DECISIONS.md), with the reading behind it in
[RESEARCH.md](RESEARCH.md). What is not done yet is in [TODO.md](TODO.md), what was left for the optimization
stage in [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md), how it is tested in [TESTS.md](TESTS.md), and how to
build and run it in [DEPLOY.md](DEPLOY.md).

## Purpose

The driver keeps the data of a degrading drive readable long enough to recover it and move it elsewhere. At the
first failures of the drive it must tell which data is damaged, and later repair it from redundancy of its own.
Today it detects damage, with a CRC per sector, writes the parity of an error correcting code (ECC) for each
stripe (D38), and rebuilds a damaged data member at a read from the other members and the parity (D42), in a stripe
whose parity may be behind its data, marked for its resync, only if both copies of its CRC accept the value, or the
leading one for a chunk written back since the last sync.

Performance is a main criterion, on a par with integrity: a design that is correct but makes large sequential
I/O much slower than the lower device is not acceptable.

What it gives, each requirement with its state and its limits, is in [REQUIREMENTS.md](REQUIREMENTS.md).

## Glossary

The terms of the project, in the order they build on each other. The source files are in `src/`.

**Layout**

| Term | What it is | What it is for | Drawn in |
| --- | --- | --- | --- |
| Lower device | The block device under the driver, formatted by `dcorrsetup` | Holds the data, its metadata and the headers | [The stack](DIAGRAMS.md#the-stack) |
| Logical sector | A sector of 512 bytes of the device on top, as the layer above sees it | Addresses the data; goes into the seed of its CRC |  |
| Chunk | 8 logical sectors, 4 KiB | The unit of the cache, of the metadata and of the bitmap | [The layout](DIAGRAMS.md#the-layout) |
| Slot | The place of one chunk on the lower device | A chunk of data or of parity lives in a slot | [The layout](DIAGRAMS.md#the-layout) |
| Slot number | The number of a slot on the device: the group times the slots of a group, plus its index in the group, parity slots included; the slots of a group run across its regions | Below the entry points everything goes by it: the cache, the tree of reads, the metadata and the bitmap of written chunks; a logical sector becomes a slot number once, as it comes in |  |
| Region | R slots with two copies of metadata in front of them, R at most 1024, chosen at the format from the size of a group: 991 slots, 4 MiB on the lower device, in a group of 1 GiB | Keeps the metadata near its data; the unit of the metadata in RAM | [The layout](DIAGRAMS.md#the-layout) |
| Group | A header of 1 MiB and c columns of whole regions, 1 GiB by default | A superblock in every group survives a lost range; the unit of the bitmap and of parity | [The layout](DIAGRAMS.md#the-layout) |
| Header | The first 1 MiB of a group | Holds the superblock, the bitmap of written chunks and the bitmap of dirty stripes | [The layout](DIAGRAMS.md#the-layout) |
| Superblock | 4 KiB at the start of every header: the version, the layout, a UUID, the salt, a generation, a CRC | Lets the driver find and check the format | [Choosing the superblock](DIAGRAMS.md#choosing-the-superblock) |
| Column, parity column, stripe | The regions of a group cut into c columns of L whole regions, c from 3 to 64, 32 by default; the last m are kept for parity; a stripe is the same offset in every column | Room for parity, far from its data, so that a damaged range takes at most m members of a stripe | [The layout](DIAGRAMS.md#the-layout) |
| Redundancy | The share r of the columns kept for parity, given to `dcorrsetup format`: m is r × c rounded, at least 1, 6.25% by default, so 2 of 32 | Chooses the space given to parity per device | [The layout](DIAGRAMS.md#the-layout) |
| Band | The c regions of one index in their columns, one in each | Holds whole stripes: the unit of the stripe cache, of the locks of a stripe and of the scrub to come | [The layout](DIAGRAMS.md#the-layout) |
| Interleave unit | u neighbouring slots of a region in one column, counted from its start, 128 by default, the last of a region shorter: the logical chunks of a band fill unit j of each data column in turn, then unit j + 1 (D45) | A write in a row fills whole stripes, k × u chunks at a time, while the physical layout of D31 stays | [The layout](DIAGRAMS.md#the-layout) |
| Bitmap of dirty stripes | A bit per stripe of a group, L × R, in blocks of the bitmap with roles of their own, in the header; the log | The log of the stripes whose parity may not match their data: a bit is set on the device before a write back to its stripe or a discard of a member written, and cleared by the sync once its parity is durable (D32, D37). In the models since [D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block), not in the driver yet: a write back waits for both copies of the write of its bit, and a block with a copy invalid is taken with every bit set | [The log of dirty stripes](DIAGRAMS.md#the-log-of-dirty-stripes) |

**Metadata**

| Term | What it is | What it is for | Drawn in |
| --- | --- | --- | --- |
| CRC | `crc64_be` of a data sector, 8 bytes | Detects damage of the sector |  |
| Salt | 16 random bytes in the superblock | Makes the CRCs of one device differ from those of another |  |
| Seed | Where the CRC of a sector starts: the CRC of the salt and of the logical sector | Data in the wrong place, from another device, or zeros with zeroed metadata fail their CRC |  |
| Entry | The 8 CRCs of a chunk, 64 bytes | The metadata of one chunk | [The layout](DIAGRAMS.md#the-layout) |
| Tombstone | A value of an entry that matches no data, `0xC1A0DE5ADEADDA7A` in each CRC, put by the sync that makes the clear of a discard durable while the parity of its stripe on the device may still encode the data below (D44); zeros replace it once the parity recomputed is durable | Tells that the parity may still encode the data below of the chunk, to rebuild another member with it; the old data passes no read, as with zeros (D26) | [The tries with discarded members](DIAGRAMS.md#the-tries-with-discarded-members), [Discard and its trap](DIAGRAMS.md#discard-and-its-trap) |
| Metadata block | 4 KiB of one copy of a metadata area: the entries of 64 neighbouring slots of a region, 8 sectors of 512 bytes. In the models since [D59](DECISIONS.md#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks), not in the format: in every sector its generation, its copy and its block, so 56 slots | The unit in which metadata is read and written, so that a lower device with logical blocks of 4 KiB takes it | [The layout](DIAGRAMS.md#the-layout) |
| Metadata area | The metadata blocks of one region, in one copy: 16 at most, the last one padded | Read whole into RAM the first time the region is used | [A metadata area in RAM](DIAGRAMS.md#a-metadata-area-in-ram) |
| Leading copy | The copy of the metadata of a region right before its slots | Gets the CRC of new data before the data is written | [The write path](DIAGRAMS.md#the-write-path), [A crash between the two copies](DIAGRAMS.md#a-crash-between-the-two-copies) |
| Trailing copy | The copy of the metadata of a region in the next region of the group | Keeps the CRC of the durable data until a flush makes the new data durable | [The sync](DIAGRAMS.md#the-sync), [A crash between the two copies](DIAGRAMS.md#a-crash-between-the-two-copies) |
| Bitmap of written chunks | One bit per slot, set once the chunk is written back and durable | Tells a chunk never written, read as zeros, from one that holds data | [The bitmap: choosing a copy of a block](DIAGRAMS.md#the-bitmap-choosing-a-copy-of-a-block) |
| Block of the bitmap | 4 KiB: a header of 32 bytes (CRC, generation, group, index, role) and 32512 bits. In the models since [D64](DECISIONS.md#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header), not in the format: of the bitmap of written chunks, for 20 whole regions the generations of their blocks of entries and their bits | The unit in which the bitmap is written, in a leading and a trailing copy | [The bitmap: choosing a copy of a block](DIAGRAMS.md#the-bitmap-choosing-a-copy-of-a-block) |
| Generation | A counter in a superblock and in a block of the bitmap | Of two valid copies, the newer is taken | [The bitmap: choosing a copy of a block](DIAGRAMS.md#the-bitmap-choosing-a-copy-of-a-block) |
| Group of copies | Of a block of the bitmap of written chunks, one of its two sets of three places; a generation lives in the group its parity tells. In the models since [D57](DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups), not in the format yet | A publication writes the other group, so a crash or a lost write never touches the copies of the last block published whole |  |
| Publication | The write of a block of the bitmap of written chunks with a new generation into the three places of the other group, then a flush and a read back of one place ([D63](DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack)), before the ack; after a refusal into the same group again. In the models since [D57](DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups) | Takes the place of the two copies in turn and their read backs of D54 |  |
| Table of generations | The generations of the blocks of entries of an area, as RAM has them, one for the two copies of a block since D61, the least of its sectors not stale since a resume, in one block with the bits of the same regions ([D64](DECISIONS.md#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header)), published by its rule in every sync that wrote entries. In the models since [D59](DECISIONS.md#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks), not in the format | A sector of a copy of the entries below it was lost, or is not its own: it reads stale and accepts nothing; an entry not above it has its CRC before out of force |  |
| Pair | Both copies of a block of entries, the same in both, written at once before the data. In the models since [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it), not in the driver: with FUA for a rewrite, with the data and no FUA for a first write back; and since [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush) in a stripe at rest with no FUA for both, one flush over the pairs of all that is written, those of the parities among them, at the level `strict` one after each copy | A lost write of either copy leaves the other, so no data is without a CRC |  |
| Stripe at rest | A stripe in the log and not marked, with nothing written that no flush has covered, no member deferred and no parity entry waiting, whose old data and old parities are read and pass their CRCs. In the models since [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), not in the driver | What is written to it goes with every pair before any data, under one flush with those of the other stripes of the pass: three waits before an ack in place of four |  |
| CRC before | The shortened CRC in force before the new one, kept beside it in an entry. In the models since [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it), not in the format: it counts while the generation of the entry is above the table of generations, or while the mark of the entry says so, as its block was written for a neighbour before the chunk was settled | Accepts the data of before where a crash cut a write back between the pair and the data |  |
| Cancel | A block that never passes, written by a resume into a place of the other group that did not read, as it may hide a larger generation. In the models since [D57](DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups); since [D58](DECISIONS.md#d58-a-cancel-is-two-writes-with-fua-in-turn-the-mark-t-then-end) two writes with FUA in turn, the mark T then the mark End, and a place showing T is cancelled again | No block of a larger generation is left hidden to win a later resume |  |
| Read only range | The chunks of a block of the bitmap invalid in both copies | Never read as zeros: their CRC decides, and writes there fail |  |

**Mechanisms**

| Term | What it is | What it is for | Drawn in |
| --- | --- | --- | --- |
| Cache | 64 MiB of RAM per device, an entry per chunk, a tree by slot number and a list by age | Every write is copied there and completes at once; aggregation, and pages that cannot change under their CRC | [The stack](DIAGRAMS.md#the-stack) |
| Entry of the cache | A chunk in the cache: a page, a mask of the sectors written, a state (dirty, writing, failed) | Holds the data until it is written back | [An entry of the cache](DIAGRAMS.md#an-entry-of-the-cache) |
| Worker | The work item of the cache, on an ordered workqueue of its own | Writes back, carries out flushes and discards; the only place besides `dcorr_map` that waits | [A pass of the worker](DIAGRAMS.md#a-pass-of-the-worker), [Who waits for whom](DIAGRAMS.md#who-waits-for-whom) |
| Write back | Writing an entry to the lower device: the bit of its stripe in the log with FUA if clear, the leading metadata block with FUA, then the data | Moves data from RAM to the device so that a crash leaves each sector old or new | [The write path](DIAGRAMS.md#the-write-path) |
| Street | A run of dirty sectors of neighbouring chunks of one region, for data of one interleave unit, at most 128 chunks and `max_sectors` of the lower device, cut by that limit at the border of a metadata block, written below as one FUA write of its leading metadata blocks, then one data bio | Aggregation: neighbouring dirty sectors cost one pair of lower writes | [Streets and jobs](DIAGRAMS.md#streets-and-jobs) |
| Job | `struct cache_job`: the lower writes of a street, its leading metadata blocks with FUA, then its data | The unit the worker sends; jobs whose metadata blocks overlap go one at a time | [Streets and jobs](DIAGRAMS.md#streets-and-jobs) |
| Lower read | `struct lower_read`: a read of the lower device for a read from above that the cache does not serve, with the check of its CRCs | Lives in the per-bio data of the read, so nothing on the I/O path allocates | [The read path](DIAGRAMS.md#the-read-path) |
| In flight | At most 4096 lower reads and jobs per device | Bounds the load, as a bio-based device has no request queue | [Who waits for whom](DIAGRAMS.md#who-waits-for-whom) |
| First write back | The write back of a chunk whose bit is clear | Writes the whole chunk, zeros around what was written, and does not settle | [The story of one chunk](DIAGRAMS.md#the-story-of-one-chunk) |
| Settle | A read of a chunk whose two copies differ: before its write back, in the sectors to be written, or after a read that matched only the leading copy. In the models since [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it), not in the driver yet: of a chunk with two CRCs in force, before a read of it returns, before a stripe operation or a write back takes it: the data written again in place with FUA, then the pair with its CRC alone | Puts the CRC that matches the data into the trailing copy, so that a second crash leaves a readable chunk | [Before a write back: barrier and settle](DIAGRAMS.md#before-a-write-back-barrier-and-settle) |
| Barrier | A sync before the write back of a chunk written back since the last flush, or of a chunk whose bit is clear while a clear of a discard is not yet synced | A completed write is not durable: two write backs between flushes would leave three versions for two copies | [Before a write back: barrier and settle](DIAGRAMS.md#before-a-write-back-barrier-and-settle) |
| Emulated FUA | A write with FUA to a lower device that has none, or whose FUA Linux does not use, as on SATA by default: Linux sends the write, then a flush of the whole cache. In the models since 2026-12-23 | Its flush may be refused, dropping writes of others that had ended well (112, [D62](DECISIONS.md#d62-a-write-with-fua-that-fails-counts-as-a-refused-flush-and-a-block-it-may-have-dropped-is-written-again)), or lie (114), where a native FUA fails or holds alone |  |
| Cache lost | The volatile cache of the lower device emptied while the table runs, by its power, its firmware or a cable, or by a flush refused to another user of it, and nobody told: the next flush succeeds. In the models since 2026-12-23 | What was written since the last flush is gone though a flush covers it (115); a read back sees it, as it comes from the medium then ([D63](DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack)) |  |
| Kept entry | An entry of data or of parity written back since the last good flush, held clean in the cache or the parity pool until a flush that succeeds covers it; a write over it takes an entry of its own. In the models since [D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them), not in the driver yet | After a refused flush, which may have dropped it from the cache of the drive, the next sync writes it again before it flushes; three refusals in a row let it go, with a warning, and mark its stripe |  |
| Fresh chunk | A chunk written back since the last sync, its write back not failed: its leading copy holds the CRC of what that write back put below, as the barrier lets no second one come before the sync (D51); in the models since D61 its new CRC, in both copies | Accepted by its leading copy only, in a read, a stripe operation and a rebuild, so that the data before a write the drive lost or dropped does not pass by the trailing copy |  |
| Sync | `cache_sync`: flush, the first copy of the changed blocks of the bitmap, flush, the flushes from above completed, the trailing metadata and the other copy of the blocks, flush; a flush after writes only if there were any | Makes data durable, then its bits, then its trailing copy. In the models since [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back), not in the driver yet: the trailing copies with the first copies of the bitmap of written chunks, a flush, their read back, the second copies, a flush, their read back, and only then the flushes from above completed | [The sync](DIAGRAMS.md#the-sync) |
| Ack window | From the completion of the flushes from above in a sync to the flush after its trailing copies: the data is durable and acknowledged, while the trailing copies may still hold the CRCs of the data before | A crash inside it leaves those CRCs on the device, see [TODO.md](TODO.md#integrity-and-durability); gone in the models since [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back), which writes the trailing copies before the ack |  |
| Read back | A read of one place of a block of the bitmap of written chunks just published and flushed, compared with what was written, before the ack: another place of its group if that one does not show it, the block published again once if none does, and then the sync fails ([D63](DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack); in the models only). The read backs of [D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back), of every copy, were dropped | Tells the sync that the drive did not lose its cache before the flush; it does not reach the medium where the drive answers from its cache, so a lie of the flush, or a write lost, it does not see |  |
| Generation of clears | A counter of the discards that cleared a bit, and the value the last sync made durable | A first write back after a discard not yet synced syncs first | [Discard and its trap](DIAGRAMS.md#discard-and-its-trap) |
| Metadata cache | 32 metadata areas in RAM, both copies each, kept by LRU | One lower read per region instead of one per chunk; no read before a metadata write | [A metadata area in RAM](DIAGRAMS.md#a-metadata-area-in-ram) |
| Pin | An area with chunks written back, or discarded, since the last flush stays in RAM | Its trailing copy is written after the flush, and the entries of the discarded chunks zeroed or given the tombstone | [A metadata area in RAM](DIAGRAMS.md#a-metadata-area-in-ram), [A failed flush of the lower device](DIAGRAMS.md#a-failed-flush-of-the-lower-device) |
| Pin marks | Of the chunks of an area: those written back since the last flush, of them those whose write back failed and the sectors that succeeded, and those a discard cleared, whose entries wait to be zeroed | What a sync needs to write the trailing copies and zero the entries, and what tells a fresh chunk; kept until the last flush of a sync succeeds, also over a suspend whose sync failed, and handed to the next table as the bitmap is (D52), in records of the metadata cache allocated with it | [A metadata area in RAM](DIAGRAMS.md#a-metadata-area-in-ram) |
| Crowded flush | A sync the worker makes by itself when half the areas are held or pinned | Lets pinned areas go, so that a write back never waits for ever | [A metadata area in RAM](DIAGRAMS.md#a-metadata-area-in-ram) |
| Tree of reads | The reads of the lower device in flight, by slot number | A write back waits for the reads of its chunk, so a read never sees data and CRC of two versions | [Who waits for whom](DIAGRAMS.md#who-waits-for-whom) |
| Unwritten read | A read of a chunk whose bit is clear | Zeros without a read of the lower device | [The read path](DIAGRAMS.md#the-read-path) |
| Event of the first error | A device mapper event raised once per table, at the first error counted | Wakes `dmsetup wait` or `dmeventd`, so that the user moves the data off a failing drive | [Every error is a signal](DIAGRAMS.md#every-error-is-a-signal) |
| Trace | The events of the protocol of parity and of the log, of the writes and the choice of the copies of the blocks of the bitmaps, and of the copies of the metadata, that a run of the driver gives through its tracepoints, one JSON object a line; projected on each stripe apart, on each bit of a block of a bitmap apart, and on each sector of a chunk apart (D40) | The model checker checks that each projection is a behaviour of the model, so that the code cannot drift from the model unseen |  |
| Cost test | A test that checks what a mechanism costs below, in bytes and requests of the lower device or by the counters of the driver, against what its design says, exactly (D47) | Finds a mechanism that works but not as it is understood, in seconds, which neither the model nor the tests of correctness see |  |
| Benchmark | A measurement of the speed, the latency or the memory of the driver, with no answer that is right, at the baselines (D47) | Compares versions and drives, and sets the budget of the cost at the baseline of stage 3 |  |
| Clean run | A run of `tools/write-cost.py clean` on a committed version, whose rows join the statistics of their series in `tools/write-cost.json`; a series starts anew where a change of the cost is accepted (D47) | Tells a change of the cost from the usual distance between the counts and the paper |  |
| Contract monitor | A part of the models that keeps the history of the writes acknowledged by a flush or FUA, the values a sector may read after a crash and the value a read has fixed, with the invariant that no read from above succeeds with another value, `NoSilent` (D48); `model/Contract.tla` | The contract with the layer above as the specification every model is checked against |  |
| Emulated drive | A block device served by the process of a test, with a volatile cache of its own, whose every request the test sees and may have refused, lost or, at a flush, dropped from the cache, and which outlives the host (`tests/drive.py`) | Shows what the driver does with one chosen fault, and what a loss of power or a restart of the host leaves at any moment |  |
| Enumeration of faults | Every outcome of an alphabet at every request of a short scenario on the emulated drive, up to two faults, and a loss of power at every moment after one (`tests/enumeration.py`) | Finds what nobody thought of testing, and says what it did not try: whole within bounds that are [written down](TESTS.md#what-the-enumeration-does-not-cover) |  |
| Choice point | A request of a scenario at which the emulated drive may do what is asked or have one of the faults; also the first read of a block of which a drive may have kept any of several versions | The tree of the choices is what the enumeration of faults goes through, and what its checker looks for branches missing in |  |
| Restart of the host | The host starts again, after a panic or a reset, while the lower device keeps its power: what the driver held in RAM is gone, what the cache of the device holds is not, and is no more durable for it. A crash in the models is a loss of power, which takes both (D48) | Shows what a table takes for durable though only the cache of the device holds it |  |
| Shut table | A table whose flushes of the lower device at its resume were all refused: until the next resume it serves reads, writes nothing to the lower device, and fails writes, discards and flushes from above (D50) | Keeps a dying drive readable, with nothing written by what may be gone from the cache of the drive |  |
| Table read only | A table loaded without the right to write to the lower device, `dm_table_get_mode` without `BLK_OPEN_WRITE` | Writes nothing below: marks the stripes of the log in RAM, settles nothing, and gives what it rebuilds to the read alone (D53); a flush from above goes to the lower device as it is |  |
| Reliability level | `strict`, `balanced` or `optimize`, `balanced` by default: which defences of the protocol are on, by what each guards against and what it costs, over one format; none gives wrong data without an error with one fault and crashes. Decided on 2026-12-22 ([D60](DECISIONS.md#d60-three-levels-of-reliability-over-one-format-above-a-floor-of-guarantees)), not in the models nor in the driver yet | Lets a user pay for a defence against a rarer fault, as a flush the drive lies about once, or not |  |
| Interface guarantee | What a mechanism promises the others, stated over the history of the contract monitor: as, which values a copy of a CRC may accept for its slot (D48) | Lets a model of one mechanism stand on its neighbours without modelling them, and shows a promise too weak where a fault hides |  |
| Slice model | A model of one chunk or one stripe through all the mechanisms at once, with the faults of the threat model, small enough to check whole (D48); `model/ChunkSlice.tla` is that of one chunk | Checks where the models of the mechanisms meet |  |
| Model of the copies | The model of the copies of the metadata and their CRCs, the chunks of one metadata block in its leading and trailing copy, with the bitmaps, the log, the parity and the sync as their interface guarantees (D48); `model/Copies.tla`, and `model/CopiesDriver.tla`, the copies as the driver keeps them before D61, for its traces alone | Shows what a write of a block does to the entries of its other chunks, and the faults of a block |  |
| Model of the bitmaps | The model of one block of the bitmap of written chunks or of the bitmap of dirty stripes, in its two copies with generations, with the copies of the metadata, the parity and the sync as their interface guarantees (D48); `model/Bitmaps.tla` | Shows which copy of a block a resume takes after a refused write, a torn one or a copy that does not read |  |
| Model of the sync | The model of one stripe of two data members and a parity through the passes of the worker and their syncs, with the bitmaps, the copies of the metadata and the arithmetic of the parity as their interface guarantees (D48); `model/Sync.tla` | Shows in which order the writes of the mechanisms become durable, and what one member of a stripe does to another between two syncs |  |
| Model of the change of the table | The model of a suspend, also one whose sync fails, and of what follows it: the same table resumed, a reload, also as a table read only, a removal, over the steps of the model of the sync (D48); `model/Table.tla` | Shows what of its RAM a table keeps, hands over, reads again or forgets |  |
| Known fault | A configuration of a model that names the invariant it breaks, as the driver has that fault today (D48); `model/cfg/*/Known*.cfg` | Keeps a fault found reproduced until it is fixed, and tells when it is gone |  |

**Parity**

| Term | What it is | What it is for | Drawn in |
| --- | --- | --- | --- |
| Dirty stripe | A stripe whose bit is set in the bitmap of dirty stripes, in RAM or on the device | Recomputed at the first resume of a table, as its parity on the device may not match its data | [The log of dirty stripes](DIAGRAMS.md#the-log-of-dirty-stripes) |
| Stripe cache | The policies of D35 over the cache: a stripe whose data members are all dirty is written with parity computed in RAM, a partial one by read-modify-write or reconstruct-write, whichever reads less, written back by bands | Brings down the cost of a write to a wide stripe; postponed until a measurement asks for it (D35, D39) |  |
| Stripe operation | Computing the whole parity of a stripe from its data members, those dirty in the cache from there and the others read and checked by their CRCs, with nothing else of the stripe in flight | The resync of a stripe marked after a failure, a CRC mismatch or a discard, its members read from the device only; the catch-up of deferred parity (D37, D39) | [The stripe operation](DIAGRAMS.md#the-stripe-operation) |
| Code | Reed-Solomon over GF(2⁸) with the polynomial 0x11d, the parity rows a Cauchy matrix scaled so that the first is all ones; byte b of parity i is the sum of its coefficients times byte b of the data, a chunk never written counting as zeros | Any m members lost of a stripe can be rebuilt, and one of them by XOR (D38) |  |
| Stale stripe | A stripe whose parity on the lower device does not match its data, as a member failed its CRC or its read in a stripe operation and could not be rebuilt, or a write back of parity failed | Counted, and marked for its resync; becomes stuck (D37, point 7) | [The life of a stripe](DIAGRAMS.md#the-life-of-a-stripe) |
| Stuck stripe | A stripe marked for its resync, or caught up and marked then, that a stripe operation found stale, a bit in a second bitmap of the stripes in RAM | Its data is written back without parity, and no stripe operation tries it again until a write back of one of its members succeeds or a discard clears one (D37, point 7) | [The life of a stripe](DIAGRAMS.md#the-life-of-a-stripe), [The stripe operation](DIAGRAMS.md#the-stripe-operation) |
| Resync | Recomputing the parity of a stripe by a stripe operation, for the stripes marked in a bitmap in RAM: the dirty stripes at the first resume of a table, as after a crash; those after a failure, a CRC mismatch of the old data or the old parity, or a discard, which no delta can follow | Brings the parity back to its data; at once after the first resume, at the next write back of a member of a marked stripe and at each flush or suspend (D32, D37) | [The stripe operation](DIAGRAMS.md#the-stripe-operation), [The log of dirty stripes](DIAGRAMS.md#the-log-of-dirty-stripes) |
| Deferred parity | A write back of a data member that leaves the parity of its stripe to a later stripe operation, the bit of the stripe kept set in the log; at most D members of a stripe, D from 0 to m set at run time, 0 in a group after its first error | A write of one chunk costs one lower write instead of 1 + m reads and 1 + m writes (D39) | [Deferred parity and the catch-up](DIAGRAMS.md#deferred-parity-and-the-catch-up) |
| Parity of new data | The m parities computed over the deferred members of a stripe alone, kept in RAM, m pages for each such stripe in a pool of its own; with the pool full, a write back goes by read-modify-write | Keeps the new data protected until the catch-up, and gives it the deferred members without a read (D39) | [Deferred parity and the catch-up](DIAGRAMS.md#deferred-parity-and-the-catch-up) |
| Catch-up | The stripe operation of a stripe with deferred members: the others read and checked by their CRCs, the deferred ones taken from the parity of new data | Brings the parity of the stripe to its data in the background, the oldest stripe first (D39) | [Deferred parity and the catch-up](DIAGRAMS.md#deferred-parity-and-the-catch-up) |
| Group under guard | A group where an error was met since the table was created, a bit in a bitmap of the groups in RAM; every group after a failed flush | No member of its stripes is deferred until the table is replaced, and those deferred already are caught up first, so that a drive that began to fail keeps the full protection (D39, point 5) | [Deferred parity and the catch-up](DIAGRAMS.md#deferred-parity-and-the-catch-up), [Failures of the lower device](DIAGRAMS.md#failures-of-the-lower-device) |
| Strict protection | m − D: the members of a stripe that can be lost and rebuilt, for the data it held before its deferred writes; its new data protected by the parity of new data while RAM lives | What a stripe is sure of while its parity is deferred (D39) | [Deferred parity and the catch-up](DIAGRAMS.md#deferred-parity-and-the-catch-up) |
| Eventual protection | m, once the stripe is caught up | What a stripe gets back once deferral ends (D39) | [Deferred parity and the catch-up](DIAGRAMS.md#deferred-parity-and-the-catch-up) |
| Erasure | A data member of a stripe that fails its lower read or its CRC, counted per sector by its offset in the chunk | What the code rebuilds: up to m at each offset (D42) | [The rebuild at a read](DIAGRAMS.md#the-rebuild-at-a-read) |
| Rebuild | Solving the code for the erasures of a stripe from its other members and its parities, the deferred members taken as unknowns, by the worker as a stripe operation, or by a resync or a catch-up for a member it reads; in a stripe marked for its resync, the members a discard cleared tried as zeros, then as unknowns, then each by its entry, with its data below where a copy of its CRC accepts it or unchecked with a tombstone, then with the tombstones as unknowns too (D44); the value taken only if it passes the CRC of the member | Gives a read or a stripe operation its data and writes it in place, without parity; checked by TLC (D42) | [The rebuild at a read](DIAGRAMS.md#the-rebuild-at-a-read), [The tries with discarded members](DIAGRAMS.md#the-tries-with-discarded-members) |
| Parity entry | An entry of the parity pool for a parity slot: a page with the delta of its parity or a whole parity, and a page with the deltas of the writes of data in flight, added once they have succeeded | Gathers the deltas of a stripe into one read-modify-write of each parity (D35, D37) | [Read-modify-write and the parity entry](DIAGRAMS.md#read-modify-write-and-the-parity-entry) |
| Parity pool | The parity entries of a device, apart from the entries of the cache: 1024 entries of two pages, 8 MiB, and never fewer than m | Writes from above never take one, so the worker always gets the parity entries of a stripe once it writes the dirty ones back (D37, point 2) | [Read-modify-write and the parity entry](DIAGRAMS.md#read-modify-write-and-the-parity-entry) |

**Documentation**

| Term | What it is | What it is for |
| --- | --- | --- |
| Requirement | What the driver gives its user, in a sentence that says what, not how, with a number for good (FR1, ...), its state, its limits, and links to its mechanisms, decisions and tests, in [REQUIREMENTS.md](REQUIREMENTS.md) | The rest of the documentation hangs on it, so that a requirement with no check and a mechanism that serves none show |
| Quality | A requirement on how the driver does what it does, not what: speed, memory, that every request completes (Q1, ...) | Holds the mechanisms that serve no function of their own |
| Rule | A point of the protocol as the model states it, with its excerpt of `model/Parity.tla`, the invariants it keeps, the mutations that break it, the tests of the driver and the functions that carry it out, in [PROTOCOL.md](PROTOCOL.md) | Ties a decision to the model, the tests and the code in one place |
| Finding | An error found in the protocol, its model, the driver or what checks them, with a number for good: what it would have done to the data, what found it and whether another way of checking would have, in [FINDINGS.md](FINDINGS.md) | Shows which errors each way of checking met, and what it passed over |
| Counter-diagram | The story of a rule broken, as a mutation of the model breaks it, up to the damage the user would see, in [PROTOCOL.md](PROTOCOL.md) | Shows why a rule is there, and which tests would see it broken |

## Threat model

The frequencies are from the field studies quoted in [RESEARCH.md](RESEARCH.md#drive-failures); "Now" is what the
code does, "Stage" is where the rest is done.

| Threat | How common | Detected by | Handled by | Now | Stage |
| --- | --- | --- | --- | --- | --- |
| **A sector fails to read**: a latent sector error, an uncorrectable read | Common: 20 to 63% of SSDs within 4 years; 3.15% of nearline and 1.46% of enterprise HDDs in their first year | An error of the lower device | Rebuilt at the read from the other members of its stripe and its parity, up to m lost at each offset, and written in place; only the bio over it fails if it cannot be | Rebuilt; in a stripe marked for its resync only if both copies of its CRC accept it | Correction |
| **Data damaged silently**: decay, firmware, transfer, bits flipped by a power fault | 0.86% of nearline and 0.065% of enterprise HDDs in 41 months, often in consecutive blocks | CRC per 512-byte sector | As above | As above | Correction |
| **A write cut short by a crash**, torn at 512 bytes on some SSDs | 3 of 15 SSDs under power faults | Two copies of the metadata, the leading one durable before the data | Each sector reads its old or its new data | Done, except a crash together with a lost metadata block of the other copy | |
| **A range reads back as zeros**: discarded by mistake, the mapping of an FTL lost, never written | No field data, only the mechanisms | A nonzero seed; the bitmap of written chunks says the chunk holds data | Rebuilt, as damaged data, for a chunk that was written; zeros, without a read, for one that was not | Done, unless the range covers both copies of the metadata of a chunk, about 4 MiB from its leading copy to its trailing one: then a read error, see [TODO.md](TODO.md#integrity-and-durability) | |
| **A lost write**: acknowledged, even flushed, but not on the medium | 0.04% of nearline and 0.007% of enterprise HDDs in 17 months; 8 of 15 SSDs and 1 of 2 HDDs lost or reordered completed writes at a power fault | Data and metadata are separate writes: once the sync after a write back has written the trailing copies, both copies hold the new CRC | Rebuilt from the parity, which the write back updated; a read error if it cannot be | Detected and rebuilt at the first read after its write back: a first write as the zeros below match neither copy, a rewrite as the chunk is fresh until that sync and only its leading copy counts ([D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only)). Not detected when both copies of the metadata are lost with the data, nor after a crash in the ack window, which keeps the old CRC in the trailing copy | Correction: a scrub against the parity may find the rest |
| **A misdirected write**: the data lands on another sector | Counted with lost writes; not seen under power faults | The CRC of the sector hit; its own place as a lost write; the logical sector and a salt per device in the seed | Rebuilt, as damaged data | Detected unless the data equals that of the sector hit, or its version before while the trailing copy still accepts it: before the sync, and after a crash until the settle; a block of entries landing on its other copy is taken there as its own, as it has no header ([TODO.md](TODO.md#integrity-and-durability), 99) | |
| **A write fails** | Rare: the drive remaps a bad place first, so an error that reaches the host means its spare is gone or the region is in a bad way | An error of the lower device | The chunk stays in RAM and is retried, every flush fails meanwhile, new writes are refused when such chunks fill the cache, reads go on. No reserved area | Done | |
| **The drive is near its end** | After the first error 14 to 39 times more likely to fail within 60 days; but over half of failed HDDs gave no warning | Every error and mismatch | Counters in `dmsetup status` and a device mapper event, so that the user moves the data off | Done | |

The "never written" state comes from the bitmap of written chunks, apart from the data it describes; a discard
clears its bits. A chunk whose bit is clear reads as zeros without a read of the lower device, as a discarded
range of the lower device need not read back as zeros.

A crash or a power loss is not a threat to the data by itself, but a requirement: which writes survive is the
business of the filesystem journal, which relies on flushes and FUA. The driver must not turn a write cut short
by the crash into a read error, see the contract.

How many of these faults at once the driver answers for goes by whether they have a cause in common, a power fault or a
dying drive, not by their number alone: one fault with any crashes loses nothing a flush acknowledged and gives no wrong
data, two of one cause give no wrong data without an error, and more are closed only where that is cheap
([D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands)). The driver falls short of that in places today, each in
[TODO.md](TODO.md#integrity-and-durability).

What the driver does not protect from, [what becomes of each failure](REQUIREMENTS.md#what-becomes-of-each-failure),
two at once among them, and where data is lost all the same, is in
[REQUIREMENTS.md](REQUIREMENTS.md#what-the-driver-does-not-protect-from).

## Contract with the layer above

The driver gives the guarantees of an ordinary block device:

1. A write that completed before a `REQ_PREFLUSH` is durable once the flush completes.
2. A write with `REQ_FUA` is durable once it completes.
3. After a crash, each sector reads back either its old or its new contents, never an error made by the driver.
4. A failed read of the lower device or a CRC mismatch fails only the bio that covers the damaged data, with
   `BLK_STS_IOERR`. The device stays usable.
5. A failed write reaches the layer above. The bio has already completed in the cache, so the error fails the
   next flush (and a later FUA write), as the page cache does for files.

The filesystem journal relies on 1 and 2 for the order of its writes, and on 3 when it replays: `jbd2` reads past
the last commit to find the end of the journal, and a read error there stops the mount.

All five hold today. Point 3 holds through the two copies of the metadata, except after a crash together with a
lost metadata block of the other copy, or when the lower device fails to flush,
known faults, see [TODO.md](TODO.md#integrity-and-durability). A discard, like a write, is durable once
a flush after it completes.

## On-disk format

Version 1, not final: nothing has been released, so a change of format needs no migration yet, and the version is
raised only at the release, 1.0.0 (D30). The layout is computed by `src/dcorr-format.h`, which the driver and
`dcorrsetup` share; the tests keep a copy of their own in `tests/harness.py`. The correction stage changes it step by
step, as D31 to D35 settle: the log of dirty stripes, the metadata of parity slots and their CRC. This
section describes the code of now: the columns of a group are whole regions, c and m chosen per device (D31), the
metadata is in blocks of 4 KiB (D34), the parity slots hold the parity of the code of D38 with the CRC of their
sector of the lower device (D33), and the bitmap of dirty stripes in the headers is the log of D32. The figures below are for the default, c = 32 and m = 2.

```text
lower device
+---------+---------+-----+-------------+
| group 0 | group 1 | ... | group G - 1 |    the last group may be short
+---------+---------+-----+-------------+

group of 1 GiB
+--------+----------+----------+-----+------------+
| header | region 0 | region 1 | ... | region 255 |    other sizes may leave the end of the group unused
| 1 MiB  | 4 MiB    | 4 MiB    |     | 4 MiB      |
+--------+----------+----------+-----+------------+
 32 columns of 8 regions: regions 0 to 239 hold data, in units of u slots, regions 240 to 255 are kept for parity

region i of a group of 1 GiB
+------------+------------+-------------+
| trailing   | leading    | slots       |
| region i-1 | region i   | 991 chunks  |    region 0 holds the trailing copy of the last region of the group
| 128 sect.  | 128 sect.  | 7928 sect.  |
+------------+------------+-------------+
```

### Groups

The lower device is a sequence of groups of one size, a power of two from 16 MiB to 4 GiB, 1 GiB by default
(`dcorrsetup format --group-size`). A group is `[header of 1 MiB | c columns of L whole regions | unused]` (D31):
L is the smallest number of regions to a column for which a region of the largest size that fits holds at most 1024
slots, R, and R is that size. So the regions are as large as the metadata areas in RAM allow, and the trailing copy
of the metadata of a region is as far from the leading one. Up to 128 MiB a column is one region, R = 116 at
16 MiB; at 1 GiB 8 regions of 991 slots, nothing unused; at 4 GiB 31 regions of 1024, 3 MiB unused. The last group
may be short: the same header and c columns of fewer regions of the same size, at least one each, which with one
region to a column takes as much as a whole group, so only from groups of 256 MiB; a smaller tail of the device is
not used. At least 2 groups.

The header of group `g` holds a full copy of the superblock with the number of the group, the leading copy of the
bitmap of written chunks of `g`, the trailing copy of the one of `g - 1` (of the last group for group 0), and the
same two copies of the bitmap of dirty stripes, a bit for each of the L × R stripes of a group, 1 block of 4 KiB at
1 GiB by default and up to 11 at 4 GiB with 3 columns; the rest is reserved.
The header and the groups are aligned to 1 MiB.

### Superblock

4 KiB: magic, version, the number of the group, a generation, flags, a UUID, a salt, the size of the lower device, the
capacity, all parameters of the layout and a CRC64 over it. Version 1 accepts c, m and the interleave unit u in their
ranges and only the values of `dcorr-format.h` for the rest; they are all in the superblock, so that a later version can
change them. The layout the driver computes from them must give the regions, the groups, the capacity and the blocks of
both bitmaps the superblock records. The driver never writes a superblock.

### Regions and metadata

The slots of a group are a sequence of regions, as in `dm-integrity`. A region holds R slots of a chunk, and is
laid out as `[trailing copy of the metadata of the region before | leading copy of this region | slots]`: 128, 128
and 7928 sectors at R = 991, 8184 in all. A copy is whole metadata blocks, the last one padded if R is not a
multiple of 64, so the slots and the regions stay aligned to 4 KiB. The trailing copy of the last region of a group
goes into the first region of the same group. The leading copy and the slots of a region are one contiguous
range.

The metadata of a chunk is an entry of 64 bytes: 8 `__le64` values, one per data sector, in order, each
`crc64_be` over the salt, the logical sector as `le64` and the 512 bytes of the sector (`src/data_crc.h`). A
metadata block of 4 KiB holds the entries of 64 neighbouring slots, 8 to each of its sectors, and the metadata
is read and written only in such blocks. Everything else the driver reads or writes below is whole blocks of
4 KiB at their borders as well: chunks, the superblock and the blocks of the bitmap. So a lower device with logical
blocks of 512 bytes or 4 KiB works, and larger ones are refused by `dcorrsetup` and by the constructor (D34). An
entry never crosses a sector, so a write of a metadata block torn at the border of a sector at a power fault
leaves each entry old or new, as D10 expects of a failed leading write.

### Parity columns

The regions of a group are cut into c columns of L regions each, and m of them are kept for parity, both chosen at the
format: `dcorrsetup format --columns C --redundancy R` takes c, from 3 to 64, and the redundancy r, and m is r × c
rounded half up, at least 1 and leaving at least one column for data (D29, D31); 32 columns and 6.25% by default, so 30
+ 2. The first c − m columns hold the data; the last m are kept for parity, a stripe being the same offset in every
column, and are outside the capacity. The c regions of one index, one in each column, are a band, which holds whole
stripes. The logical chunks of a group fill it band by band, and a band unit by unit (D45): a region is cut from its
start into interleave units of u slots, `dcorrsetup format --interleave U`, from 1 to 1024, 128 by default and kept in
the superblock, the last unit of a region shorter, R mod u slots, and a u of R or more makes the whole region one unit;
the logical chunks fill unit j of data column 0, then unit j of column 1, up to column k − 1, then unit j + 1. So k × u
neighbouring logical chunks fill u whole stripes, 15 MiB at 30 + 2, and a unit never crosses a region, nor, as 128 is a
multiple of 64, a metadata block. Neighbouring logical chunks are neighbouring slots inside a unit only; the physical
layout does not depend on u. So a region holds data only or parity only, and a street, which stays inside a region,
never holds two members of one stripe. A parity slot is an ordinary slot with its own metadata and its bit in the bitmap
of written chunks; it has no logical sector, so the seed of its CRC is the sector of the lower device instead (D33). It
holds parity i of its stripe, computed by the code of D38 from the k data members, a chunk whose bit is clear counting
as zeros; a stripe never written has its parity bits clear, zeros too. The capacity is (c − m) × L × R chunks a group,
929 MiB at 1 GiB by default: the header takes 0.1%, the metadata 3%, the parity 6.25%.

### Bitmap of written chunks

One bit per slot of a group, in blocks of 4 KiB with a header of 32 bytes (CRC, generation, group, index, role) and
32512 bits. The bitmap of group `g` leads in the header of `g` and trails in the header of `g + 1`. The CRC of a
block starts from the salt, so a block of another device does not pass; its group, index and role are checked
too. A bit on the device means the data of its chunk is durable, so a device is only formatted, never zeroed.

### Bitmap of dirty stripes

One bit per stripe of a group, L × R, the stripe of offset i in a column being bit i, in blocks of the same format
with roles of their own, so that a block of one bitmap is never taken for one of the other: the leading copy of the
group in its header, right after the bitmap of written chunks, the trailing copy in the header of the next group
(D32). The format writes them empty. A bit on the device means that the parity of the stripe may not match its data
there; a clear bit, that it does, see [Log of dirty stripes](#log-of-dirty-stripes).

### Formatting and loading

`dcorrsetup format` writes the header of every group, with empty bitmaps of generation 1, and wipes the starts of
group 1 of the smaller sizes, where an older format would have left a copy; nothing else.

The constructor reads the superblocks of groups 0 and 1, takes the valid one with the larger generation, warns
about a copy that is not valid, and refuses the device when neither is, when its size is not the one formatted
for, or when the length of the table is not the capacity. With group 0 not valid, the start of group 1 is probed
for each size of a group, from the largest: there the start of group 1 of a larger size is the header of another
group of the format, and that of a smaller one lies in the data of group 0, which may hold the image of a
superblock ([D24](DECISIONS.md#d24-the-probe-starts-from-the-largest-size-of-a-group)).

One device of the driver uses a format: the constructor refuses a superblock whose UUID another target of the
module holds, unless that target is of the same device in another table, as in a reload, and a second target of the
same table too ([D25](DECISIONS.md#d25-one-device-of-the-driver-per-format)). Device mapper itself would take a
second device over a lower device in use, and each would overwrite the bitmap of the other.

On the first resume of the table, after the [flush of a resume](#flushes), the header of every group is read, one request each: the superblocks of groups 2
and on are checked against the one taken, and a copy that is not valid or differs is counted and named in the log,
not refused. Each block of the bitmap is taken from its valid copy with the larger generation; if the other copy is valid
but older, after a crash between the two writes, the next flush writes both, and the log says how many blocks
had one. A block valid in one copy is repaired by the next flush, unless the table is read only; a block invalid in both makes its range read
only. The bitmap is read on the first resume, not in the constructor: on a reload the old table has written its
bitmap by then. If its suspend failed to write it, the new table takes the bitmap of the old one from RAM instead,
with the blocks still to write, and counts a clear as not synced, so that a first write back of a chunk with its bit
clear takes a barrier (D27). A removal after such a suspend loses those bits, and the destructor says how many
blocks. A later resume of the same table keeps its bitmap in RAM, unless the table was shut as it read it, see [Flushes](#flushes).

## I/O path

### Rules

- Nothing on the I/O path allocates in a way that can fail: per-bio data, embedded structures, pools allocated
  when the target is created.
- All waiting happens in `dcorr_map`, which slows down the submitter as a full disk queue would, or in the worker of
  the cache, which runs on a workqueue of its own. The workers of `io_wq` never wait for memory, a limit or
  a lock, as they run the completions that give those back.
- `dcorr_map` never waits for a lower bio of its own: it stays on `current->bio_list` until `map` returns.
- A lower read or a job never holds one element of a pool while waiting for another from the same pool.
- The number of requests in flight is bounded.

The debug kernel checks the second and the third rule at run time: lockdep through pseudo-locks on the waits, and a
warning before a wait for a lower bio, see [Synchronization](#synchronization).

Device mapper splits each read and write at chunk boundaries (`max_io_len` of 8 sectors), so each piece is within
one chunk. A discard is not split at chunks, only by the limits of the queue.

### Write path

1. A write is copied into the entry of its chunk in the cache and completes at once. It waits in `dcorr_map` while
   the entry is under write back, or while no entry is free. A write to a read only range fails.
2. The worker writes the entry back later: by age, under pressure, or for a flush, a FUA write or a suspend. It
   takes its dirty neighbours in the interleave unit with it, those of a parity entry in the region, before they are
   due, as long as a street goes on across the border of two chunks, and cuts the run into streets: a clean sector,
   the end of the unit or of the region and the limit, 128 chunks and `max_sectors` of the lower device, end one. A chunk whose bit is clear is written whole, zeros
   around what was written from above, so it never breaks a street.
3. Before the first street of each chunk, the worker waits until no read of the chunk is in flight. If a chunk of
   the street was written back since the last flush, or its bit is clear while a clear of a discard is not yet
   synced, the worker syncs first, once for the street: a barrier. If the two copies of the metadata of a chunk
   differ in the sectors to be written, after a crash or a failed write back, the chunk is read and settled. A
   chunk whose bit is clear is not read. Then the bits of the stripes of the street are made durable in the log of
   dirty stripes, see [Log of dirty stripes](#log-of-dirty-stripes).
4. One job per street: when it starts, it computes the CRCs from the pages of the entries, puts them into the
   leading copy of the metadata area in RAM, writes the range of leading metadata blocks from there with FUA,
   and only then the data, in one bio over the pages. A failed street fails all its chunks.
5. Once a job succeeds, the bit of a first write back is set in RAM. After the next flush of the lower device the
   bit and the trailing copy follow, see [Flushes](#flushes). Until then the trailing copy has the CRC of the old
   data and the leading one that of the new, so after a crash each sector reads its old or its new data.

Drawn in [The write path](DIAGRAMS.md#the-write-path) and [Streets and jobs](DIAGRAMS.md#streets-and-jobs).

### Read path

1. The sectors held in the cache are copied from it.
2. A chunk whose bit is clear completes with zeros, without a read of the lower device or its metadata.
3. For the others: the read is registered in the tree of reads of the cache, both entries of the chunk are copied
   from the metadata area of its region in RAM, the data is read, and in a worker each sector is checked: it
   passes if it matches either copy, but a sector of a fresh chunk only if it matches the leading copy
   ([D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only)): the trailing one may still accept the data before a write the drive lost.
   A mismatch, or a failed lower read, hands the read to the worker of the cache,
   which rebuilds it, see [Rebuild](#rebuild); a chunk whose metadata block reads in neither copy fails at once with
   `BLK_STS_IOERR`, as nothing would check what is rebuilt.
4. A sector that matched only the leading copy, of a chunk not written back since the last flush, hands the chunk
   to the worker, which settles it: after a crash between a flush and the trailing copy, or with the trailing write
   lost, the trailing copy holds the CRC of an older version, which the drive could give back later. The worker
   takes up to 64 such chunks at a time; a read finds the others again.

### Cache

Every write goes through a write back cache of 64 MiB per device, allocated when the target is created: one entry
per chunk, with a page, a mask of the sectors written into it, a place in a tree ordered by slot number and a place
in a list ordered by age (`src/cache.c`). The neighbouring logical chunks of an interleave unit have neighbouring
slot numbers (D45), so a run written from above stays a run in the tree up to the end of its unit; a parity slot, which
has no logical sector, gets a parity entry from the parity pool, in the same tree (D35). Only dirty data is kept; clean data is not cached. The worker and the write
back are in `src/writeback.c`; the parity of the stripes, its pool, read-modify-write, deferred write backs, stripe
operations, the catch-up and the resync, in `src/parity.c`; the pool of the parity of new data in
`src/new_parity.c`; the syncs in `src/sync.c`; the rebuild at a read in `src/rebuild.c`; the arithmetic of the parity
in `src/gf.c`.

The worker writes back the entries older than 1 second, as many as keep at least 55% of the entries free once more
than half are in use, and all of them for a flush, a FUA write or a suspend. An entry whose write back failed keeps
its data, every flush fails while it is there, and it is tried again on the next flush, suspend or write to it. If
every entry has failed, new writes fail. A suspend writes back everything, so a table reload or a removal loses
nothing, except chunks that still fail to write: they are named in the kernel log. If its sync fails, a reload
hands the bitmap to the new table, and a removal loses the bits not written, see
[Bitmap of written chunks](#bitmap-of-written-chunks).

Drawn in [An entry of the cache](DIAGRAMS.md#an-entry-of-the-cache) and [A pass of the
worker](DIAGRAMS.md#a-pass-of-the-worker).

### Parity

A write back of data goes by read-modify-write (D37, points 3 and 4). The worker gathers the neighbouring dirty
chunks of a region as for streets, inside the interleave unit of the chunk it picked: so the write backs go unit by
unit in their order of age, and a column does not run ahead of the others over its next units, which would fill the
parity pool with stripes of one delta each (D45). For each batch of their stripes, at most 128, a batch cut short
ending at the border of a metadata block, as a street cut by its limit does, it takes from the parity pool the parity entries the
stripes lack, as many stripes as the free ones hold, at least one; reads the old data of its chunks with one read,
checked by its CRCs in the sectors written back, a chunk whose bit is clear counting as zeros and not read; puts the
delta, the old data plus the new, times the coefficient of each parity (`src/gf.c`), into the pending page of the
parity entry; and writes back the data in streets. A write of data counts itself among the writers of the parity
entries of its stripe, and once the last one has succeeded the deltas pending are added to the entry, which becomes
dirty. A dirty parity entry is written back as any entry, by age, when the pool runs short and for a flush, by
read-modify-write of the parity: the old parity is read and checked by its CRC, zeros if its bit is clear, and the
delta added to it. A flush writes back the parity entries after the writes of data whose deltas they take, so once a
flush has passed, the parity of every stripe on the lower device is that of its data, but of the stripes with
deferred members, whose bits stay set in the log.

A stripe that no delta may follow is marked for its resync, in a bitmap of the stripes in RAM, a bit each: when a
write back of data or of parity fails, when the old data or the old parity fails its read or its CRC, and when a
discard clears a member. Its parity entries drop what they hold, and the next write back of one of its members goes
by a stripe operation: it waits until nothing is in flight on the stripes, reads the same range of each data column
with one read, checked by its CRCs, puts the new data over the old sectors, computes the whole parity into the
parity entries, and writes back the data, then the parity. A batch holds stripes that go one way only: a stripe
operation takes no neighbour that would go by read-modify-write. Read-modify-write of a stripe waits only for the
jobs of a stripe operation. A flush or a suspend, once its data and parity entries are written back, recomputes the marked
stripes left, in order, in batches as above, by a stripe operation that writes the parity only; a stripe whose data
members all have their bit clear, as after a discard of all of them, has zeros for its parity, so the bits of its
parity slots are cleared as by a discard and no parity is written. So a flush leaves marked only the stripes marked
during it and those stuck. A member that fails its read or its CRC in a stripe operation is rebuilt from the parity
on the device and written in place before the parity is computed, see [Rebuild](#rebuild); one that cannot be leaves
its stripe stale, marked and stuck, in a second bitmap: its parity is not computed, its data is written back without
it, and no stripe operation tries it again until a write back of one of its members succeeds or a discard clears one
(D37, point 7). Before the streets of each parity column, a stripe operation gives back unwritten the parity entries
of a stripe marked meanwhile, by a failed write of its data or of its parity in a column before, as the model drops
a parity entry whose write back has not started (D40).
A stripe operation does not take the members dirty in the cache; the stripe cache would (D35), postponed by D39.

Drawn in [The life of a stripe](DIAGRAMS.md#the-life-of-a-stripe), [Which way a write back
goes](DIAGRAMS.md#which-way-a-write-back-goes) and [Read-modify-write and the parity
entry](DIAGRAMS.md#read-modify-write-and-the-parity-entry), [The stripe operation](DIAGRAMS.md#the-stripe-operation);
the rules, with the model, the tests and the code: [Parity entries from a pool of their own](PROTOCOL.md#parity-entries-from-a-pool-of-their-own), [Only verified old data](PROTOCOL.md#only-verified-old-data), [The delta after the write](PROTOCOL.md#the-delta-after-the-write), [The old parity verified](PROTOCOL.md#the-old-parity-verified), [Recomputed, never repaired by a delta](PROTOCOL.md#recomputed-never-repaired-by-a-delta), [Alone on its stripe](PROTOCOL.md#alone-on-its-stripe), [Only verified members](PROTOCOL.md#only-verified-members) and [A stripe that cannot be recomputed](PROTOCOL.md#a-stripe-that-cannot-be-recomputed).

**Deferred parity** ([D39](DECISIONS.md#d39-deferred-parity)). With D above 0, a batch whose stripes may each take
one more deferred member goes without parity: D allows it, no parity entry of the stripe holds anything, so that
nothing but deferred write backs is in flight on it, and the stripe has an entry in the pool of the parity of new
data or one is free there. A chunk written back whole and not yet deferred is not read; a member deferred already is
read and checked by its CRCs in the sectors written back, a chunk written back in part in the other sectors, so that
the change of the chunk is known; the batch is read with one read. The change, times the coefficient of each parity,
goes into the parity of new data of its stripe, and the data is written back in streets, the bits of its stripes set
in the log as for any write back; the sync does not clear the bit of a stripe with deferred members. The catch-up is
a stripe operation whose parity starts from the parity of new data: it reads the members not deferred, not the
deferred ones, and gives the entry back once the parity is computed. The worker runs it the oldest stripe first,
with the neighbours after it that have deferred members too: when it has nothing else to do, no dirty entry, flush,
discard or read to rebuild; at once while half of the pool or more is in use; for every stripe at a suspend; never for a flush. A
write back that would take a stripe over D goes by the stripe operation that catches it up, a deferred member that
it writes back read whole and taken out of the parity of new data first. With the pool full, the stripes left go by
read-modify-write. A deferred write back that fails, or a chunk that fails its read or its CRC, marks its stripe for
its resync, which does without its parity of new data and gives it back (D39, point 7); a catch-up that cannot
compute the parity marks its stripe too, stuck. Every error that the event of the first error counts puts its group
under guard: of the slot, the metadata area or the block of a bitmap that failed, every group for a failed flush
(D39, point 5). Nothing more is deferred there until the table is replaced, a resume of the same table keeps the
guard; a member of such a stripe goes by read-modify-write, or by the stripe operation that catches its stripe up.
Before the next picked entry, the worker catches up at once the stripes of a group gone under guard and, once a
message has lowered D, those with more deferred members than D, in the order of the stripes and whatever their age
(D39, point 3).

Drawn in [Deferred parity and the catch-up](DIAGRAMS.md#deferred-parity-and-the-catch-up); the rules: [At most D deferred members](PROTOCOL.md#at-most-d-deferred-members), [The catch-up from the parity of new data](PROTOCOL.md#the-catch-up-from-the-parity-of-new-data), [A deferred member read before it is written again](PROTOCOL.md#a-deferred-member-read-before-it-is-written-again) and [Every deferred stripe caught up](PROTOCOL.md#every-deferred-stripe-caught-up).

The parity pool holds 1024 parity entries of two pages, 8 MiB, beside the 64 MiB of the cache, and never fewer than
m; writes from above never take one. With none free, the worker writes back the dirty ones, which needs no entry, and
else waits for the jobs in flight, whose deltas make entries dirty or free them. A crash between the data and its
parity, and the marks a suspend leaves in RAM, of stuck stripes, are covered by the log of dirty stripes. The
rebuild reads the parity, see [Rebuild](#rebuild).

### Rebuild

A read whose lower bio fails, or with a sector that fails its CRC, has an erasure, and goes to the worker of the
cache (D42), `src/rebuild.c`, which takes such reads at the start of each pass, after the settles, and rebuilds each
as a stripe operation. It waits until no job is in flight on the stripe and writes back its dirty parity entries, so
that the parity on the lower device encodes the data there; only the worker starts write backs, so this holds while
it goes on. It reads every member of the stripe again, a chunk at a time, into the pages of the stripe operations, a
member whose bit is clear counting as zeros and not read: the sectors of the range of the read that fail their read
or their CRC are the erasures of each member, a lost parity among them, and those of the other members are errors
found now, counted and logged as any. At each offset of the chunk apart, it solves for the member read with as many
parities not lost there as data members lost there, by the inverse of their coefficients in the field (`gf_invert`,
at most m × m); more data members lost than parities left fail it. A value is taken only if a copy of the CRC of the
chunk accepts it; one it rejects is solved again with the next choice of the parities, in the order of their columns,
until none is left, as a stale parity may pass its own CRC by the trailing copy, with no bound on the choices yet
(see [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md#parity)). The read gets its sectors, those that pass now taken as read, and the
sectors rebuilt are written in place by the worker, with no parity and no bit of the log: the parity encodes them
already, so a crash or a failed write leaves the member damaged or rebuilt, and the stripe consistent either way; a
failed write counts in `write_errors`, and the next read rebuilds again. Only the range of the read is rebuilt; the
rest of the chunk waits for its own read, or for the scrub.

In a stripe with deferred members the parity on the device encodes their old data. A member not deferred is solved
with the deferred members among its unknowns, which are not read: it is rebuilt while its erasures, the parities lost
and the deferred members are at most m at each offset, the strict protection m − D. A deferred member is solved from
the parity of new data, copied into the pages of the parities, with only the other deferred members read and the
others counting as zeros, and those a discard cleared since among the unknowns, as it still encodes their data: it
encodes the deferred members alone and is never lost, so a deferred member is rebuilt whatever else the stripe lost.
A read to rebuild holds back the catch-up of an idle worker, which would otherwise
take the parity of new data away first.

A read whose chunk has an entry in the cache waits for its write back, at a later pass, as only then does the parity
on the device hold the chunk; one whose entry failed to write back fails. In a stripe marked for its resync the parity
may be behind its data, and the trailing copy of the CRC of a chunk written back since the last sync still accepts the
data before it: a value is taken only if both copies accept it, or if the leading one does and the sector was written
back since the last sync, as the leading copy then holds the CRC of what the device holds, which after a crash it may
not. A chunk whose metadata block is lost in one copy fails until the scrub, as the copy left cannot show that the
other agrees, unless the copy left is the leading one of a sector so written. There the parity may also still encode the
data of members a discard cleared since (D44), so a sector that the first try, with them as zeros, does not rebuild,
is tried three times more: with all of them among the unknowns, if the parities not lost suffice for them with the
erasures and the deferred members; then each by its entry, its data below read once a sector needs it: a sector of
theirs zeros if its CRCs are zeros in both copies, known if a copy of its CRC accepts its data, known unchecked if a
copy holds the tombstone, and an unknown if none does, as when it is damaged below, fails its read or has its metadata
lost; then the same with those with a tombstone among the unknowns too. A wrong try is safe, as the CRCs of the chunk
read reject what it gives. Those members are read quietly: nobody asks for their data any more, so their errors are
not counted and put no group under guard. A sync before the resync, a barrier, a sync of crowded areas, or one before
a crash, puts the tombstone in their entries instead of the zeros of D26, as the parity on the device still encodes
their data: the sync asks the data cache, which says zeros only for a stripe not marked, with no parity entry in the
cache and no parity of new data, or with no data left, and remembers in RAM the stripes it gave a tombstone, and at
the first resume every stripe of the log. Each later sync has the tombstones of those stripes once settled replaced
by zeros, area by area, whether a stripe operation, a catch-up or the resync of a stripe with no data recomputed it.
A write back of parity that fails to sync
while the worker readies the stripe marks it, and the rebuild goes on so. A read that cannot be rebuilt fails with `BLK_STS_IOERR`, counted
in `rebuild_failed`; the erasure is an error either way, see [Errors](#errors). For the trace of
[D40](DECISIONS.md#d40-trace-validation-of-the-driver-against-the-model), the worker emits `Rebuild` once it has
decided, with the other members it found erased, those a discard cleared that were unknowns of the third try among
them, and `RepairDone` after the write in place.

Drawn in [The rebuild at a read](DIAGRAMS.md#the-rebuild-at-a-read) and [The tries with discarded
members](DIAGRAMS.md#the-tries-with-discarded-members); the rules: [The rebuild waits for the parity](PROTOCOL.md#the-rebuild-waits-for-the-parity), [A value only as its CRC accepts](PROTOCOL.md#a-value-only-as-its-crc-accepts), [The deferred members unknown](PROTOCOL.md#the-deferred-members-unknown) and [The discarded members tried](PROTOCOL.md#the-discarded-members-tried).

A stripe operation, a resync or a catch-up, rebuilds the same way a data member it reads that fails its read or its
CRC (D42, point 4): the stripe has nothing in flight, and no parity entry of it holds anything, as a marked stripe
drops what they hold and a stripe with deferred members takes no delta. Once the column read has gone into the
parity of the other stripes of the batch, the member is read again with its stripe into the pages of the stripe
operations, its erasures solved, checked and written in place, and it goes into the parity; for the member the
operation writes back, only the sectors it takes from the device, so each run of the sectors rebuilt is written apart,
the sectors between them, which it takes from the cache, not checked. Its sectors count in `rebuilt`. One that cannot be
rebuilt leaves its stripe stale, as before (D37, point 7), and so does a deferred member written again that fails,
as its old data must leave the parity of new data. The trace has the rebuild in `OpReadDone`, with the other members
found erased, then `RepairDone`.

### Log of dirty stripes

The bitmap of dirty stripes is the log of D32, kept by the order of D37, points 1, 8 and 9 (`src/stripe_log.c`):

- **Set.** Before the worker sends a street, of data or of parity, it sets the bits of its stripes in RAM; if any
  was clear, or its block has a write that failed, it writes the block with the next generation, the first copy
  with FUA, and waits for it, then the other copy with FUA, which it does not wait for. A street touches the
  neighbouring stripes of one block, or of two at its border, so a first write back to a clean stripe costs one
  write of the log, which later write backs to it skip. If the first copy fails to write, the street is given up as
  after a failed sync: its entries keep their data, the flushes fail until the block writes again. A discard sets
  the stripes of the chunks it clears the same way before it clears them, see [Discard](#discard).
- **Clear.** The sync, once the flush after the first copies of the bitmap of written chunks has made the parity
  written back durable, and the bits of its members, clears the bits of the stripes that wait for nothing: not
  marked for their resync, not stuck, with no entry in the cache, of data or of parity, which a stripe
  operation holds too, and with no deferred members. It finds them by a walk of the tree of the cache under its lock. The blocks it changed are
  written with the trailing metadata, before the last flush of the sync, and their other copies after it with
  FUA. A block whose write failed stays to be written by the next sync; a bit left set on the device costs only a
  resync.
- **One write of a block at a time.** Each change of a block waits for both copies of the one before, and so does
  each sync before it starts, so a crash leaves one copy of the newer log whole, and a flush from above finds the
  log on the device. Of two valid copies the newer by generation is taken, as for the bitmap of written chunks.
- **Load.** The first resume of every table reads the log with the bitmap of written chunks, one request per
  header, marks every dirty stripe for its resync, and the worker recomputes them at once, without waiting for a
  flush. The driver cannot tell a crash from a table replaced: after a clean suspend only the stuck stripes and
  those whose clear failed to write keep their bit, and they are to be recomputed too, so the marks of stuck
  stripes survive a reload. A block of the log with one valid copy is repaired by the next sync; one with none has
  every bit taken as set, all its stripes recomputed, and is written again. A table read only marks them too, but
  runs no resync, as it writes nothing ([D53](DECISIONS.md#d53-a-table-read-only-writes-nothing-to-the-lower-device)): a
  rebuild in one of them takes the rule of a stripe marked.
- **In the models since [D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block), not in the driver yet:** a write back waits for both copies of the write of its
  bit, and a second copy refused has the block written again before it; a block of the log with one valid copy, or none, is
  taken with every bit set, and its generation starts above any a copy not read could hold, taken from the clock.

A rebuilt chunk will be checked by the CRC of the lost member, so a stripe left stale by the log could only turn a
rebuildable chunk into a detected error, never return wrong data (D32).

The life of the bit of a stripe is drawn in [The log of dirty stripes](DIAGRAMS.md#the-log-of-dirty-stripes); its
rules, with the model, the tests and the code: [The bit before the write](PROTOCOL.md#the-bit-before-the-write), [The clear after the parity](PROTOCOL.md#the-clear-after-the-parity) and [The resync at the first resume](PROTOCOL.md#the-resync-at-the-first-resume).

### Metadata in RAM

The driver keeps the metadata of the regions it used in RAM: 32 areas, each with room for both copies of a region of
1024 slots, 64 KiB each, 4 MiB per device, covering up to 128 MiB of data (`src/metadata.c`; the trailing copy in `src/metadata_trail.c`). The first read or write back that needs a region reads both
copies, one request each, on a workqueue of its own; whoever needs it meanwhile waits, `dcorr_map` included. Then
reads and write backs of the region take the CRCs from RAM, and a write back changes the leading copy there in
place before it writes the sector. The trailing copy in RAM changes only when it is written.

An area with chunks written back since the last flush is pinned until their trailing copy is written, and so is
one with chunks a discard marked, until their entries are zeroed, see [Discard](#discard). When
another region needs a place, the area used longest ago that nobody holds is dropped. When half the areas are held
or pinned, the worker syncs by itself before the next write back: a crowded flush. A suspend writes the trailing
copies and then drops every area, so that the next resume reads what the device holds, one request per region;
copies that differ after a failed sync are settled before a write back, as after a crash.

If the read of a copy fails, its metadata blocks are read one at a time. A block that failed in one copy is taken
from the other, and a rate-limited warning names each chunk read or written with one copy; the next write of that
block puts it right, once checked: after a crash in a write back the failed copy may hold the only CRC that matches
a chunk, so it is read again first, and while it fails the chunks of the block are read and compared with the copy
that reads, but those the write covers, those written back since the last flush and chunks never written, a
parity slot checked by the CRC of its lower sector. If one does not match, a leading block is not written and the write back fails, so the neighbours
wait until the block reads again or that chunk is rewritten whole; a trailing block is left and counted. Only the
64 chunks whose entries are in a block failed in both copies fail, and an area with such blocks is read again by
the next request that finds it unused. A trailing block that fails to write is counted, and its chunks go on with
the leading copy; known faults follow from that, see [TODO.md](TODO.md#integrity-and-durability).

Drawn in [A metadata area in RAM](DIAGRAMS.md#a-metadata-area-in-ram) and [A metadata block rebuilt from one
copy](DIAGRAMS.md#a-metadata-block-rebuilt-from-one-copy).

### Flushes

The device reports a write cache with FUA. An empty flush and a FUA write go to the worker, which writes back
everything dirty, waits for it, and syncs:

1. flush the lower device: the data written back is durable;
2. write the first copy of each block of the bitmap with new or cleared bits, with the next generation, and flush
   if there was any: a bit on the device means durable data;
3. complete the flushes from above: with an error if any entry has failed to write back, or a block of the bitmap
   failed to write, as a flush promises that nothing is left only in RAM; a write over an entry that failed hides it
   from this, a known fault, see [TODO.md](TODO.md#integrity-and-durability);
4. clear in the log the bits of the stripes that wait for nothing, write the trailing copies of the metadata of
   the chunks written back, the other copy of the blocks of the bitmap and the first copy of the blocks of the log
   changed, and flush if there was any, so that both copies are durable before the chunks are written back again;
   then the other copy of the blocks of the log, with FUA, see [Log of dirty stripes](#log-of-dirty-stripes).
   A sync with nothing new to write leaves the lower device alone once the flushes from above complete.

If the first flush fails, no trailing copy is written, as the data may not be on the device: the areas stay pinned
and their chunks count as written since the last flush, so none of them is written back before a sync succeeds,
and that sync writes their trailing copies. The same if the last one fails, as the trailing copies and the zeroed entries
may not be on the device then: the **pin marks** of an area go only once a last flush succeeds, and the next write back of
such a chunk, or of one whose entries wait to be zeroed, waits for a sync, which writes them again
([D52](DECISIONS.md#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds)). The areas the sync pins only to replace
tombstones by zeros are written and unpinned at once, as a band may have more data columns than the cache has areas. When the
sync of a barrier or of crowded areas fails, the worker stops: the entries it has not written back yet fail without I/O and
keep their data, and a later pass or a flush tries the lower device again. A suspend whose sync fails unpins the areas anyway,
as it drops the metadata in RAM, but keeps their pin marks in records of the metadata cache, allocated with it, one for each
area: an area read again takes the marks of its region, the same table resumed, or the next one, to which a reload hands them
as the bitmap is, holds them as its own, and a table that may write reads those areas at its resume, so that its first sync
writes their trailing copies and zeroes the entries of the chunks discarded. A table read only or shut holds them in the records
alone. A removal loses them, and says how many chunks they were. In the code: `metadata_keep_marks`,
`metadata_take_kept_locked`, `metadata_load_kept`, `metadata_unpin_synced` in `src/metadata_trail.c`.

A flush from above fails also when a write back failed since the worker took it, whatever came over the chunk meanwhile: a
write from above over an entry that failed takes it off the count of failed ones, but its data may be only in RAM when the
pass ends (`cache->erred`).

**The flush of a resume** comes before a table reads anything, at every resume, also of the same table
([D50](DECISIONS.md#d50-a-table-flushes-the-lower-device-before-it-reads-anything)). What is below may be
only in the cache of the drive: written by an earlier table before a restart of the host, or by this one before a suspend
whose sync failed. A settle that took the CRC of such data, a write back over the leading copy of its CRC, or a bit of the
log written over the newer copy of its block would leave a chunk with no CRC that accepts it, or a stripe written to
unmarked, once a loss of power took it back. After the flush all that the table reads is durable, so no later step asks.

A drive that refuses a flush may drop what it could not write and go on without it, so the flush is sent up to three
times (`CACHE_OPEN_FLUSHES`), with nothing read in between. If all are refused, the table is **shut** until its next resume:
it serves reads, also by a rebuild, under the strict rule of the stripes the log has marked, and writes nothing to the lower
device: no settle, no sector rebuilt in place, no resync, no sync at its suspend. Writes, discards, write zeroes and flushes
from above fail. `shut` of `dmsetup status` is 1, and the kernel log says it. `dmsetup suspend` and `dmsetup resume` try
again; a table shut then reads the bitmaps once more, as the drive may have dropped a copy it had read, but for one that is its
own: taken from the table before ([D27](DECISIONS.md#d27-a-reload-takes-the-bitmap-the-old-table-failed-to-write)), or left
to write, with data in RAM, by a suspend that failed. In the code: `cache_open` in `src/sync.c`, `bitmap_blocks_forget` in
`src/bitmap.c`.

A **table read only**, loaded without the right to write, writes nothing to the lower device either, as a table shut does
([D53](DECISIONS.md#d53-a-table-read-only-writes-nothing-to-the-lower-device), `cache_writes_nothing` in `src/sync.c`): it
settles nothing, gives what it rebuilds to the read alone, so each read of a damaged chunk rebuilds it again, and its suspend
does not sync. It marks the stripes of the log in RAM without the resync, and goes by the pin marks it takes over. A flush
from above goes to the lower device as it is, as the table has nothing of its own to make durable.

### Discard

The device offers discard in whole chunks (`discard_granularity` 4 KiB, no limit of its own on the length) and
never passes it down. A discard of no whole chunk completes at once; one that touches a read only range fails. The
rest goes to the worker, which waits for the write backs in flight, then, a region at a time, sets the stripes of the
chunks written in the log of dirty stripes, drops the entries of the whole chunks of the range with their data and
clears their bits, and completes the bio; the partial chunks at the ends are left as they are. The worker does it,
not `dcorr_map`, as a sync writes the blocks of the bitmap from RAM and no bit may change under it.

The mark drops what the parity entries of a stripe hold, and the delta of a member written back since the last sync may
be all that is left of its new data, if the drive lost the write: so the dirty parity entries are written back first,
and the resync rebuilds such a member from the parity, as it passes by its leading copy only ([D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only)).

The entries of the chunks of a region are dropped, their bits cleared and their stripes marked for the resync in one
hold of the lock of the cache, so a read meanwhile returns the data of the last write or zeros: between two holds it
would find neither the entry nor the bit clear, and return the data below, older than the last write.

The log comes first ([D43](DECISIONS.md#d43-discard-and-write-zeroes-with-parity), point 2): a sync may make the clear
durable before the stripe is recomputed, as that of crowded areas or of a first write back after the discard, and
after a crash only the log tells that the parity encodes the old data of a member that reads as zeros. One write of
the log covers the chunks of a region, two where their stripes lie in two blocks of it; only the stripes of chunks
written are set, and a discard over chunks never written writes nothing. If the write of the log fails, the discard
stops there and fails with an I/O error: the chunks from there on keep their data, in the cache too, and those
cleared before stay cleared. In the trace a discard of a chunk is `DiscardReq` before the log, then `Discard` in
that hold, or `DiscardFails`.

The cleared bits reach the device with the next sync, so after a crash before it the chunks may hold their old
data. Until then the bit of such a chunk is still set on the device, so its first write back, which does not
settle, syncs first, counted as a barrier; if that sync fails, the write back is given up, as for any barrier.

The old data and its CRCs stay below, and a range read only reads its chunks as written (D18), so the old data of a
discarded chunk would pass there. So the chunks whose bit was set are marked in the metadata area of their region,
which stays pinned, and the sync that makes the clear durable zeroes their entries in both copies, after the first
copies of the bitmap and the flush: no data matches them (D26). Not at the discard, as after a crash before the
sync the bit is set and the chunk must read its old data. The worker waits for the reads in flight of the chunks
first, as they may still copy the entries; a sync of crowded areas comes first if needed, and if it fails, the
chunks are not marked. A chunk never written costs nothing: its entries match no data already.

Write zeroes is offered where the device below has it, as device mapper offers it only then (D23), and is never
passed down either. Device mapper does not split it at chunks. Its partial chunks are written as zeros through the
cache, as a write would be; its whole chunks go to the worker as a discard and read as zeros once their bits are
cleared, without counting as a discard. `REQ_NOUNMAP` changes nothing. Like a write it is durable after the next
flush, and with FUA it completes after the worker has flushed. One that touches a read only range fails. Where
the device below has no write zeroes, the kernel zeroes with ordinary writes.

Drawn in [Discard and its trap](DIAGRAMS.md#discard-and-its-trap); the rules: [A discard marks its stripe, after the
log](PROTOCOL.md#a-discard-marks-its-stripe-after-the-log), [The tombstone until the parity
follows](PROTOCOL.md#the-tombstone-until-the-parity-follows).

### Synchronization

Only reads from the lower device and write backs reach the lower device, and the cache keeps them apart, the way
`dm-integrity` keeps its ranges in flight:

- A read from the lower device is put into the tree of reads of the cache before it is sent, and taken out when
  it completes. The node is in the per-bio data of the read, so this allocates nothing.
- A write back of an entry waits until no read of its chunk is in flight: a read that met it could get the data of
  one version of a sector and the CRC of another, and fail.
- New reads of the clean sectors of an entry under write back wait in `dcorr_map`, so the reads of a chunk end. Reads
  of its dirty sectors are copied from the cache.
- The rebuild reads the members of a stripe and writes the sectors rebuilt in place from the worker, once no job is
  in flight on the stripe, and no write back starts meanwhile, as only the worker starts them. A read from above of
  the chunk meanwhile gets the damaged data or the data rebuilt, each checked by its CRC.
- Jobs whose ranges of metadata blocks overlap go one at a time, as each writes those blocks from the same
  memory: a second one would change it under the first. The jobs in flight are in a tree of ranges that do not
  overlap; a job that overlaps one waits on it, and the end of one places those that waited again, without a
  worker waiting.

The cache has one spinlock, held only for a lookup and a copy of at most one chunk, never across I/O. The worker
waits for no job or no write back in flight without it, before a sync or a discard, and then takes it once: the
completion of the last job lowers the counters and sets the bit of its chunk in one hold of the lock, and the
sync must not write the bitmap before that hold ends.

The locks are annotated for the context analysis of Clang, which `deploy/vm.sh check` runs (D36): the fields of the
cache and of the metadata cache that their spinlock protects are `__guarded_by` it, the functions called with it
held are `__must_hold` it, `cache_take_entry` returns with it only when it returns an entry, and the list of the
targets of the module is guarded by its mutex. The constructors take the lock as held from its initialization on,
and the destructors are left out, as nothing else runs then. The counters a wait reads without the lock are read
through `cache_peek_*`, which the analysis skips. Not annotated: the entries of the cache and the areas of the
metadata cache, as the analysis cannot tell that the lock an entry or an area is reached through is the one its
caller holds, the bitmap of written chunks, which changes with atomic bit operations, and the log of dirty stripes,
which only the worker changes, or a suspend or a resume while the worker does not run.

The waits for events, counters and the semaphore of places in flight are no locks to lockdep, so `src/waits.h` gives
them pseudo-locks, after `dma_fence_begin_signalling()` (D36). The works of `io_wq` and the loads of the metadata
cache are sections of the map `dcorr_completion`, the worker of the cache a section of `dcorr_worker`; every wait of
the driver takes `dcorr_completion` once its spinlock is dropped, and the waits for a free entry and for a cache with
nothing dirty take `dcorr_worker` as well. Lockdep then reports a wait inside a section of its own map, as recursive
locking, and a lock held across a wait that a section takes, as a circular dependency. The waits for a metadata area
take only `dcorr_completion`: the worker may wait there for an area that others give back, and that it never waits
for one only it can free is a matter of counts (`METADATA_CROWDED`), which lockdep cannot see. A wait for a lower bio
of the driver goes through `dcorr_submit_bio_wait`, which warns when `current->bio_list` is set, as it is in
`dcorr_map`, where the bio would never be sent. A write or a read in `dcorr_map` that waits for an entry under write
back waits for the worker too, as the worker may not have sent it yet, but takes only `dcorr_completion`, see
[TODO.md](TODO.md#testing).

Drawn in [Who waits for whom](DIAGRAMS.md#who-waits-for-whom).

### Memory

Nothing on the I/O path allocates memory. The cache, with its pages, the parity pool and 256 write back jobs, the
bitmaps of stripes to resync and of stuck stripes and the scratch of the sync, 1 MiB per TiB each with 32 columns, the metadata in RAM, with its 32 areas and a scratch area
where the trailing metadata blocks are built, the bitmap, 32 MiB per TiB, and the log, a block of 4 KiB per group,
4 MiB per TiB with groups of 1 GiB, and the bitmap of the groups under guard, a bit per group, and the scratch of the rebuild, two matrices
of m × m bytes, are allocated when the target is created; the pool of the parity of new data,
8 MiB by default, when D is first set above 0, kept until the table goes. A lower read lives in the per-bio data of its bio, with the entries of its
chunk copied into it; a job holds its two bios. `dcorr_map` and the worker wait for an area to be read, or let go when
all are in use; the workers of `io_wq` never wait.

The sizes of the pools are in `src/pools.h`, which the build with the smallest pools changes (D36), and the module
gives them as read only parameters. A read in `dcorr_map` finds a metadata area only while the worker keeps fewer
areas busy than there are, so `METADATA_AREAS` must be above `METADATA_CROWDED` and that at least 1: with one area,
the smallest pools found that area left pinned after the last write back and a read waiting for it for ever.

At most 4096 lower reads and jobs are in flight per device. A bio-based device has no request queue with tags,
so `dcorr_map` and the worker wait for a place instead, which slows down the submitter as a full disk queue would.
Ordinary load never reaches the limit: 4096 of them are 16 MiB of data.

## Errors

A failed lower bio or a CRC mismatch of data is rebuilt from its stripe, see [Rebuild](#rebuild), and fails the
read with `BLK_STS_IOERR` only if it cannot be; either way it is an error, as below. A failed write back fails the
flushes until the chunk is written. An error is a strong sign that the drive is failing (D22), so each is a signal:

- **Counters** in `dmsetup status`, see [Interface](#interface): failed reads of data, sectors that match neither
  CRC (a read checks all its sectors), sectors rebuilt and reads that could not be, failed write backs, metadata blocks that fail to read, failed
  flushes of the lower device; and those of the metadata and the bitmap from before.
- **A device mapper event** at the first error since the table was created, of any kind counted, from a work
  item; `dmsetup wait` and `dmeventd` see it, and read the counters. Later errors raise none.
- **The guard of the group** where the error lies, every group for a failed flush: no deferred parity there until
  the table is replaced, see [Deferred parity](#parity) and `guarded_groups`.
- **A line in the kernel log**, naming the device as `dmsetup` does, the logical sector of a chunk of data and its
  sector of the lower device, so that the place is found without the driver too; every message that I/O can repeat is
  rate limited, 10 in 5 s for each place in the code of each device, so that a failing device neither floods the log
  nor hides the errors of another. The messages of a device are printed from process context, as the name is looked up
  under a mutex of device mapper: a failed read is logged by `lower_read_complete`, not by the completion of its bio.

## Interface

**`dcorrsetup`** (`tools/dcorrsetup.c`): `format` writes the headers, refusing a device in use, one smaller than two
groups, and one that already holds a valid superblock unless given `--force`; `--group-size` chooses the size of a
group, a power of two from `16M` to `4G`, `1G` by default; `--columns` the columns of a group, from 3 to 64, 32 by
default; `--redundancy` the share of them kept for parity, a fraction such as `0.1` or a percentage such as `10%`,
`6.25%` by default; `--interleave` the interleave unit u, from 1 to 1024, 128 by default (D45). `dump` prints the
superblock and the layout as `key=value`, `table` the line for `dmsetup`.

**The parameters of the module** in `/sys/module/dm_dcorr/parameters/` are read only and tell the sizes the build
chose: `small_pools`, `cache_entries`, `cache_jobs`, `cache_settles`, `metadata_areas`, `parity_entries`,
`max_in_flight`. A value given at load is refused.

**The table line** is `0 <capacity> dcorr <lower device> [<#opt_args> <opt_args>...]`; the length must be the
capacity in the superblock. The optional arguments go in the way of device mapper, their number, then pairs of a
name and a value, in any order, the last of one given twice taken ([D39](DECISIONS.md#d39-deferred-parity)):
`defer_parity <D>`, D of deferred parity, from 0 to m, 0 by default; `new_parity_mb <N>`, the size of the pool of
the parity of new data in MiB, from 0 to 1024, 8 by default, m pages for each stripe with deferred members; with 0
nothing is deferred. `dmsetup table` gives the lower device as major:minor, as every target does, then the optional arguments
that differ from their defaults, D as it is now, so the line it prints loads again.

**`dmsetup message <device> 0 defer_parity <D>`** sets D at run time, from 0 to m; anything else is refused with
`EINVAL`. The first D above 0, of the table or of a message, allocates the pool of the parity of new data, kept until
the table goes; a message that cannot allocate it fails with `ENOMEM` and leaves D as it was. A message that lowers D
has the stripes with more deferred members than the new D caught up first.
A table whose superblock another device of the driver uses, or with two targets on one, is refused with `EBUSY`
([D25](DECISIONS.md#d25-one-device-of-the-driver-per-format)); a reload of the same device is taken.

**The tracepoints** `dcorr:dcorr_stripe`, `dcorr:dcorr_log` and `dcorr:dcorr_table` (`src/trace.h`) give the events of
the protocol of parity and of the log, each the step of an action of the model, as `key=value` fields: the trace of
[D40](DECISIONS.md#d40-trace-validation-of-the-driver-against-the-model). `dcorr:dcorr_block` gives each write of a
copy of a block of a bitmap, its end as the driver takes note of it, and the changes of the bits of written chunks;
`dcorr:dcorr_take` the copy of each block chosen at the first resume. `dcorr:dcorr_copy` gives each read and write of
a copy of a metadata block, its end, and a block left unwritten as its copy does not read; `dcorr:dcorr_entry` the
CRCs of a chunk read or put into a copy, its data sent, read to settle it, and the end of its write back.
`dcorr_table` also has each flush of the lower device, and the suspend with the result of its sync. They are in every
build and off until turned on in tracefs, which the tests do with `--trace-dir`; a field an event does not have is -1.

**`dmsetup status`** prints 43 counters after `<start> <length> dcorr`, in this order. In the driver they are the
fields of `struct dcorr_stats` (`src/stats.h`), with the same names, but `dirty`, `failed`, `resync_pending` and
`deferred_stripes`, which are states of the cache, and `guarded_groups`, of the target; `dcorr_status` prints them:

| # | Name in the tests | What it counts |
| --- | --- | --- |
| 1 | `map_waits` | Reads that waited in `dcorr_map` for a place among the reads and jobs in flight |
| 2 | `free_waits` | Writes that waited for a free entry of the cache |
| 3 | `busy_waits` | Writes that waited for an entry under write back |
| 4 | `read_waits` | Reads of the lower device that waited for the write back of their chunk |
| 5 | `dirty` | Entries with data or parity not yet on the lower device |
| 6 | `failed` | Entries whose write back failed |
| 7 | `metadata_loads` | Metadata areas read from the lower device |
| 8 | `metadata_waits` | Waits for a metadata area to be let go, as all were in use |
| 9 | `trail_errors` | Metadata blocks of the trailing copy that failed to write, or were left as their copy did not read and a chunk there matched only it |
| 10 | `crowded_flushes` | Syncs the worker made by itself, as too many metadata areas were busy |
| 11 | `barriers` | Syncs before a write back of a chunk written back since the last flush, or of a chunk whose bit is clear while a clear is not yet synced |
| 12 | `settle_reads` | Chunks read to settle them, before a write back or after a read, as their two copies of the metadata differed |
| 13 | `settle_mismatches` | Sectors so read that matched neither copy, or did not read |
| 14 | `unwritten_reads` | Chunks read as zeros without a read of the lower device, as never written |
| 15 | `read_only_blocks` | Blocks of the bitmap invalid in both copies when the device was created |
| 16 | `single_blocks` | Blocks of the bitmap with one valid copy then, repaired by the next flush |
| 17 | `bad_superblocks` | Copies of the superblock of groups 2 and on that are invalid or differ |
| 18 | `bitmap_write_errors` | Copies of blocks of the bitmap that failed to write |
| 19 | `refused_writes` | Writes and discards refused, in a read only range or by a table shut |
| 20 | `discards` | Discards that reached the target, those covering no whole chunk among them |
| 21 | `discarded_chunks` | Whole chunks they covered, up to where one failed |
| 22 | `read_errors` | Reads of data from the lower device that failed |
| 23 | `crc_mismatches` | Sectors read from the lower device that matched neither CRC of their chunk |
| 24 | `write_errors` | Streets that failed to write back, at the leading metadata blocks or at the data, or before them, as a leading block could not be written from RAM; and leading metadata blocks where the entries of discarded chunks could not be zeroed |
| 25 | `metadata_read_errors` | Metadata blocks of a copy of the metadata that failed to read, counted at each read of the area |
| 26 | `flush_errors` | Flushes of the lower device that failed |
| 27 | `streets` | Streets of data written back: write back jobs sent, those of parity not counted |
| 28 | `stripe_ops` | Stripes whose parity a stripe operation computed and put into parity entries: the resync of stripes marked after a failure or a discard, and the catch-up |
| 29 | `stale_stripes` | Stripes left stale: a member failed its CRC or its read in a stripe operation and could not be rebuilt, or a write back of parity failed or was given up |
| 30 | `rmw_chunks` | Chunks of data written back by read-modify-write |
| 31 | `rmw_parity` | Parity entries written back by read-modify-write of the old parity |
| 32 | `parity_waits` | Times the worker waited for the parity pool |
| 33 | `resync_pending` | Stripes marked for their resync now, stuck stripes included |
| 34 | `log_writes` | Copies of blocks of the bitmap of dirty stripes written, as bits were set or cleared |
| 35 | `log_errors` | Copies of blocks of the bitmap of dirty stripes that failed to write, and blocks of it read with a copy or both invalid |
| 36 | `deferred_chunks` | Chunks of data written back with the parity of their stripe deferred |
| 37 | `defer_reads` | Chunks so written back that were read first: a member deferred already, or a chunk written back in part |
| 38 | `catch_ups` | Stripes caught up: a stripe operation computed their parity with the deferred members taken from the parity of new data |
| 39 | `new_parity_full` | Chunks written back by read-modify-write with D above 0, as the pool of the parity of new data had no free entry |
| 40 | `deferred_stripes` | Stripes with deferred members now, an entry of the pool of the parity of new data each |
| 41 | `guarded_groups` | Groups under guard now, where nothing is deferred until the table is replaced |
| 42 | `rebuilt` | Sectors of data rebuilt from the other members of their stripe and its parity, at a read, given to it, or in a stripe operation |
| 43 | `rebuild_failed` | Reads with an erasure that could not be rebuilt, and failed |
| 44 | `shut` | 1 if the lower device refused the flushes of the last resume, so that the table only reads, see [Flushes](#flushes); 0 otherwise |

The first error that any of `trail_errors`, `settle_mismatches`, `read_only_blocks`, `single_blocks`,
`bad_superblocks`, `bitmap_write_errors`, counters 22 to 26 and `log_errors` counts raises a device mapper event, see
[Errors](#errors).

**Queue limits:** the limits of the lower device are stacked through `iterate_devices`, over the range of it
the layout uses, then `io_hints` puts what the target does itself (D23): the logical block is that of the lower
device, 512 bytes or 4 KiB, larger ones refused; the physical block and the minimal I/O a chunk, 4 KiB, or larger if the lower device
has them; the optimal I/O the k interleave units of one index, k × min(u, R) chunks, which hold whole stripes, so
that a filesystem aligns its stripe width to them (D45); no alignment offset, as the layout breaks that of the lower
device; discard in
chunks, `discard_granularity` 4 KiB and `max_hw_discard_sectors` of `UINT_MAX >> 9`; write zeroes of the same
length where the lower device has it; no polling and no stable pages. The device reports a write cache with FUA.
A zoned lower device is refused by device mapper, as the target is not zoned.

## Open questions

- **Proportions.** How much data one metadata block covers: 256 KiB per block of metadata today. A larger unit
  means less overhead and fewer metadata requests, but more read amplification for small reads, and it sets the
  unit of the cache and of ECC. To be measured against the baseline.
- **ECC.** The code, how much space it takes, and how it combines with the CRC; being settled in [ECC.md](ECC.md),
  where the redundancy and the width of a stripe are chosen per device at the format (D29); the layout, the write
  hole, the metadata of parity and the cache are settled in D31 to D35, the tools against deadlocks in D36, and the
  protocol of parity and of the log in D37. What
  the reading on drive failures settled: it corrects erasures between chunks, as a drive returns an error and not damaged bits; a stripe
  is not made of neighbours, as damage comes in consecutive blocks; on an HDD its redundancy lies far from the data;
  parity is updated only from data that passed its CRC, or one error spreads over the stripe.
- **What correction does**: rebuild the data, write it back in place or elsewhere, and what it counts.
- **Writing the superblock**: when the driver writes the header and raises its generation, putting a damaged copy
  right, and growing a device, which is a feature of its own.
