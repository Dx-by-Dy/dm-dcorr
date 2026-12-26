# Optimization

What was left simple on purpose while the driver was built, to be revisited in the optimization stage with the
numbers of the baseline ([TODO.md](TODO.md#stages)). Correctness problems are in [TODO.md](TODO.md); why each
simple form was chosen is in [DECISIONS.md](DECISIONS.md). An item is kept as in `TODO.md`: a short bold
statement, the cause, what it costs, and a way to fix it if known; it is removed once done.

## Measuring

- **Benchmarks are not formalized.** `benchmarks.py` has hardcoded devices, test sets commented in and out by
  hand, and needs `pandas` and `matplotlib`. Numbers need a non-debug kernel. Done right after correction, for a first
  baseline (D41), and run again in the baseline stage, before anything here is changed.
- **Defaults are constants.** 64 MiB of cache per device, write back from 50% used down to 45%, an age of 1 s, 32
  metadata areas (4 MiB), 1024 parity entries (8 MiB), 4096 lower reads and jobs in flight, 256 write back jobs (D7, D11). The metadata areas are a count, so
  the data they cover follows R: 124 MiB in groups of 1 GiB, 14.5 MiB in groups of 16 MiB. Fix: tune them on the
  baseline, and make the ones that depend on the device parameters of the table.
- **Proportions of the metadata.** 32 KiB of data per sector of metadata. A larger unit means less overhead and
  fewer metadata requests, but more read amplification for small reads. See the open questions of
  [ARCHITECTURE.md](ARCHITECTURE.md#open-questions).

## Cache

- **Kept entries make the worker flush by itself.** By decision
  ([D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them)), in the
  models only: the data and the parity written back stay in the cache until a flush covers them, so under a stream of
  writes half the cache fills with them faster than a flush from above comes, and the worker flushes, about once for each
  32 MiB written back, up to twice the crowded flushes of today; a write over a kept entry takes a second entry. Not
  measured. Fix if the baseline asks for it: a larger cache, or kept entries counted apart from the dirty ones. Their gain to
  measure too: reads served from data nearly clean.
- **A write to a chunk under write back waits.** By decision (D7), for simplicity: a hot chunk stalls its writers
  for the length of a lower write. Fix: a second copy of the chunk, as `dm-writecache` does. A cheaper partial
  fix: a mask of the sectors under write back, so that only writes to those sectors wait.
- **A FUA write writes back the whole cache.** By decision (D7), one path of code with the flush. Fix: write back
  only the chunks of the bio, with FUA.
- **One spinlock for the whole cache.** It is held only for a lookup and a copy of at most 4 KiB, but every
  request takes it, and a read from the lower device twice, to register in the tree of reads in flight and leave
  it. Not measured. Fix: locks per range of the tree, as `dm-bufio` hashes its buffers over several trees.
- **A write back waits for reads of its chunk one entry at a time.** By decision, for simplicity: the worker waits
  for the reads in flight on one entry before it sends the next, so a slow read of one chunk delays the write back
  of the others. Fix: mark all the picked entries first and send each once its reads are done.
- **Use preallocation where possible.**

## Write back and flushes

- **A write back is two requests in a row, the first with FUA.** By decision (D10): the leading metadata blocks of a
  street are a FUA write, and its data waits for it, so every street costs the latency of two writes and a FUA; with
  [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) both copies go so at once. Fix, asked
  for by the user on 2026-12-23: the entries of a batch of streets with no FUA, one flush for all of them, then their data.
  - *Gain*, [measured](RESEARCH.md#the-price-of-d61-and-of-the-read-back-measured-2026-12-23) on an NVMe drive with a FUA of its own: such a
    write takes 3.0 to 3.8 ms there, a write and a flush of the whole cache 1.0 to 1.5, so two to three times as many write
    backs of 4 KiB, alone as with 32 under way. With 32 of 256 KiB there is none, and it may be up to 40% slower: the
    flush writes out their data too. On the HDD, with no FUA, each is a flush already: 7% less time alone, and with 32 under
    way 21% more write backs of 4 KiB and 17% more of 256 KiB.
  - *When*: small write backs, or a drive whose FUA is dear. To be learnt by a measurement as the table is loaded, or as it runs,
    not from the kind of the drive.
  - *Price*: on a drive with a FUA of its own a flush that lies then leaves the entries in the cache too, so a read of data acknowledged may
    fail after a crash (114), a limit below the level `strict` that such a drive has not today. Refused, it counts as any
    refused flush. The models have this order already, as the FUA of a drive that has none
    ([D62](DECISIONS.md#d62-a-write-with-fua-that-fails-counts-as-a-refused-flush-and-a-block-it-may-have-dropped-is-written-again)).
  - *Taken on 2026-12-24*, in the models, for every stripe at rest, with one parity as with two: [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), one flush for the pairs of all that a pass writes back, those of the parities among them, then their data with the parities. It takes half the time of D61
    ([measured](RESEARCH.md#the-price-of-a-rewrite-in-one-batch-measured-2026-12-24)). Left for this item: a stripe marked, or with a member deferred, whose pairs still go with FUA. *For a stripe marked* they could go under the same flush as all the others: a FUA would then be left to the log, a settle and a repair in place,
    and a first write back there would have a flush over its pair before its data, so that a first flush of the sync that lies would no longer make stale the entries of the chunks at rest in the same block (121). It is to be run in the models first.
- **A rewrite with two waits, the parities beside the publication.** Drawn on 2026-12-24 as the second half of [R4](../../plan/steps/K10i-sync-and-format.md#r4-a-rewrite-in-one-batch-2026-12-24), its data in one batch with its pair, and set aside with it. *Gain*, measured: on the NVMe drive the ack of one rewrite after 5.1 ms where three waits
  take 7.2, that of 32 after 7.2 for 9.1, nothing with 512 nor on the HDD. *Price*: a bit a chunk in the format; seven rules, each found by an error; one lying flush makes a whole block of entries stale, 56 chunks, and two of one sync give the old data with no error. On the order of D68, each pair before its data, it is not worked out: after
  every crash, not only one with a write lost, old data might stand under a new table, by the word of the parities alone. For the level `optimize`, if at all.
- **The bits of the log under the flush of the pairs.** Before the first write to a stripe since the last sync the bit of the stripe goes to the log, both copies with FUA, and the write back waits for them ([D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block)): a fourth wait in front of the three
  of D68, in nearly every pass of small writes at random. The bit has to be there before the data and the parities, not before the pairs, so its two copies could go with the pairs, under the same flush. *Gain*: one wait of four; not measured, as the measurements of D68 leave the log out. *What it needs*: a crash may then leave
  entries above the table in a stripe the log does not mark. Its chunks are settled as any with two CRCs in force; the entries of its parities would have to keep both CRCs there too, until the parity is written again, which now only a stripe marked has (138). *What it costs*: below `strict` one lying flush then leaves new data or parities in a stripe the log does not mark, so nothing computes its parity anew and its other chunks lose their
  protection unseen, until a scrub; today the log stands on a FUA of its own. Thought of on 2026-12-24, not in the models yet.
- **Streets are to be tuned**: the longest street, whether neighbours not yet due by age join, and the scheme
  without the queue of jobs whose metadata blocks overlap (D12).
- **Jobs of one metadata block go one at a time, so small regions write back slowly.** By decision (D12), each writes
  the leading blocks from the same memory. The write back then runs in at most as many chains as there are metadata
  blocks in the regions under write back: 16 to a region in groups of 1 GiB, 2 in groups of 16 MiB, where R is 116,
  and the metadata areas cover only 14.5 MiB there. On a slow lower device that bounds it: over `dm-delay` holding
  each write 1 s, 96 MiB past the cache took 38 s with regions of 1024 slots and 319 s with those of 116 slots
  (K3a, measured on 2026-12-05). Fix: measure on the baseline with real disks and small groups; write the leading
  blocks of the queued jobs of one block as one write, or let one job carry several streets of its block.
- **Two flushes of the lower device per flush from above.** By decision, for simplicity: the second makes the
  trailing copies durable before a chunk can be written back again. The flush from above completes after the
  first. Fix: leave the trailing copies to the next flush, with a state for chunks whose trailing copy is written
  but not yet durable; and make the moment the trailing copy is written configurable.
- **A chunk written back again before a flush forces a flush (a barrier).** By decision (D10): after a write back
  the drive may hold the old or the new version of each sector until a flush, and a second write back would make
  a third with two slots of metadata. Counted as `barriers`. Options, asked about by the user on 2026-11-15:
  - **Keep such a chunk dirty until the next flush instead of forcing one**, the choice of the user: the newer
    data waits in the cache, so the drive never holds more than the old and the new version, and the flush that
    comes anyway (from above, or of the trailing copies) settles it. Under memory pressure the worker may still
    have to flush.
  - Take the barrier only where the sectors of the two write backs overlap; the code takes it for the whole
    chunk. Helps partial writes, not full rewrites of a chunk.
  - FUA data writes, after which the trailing copy can take the new CRC at once: cheap on SSDs with power loss
    protection, slow on HDDs.
- **The settle is synchronous in the worker.** It happens only for chunks whose copies differ, after a crash or a
  failed write back, before their write back or after a read that matched only the leading copy. Fix, if it matters: settle them in the background after activation.
- **The trailing copies are written one range at a time, synchronously, in the worker.** Each range of an area is
  a request of its own. Fix: send them all, then wait, as a street does for its data.

## Metadata in RAM

- **A read of a region whose metadata is not in RAM blocks `dcorr_map`.** By decision, for simplicity: the read of
  the metadata area is waited for in `dcorr_map`, so a submitter with many requests in flight stalls for one lower
  read each time a request comes to a new region. Fix: a list of the reads waiting for an area, started by the
  end of its read.
- **When half the metadata areas are busy, the worker flushes by itself.** A write back pins its area until the
  trailing copy is written, so random writes over many regions without flushes from above cost a flush of the
  lower device every 16 regions. Counted in `dmsetup status`. Fix, if it matters: more areas, or a pin that does
  not hold the whole area.
- **A metadata area with a sector failed in both copies is read again by every request that finds it unused.** By
  decision, so that a sector that reads again is seen. On a failing device such a request then costs two reads of
  64 KiB and one read per sector of the failed copy. Fix, if it matters: read again only the failed sectors.
- **The metadata area of a region with no bit set is read from the device.** Its entries are never used. Fix:
  fill such an area with zeros without a read.

## Bitmap and format

- **The first resume reads the header of every group, one after another.** By decision (D18), the simple way: a
  request per group, about 76 KiB for groups of 1 GiB, so a seek per group on an HDD. Measured in the VM, on a
  disk in RAM and a debug kernel: 128 groups in 24 ms, 32 in 6 ms, so about 0.2 ms a group without a seek, 0.2 s
  for a TiB in groups of 1 GiB; on an HDD the seeks add around 10 ms a group, so around 10 s for a TiB, not
  measured. Fix: several reads in flight, or the bitmap of a group read when it is first needed.
- **The whole bitmap of written chunks is in RAM.** By decision (D18): 32 MiB per TiB, allocated in the
  constructor.
- **A chunk whose bit is not on the device yet still takes a barrier.** By decision on 2026-11-15, for simplicity:
  written back twice before a flush, such a chunk reads as zeros after a crash whatever its slot holds, so no
  barrier is needed. Fix: a second bitmap, of the bits on the device.
- **One discard makes every first write back sync until the next flush.** By decision (D20): the generation of
  clears is one counter for the device, so a first write back of any chunk with its bit clear, not only of a
  discarded one, syncs while a clear is not durable. Fix: the second bitmap of the item above, which tells the
  chunks whose bit is set on the device.
- **A discard waits for every write back in flight, and clears its bits one at a time.** By decision (D20), for
  simplicity. Fix: wait only for the entries of its range; clear whole words of the bitmap.
- **A discard of written chunks reads and zeroes their metadata one region at a time.** By decision (D26): the
  worker reads the area of each region with a cleared bit that is not in RAM, waiting for it, and the sync writes
  the zeroed sectors of each area one request after another; a large `fstrim` of data once written is slowed by
  it. Fix: read the areas and write the sectors with several requests in flight.
- **A discard of written chunks recomputes their stripes.** By decision (D43): it writes the log of dirty stripes
  with FUA before it clears, as a write back does, and each stripe it touched is resynced at the next flush, reading
  its other data members and writing its parity, as no delta follows a discard. Fix, if measured to matter: a delta
  from the old data to zeros where the old data is read anyway, or none for a stripe discarded whole, whose parity
  slots are cleared without I/O already.
- **The parity slots of a stripe with no data are not discarded on the lower device.** By decision (D43, point 6),
  as the discards of data are not passed down (D20): a thin or flash device below keeps m/(k + m) of the space of
  the stripes discarded whole. Fix: pass down a discard of the parity slots once the sync has made the clear of their
  bits durable, never before, as a crash before it needs their old parity.
- **The unused end of every group is lost.** By decision (D17): a group holds whole regions only, so 1 to 3.6 MiB
  of a group of a size other than 1 GiB is not used, and so is a tail of the device shorter than a header and two
  regions. Fix, if it matters: short regions.
- **The metadata of parity slots has two copies.** By decision (D33), as for data, so that one code serves both. A
  parity slot can be recomputed from the data of its stripe, so one copy may be enough. Counted on 2026-12-12: at a
  small random write 5.4 metadata blocks are written for each chunk of data, of which, by the count of the protocol,
  about two thirds are those of its m = 2 parities, see [Parity](#parity). Fix, a choice of the format of stage 2 (D46):
  one copy, with a rebuild of the parity when it fails its CRC.
- **The log of dirty stripes has a bit per stripe, cleared at the first sync it can be.** By decision (D32, D37):
  each first write back to a clean stripe costs a FUA write of the log, in the header of its group. Counted on
  2026-12-12: about 1.4 blocks of the log for each small random write, 348 to 862 MiB for 256 MiB of data; under 0.3%
  of a write in a row. A place nearer the stripes does not exist, as the members of a stripe lie across the whole
  group (D31); a place on an SSD does not matter, only the count of writes; on an HDD the header adds one seek to the
  three or four of a small write. Fixes, choices of the format of stage 2 (D46): bits left set for a while after their
  stripe is clean, as the bitmap of md does, so that a stripe written again soon costs no write of the log, for a
  longer resync after a crash (needs a load with hot places to be counted: `tools/write-cost.py` writes uniformly
  at random, `fio` has `random_distribution=zipf`); a bit per band (D31); the log taken from the leading copies of the
  metadata, which tell a member written since the last sync already (D42), for no write of the log but a read of all
  the metadata to find the stripes to resync after a crash, about 1/64 of the device for each copy; the log on a
  device of its own, as an external bitmap of md.
- **The sync finds the stripes to clear in the log by a walk under the lock of the cache.** A sync with bits set in
  the log walks the tree of the cache, up to 17,000 entries with the parity pool, and the bits set in the log,
  holding the spinlock that writes from above take. Fix, if measured to matter: a count of the entries of each
  stripe kept as they come and go, or the walk in pieces with the lock dropped between them.
- **The regions are aligned to 4 KiB only.** The header is 1 MiB and a region 8184 sectors in a group of 1 GiB, as
  the regions fill the group (D31), so a filesystem block of 4 KiB stays aligned but larger units of an SSD may not.
  Fix, if measured to matter: pad the regions, for fewer slots.
- **The metadata cache works by region, a write in a row by interleave unit.** Since D45 a row of units, k × u chunks,
  touches a region in every column, so all 32 areas of the metadata cache at c = 32, and a crowded flush comes when half
  of them are held or pinned. Counted by the first clean run (2026-12-13, 30 + 2, groups of 1 GiB, D = 0): 2 GiB written
  in a row made 277 crowded flushes, about two a row of units, and 836 loads of areas for the 576 regions it touched,
  104 MiB of metadata read and 72 MiB written; the cost in bytes, 1.13 times the data, does not show it. Fix: an area in
  RAM for the metadata of an interleave unit, or a few, which lies in u / 64 neighbouring blocks of each copy, 8 KiB at
  u = 128, so that the cache holds several rows of units; the leading copy read alone, the trailing one only where they
  differ; the crowded flush counted against the band. A cost test can pin the crowded flushes and the loads of a write
  in a row (D47). The unit and the distance of the copies are reasoned in D46. Not explained yet: a count of the
  same write by an outside review (2026-12-14) loads each of the 576 regions once, so 260 of the 836 loads measured
  are of areas evicted and needed again; a trace of one write in a row would tell which.
- **A region holds at most 1024 slots.** By decision on 2026-12-01 (D31): the format takes the largest region that
  fits up to that bound, which is the size of a metadata area in RAM today, 64 KiB a copy. A larger region
  puts the trailing copy of its metadata farther from the leading one, but takes more RAM per area, and reads more
  metadata at the first access of a region and while a block failed in both copies; a smaller one the reverse. Fix:
  choose the bound on the baseline, by the RAM, the delay of the first read of a region and the metadata read, for
  example with 1024, 2048 and 4096 slots. The bound gives the regions of a column: at 1 GiB with c = 32 a column of
  32 MiB takes at least 8 regions of 1024 slots, 7 would need 1133; with 2048, 4 regions of 1984. With the number of
  columns it also decides whether a region holds whole interleave units (D46).

## CRC

- **Use the Crypto API to speed up CRC64.**
- **The seed adds a CRC over 8 bytes per sector** (D19); to be measured in the baseline stage.
- **The CRC function itself is to be chosen again**, against its cost measured in the baseline and the detection
  the threat model asks for (D13); the format may still change until the release (D30). In stage 2 (D46).
- **A CRC is linear, so a rebuild may take wrong data by structure, not by chance** (D44, the CRC is linear): a
  wrong value passes when its difference from the right one has a zero CRC, the same on every device, as the salt
  and the place do not change that; sectors that end with a CRC-64/ECMA of their own bytes have it for certain. Ideas
  of an outside review on 2026-12-12, for the choice of the CRC: a polynomial of 64 bits drawn at random for each
  device and kept in the superblock, so that a fixed difference passes with a chance of about 2⁻⁵² on any device and
  no data is wrong for all of them (hashing by an LFSR, Krawczyk); or a hash of 64 bits that is not linear, with the
  salt as its seed, as `xxh64` of the kernel, with no such bound proven but no structure of the CRC either. Fix: weigh
  them against CRC64 with the cost measured at the baseline.
- **The order of the choice** (2026-12-25). The chance is what is given, 10⁻¹⁵ a chunk rebuilt; from it b ≥ 53 + log₂ T bits, T the values tried for a sector (8 T × 2⁻ᵇ, [D67](DECISIONS.md#d67-a-rebuild-tries-each-discarded-member-both-ways)): 53 bits for one, 60 for a hundred, 64 for 2,305. So first what an entry has to hold and how many tries are left, after 91 and 164
  (a third CRC, a digest of the stripe, below); then whether the chance has to hold with one copy of the metadata left or with two; then the function, by its speed on the kernels of the users, not linear or with a second check that is not, and by what it promises for small errors, where a CRC finds every burst up to its width and a hash finds it by chance; then the widths of the new CRC,
  of the one before, of the digest and of the blocks of metadata, each from its own chance; last what fits a block of entries, as the widths go in steps: 56 chunks a block today.
- **What a CRC that passes by chance does, and how to keep it small** (the user, 2026-12-25; to look at with the choice of the function, not worked out). So far only the chance is counted ([D67](DECISIONS.md#d67-a-rebuild-tries-each-discarded-member-both-ways)), not what follows. Reasoned, to be checked:
  - At a read, one sector of wrong data with no error. At a rebuild more, as the value is written in place too ([D42](DECISIONS.md#d42-the-rebuild-at-a-read), point 5): it stays, the parity no longer fits it, and the next stripe operation computes the parity from it, so the last trace of the right data goes; a difference added to that parity
    instead leaves the other members of the stripe without protection at that offset.
  - In metadata one block is much more than one sector: a block of entries has the CRCs of 56 chunks, a block of the bitmap of written chunks tells of 77 MiB of slots whether they are zeros and which of their CRCs are in force ([D64](DECISIONS.md#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header)), a block of the log of 32,512 stripes whether they need a resync.
  - Ways to weigh, each simple: where more parities read than there are unknowns, a rebuilt value is taken only if all of them give it, which checks the whole sector and not 64 bits of it, and closes the linear CRC (34) there too; one choice of unknowns for all eight sectors of a chunk, so that a wrong one has eight CRCs to pass; a value found only by a late try
    given to the read but not written in place, counted and named in the kernel log; the most likely tries first, and a bound on them; a wider CRC for the blocks of metadata, where it costs nothing, and their two copies compared where both read.
  - **Something else in the trailing copy** (the user, the same day), so that a value has two checks to pass while both copies read. Another salt or place mixed in does nothing with a linear CRC: a difference it does not see is unseen with any salt (run); it takes another polynomial, a hash that is not linear, or the other half of a wider one, counted once.
    What it gives: a chunk with one value a sector passes by chance with 4 × 10⁻¹⁹ at 64 bits, 2 × 10⁻³⁸ at twice that; and 48 bits in each copy make 96 between them, 10⁻²⁸, where 48 alone hold no rebuild (3 × 10⁻¹⁴), which would make room in the entry for the CRC before and for what 91 may need. The most for the CRC before, which is short by [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it): 16 bits pass
    1 chunk in 8,000, so other 16 bits of the same CRC in the trailing copy make it 1 in 5 × 10⁸, for nothing. A drive that keeps two equal blocks once (REQUIREMENTS) would keep both too.
    What it costs: a copy lost is no longer made anew from the other, as its CRCs are of the data: 56 chunks to be read, or both halves in RAM; with one copy left the chance is that of one. And two things rest on the copies being the same today, a block that lands on its other copy (99) and the repair of one by the next write, so the models of the copies and the slice have to see it.
- **A tree of CRCs, as a tree of hashes, with a function that is changed by a difference** (the user, 2026-12-25; to look at with the format, not worked out). Changed so: a sum or an XOR over the children of a mix, not linear, of the place and the CRC; the old one taken out, the new one put in, the others not read. A plain XOR of the CRCs will not do, as the same change of two chunks cancels (155). Reasoned:
  - *Up the levels*, sector, chunk, block of entries, block of the header: a parent over CRCs sees a CRC that is old or damaged, not data whose CRC matches by chance, as that CRC is the same; and a CRC of a chunk of the same function follows from those of its sectors, so it tells nothing new. What such a tree is for, a stale block of metadata told by its parent, is there: the table of generations
    ([D59](DECISIONS.md#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks), [D64](DECISIONS.md#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header)), 4 bytes a block, published in one write. A digest in its place would be longer, and every level would need the version before beside it over a crash, as the pair of D61 has.
  - *Across a stripe*, the part worth most: the entry of a parity has a digest of the CRCs of the chunks it encodes, brought up to date by the same difference as the parity. Then a crash leaves no doubt which version of each chunk a parity is of: a rebuild in a stripe marked has one try in place of every other chunk as an unknown ([D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), point 9), so fewer chances for a wrong value;
    a resync after a crash can tell from the metadata alone which stripes marked have a parity of their data as it is, and leave these out; and the scrub sees a parity gone stale without reading the stripe. To see with what is left of 91 and with 164, where the question is whose version a parity gives, though the digest does not say by itself whether that version may still be given. The price is about 8 bytes for each version of a parity chunk.
    For the first parity it is there already, as long as the CRC is linear: the CRC of an XOR is the XOR of the CRCs (run), so its entry and those of the chunks tell whether they are of one stripe. Not for the others, and gone with a function that is not linear.
  - *One root of all*, 16 bytes a device: kept anywhere outside the drive it finds a drive that has gone back as a whole, which nothing finds today. For that alone the last generation published is enough, with no tree.

## Parity

- **A sequential write never fills a stripe.** By the layout (D31): the logical chunks of a group run down one column,
  so the members of a stripe lie a column apart, 32 MiB in a group of 1 GiB with 32 columns, more than the cache
  gathers, and each chunk goes by read-modify-write. Counted on 2026-12-12 by `tools/write-cost.py`
  ([DEPLOY.md](DEPLOY.md#counting-what-a-write-costs)), debug kernel, 2 GiB in a row with requests of 1 MiB, written
  below for each byte from above:

  | | first write | rewrite | a flush every 16 MiB |
  | --- | --- | --- | --- |
  | 30 + 2, 1 GiB, D = 0 or m | 3.11 | 3.10 | 3.12 |
  | 30 + 2, 32 MiB, D = 0 | 1.58 | 1.56 | 1.22 |
  | 30 + 2, 32 MiB, D = m | 1.73 | 1.72 | 1.73 |
  | 4 + 2, 1 GiB or 32 MiB, D = 0 or m | 2.95 to 3.12 | 2.95 to 3.12 | 3.03 to 3.12 |

  Of 6369 MiB below at 30 + 2 in groups of 1 GiB, 2048 are data, 4096 parity, 220 metadata, 4 the log and 1 the
  bitmap of written chunks: m parities for each chunk. Only where a column fits the parity pool, 240 stripes at 30 + 2
  in groups of 32 MiB, do the deltas gather, and then only between two syncs: without flushes from above the syncs
  come from the barriers of the write back, 532 for 2 GiB, one every 3.8 MiB, each writing the parity entries out;
  with a flush every 16 MiB there are none. The paper reckoned 5 to 6 times at 1 GiB, 1.2 and a little over 2 at 32 MiB.
  Fix, chosen: the logical chunks interleaved by stripes (D45), counted on paper at about 1.3 times at 30 + 2 and 1.55
  at 4 + 2, and about 1.1 at 30 + 2 with the stripe cache of D35, decided after it. Counted again on 2026-12-13 with
  D45 in the code, u = 128, likewise (before → after):

  | | first write | rewrite | a flush every 16 MiB |
  | --- | --- | --- | --- |
  | 30 + 2, 1 GiB, D = 0 | 3.11 → 1.13 | 3.10 → 1.12 | 3.12 → 1.17 |
  | 30 + 2, 1 GiB, D = m | 3.11 → 1.73 | 3.11 → 1.72 | 3.12 → 1.73 |
  | 30 + 2, 32 MiB, D = 0 | 1.58 → 1.11 | 1.56 → 1.13 | 1.22 → 1.16 |
  | 30 + 2, 32 MiB, D = m | 1.73 → 1.73 | 1.72 → 1.72 | 1.73 → 1.73 |
  | 4 + 2, 1 GiB, D = 0 | 3.12 → 1.64 | 3.12 → 1.66 | 3.12 → 1.61 |
  | 4 + 2, 1 GiB, D = m | 3.12 → 2.08 | 3.12 → 2.07 | 3.12 → 2.08 |
  | 4 + 2, 32 MiB, D = 0 | 3.10 → 1.61 | 3.10 → 1.68 | 3.10 → 1.58 |
  | 4 + 2, 32 MiB, D = m | 3.00 → 2.07 | 2.95 → 2.07 | 3.03 → 2.07 |

  With u = 1024, a unit of the whole region, 30 + 2 and 4 + 2 in groups of 1 GiB at D = 0 stay at 3.11 in a row, as
  before D45. At D = m the reads fall too, at 30 + 2 in groups of 1 GiB from 51 to 18 GiB at a rewrite. Small random
  writes do not change. 30 + 2 at D = 0 comes below the paper's 1.3, near its 1.1 with the stripe cache: 178 MiB of
  parity, where full stripes would write 137. 4 + 2 at D = 0 comes near its 1.55: 1179 MiB of parity against 1024. At
  D = m both stay higher, as each parity is written back once for every 3 members of its stripe at 30 + 2 (1366 MiB)
  and every 2 at 4 + 2 (2048 MiB), see the item below. The stripe cache waits for more counts (the user, 2026-12-13):
  at 30 + 2 the write in a row is near what the paper gave with it.

  Counted first with the worker gathering a run of a column over its region, 4 + 2 at D = 0 gained nothing: every
  chunk still wrote both parities by read-modify-write (`rmw_parity` 1048064 for 524288 chunks, `parity_waits` 1951
  against 31 at 30 + 2). The next units of a column are its neighbours, so a gather took 8192 / k stripes of one
  column at once, the chunks dirty when the write back starts at half the cache, and where those are more than the
  512 stripes of the pool at m = 2, the pool filled with the delta of one member each. Counted at 1 GiB in a row:
  8 + 2 3.09 times, 20 + 2 2.00, 30 + 2 1.31. Fixed on 2026-12-13: a gather of data stays inside its interleave unit
  (D45); the table above is counted with the fix.
- **A small random write moves 10 to 15 times its data.** Counted on 2026-12-12 likewise, 256 MiB in writes of 4 KiB at
  queue depth 16 over 2 GiB: 11.2 to 15.2 times at a first write, 9.7 to 11.9 at a rewrite. At 30 + 2 in groups of 1
  GiB, a first write: 256 MiB of data, 505 of parity, 1371 of metadata, 348 of the log, 384 of the bitmap of written
  chunks; about 11 writes and 4 flushes below for each write from above. Two thirds of the metadata are, by the count of
  the protocol, that of parity, two copies for each of the m parities (D33), see [Bitmap and
  format](#bitmap-and-format); the log and the bitmap are a FUA write of a block in the header of the group for each
  first write back to a clean stripe or chunk. A single write of 4 KiB costs 15 to 19 writes below and 10 to 12 flushes.
  Fix: the copies of the metadata of parity, the unit of the log and how long its bits stay set, and its place, all
  choices of the format of stage 2 (D46).
- **The code is computed byte by byte through a table** (`gf_mul_add`). Fix: vector instructions, as the RAID 6 library
  of the kernel has for its own code, if they fit our coefficients (D38), with the table where there are none.
- **Every flush writes the parity entries back.** By decision of the user on 2026-12-03, for now: the protocol of
  D37 needs it only for the log, and the deltas of many flushes could gather in one read-modify-write of each parity.
  Fix: leave the parity entries to age and to the pressure on their pool, once the log covers them.
- **The deltas of a parity entry are added under the lock of the cache.** A XOR of 4 KiB for each parity member, in
  the completion of the last write of data of its stripe; not measured. Fix: swap the pages of the entry instead,
  or add them outside the lock.
- **A write in a row at D = m catches each stripe up once for every D + 1 members.** A stripe holds at most D
  deferred members (D39), so in a row its first D members are deferred, the next goes with the catch-up of the stripe,
  a stripe operation that writes the m parities, and so on: ⌈k / (D + 1)⌉ catch-ups of each stripe, 10 at 30 + 2 and
  2 at 4 + 2, where one would do. Counted on 2026-12-13 by `tools/write-cost.py`: 1.73 times its data at 30 + 2 and
  2.07 at 4 + 2, against 1.13 and 1.64 at D = 0, the catch-ups reading 9.3 GiB below for 2 GiB written at 30 + 2;
  `test_a_write_in_a_row_with_d_equal_to_m_catches_up_once_for_every_d_plus_1_members` keeps the count (D47). Fix: a
  stripe being written in a row, its next members dirty in the cache, caught up once with them, as a stripe operation
  takes the members it has in the cache; or the catch-up of a stripe left to age while its members still come.
- **A stripe operation reads every data member.** The resync of a marked stripe reads k − 1 chunks besides its own, even
  when its members are dirty in the cache. Counted on 2026-12-12 at D = m, 30 + 2, groups of 1 GiB, 2 GiB in a row: 288
  thousand catch-ups by a stripe operation for 524 thousand chunks, 20 GiB read below at a first write and 50 GiB at a
  rewrite, against 4 and 6 GiB at D = 0. Fix: take them from there, as the stripe cache of D35 would have; postponed
  with it (D39).
- **A stripe operation goes through a metadata area for each member.** Its members lie in c regions, and the
  metadata cache holds 32 areas, as many as the members at 30 + 2: a stripe operation evicts the areas of the write
  backs, and with c = 64 the areas of one batch of stripes do not fit, so the next batch of neighbouring stripes
  reads them again. Counted on 2026-12-12 at D = m, 30 + 2: 256 MiB of random rewrites of 4 KiB loaded metadata
  areas 1.67 million times in groups of 1 GiB, against 84 thousand at D = 0, and read 210 GiB below in 26 minutes
  against 7. Fix: size the metadata cache by c, measured at the baseline.
- **A flush recomputes every marked stripe.** After a discard of free space, as `fstrim` does, the next flush reads
  k − 1 members of each stripe with data left, all in the flush. The user's idea of 2026-12-03, after the baseline: a
  worker of its own that resyncs in the background when the device is idle, the flush taking only what is left.
- **A rebuild tries every choice of the parities, with no bound.** By decision of the user on 2026-12-11: a sector
  whose value the first choice of n parities not lost gives is rejected by its CRC is solved again with the next
  choice, up to C(g, n) of them for g parities not lost, so that a stale parity that passes its CRC does not hide the
  right value; C(16, 8) is 12870 for each sector, and the format allows m up to 63. Counted by an outside review on
  2026-12-12 and checked: the most the format allows is C(46, 18), about 2.8 × 10¹², at 18 + 46, far beyond what the
  worker can solve in time. Each distinct value tried passes a wrong CRC with a chance of 2⁻⁶⁴ (D44, the CRC is
  linear), so T values for each sector give at most 8T × 2⁻⁶⁴ for a chunk: 2.2 × 10⁻¹⁸ at m = 2, with at most 5 values
  for each sector over the four tries of D44, 5.6 × 10⁻¹⁵ at 12870, 1.2 × 10⁻⁶ at C(46, 18). For a risk of 10⁻¹⁵ for
  each rebuild of a chunk the CRC64 allows up to 2305 values for each sector; 12870 would need 67 bits of check. Fix,
  with the numbers of the baseline: a bound, about 2000 values for each sector, needed for the time anyway, or a mode
  of the driver that sets it; such places may gather into modes of work, with the idea
  of turning parity or CRCs off, see [TODO.md](TODO.md#device-mapper-integration).
- **How many values a rebuild tries speaks for narrower stripes.** The user's note of 2026-12-23, to be counted again when the driver takes the search over the
  discarded members ([D67](DECISIONS.md#d67-a-rebuild-tries-each-discarded-member-both-ways)). Each member that may be zeros or its old data in the parity doubles the values, and a stripe
  has at most one fewer of them than it has data members: at most 28 values a sector at 4 + 2 and 704 at 8 + 2; at 30 + 2 only a bound ends it. The bound is counted and measured
  there too, by the width of the CRC as it is then, of 64 bits or fewer. Against narrow stripes stands the room for parity: a third of the device at 4 + 2, a fifth at 8 + 2, a sixteenth
  at 30 + 2.
- **A tombstone is replaced by zeros after every resync, by a stripe operation or of a stripe with no data left.**
  By decision of the user on 2026-12-11 (D44): the next sync writes the entries of the discarded members of the stripe
  again, in the metadata areas of their columns, up to k − 1 of them for each stripe recomputed after a large discard.
  Measured on 2026-12-11 in the development VM, debug kernel, 30 + 2, groups of 1 GiB: 1858 MiB written and flushed,
  then a discard of the whole device and a flush. Before the tombstone, 1272 writes of 66 MiB below in 0.75 s, both
  copies of the entries once; with it, 2168 writes of 120 MiB in 2.28 s, as most stripes are left partly cleared by
  the syncs of crowded areas during the discard (29 of them), get the tombstone, and get zeros once they have no data
  left. The hold of the lock of each part of a discard, one region of a group (K10c), was 0.31 to 0.75 ms at most and
  42 to 45 ms in all for the 480 parts of that discard. Fix, if the baseline shows it matters: leave the tombstones of
  a stripe with no data left, where a rebuild never needs them, or replace them only when their metadata block is
  written anyway.
- **Stuck stripes are skipped one by one.** The resync of a flush scans the bitmap of marked stripes and passes over
  each stuck one; with many, as on a failing drive, each flush pays for them. Fix, if it shows: a list or a cursor of
  the stripes that may be tried, or a third bitmap; the user's note of 2026-12-03 that this may be optimized later.

## Kinds of drives

By decision of the user on 2026-12-03, from a discussion of HDDs and SSDs; to be weighed with the numbers of the
baseline on both kinds. How the driver learns the kind of a drive is in [TODO.md](TODO.md#kinds-of-drives).

- **The write back ignores the kind of drive.** On an HDD a write back costs seeks to the data, its metadata block,
  the parity regions and theirs, and each street a FUA write, costly without protection against a power loss; on
  an SSD reads are cheap and parallel, and every small write of metadata adds to the wear of the flash. Fixes: on an
  HDD, write back in the order of the LBA, gather longer before it, and group the FUA writes; on an SSD, a deeper
  queue (`CACHE_JOBS`, `MAX_IN_FLIGHT`) and larger writes of metadata.
- **A stripe operation always takes the same path.** A delta costs 1 + m reads, a read of the whole stripe k − 1:
  the delta is the better one on an HDD nearly always, a read of the stripe may be on an SSD when many members of
  it are dirty. Fix: choose by a count, as md raid5 does between rmw and rcw, with the kind of drive in it.
- **The members of a stripe may be written together.** On an SSD what is written together may land in one page or
  superpage and be lost with it ([RESEARCH.md](RESEARCH.md#what-the-failures-mean-for-this-driver), point 12). The parity
  follows its data by age, or when its pool runs short, but at a flush right after it. No paper read gives how far apart
  they must be, the drive may move them later, and whether it helps cannot be measured on an ordinary drive, only how
  far apart they are written, which the correction stage counts. Counted on 2026-12-12 by `tools/write-cost.py`, from a
  data member to the last parity of its stripe, the median: in a row 17 to 145 ms and 4 to 11 MiB written below between
  them at D = 0, 45 to 615 ms and 3 to 15 MiB at D = m; small random writes 1.5 to 2.1 s and 10 to 15 MiB at D = 0, 3.7
  to 12.6 s and 20 to 30 MiB at D = m; nearly always a flush between them. About 1% of the members at D = m have the
  parity of their stripe written 1 to 4 ms before them, by the stripe operation of a catch-up. Counted again on
  2026-12-13 with D45 in the code (u = 128): in a row 25 to 419 ms and 5 to 14 MiB at D = 0, the parity now waiting
  for its stripe to fill (at 30 + 2 in groups of 1 GiB the median rose from 20 to 379 ms, p90 from 153 to 776 ms),
  17 to 62 ms and 1.6 to 3.1 MiB at D = m, where with a flush every 16 MiB 0.1% of the members have the parity of
  their stripe written about 1 ms before them; small random writes as before. By decision of the user
  on 2026-12-10, moved here from that stage, as neither the format nor the protocol depends on it. Fix: first, no parity
  written at every flush, see [Parity](#parity), which sets them apart by itself; then, if it is still needed, a
  scheduler that keeps the members of a stripe apart; filler written between them, which wears the drive, for a few
  critical places if at all. An outside review of 2026-12-13, on a model of an FTL it assumed (pages of 16 KiB of four
  chunks, pages dealt round over 16 dies): a whole stripe is no worse than read-modify-write by itself, the order of
  the streets is what matters. Since D45 a street holds at most one member of each stripe, so its members land on
  different pages; but streets of 128 chunks, one per column in a row, are 32 pages apart, and 32 pages over 16 dies
  put every member of the stripe on the same die; a street of another band between them, 33 pages, leaves at most
  two on a die. A read-modify-write writes the chunk and its m parities close in time, maybe in one page: losing that
  page loses one member and both parities at m = 2, which no rebuild undoes. Its advice: the parity computed at once,
  ready streets of different bands interleaved, no flush held back, no filler. What would decide it: from the trace
  of the lower device, the shortest window in bytes and in time that holds m + 1 members of a stripe, parity
  included, a measure for `tools/write-cost.py`; and on an SSD whose physical addresses the host sees (open-channel,
  [RESEARCH.md](RESEARCH.md#claimed-by-an-outside-review-to-be-checked)) the most members of a stripe on each unit of
  the flash, before and after garbage collection; power cut at each step of a sync on an ordinary SSD, the image
  compared with a log of the versions written. None of the papers read gives how likely members written within
  milliseconds share a page, a block or a die.
- **Whether G / c suits the bad sectors of an HDD is not measured.** The members of a stripe lie about 32 MiB apart
  in a group of 1 GiB (D31); the papers read give bursts and neighbours, not how often three errors fall at
  multiples of that distance. An outside review of 2026-12-13 read in them: a neighbouring error within 10 MB with a
  chance of about 0.5 for most models with 2 to 10 latent errors (Bairavasundaram, SIGMETRICS'07, 5.4.2), 90 to 98%
  of the bursts one sector long with a heavy tail and peaks of the nearest neighbour near 10³ and 10⁵ sectors for
  one model (Schroeder, FAST'10, 3.1 to 3.2), and regular defects on neighbouring tracks (a paper we have not read,
  [RESEARCH.md](RESEARCH.md#claimed-by-an-outside-review-to-be-checked)); its readings of the first two to check
  against ours. What would decide it: maps of the LBAs that failed to read or to match, by model and zone, before
  any repair, with the layout of D31 laid over them, counting by stripe and offset where e + p > m, e the members
  lost and p the parities, and apart where both copies of a CRC go; if triples at multiples of the distance are
  common, unequal steps inside a group, as a permutation of the columns keeps the same set of LBAs.
- **Discards go down whatever the drive.** They help the FTL of an SSD and cost a request on an HDD for nothing,
  unless it is a thin device. Fix: send them down only where the lower device gains from them.
