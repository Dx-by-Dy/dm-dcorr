# Research

What the decisions in [DECISIONS.md](DECISIONS.md) are based on: how others solved the same problems, what it
costs, and what follows for this driver. The decisions live in `DECISIONS.md`, the driver as it is in
[ARCHITECTURE.md](ARCHITECTURE.md); this file holds the reading.

Unless said otherwise, the findings come from reading the sources of Linux v7.2. Nothing here was run or
measured, so there are no performance numbers of our own.

## Caches and integrity in device mapper

Read on 2026-11-11, to answer the open points of the cache, decided as [D4](DECISIONS.md#d4-a-write-back-cache-of-our-own-in-ram).

Sources: [`dm-writecache.c`][wc] and [its documentation][wc-doc], [`dm-integrity.c`][int] and
[its documentation][int-doc], [`dm-bufio.c`][buf] and [`dm-bufio.h`][buf-h], [`dm-ebs-target.c`][ebs].

### Comparison

| Question | `dm-writecache` | `dm-integrity` | `dm-bufio` |
| --- | --- | --- | --- |
| Unit | A block up to a page, 4 KiB recommended | A block of 512 B to 4 KiB | Any multiple of 512 B, [9 sectors too][buf-size] |
| Size | The whole cache device, entries allocated up front | A journal on disk, [up to 64 MiB by default][int-jsize], and its copy in RAM | One limit for all clients, [2% of RAM by default][buf-limit] |
| When it writes | [Starts at 50% used, stops at 45%][wc-wm]; optionally by age | Journal commit [on a flush, a timer of 10 s or when filling up][int-commit]; [copy to the final place][int-writer] when 50% full | On an explicit call, [when dirty buffers outnumber clean ones three to one][buf-wm], [under memory pressure][buf-shrink] |
| Aggregation | [Neighbours, up to 256 blocks in a request][wc-neighbours] | [Neighbours inside one journal section][int-merge] | [One bio per buffer][buf-bio], merging left to the block layer |
| Structure | Its own: a tree by sector, an LRU, one mutex | [A journal of its own for data][int-copy], `dm-bufio` [for tags][int-tag] | |
| Reads | [Clean data is not kept][wc-read]; only blocks not yet written back are served | Clean data is not kept; [recent blocks come from the journal in RAM][int-jread] | Everything is kept; [a block is read whole and synchronously][buf-read] |
| Failed write | [One error for the device][wc-err]: writes and flushes fail, reads go on, [the data stays in the cache][wc-keep], no retry | [One error for the device][int-err]: [everything fails, reads too][int-fail] | No retry: [the buffer is marked clean before the write][buf-clean], [freed on release][buf-release]; [one error per client, reported once][buf-async] |
| Crash | [Write to a new place][wc-copy], [commit through a counter in the superblock][wc-commit], [what is not committed is dropped][wc-resume] | Journal with a commit id in each sector, a bitmap, or nothing | Not its task |

### Trade-offs

- **`dm-writecache`** is safe thanks to its persistent medium: [a flush stops at the cache][wc-flush] and never
  reaches the origin. A cache in RAM does not have this. Its pmem mode is the closest to us in shape: it copies
  the data of the bio, completes it at once, and [waits for a free entry in `map`][wc-wait].
- **`dm-integrity` with a journal** is atomic, but its documentation says write throughput drops by half.
- **`dm-integrity` with a bitmap** writes once. [A bit is set and written with FUA before the first write to a
  region][int-bit], one bit covers 16 MiB by default, and [clearing the bits every 10 s stops all I/O][int-bitflush].
  After a crash the tags of dirty regions are recalculated, so damage in them is not detected, and
  [reads there are not checked until then][int-skip].
- **`dm-integrity` and errors.** [A read error during that recalculation fails the whole device][int-recalc]. A
  failed read of a tag buffer fails the bios it covers: 8 MiB of data with the default buffer and 4-byte tags.
  A CRC mismatch [fails only its bio][int-recheck], which is what we want.
- **`dm-bufio`** is made for metadata. [`dm_bufio_read` and `dm_bufio_new` refuse to run from `map`][buf-map], and
  [a thread may hold only one buffer][buf-hold] outside the reserved ones. `dm-ebs` passes data through it, but
  [writes the dirty buffers before completing each batch][ebs-write], so it defers nothing.

### What follows for this driver

- **Structure.** A structure of our own in the shape of the pmem mode of `dm-writecache`, without `dm-bufio`, so
  that write back stays under our control. See [Cache](ARCHITECTURE.md#cache).
- **Flush.** Unlike `dm-writecache`, a flush has to reach the lower device, so `fsync` waits for the write back of
  everything dirty before it.
- **Reads.** Only dirty data is served from the cache for now, as in both analogues.
- **Waiting.** The rule "all waiting happens in `dcorr_map`" of [I/O path](ARCHITECTURE.md#io-path) needs one
  limit: `dcorr_map` may wait for a free page, but never for a lower bio of its own, which
  [stays on `current->bio_list` until `map` returns][int-sleep]. Both modules give flushes to a worker of their own.

## A write cut short by a crash: two CRCs

Discussed on 2026-11-11, for point 3 of the [contract](ARCHITECTURE.md#contract-with-the-layer-above) and the
options of [D5](DECISIONS.md#d5-a-write-cut-short-by-a-crash-two-crcs). The metadata holds the old and the new CRC of each sector and is made
durable before the data; a read accepts either. A drive is atomic per sector, so after a crash each sector
holds its old or its new contents, and one of the two matches.

Why it fits: there is no blind spot as with a bitmap, no double write as with a journal, and it fits the format,
as 8 pairs take 128 of the 512 bytes of a metadata sector.

What it requires, all still open:

1. **Order against one request.** Metadata has to be durable before the data: a FUA write of the metadata, wait,
   then the data. With 8 data sectors and 1 of metadata, the first step is a row of scattered 512-byte writes, so
   a street can no longer be one request, as [On-disk format](ARCHITECTURE.md#on-disk-format) assumed. A larger
   metadata block per street would give two sequential requests. This raises the weight of the proportions question.
2. **The old CRCs have to be known.** A write back of a chunk needs its old metadata: a read, unless metadata is
   kept in RAM.
3. **Which CRC is current on the next overwrite.** After a completed write the new one is. After a crash a chunk
   that was in flight is ambiguous, and writing `{new, newer}` over data that is still old would break on a second
   crash. Such chunks need one read of the data to settle it. They could be told apart by an epoch in the
   metadata, raised at each unclean start.
4. **Lost writes.** The old CRC stays valid until the next overwrite, so a write the drive dropped passes as the
   old contents. Lost writes are an open threat in the [threat model](ARCHITECTURE.md#threat-model). Rewriting the
   metadata with a single CRC once the data is durable closes it, at the cost of one more write.
5. **The CRC unit is limited by what the drive writes atomically.** A CRC over 4 KiB does not work on a drive
   atomic per 512 bytes, as a torn block matches neither CRC.
6. **ECC.** It needs the old and the new redundancy, or a scheme of its own. Due before correction.

Revised on 2026-11-14, an idea of the user: the two CRCs are not a pair in one entry but the two copies of the
metadata, the leading one in the region and the trailing one in the next. The leading copy gets the new CRC
before the data, the trailing copy keeps the old one until a flush makes the new data durable, and is written
then. The entry stays 64 bytes. In the steady state both copies are equal, so the copy still guards against a
lost metadata sector, point 3 needs no record of which CRC is current, and point 4 is closed once the trailing
copy is written. A crash in the window together with a lost sector of the other copy is not covered.

A trap found on the way, which holds for a pair in one entry too: a completed write is not durable until a
flush. A chunk written back twice between two flushes may hold any of three versions after a crash, with two
slots, so the second write back needs a flush first.

Point 3 in the end: a chunk whose copies differ is read before its next write back, which is enough without an
epoch, as in the steady state they are equal. The read is valid only for data that is durable, so it comes
after the flush that a chunk written back since the last one waits for anyway. Point 1: the leading copy is a
FUA write of one sector per write back, and the data waits for it, two requests in a row; streets will make the
first a range of the metadata area.

## A failed write back: a reserved area

**Rejected on 2026-11-15**, agreed with the user, after the [reading on drive failures](#drive-failures): by the
time a write error reaches the host the spare of the drive is gone, and an LBA says nothing about the place on
flash. Kept for the reasoning.

Discussed on 2026-11-11, an idea of the user, not decided. A small area is set aside in advance. A write back that
failed goes to a slot there, and a table redirects later reads and writes of that chunk. The device keeps working
when partly damaged, with warnings, and past some point only writes that matter for the filesystem are accepted.

It is feasible, and has been done:

- **Drives** relocate sectors in firmware, so an error that reaches the host on a write suggests that this
  is exhausted or that the region is in a bad way.
- **`dm-bbr`**, from the EVMS project, did exactly this: [the patch][bbr-patch] kept a table of bad and replacement
  sectors with a signature and a CRC on disk, looked up through a binary tree, and was meant for when the
  drive's own relocation is exhausted. It was [posted to dm-devel in 2007][bbr-list]; there is no `dm-bbr.c` or
  mention of it in `drivers/md` of v7.2. We know it from search results and the patch header, not from a full reading.
- **md** has a [bad block log][md-doc], which records but does not relocate. Its [`narrow_write_error`][raid1-narrow]
  retries a failed write block by block to find what is really bad, and we need the same.

What it takes:

- **A superblock**, for where the area is. The capacity shrinks, and the layout in the tests changes.
- **Narrowing.** A failed bio over a street says nothing about which chunk is bad, so each chunk is retried alone.
- **A slot holds a whole chunk with its metadata**, so it is self-describing. If the position goes into the CRC, it
  has to be the logical one.
- **Partial chunks.** The rest of the chunk has to be read from the old place, and that may fail, so a slot needs a
  mark for bad sectors. The metadata sector has room.
- **Commit order.** The slot is made durable, then the table entry with FUA, and only then is the RAM freed.
- **The table lives on the failing drive**, so two copies with a generation and a CRC.
- **In RAM the table is allocated up front** and searched before mapping. For example, 64 MiB of slots of 4.5 KiB
  is about 14500 entries, around 230 KiB. Nothing allocates on the I/O path.
- **Failures of the area.** A failed slot is skipped. Several in a row mean the device itself is gone, and then
  relocation should stop instead of burning all slots.
- **Correction gets it for free:** data rebuilt by ECC has somewhere to go, which is an open point of
  [Errors](ARCHITECTURE.md#errors).

Stages of degradation, as a proposal: healthy; degraded, once a slot is used (counters in `dmsetup status`,
rate-limited warnings, a device mapper event); critical, when few slots are left (only priority writes accepted);
read only, when none are left.

What counts as a priority write:

- **Refusal has to happen in `dcorr_map`.** A plain write is acknowledged before its write back, so by the time the
  write back fails it can no longer be refused.
- **FUA alone is not enough.** [Journal blocks of `jbd2`][jbd2-log] carry [`REQ_META | REQ_SYNC | REQ_IDLE`][jbd2-flags]
  and no FUA; only [the commit block][jbd2-commit] has `REQ_PREFLUSH | REQ_FUA`. Refusing them
  [aborts the journal][jbd2-abort] at the next commit, and the filesystem stops writing. A better rule is to accept
  flushes, FUA and `REQ_META`, and refuse plain data.
- **Only a failed write consumes a slot**, so writes to healthy places need not be refused until the slots run out.
- **Not checked:** what refused plain data does to ext4 in ordered mode. This needs a test in the VM.

## Drive failures

Read on 2026-11-15, to settle the open threats of the [threat model](ARCHITECTURE.md#threat-model) and the reserved
area; extended on 2026-11-27 by the user, and on 2026-12-01 for the [ECC](ECC.md): the lengths of bursts of errors,
and where an SSD puts what is written together. The user collected the material; the numbers below were checked
against the papers themselves, with the section given. Those checked on 2026-11-27 were checked through a retelling of
the full text by a tool that reads web pages, and those of 2026-12-01 in the text drawn from the PDF; the figures and
the tables drawn as pictures were seen by neither, so a number that changes a conclusion is worth checking once in the
PDF. Marked otherwise:

- **[abstract]**: the claim is in the abstract, the full text was not opened;
- **[slides]**: from the slides of the talk, not from the paper;
- **[press]**: a quote of the source known only through the press;
- **[not opened]**: the full text could not be opened;
- **[to check]**: claimed by an outside review of 2026-12-13, not read by us yet, see [Claimed by an outside review,
  to be checked](#claimed-by-an-outside-review-to-be-checked).

Sources: [Pinheiro et al., FAST'07][pinheiro] (Google, over 100 000 consumer HDDs), [Backblaze][bb-smart] (SMART of 67
814 HDDs), [Schroeder et al., FAST'16][schroeder] (Google, SSDs of ten models over 6 years),
[Maneas et al., FAST'20][maneas] (NetApp, 1.4 million enterprise SSDs), [Bairavasundaram et al., FAST'08][bairava]
(NetApp, silent corruption on 1.53 million disks over 41 months), [Krioukov et al., FAST'08][krioukov] (what each
protection technique detects), [Zheng et al., FAST'13][zheng] (15 SSDs under power faults). Added on 2026-11-27:
[Bairavasundaram et al., SIGMETRICS'07][bairava07] (latent sector errors, NetApp, 1.53 million disks over 32 months
from January 2004), [Schroeder, Damouras, Gill, FAST'10][schroeder10] (latent sector errors and redundancy inside a
disk, a subset of the same data; extended in ACM TOS 6(3), 2010), [Prabhakaran et al., SOSP'05][iron] (IRON file
systems), [Schroeder and Gibson, FAST'07][schroeder07] (replacements of over 100 000 disks), [Jiang et al.,
FAST'08][jiang] (about 39 000 systems of NetApp, 1.8 million disks, 44 months, January 2004 to August 2007), [Han et
al., FAST'21][han] (correlated failures of about a million SSDs at Alibaba), [Meza et al., SIGMETRICS'15][meza] (flash
failures at Facebook, six platforms, drives up to almost 4 years old, a cut of November 2014), [Lu et al., ATC'22][lu]
(over a million NVMe SSDs at Alibaba), [Cai et al., Proc. IEEE 2017][cai] (errors of NAND flash), [Zhang et al.,
FAST'10][zhang] (ZFS under corruption), [Gunawi et al., FAST'18][gunawi] (fail-slow hardware, 101 incidents of 12
organizations; 114 of 14 in [the version of ACM TOS][gunawi-tos]), [HPE][hpe] (SAS SSDs failing at a count of hours).
Added on 2026-12-01: [Ahmadian et al., DATE'18][ahmadian] (power faults of six SSDs).

### Hard disks

- **The first error is a strong signal.** After the first scan error a drive is 39 times more likely to fail within 60
  days than one without, 14 times after the first reallocation, 21 after the first offline reallocation, 16 after the
  first probational (pending) sector (Pinheiro, 3.5). At Backblaze at least one of SMART 5, 187, 188, 197 and 198 is
  above zero on 76.7% of failed drives and 4.2% of working ones.
- **Many drives die without a warning.** Over 56% of failed drives had none of the four strong signals above, and over
  36% no SMART signal at all (Pinheiro, 3.5.6). Temperature and utilization correlate weakly with failures; only very
  high temperatures show an effect (Pinheiro, 3.4).
- **Latent sector errors** (Bairavasundaram, SIGMETRICS'07): 3.45% of the 1.53 million disks had at least one in 32
  months (1, 5.2); **in their first 12 months 3.15% of nearline and 1.46% of enterprise disks** (5.2), the cleanest
  yearly figure. By class over the 32 months, without regard to age, about 8.5% of nearline and 1.9% of enterprise
  disks. Nearline disks do worse in their second year than in their first (5.3.1). The worst models: almost 20% of the
  nearline model E-2 within 24 months of shipping, 4% of the enterprise model k-3 (5.3.1). The chance of another error
  within 10 MB of one found is 0.5 (5.4.2); depending on the model 40 to 80% of errors come within a minute of the one
  before, and most of the later ones within a month (5.4.3).
- **A correction.** This section said "about 19% of nearline and 2% of enterprise disks within 2 years", quoting
  Krioukov (2.2), who cites this paper; its text has no such figures, and "almost 20% in 24 months" is of the one
  model E-2. Krioukov likely took the worst model for the class. The figures of the paper were not seen, so a reading
  off a graph is not quite ruled out.
- **Bursts of latent sector errors** (Schroeder FAST'10, 3; disks of at least 12 months with at least one error, 29
  615 nearline and 17 513 enterprise, 2). A burst is a run of errors contiguous in logical space. In 90 to 98% of
  cases it is one sector; for all models but two less than 2.5% of runs have two errors and less than 2.5% more (3.1).
  Lengths and the good sectors between bursts follow a Pareto distribution with a long tail, not a geometric one: a
  share `p` of single errors from 0.9 to 0.98, and for longer ones `α` from 1.15 to 1.79 (3.1, table 1). 20 to 60% of
  errors have a neighbour closer than 10 sectors; the distances have "bumps" at model-specific values, as around 10³
  and 10⁵ sectors for model o-2, which the authors relate to the geometry of the disk, as the sectors of a track
  (3.2). 20 to 50% of errors lie in the first 10% of the logical space, and for two models 20 and 30% in the last 10%
  (3.3). In over 90% of bursts all errors are found within one scrub interval of two weeks, in over 95% within a
  month: errors of a burst come from one event, at one time (3.6); for 55 to 85% of disks all errors fit in one
  two-week window (3.4).
- **Our extrapolation, not the paper's:** with `p` = 0.97 and `α` = 1.2 from 2 sectors, a burst longer than 1000
  sectors (500 KiB) is about 2 in 100 000, one longer than 10⁵ sectors (50 MiB) about 1 in 10⁷. The tail is fitted to
  the bursts seen, and nothing in the text speaks of a scratch or a whole track.
- **Replacements are more frequent than the datasheets say** (Schroeder and Gibson, FAST'07): a rated MTTF means an
  AFR of 0.58 to 0.88% (2.2); yearly replacements are usually above 1%, often 2 to 4%, up to 13% on some systems
  [abstract], on average 3.4 times 0.88% (4.1). Instead of infant mortality, wear starts early: replacements grow
  steadily with age (4.2). The times between replacements are not exponential, and their counts are strongly
  autocorrelated (5.2).
- **The disk is not the only source of failures** (Jiang, FAST'08; the HTML has no numbered sections, the numbers are
  restored from cross references): disks give 20 to 55% of failures of the storage subsystem, the physical
  interconnect 27 to 68%, protocols 5 to 10%, performance 4 to 8% (3). Failures come in bursts: about 48% of failures
  of a subsystem come to the same shelf within 10 000 seconds of the one before (5). Administrators often replace a
  disk that cannot be reached, so the published rates of replacement are closer to failures of the subsystem than of
  disks (1, 3).

### SSDs

- **Uncorrectable errors are common:** 20 to 63% of drives have at least one within four years, on 2 to 6 of 1000
  drive days. SSDs are replaced less often than HDDs, but have significantly more uncorrectable errors (Schroeder,
  summary and 8).
- **Errors cluster.** In the month after an uncorrectable error the chance of another is nearly 30%, against 2% in a
  random month; prior errors raise it by more than an order of magnitude (Schroeder, 5.6). At Facebook 99.8% of the
  SSDs with an error in one week had one in the next; the 10% of SSDs with the most errors have over 80% of the errors
  of their platform, over 95% on four platforms, with counts close to a Weibull distribution of shape 0.3 (Meza, 3.2).
- **Bad blocks and chips.** 30 to 80% of drives develop bad blocks within four years, a median of 2 to 4. After the
  second, the median total for MLC jumps to about 200, likely a failing chip. 2 to 7% develop a bad chip. A block is
  declared bad after a final read error, a write error or an erase error, and remapped (Schroeder, 6).
- **Age matters apart from wear.** Errors grow with P/E cycles, but linearly rather than exponentially, and the age of
  a drive affects reliability independently of use (Schroeder, summary).
- **No rise at the end of life, a long infant mortality.** At NetApp failure rates rise for 12 to 15 months and are 2
  to 3 times higher than later; there is no rise at the end of life, but few drives get there: 99% of systems use at
  most 15% of the rated life of their drives (Maneas, 5.1 and 8).
- **Facebook** (Meza): 4.2 to 34.1% of SSDs report uncorrectable errors, by platform, with no overall share (3.2);
  their SSDs pass an error they cannot correct to a driver of the host, which corrects it or loses the data (2.2).
  Failure rates do not grow monotonically with wear, but go through early detection, early failure, useful life and
  wear out (4.1). Read disturb plays no visible role in the field (4.2). Sparse logical layouts, small writes to
  non-contiguous data, raise the failure rate on three platforms (4.6). Higher temperatures bring more failures, but
  throttling seems to curb it (5.1). The writes of the OS do not always reflect the wear of the cells (5.3). The paper
  gives no total count of SSDs (2.3).
- **NVMe** (Lu, ATC'22) [abstract]: NVMe SSDs resist infant failures and access patterns better, but are more
  vulnerable to complex correlated failures, and suffer slow failures far more often for their low latency. A low
  write amplification (WAF ≤ 1) gives a 2.19 times higher yearly replacement rate than a high one (1).
- **Mechanisms of NAND errors** (Cai): P/E cycles, retention, read disturb, interference between cells, and what the
  controller does against them; the parts used here are in [Where an SSD puts the data](#where-an-ssd-puts-the-data).
  It is also the reading for the threat of an SSD left long without power.
- **Not checked:** that drives at the end of their endurance go read only or disappear, as in the material of the
  user, from the endurance experiment of The Tech Report (2015). The original article is gone, and secondary reports
  do not agree on the details.

### Where an SSD puts the data

Read on 2026-12-01 in Cai (2.1, 2.3), to know whether the members of a stripe far apart in LBA are apart on the flash.

- **Units.** An SSD has 4 to 16 chips of up to 16 dies each, a die 1 to 4 planes, a plane hundreds to thousands of
  blocks, a block hundreds of pages, a page 8 to 16 KiB, read and written whole (2.1). A logical block is typically 4
  KiB, so a page holds 2 to 4 of them (2.3).
- **What is written together lands together.** The controller groups the blocks with one number across the chips and
  planes into a superblock, and the pages with one number in it into a superpage; it opens one superblock at a time
  and writes one superpage at a time, across all the dies (2.1). So data written at about the same time sits in one
  superpage: in one page for neighbours in time, in other dies for the rest of the superpage.
- **Many SSDs keep a parity of their own** across the dies of a superpage, as RAID 4: one die holds the XOR of the
  others, plane by plane, so the SSD survives the loss of the part of a superpage in one die (2.3). A block that fails
  a program or an erase is recovered with it and its superblock copied elsewhere (2.3). How many consumer SSDs have it
  is not said.
- **A power fault can lose data acknowledged before it** (Ahmadian, DATE'18, six SSDs of 2013 to 2015): on average 700
  ms after its acknowledgement, a request was still corrupted by a power fault, and turning the cache of the drive off
  showed similar failures (4.A); about two failures of data per power fault under writes (4.B). The paper names no
  mechanism.
- **Not found in papers:** the paired pages of MLC, where a power fault while programming the upper page of a cell is
  said to corrupt the lower page, written earlier, are known to us only from patents.

### Silent corruption

- **NetApp** saw about 400 000 checksum mismatches over 41 months, on 0.86% of nearline and 0.065% of enterprise disks
  of any age, 3 088 of about 358 000 and 767 of about 1.17 million (Bairavasundaram, 4.1); **in their first 17 months
  0.66% of nearline and about 0.06% of enterprise disks** (4.2.1), comparable with the lost writes of Krioukov. On
  disks with 2 to 10 mismatches, over 50% of the corrupt blocks on nearline and over 40% on enterprise disks have a
  corrupt neighbour, mostly in consecutive blocks (4.3.3). Parity inconsistencies are 4.4 times rarer than checksum
  mismatches on nearline disks and about 3.5 times on enterprise ones (5.2), and about 8% of the mismatches on
  nearline disks were found during a reconstruction of RAID (4.5).
- **Lost and misdirected writes** showed as identity discrepancies on 365 disks, more than an order of magnitude fewer
  than checksum mismatches (Bairavasundaram, 5.1); Krioukov gives 0.04% of nearline and 0.007% of enterprise disks
  within 17 months (2.2). NetApp knows of disk firmware that reported writes never written.
- **What detects what** (Krioukov, 4): a checksum kept with its block detects neither a lost write (the old data and
  the old checksum agree) nor a misdirected one. An identity in the block, physical (disk and sector) or logical
  (inode and offset), detects misdirected writes; a checksum kept in a parent block detects lost ones. **Parity
  pollution:** parity recomputed from data that was not verified spreads one error over the stripe.
- **All of it is on HDDs** in arrays of NetApp. We found no comparable field data on silent corruption of SSDs.

### Corruption outside the drive

Zhang, FAST'10, on ZFS: its checksums in the block pointers found all corruption injected on the disk (4.3); one
corrupt block of metadata is repaired from its ditto copies, a block of data is not, as data has no copies by default
(4.3). Against corruption in memory it has no defence (5): `read()` may return corrupt data (5.3, observation 8), many
corruptions crash the system (5.3, observation 7), checksums are checked only on a read from the disk, not in the
cache, and a corrupt dirty block is written with a new checksum computed from it, which makes the corruption permanent
(5.3); one flipped bit leads to reading corrupt data with a probability above 0.6%, to writing it with 0 to 3.6%, by
workload (6.3). A checksum computed over a buffer already corrupt in memory agrees with it, and no check on the disk
can see it.

### Slow failures

Gunawi, FAST'18 (the sections by the version of TOS): all kinds of hardware degrade in performance, HDDs and SSDs
included [abstract], 26 incidents of HDDs and 24 of SSDs by cause (table 3). Masking errors over and over can itself
become a slowdown (3.2). Causes may be outside: a fan of a node stopped, the others went to full speed, and the
vibration hurt a disk (3.4).

### Correlated failures

Redundancy inside one drive does not help against them; that takes a copy on another device.

- **A failure at a count of hours** (HPE): some SAS SSDs with firmware before HPD8 fail at 32 768 hours of power on (3
  years, 270 days and 8 hours), another group before HPD7 at 40 000 hours (bulletins a00092491 and a00097382). The
  page of HPE confirms the failure of the drive and the loss of the data; the bulletins themselves say [press] that
  neither the drive nor the data can be recovered, and that SSDs put in service together will likely fail nearly
  together. A whole drive at once, with no warning of SMART.
- **Node and rack** (Han, FAST'21): correlated failures within a node or a rack are frequent [abstract]; failures
  within 30 minutes count as correlated, 12.9% of failures within a node and 18.3% within a rack, January 2018 to
  December 2019 [slides].
- **Time:** replacements are autocorrelated (Schroeder and Gibson, 5.2), and failures of a subsystem come in bursts
  (Jiang, 5).

### Power faults

Zheng et al. cut the power of 15 SSDs of five vendors, and 13 of them failed (5):

- **Bit corruption** on 3 devices.
- **Shorn writes** on 3, two of them sold as enterprise: a 4 KiB block partly new and partly old, always in multiples
  of 512 bytes; 72 in 441 iterations.
- **Unserializable writes** on 8 SSDs and on 1 of the 2 HDDs: completed writes lost or reordered, so the drive likely
  ignores flushes.
- **Metadata corruption** on 1: after 8 faults 30.5% of the device could not be read, and access there hung.
- **A dead device**, 1, after 136 faults.
- **No misdirected writes**, and no range that reads back as zeros.

On 2026-11-27 only the abstract could be checked again: 15 SSDs of five vendors, over three thousand cycles of the
power, failures on 13 of 15. The full text and [the extended version in ACM TOCS 2016][zheng16] could not be opened
[not opened], so the numbers by type stand as first read.

### What the drive does by itself

- **ECC per sector or page.** An error that reaches the host means its ECC gave up, and the host gets an error, not
  damaged bits to correct.
- **Relocation.** An HDD remaps a pending sector when it is written; an SSD writes to a new page anyway and remaps bad
  blocks itself. A write error that reaches the host means the spare is exhausted, or the region is in a bad way.

### Redundancy inside a drive

- **IRON file systems** (Prabhakaran, SOSP'05) [abstract]: file systems assume a disk works or fails whole; with a
  model of partial failures, latent sector errors and corrupt blocks, their handling is inconsistent, sometimes wrong
  and on the whole insufficient. In the prototype ixt3, checksums, replicas and parity on the disk raise robustness
  much at a small cost of time and space; the costs were not checked.
- **Schemes on field data** (Schroeder FAST'10, 4), simulated on the disks with at least one latent sector error (2),
  so the shares below are of those disks; over the whole fleet they are smaller by about that share, some 3% for
  nearline disks in their first year. The parity groups there are of contiguous sectors.
  - **Simple parity** (SPC, k+1 over k contiguous sectors, 4.1.1): at practical k about a quarter of the disks have at
    least one group with several errors, nearly half for some models; even at 1+1, half of the space, 15% do. In an
    8+1 group with several errors, about half have two.
  - **Interleaved parity** (IPC, members spaced at least m apart, 4.1.2) needs at least 56+7 or 64+8 to match a 16+2
    MDS, as bursts have a long tail and correlations go beyond a burst.
  - **MDS** (Reed-Solomon, any m of k+m): the best of all; going from 8+1 to 16+2 halves nearly every metric. "For a
    fixed storage efficiency, codes with larger parity segments provide stronger reliability for correlated errors
    that appear in bursts", at the price of more head movement for the updates; the authors deem MDS impractical
    inside a disk for its computation and its I/O (4, 4.1.2).
  - **MDS on the first 10% and 8+1 on the rest**: about 25% better than simple parity (4.1.2); in the summary 30%
    fewer disks with unrecoverable errors (6), another metric.
  - **Column-diagonal parity** (CDP, the scheme of the authors, from row-diagonal parity of RAID): an order of
    magnitude better than IPC and MDS+SPC at large `p`; k = (p − 1)², m = 2(p − 1), `p` from 5 to 23, 66 to 92% of the
    space for data, segments of 24 to 528 sectors (4.1.2).
- **Scrubbing** (Schroeder FAST'10, 5, on regions of 128 MB and segments of 1 MB): local and accelerated scrubbing
  give almost nothing; staggered scrubbing at the usual intervals of 7 to 14 days finds an error 30 to 70 hours
  sooner, 10 to 20% (5.2.3), up to 40% in the summary (6); 2 to 5% if errors were not correlated in time, which the
  authors deem unrealistic (5.2.4).
- **On SSDs** (our conclusion, not tested in the papers): all the data on locality is from HDDs. The FTL unbinds the
  LBA from the place on the flash, so neither the errors at the start of the LBA nor neighbours in LBA carry over;
  clustering in time does (Schroeder FAST'16, 5.6).

### Parity put off

Arrays of disks, not one drive; added on 2026-12-15 as the sources of deferred parity
([D39](DECISIONS.md#d39-deferred-parity)), both from their abstracts alone, as a search engine retold them:

- **[AFRAID][afraid]** (Savage and Wilkes, USENIX 1996) [abstract]: a RAID 5 that writes the data at once and its parity
  in the idle time of the array; 42% better performance for 10% less availability, up to 4.1 times for less than half
  of it given up.
- **[Parity logging][paritylog]** (Stodolsky, Gibson and Holland, ISCA 1993) [abstract]: the updates of the parity
  gathered in a log, many small writes made into few large ones in a row; about the performance of a mirror at nearly
  the space of RAID 5.

### Other systems

- **btrfs** checks all data, with crc32c by default, and [keeps metadata in two copies on a single device by default
  since btrfs-progs 5.15][btrfs-mkfs]. Data can be kept in two copies too, at twice the space; there is no parity on
  one device.
- **ZFS** has `copies=2` per dataset, out of the tree of the kernel.
- **bcachefs** has erasure coding only across devices, and was [removed from the mainline in 6.18][bcachefs].
- **`dm-integrity`** [mixes the logical sector into every checksum][int-seed], and with `fix_hmac` also [a random salt
  from its superblock][int-salt]. It has no correction.

So redundancy on one device cheaper than a full copy, below any filesystem, is not offered by any of them; LVM RAID
can be assembled to give it, see [Redundancy on a single drive](#redundancy-on-a-single-drive).

### Summary in percent

The numbers of different papers cannot be added or averaged into one "share of corruption": the denominators differ
(field studies count the share of disks with at least one event in a period, the paper on power faults the share of
the devices tested that failed at least once under repeated faults, not a rate in the field); the windows differ (by
the age of a disk where possible, as a calendar window mixes ages); the types overlap (one disk may have latent
errors, mismatches and a replacement); and the populations differ. So each row is one share from one paper. The column
"≈ per year" brings it to a year assuming a constant rate, 1 − (1 − p)^(1/T) for T years, only to compare scales:
errors cluster in time, and nearline HDDs do worse in their second year.

HDDs, the share of disks hit within the period:

| Type | Nearline (SATA) | Enterprise | Period | ≈ per year, nearline / enterprise | Source |
| --- | --- | --- | --- | --- | --- |
| Latent sector errors (a sector does not read) | 3.15% | 1.46% | first 12 months | 3.15% / 1.46% | Bairavasundaram SIGMETRICS'07, 5.2 |
| The same, worst model of the class | about 20% (E-2) | 4% (k-3) | 24 months / not given | about 10.6% / — | ibid., 5.3.1 |
| Checksum mismatches (silent corruption of contents) | 0.66% | about 0.06% | first 17 months | about 0.47% / 0.042% | Bairavasundaram FAST'08, 4.2.1 |
| Lost or misdirected writes (identity discrepancies) | 0.04% | 0.007% | first 17 months | about 0.028% / 0.005% | Krioukov FAST'08, 2.2, citing Bairavasundaram FAST'08 |
| A whole drive (yearly replacements) | 2 to 4% usually, up to 13% | — | a year | 2 to 4% (up to 13%) | Schroeder and Gibson FAST'07, abstract and 4.1 |

For reference, regardless of age: latent errors on 8.5% of nearline and 1.9% of enterprise disks in 32 months of
observation (SIGMETRICS'07, 5.2), mismatches on 0.86% and 0.065% in 41 months (FAST'08, 4.1). By yearly shares, latent
sector errors are about 7 times more frequent than silent corruption on nearline disks and about 35 times on
enterprise ones, and about 110 and 300 times more frequent than lost and misdirected writes. Enterprise HDDs are about
2.2 times better on latent errors, 11 on silent corruption, 6 on lost writes. Latent errors of nearline disks in their
first year, about 3%, are of the order of the yearly replacements, 2 to 4%, but in other populations and papers; and
the replacements of Schroeder and Gibson are closer, by Jiang, to failures of the subsystem than of disks, so the
share where the disk is to blame is lower. Over 36% of failed HDDs give no SMART signal, over 56% none of the four
strong ones (Pinheiro, 3.5.6).

SSDs, the share of drives hit within the period:

| Type | Share of drives | Period | ≈ per year | Source |
| --- | --- | --- | --- | --- |
| Uncorrectable error (the ECC gave up, the host got an error), Google | 20 to 63% | 4 years | about 5 to 22% | Schroeder FAST'16, summary and 8 |
| Uncorrectable error, Facebook | 4.2 to 34.1% by platform | up to about 4 years, mixed ages | not given | Meza SIGMETRICS'15, 3.2 |
| Bad blocks appeared | 30 to 80% | 4 years | about 9 to 33% | Schroeder FAST'16, 6 |
| A chip failed | 2 to 7% | 4 years | about 0.5 to 1.8% | Schroeder FAST'16, 6 |
| Silent corruption, lost and misdirected writes | no field data | — | — | — |

Uncorrectable errors of the SSDs of Google, about 5 to 22% a year, are well above the latent errors of the HDDs of
NetApp in their first year, about 1.5 to 3%. A failed chip, up to about 1.8% a year, is the worst for redundancy
inside a drive: a large physical range that the FTL spreads over the whole LBA (our conclusion).

Power faults, the share of devices tested (Zheng FAST'13, 5), not a rate in the field: at least one failure of any
type on 13 of 15 SSDs; unserializable writes on 8 of 15 SSDs and 1 of 2 HDDs; bit corruption and shorn writes on 3
each; metadata corruption and a dead device on 1 each; misdirected writes on none. The types other than unserializable
writes were not written out for the HDDs, and two HDDs mean nothing statistically.

By frequency in the field, from the most common:

1. **An unreadable sector or page, and the loss of a whole drive**, comparable: about 1.5 to 3% of HDDs in their first
   year (up to about 10% for the worst models) and about 5 to 22% of SSDs a year; whole drives about 2 to 4% of HDDs a
   year, often without a SMART warning, sometimes correlated (firmware, batch, time in service). The drive itself
   detects an unreadable sector; redundancy inside the drive or a copy heals it. Against the loss of the whole drive
   redundancy inside it does not help.
2. **Silent corruption of contents**: about 0.04 to 0.5% of HDDs a year. A checksum kept with the block detects it.
3. **Lost and misdirected writes**: about 0.005 to 0.03% of HDDs a year. An ordinary checksum does not detect them: it
   takes an identity in the block or a checksum in a parent.

Apart from these, **power faults**, under which unserializable and shorn writes are the norm on SSDs without
protection against power loss, and **corruption in memory**, which no check on the disk sees.

### Claimed by an outside review, to be checked

An outside review of the layout against the failures of drives, on 2026-12-13, cited the papers below, which we have
not read; each claim is the review's, with the section it gave, all **[to check]** before anything rests on them. The
papers it cited that are above already (Cai, Ahmadian, Schroeder FAST'16 and FAST'10, Bairavasundaram SIGMETRICS'07
and FAST'08, Meza, Zheng FAST'13) are not repeated; its readings of them are to be checked against ours too.

- **[Tseng, Grupp, Swanson, DAC'11][tseng]** (power cut during program on MLC chips, 4.1.2): a power cut while the
  second page of a pair is programmed can damage the first, written before. If so, it is the paper missing from
  [Where an SSD puts the data](#where-an-ssd-puts-the-data), which knows the paired pages from patents only.
- **[Zheng et al., ACM TOCS 2016][zheng-tocs]** (the journal version of Zheng FAST'13, 5.5.2, 5.11): a fix of the flush
  in the kernel removed part of the reordering seen; one of five SSDs with power loss protection still reordered.
- **[Chen, Hou, Lee, ACM TOS 2016][chen-tos]** (internal parallelism of SSDs, 5.4): one SSD laid data out by the order
  of the writes; others may by the LBA.
- **[Kang et al., HotStorage'14][kang]** (the multi-streamed SSD): data of separate streams placed apart, so the
  stream, not only the time, decides what lands together.
- **[Schlosser et al., FAST'05][schlosser]** (multidimensional data on disks, figure 4): the sectors of a track depend
  on the zone; for the serpentine layout of an HDD, where a head goes over several tracks before the surface changes.
- **[Huang and Shin, MSST'07][huang]** (4): regular defects on neighbouring tracks of HDDs. The review gave no more,
  and we are not sure of this paper.
- **[Aghayev and Desnoyers, FAST'15][aghayev]** (Skylight, drive-managed SMR): on the two SMR disks studied part of the
  writes went first to a cache on the disk.
- **[Bjørling, Gonzalez, Bonnet, FAST'17][lightnvm]** (LightNVM, open-channel SSDs): the physical addresses of the
  flash seen by the host, the way to measure where the members of a stripe land.

### What the failures mean for this driver

1. **ECC between blocks, not inside a sector.** It corrects erasures: chunks that failed to read or did not match
   their CRC, whose place is known. Mismatches come in consecutive blocks and SSD errors cluster, so a stripe must not
   be made of neighbours. On an HDD its redundancy lies far from the data; on an SSD distance in LBA means nothing,
   and only more redundancy per stripe helps. Parity is updated only from verified data. For the correction stage.
2. **The CRC stays per 512-byte sector.** Shorn writes come in units of 512 bytes, so a CRC over 4 KiB would turn a
   crash into a read error, against point 3 of the contract.
3. **No reserved area.** Data rebuilt by ECC is written in place: an HDD remaps the sector, an SSD writes to a new
   page.
4. **Errors as a signal to move the data off.** The first error is a strong predictor for both kinds of drive, so it
   has to reach the user: counters in `dmsetup status` and a device mapper event, not only the kernel log. Half the
   drives die without a warning, so integrity cannot wait for one.
5. **Reads go on when writes fail**, as for a drive gone read only. This holds already.
6. **A nonzero seed with the logical sector and a salt per device.** It costs nothing. A zero chunk with zero metadata
   no longer passes. The position catches a misdirected write whose data equals that of its victim, a table offset
   wrong by a whole number of regions (every check passes today), and a chunk copied with its metadata. The salt
   catches data from another device of ours.
7. **Lost writes are partly detected by the layout.** Data and metadata are separate writes, and once the flush after
   a write back has passed both copies hold the new CRC, so data that was not written no longer matches. Not covered:
   the window before that flush, and a write lost together with both copies of its metadata, as by a drive that
   ignores flushes. A generation kept far away, as a checksum in a parent, would close it.
8. **Ranges that read back as zeros** have no field data behind them, only mechanisms: a discard by mistake, a
   discarded range read back, the mapping of an FTL lost. They are handled because "never written" is needed anyway,
   for fresh devices and for discard. Decided by the user: a bitmap of written chunks in the superblock and in RAM,
   apart from the data it describes.
9. **An SSD that deduplicates** could keep the two equal copies of the metadata once. Rare today; mixing the number of
   the copy into its contents would answer it.
10. **Bursts are short but heavy-tailed, and come at once.** 90 to 98% of bursts of latent errors are one sector, but
    their lengths follow a Pareto distribution, and the errors of a burst appear together, so a scrub does not
    separate them. The members of a stripe must lie farther apart than any burst worth covering; with members a fixed
    distance apart, the "bumps" of the distances between errors, tied to the geometry of a model, may fall on that
    distance. For [ECC.md](ECC.md).
11. **At a fixed share of the space, wider stripes protect better**, MDS better than simple or interleaved parity; the
    price is the updates, all m parities at each write. For [ECC.md](ECC.md).
12. **On an SSD what is written together lands together.** A chunk and its parities written in one write back may
    share a superpage, even a page of 8 to 16 KiB, so one failed page or die may take several members of a stripe at
    once, whatever their LBA. Writing the members of a stripe apart in time, as streets of one column after another,
    makes it less likely; nothing guarantees it. For [ECC.md](ECC.md).
13. **Design for the damaged drive, not the average one.** A drive with an error goes on having them, and a tenth of
    the drives hold most errors: the redundancy is sized for a drive that is failing, while its data is moved off.

## Parity Lost and Parity Regained, read whole

Read on 2026-12-21, whole, for the order of the sync and the versions (K10i): [Krioukov et al., FAST'08][krioukov],
NetApp and the University of Wisconsin. Above, only what detects what was taken from it.

### What they did

A model checker of their own, not a general one, over **one stripe** of RAID-4 (4 data disks and a parity disk in the
numbers), its blocks made of entries, each an atomic sector. A scheme is written in its primitives (disk read, disk
write, parity, the checks of the scheme), and the checker applies every sequence of user reads, user writes (additive
parity, from the other members, or subtractive, from the old data and the old parity, partial or full stripe) and
scrubs, with **exactly one error**, and keeps the states it reached, the data disks taken as interchangeable. A read
from the user ends in a check of validity by the checker: **corrupt data** if it is not the data written (a silent wrong
read), **data loss** if the scheme detects the error and cannot recover. The output is a state machine from the clean
state; probabilities of field data are put on its transitions afterwards (section 5).

The errors (3.2, table 2): a **latent sector error** (a read fails; a write always succeeds, the drive remaps); a
**corruption** (a sector gets a new value); a **lost write** (success reported, no sector of the block written); a
**torn write** (only the first sector of the block written, success reported); a **misdirected write** (the target loses
the write, the victim, in another stripe, is overwritten with a block of valid layout). Checksums and parity never collide
by assumption: the spirit of a protection, not the choice of the hash.

**Not in the model:** a crash or a loss of power, a write cache and its flushes, a refused write or flush, a cache dropped,
two errors, concurrent requests, a restart, discard, metadata of the scheme itself apart from the blocks of the stripe.

### What they found

Every scheme of the real systems of their table 1 has a hole with one error. Linux software RAID is listed with RAID and
scrubbing only.

| Scheme (each with RAID and scrubbing) | With one error |
| --- | --- |
| Bare RAID | Only a latent sector error is handled; any other error returns corrupt data |
| Checksum per sector, in the block | Corruption detected; torn, lost and misdirected writes return corrupt data (each sector agrees with its checksum) |
| Checksum per block, in the block | Torn writes detected too; a lost or misdirected write leaves old data with its old checksum, consistent: corrupt data |
| Parental checksum (in a block read first, as an inode) | No corrupt data, but **data loss**: it is checked on user reads only, so a scrub or an additive parity computes the parity from the bad data (**parity pollution**), and the later read detects the error with nothing left to rebuild from |
| Write-verify (each write read back), with block checksums | Lost and torn writes caught as they happen; a misdirected write's victim returns corrupt data; a read for every write |
| Physical identity (disk and block in the block) | Misdirected writes detected on every read, scrub and parity computation included; a lost write keeps the right identity: corrupt data |
| Logical identity (inode and offset, checked from the parent) | Like the parental checksum: data loss by pollution |
| Version mirroring with logical identity | Lost writes handled; a misdirected write of a block with a higher version pollutes the parity (data loss); one of the parity block makes every member look old (**data loss declared**, a false alarm of the policy) |
| Version mirroring with logical and physical identity and block checksums | No data loss and no corrupt data with one error |

**Parity pollution** (4.1, figure 7) is the general one: any scheme that computes parity from data on the disk that it did not
verify spreads one bad block into the parity, and a scrub, which recomputes parity, is its main cause; in their numbers scrubbing
raises the chance of loss with a parental checksum about three times (0.486% against 0.153% a year, 4 + 1 nearline disks).
Their remedy, if no versions: check the data **on the same path for the scrub, the parity computation and the rebuild** as for the
user read (4.7).

**Version mirroring** (4.6): each data block holds a version, incremented at every write; the parity block holds the list of
the versions of the members it encodes. A member read for a parity computation or a scrub is compared with its entry there; on
a mismatch **the higher version is the newer**, and the other is rebuilt from it. A user read does not pay a read of the parity
block, as it checks the logical identity instead; only an additive parity computation does. The width of the version matters: the
1-bit "write stamp" of Dell Powervault tells only that data and parity disagree, not which is right. The versions themselves are
trusted, apart from a misdirected write of a block that holds them, which the physical identity catches.

Their trade-off of section 5: a parental checksum turns corrupt data into data loss, more often: 0.486% of loss against 0.041% of
corrupt data with a checksum in the block.

### Their terms and ours

| Theirs | Ours |
| --- | --- |
| Parental checksum | The CRC of each sector in the metadata of its region, apart from the data, in a **leading** and a **trailing copy**; checked on a read from above, for a member of a stripe operation and the old data of read-modify-write, and for a rebuild ([D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only)), which is their remedy for pollution |
| Physical identity | The logical sector and a salt per device in the seed of the CRC (point 6 above); the headers of the blocks of the metadata, the bitmaps and the log (group, index, role) |
| Logical identity | None: there is no file system |
| Block checksum in the block | None: a sector of data has no spare bytes |
| Write-verify | Option 2 of D51, turned down: a read for every write back |
| Version mirroring | None yet: the third candidate of K10i, a copy of the version of each member beside the parity |
| Scrub | To come, K11 |
| Corrupt data / data loss | A wrong read (NoSilent of `model/Contract.tla`) / a read error, never silent |
| One error | [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands): one fault with crashes, and two of one cause never silent |

### Our findings in it

- **Parity pollution** is 55 (the resync computes the parity from the old data of a lost write, which the trailing copy
  accepts), the second part of 60 (a parity dropped, then the old data rebuilt) and the fault 63 showed: all of the trailing copy
  accepting the data before a write back, closed with no crash by D51, which checks the data on every path, as they advise.
- **Data loss** in their sense is 74 (a refused flush drops the data and both parities: an error, nothing to rebuild from)
  and 46 and 45 (no copy of the CRC accepts the data): detected, not recovered.
- Their lost, torn and misdirected writes and corruption are in our threat model ([ARCHITECTURE.md](ARCHITECTURE.md#threat-model));
  the misdirected write is the one fault of theirs that neither the models nor the enumeration of faults has: a write landing on a
  victim elsewhere is only in tests written by hand, a region shifted whole with its metadata (`test_corruption.py`) and a copy
  of the superblock found where another belongs (`test_superblock.py`).
- **Not in their model, so the paper says nothing of them:** everything with a crash, a refused write or a refused flush: 36,
  37, 39, 45 to 48, 49 and 60 with a crash, 51 to 53, 74, 75; the order of the sync; the linear CRC of 34, as their checksums never
  collide by assumption.

### What follows for K10i

1. Their version mirroring is the third candidate, worked out by others with one error and no crash. What it rests on, **the
   higher version is the newer**, also answers the question of a crash between the data and its parity, in both directions: a
   member newer than its entry in the parity says the parity is old, an entry newer than the member says the member's write was
   lost. Whether that holds here has to be shown in our model, not taken from the paper.
2. Where its version would live: not in the data, which has no spare bytes, but beside the CRC in the metadata entry of the member,
   with a copy in the entry of the parity slot. Then the version is only as durable as that entry, and the entry of a parity
   deferred (D39) or still in RAM at a crash comes no sooner than the parity: the question of the step stands.
3. The width: one bit tells only that the two disagree. A counter that wraps needs a rule for the wrap, as the generations of
   the bitmaps and the log already have (52 is of a generation that starts again at 0).
4. Their false alarm of the policy (one bad block of versions makes every member look old) is to be looked for in ours: a block
   of metadata whose copy of the versions is damaged must not condemn the members, but be rebuilt from them.
5. The scrub of K11 must check each member by its CRC before it recomputes a parity: by their numbers the scrub is the main
   cause of pollution.
6. A misdirected write could join the alphabet of the enumeration of faults (a write that also lands on another block of the
   stripe or the metadata), with the faults in the recovery and under load of K10i, or after them.

## Crashes, flushes and faults: is there a count?

Asked on 2026-12-21, in the step of the order of the sync (K10i): is there a theory that some number of crashes needs at
least some number of syncs or flushes? Reasoned from the models of the step and from what is known; the sources read only
in part, as marked.

### Crashes add no flush

No such bound exists in that form, and none should: an order of writes that keeps an invariant of what is durable, whatever a
crash leaves of the writes in flight, and a recovery that keeps it too, survive any number of crashes, by induction on the
steps. Recovery has to be safe against a crash in its middle and to decide the same again after one: the lesson of ARIES,
whose recovery is repeated as often as it is cut. The faults of the step that needed two crashes were all of that kind: a
resume decided something (a bit rebuilt, entries to zero) and served reads before the decision was durable, so the next
resume decided otherwise (data, then zeros, or the other way). They closed by writing what a resume changed before it
serves, not by more flushes.

What the models give is weaker: every behaviour up to two or three crashes (`MaxCrashes`). That any number holds wants the
invariants of the durable state checked as inductive, see [Models of the
protocols](TODO.md#models-of-the-protocols).

### The flushes of a sync are the longest chain of its order

Where flush and FUA are the only ways to order writes, as on SATA and NVMe drives, the writes of a sync form a partial
order, "durable before", and the fewest rounds of flushes it needs is the length of its longest chain: by Mirsky's theorem a
partial order splits into as many antichains as its longest chain is long, and an antichain is one batch between two
flushes. Soft updates (Ganger and Patt) and Featherstitch track such orders instead of sending barriers.

The order chosen in the step (B6) has the chain: the data durable; then the trailing copies of the entries, the first copy of
each block of the bitmap of written chunks and the leading copies of the entries discarded, zeroed; then the second copy of
the block; then the ack. Three links, three flushes before the ack; B5 drops the last link and has two.

### A chain is cut by detection, not by order

A link can go where the reader can tell the combination that the order was to prevent, and has a safe way out of it:
- the transactional checksum of a journal: the commit block carries a checksum of its transaction, so it needs no flush
  before it (IRON file systems [to check: from memory, not read here]; in ext4, `journal_async_commit`);
- the cyclic commit of Transactional Flash: a mark in each page replaces the commit record;
- our version in the CRC, weighed in the step and not needed.

What followed here, a guess: since a block of the bitmap of written chunks with no valid copy was to be rebuilt from its
entries at a resume, its two copies might go in one batch. The outside review below refuted both the rebuild and the
guess: a crash then tears both copies.

### What an outside review added, 2026-12-21

The review of the order of the sync and of the rules of the resume (findings 80 to 84) gave, in its copy of our models:
- **A bound under conditions, not a theorem.** If the data must be durable before a copy of the bitmap may say it is
  written, the last whole copy must never be lost, and nothing read back proves a write, then the first write of a chunk
  needs three ordered points of durability: the data, the first copy, the second copy, then the ack. FUA on the second
  copies can replace the third flush, still three waits in a row.
- **No rule by which a resume chooses can serve alone.** Two behaviours of one lost write each leave the same image of the
  device where the contract wants the data in one and zeros in the other (finding 81). What tells them apart has to be learnt
  before the ack: that a write landed, or more kept. The second behaviour needs a resume that writes the block of the bitmap and
  the zeroed entries in one batch, so it says nothing of a resume that writes them in another order (noted on 2026-12-23).
- **A read back as the witness.** A copy read again after its flush and compared with what was written makes a lost write a
  failure the program sees, and so lets the chain be cut otherwise: the copies of the bitmap written in turn, only the one
  not in use, read back and then taken, give two flushes before the ack. Whether such a read reaches the medium, not the
  cache of the drive (a read with FUA), is the open question of the idea.

### A read back after a flush, measured, 2026-12-21

The proposal of the review rests on a read back that reaches the medium. Linux does not give one: `submit_bio_noacct()` in
`block/blk-core.c` (mainline) fails a bio that carries `REQ_FUA` or `REQ_PREFLUSH` unless it is a write or a zone append,
with a warning, so a read with FUA never reaches the driver of the drive, though the drivers of NVMe and SCSI would pass the
bit for a read too (`nvme_setup_rw()`, `sd_setup_read_write_cmnd()`). [A patch of 2025][fua-read-patch] to allow it, for a
second read after a checksum error, was not taken; [against it][fua-read-reply]: a FUA read does not bypass the cache, it
makes the drive write its cache first; [the series of 2022][fua-libata] had forbidden it, as the flush machinery cannot
enforce it.

Measured on the drives of the host, a file of 1 GiB, 4 KiB with `O_DIRECT`, medians:

| Drive | Write and flush | Read back after the flush | Cold read elsewhere |
| --- | --- | --- | --- |
| NVMe SSD (990 PRO, XFS on LVM), 500 rounds | 1.41 ms | 0.046 ms | 0.045 ms |
| HDD (ST4000VX015, 5900 rpm, XFS), 300 rounds | 9.71 ms | 0.23 ms | 7.22 ms |

On the HDD the read back is thirty times faster than a cold read and than a turn of the disk: it comes from the cache of the
drive, not the medium. On the NVMe the two cannot be told apart by time. So a read back sees a write lost before the cache of
the drive, or dropped from it by a refused flush, not one the drive loses between its cache and its medium; and it costs
little, about 3% of a write and a flush on both. A read that reaches the medium would need a command sent past the block
layer to a whole NVMe or SCSI drive (not to a partition of LVM or md), or the cache of the drive turned off.

### What can be checked of a drive whose acknowledgements are not trusted, 2026-12-22

The question of K10i after the check of availability found 91 to 93: if a successful flush is not trusted, can the driver
check anything? Read from sources only: one drive or two on a bench of power faults would tell nothing.

**What the sources say.**

- Write-verify, a read of each block after its write, catches lost and torn writes as they happen in the model of
  [Krioukov et al.][krioukov] (4.4), at "a disk read as well" for every write, but their model has no write cache and no
  flush (above): the read is taken to reach the medium. On the HDD of the host it does not
  ([measured](#a-read-back-after-a-flush-measured-2026-12-21)), and Linux refuses a read with FUA.
- A drive that lies about a flush is real: in the field study of [Bairavasundaram et al.][bairava] (6.1.3) one model
  "sometimes returned success without committing the data to stable storage", and a power cycle lost it; "thanks to block
  identity protection (and RAID)" no data was lost: the lost write was found at the next read, by an identity written with the
  block, and rebuilt from parity. Lost writes are found only "during file system reads" there (2.3), never at write time.
  Lost or misdirected writes hit about 0.04% of nearline and 0.007% of enterprise disks in their first 17 months (as cited by
  Krioukov et al., 2.2).
- SSDs under power faults: 13 of 15 failed in some way, unserializable writes among the failures ([Zheng et al., FAST
  2013][zheng]); in the journal version only three SSDs of 17 and one enterprise HDD kept the expected semantics ([Zheng et
  al., TOCS 2016][zheng16]). Both read in their abstracts only: the text of the paper did not extract.
- ZFS keeps the checksum of a block in the pointer of its parent, not with the block, so a write that never reached the
  disk, or a misdirected one, mismatches at the next read and is repaired from a mirror or RAID-Z ([OpenZFS][openzfs-checksums]);
  btrfs keeps in the pointer of the parent the generation that last changed the child, and "parent transid verify failed" is
  the lost write found ([btrfs][btrfs-trouble]). Both chain to a root rewritten by copy on write.

**What follows.** Nothing a host sends can tell, at the time, what a lying drive will keep: a read is answered from its cache,
a read with FUA does not exist in Linux and only asks the drive to write its cache first, and a cache turned off is the drive's
word too. Every system read above finds a lost write **later, at a read, by something written apart from the block**, and repairs
it from redundancy. Ours does so for the data: the CRC of a sector lives in the metadata of its region, a parental checksum in
their terms, and a lost write of data is found and rebuilt from parity. What has no parent here is the metadata itself: a lost
write of a block of entries, of a copy of the bitmap or of the log leaves a valid older block, which nothing tells from the new.
That is 76, 83 and 91 to 93 (91 a lost write of data, but read when the copies of the CRC have moved on), and what the read
back of D54 was for.

| Mechanism | With an honest drive | With a drive that lies about its flushes |
| --- | --- | --- |
| A read back after a flush (D54) | Sees a write lost before the cache of the drive, or dropped by a refused flush, or with the whole cache as the drive restarted (115) | Sees nothing: answered from the cache |
| Kept entries written again after a refused flush (D56) | What a refused flush drops | Nothing: such a drive refuses nothing |
| The CRC of data in the metadata | A lost write of data, found at a read and rebuilt | The same, while the metadata and the parity are durable |
| A lost write of metadata | Not found: a valid older block | Not found |
| Versions written apart, compared at a read, the higher the newer (version mirroring) | A stale copy told by its number | The same, at a read, while the second witness lives |
| A scrub (K11) | Finds later, repairs while the redundancy holds | The same |

So the read back of D54 and the one proposed for 83 can only see a write lost before the cache, a fault no source counts
apart, since D56 writes again what a refused flush drops; and a second witness written apart, as versions, is the one way of
the sources that answers a lost write of metadata. Where it would live and whether it closes 76, 83 and 91 to 93 with crashes
is for the model, as point 1 of [What follows for K10i](#what-follows-for-k10i) above already says.

### What Linux does with FUA and with a drive that restarts, 2026-12-23

Read in the source of Linux 6.18 for K10i (112 to 115), not run.

- **A write with FUA to a drive that has none is the write and a flush after it** ([`blk-flush.c`][blk-flush]). SATA drives are taken
  to have none unless the module parameter `libata.fua` is set ([`libata-core.c`][libata-fua]); NVMe drives with a volatile cache are
  taken to have it. A device of dm or md says it has FUA whatever is below ([`dm-table.c`][dm-fua], [`md.c`][md-fua]), so what lies
  over LVM cannot ask.
- **One such flush may stand for several writes, and refused it fails them all**, and only them: a write without FUA that had ended
  before hears nothing, though its data may be dropped. The flush waits for the writes with FUA under way, 5 s at most, and each
  hardware queue has its own, so of two sent at once each may have a flush of its own.
- **A drive that restarted by itself is not told to those who write.** The SCSI layer, USB drives with it, takes the sense "power on or
  reset" for "a power glitch, or a bus reset" and sends the command again ([`scsi_lib.c`][scsi-ua]); it logs it, sends an event to
  user space, and counts it per device ([`scsi_error.c`][scsi-por]). For SATA, a flush that failed with the link is sent again after
  the reset, and its success is taken to mean that the cache is on the platter ([`libata-eh.c`][ata-flush]). What a reset of the
  controller of an NVMe drive leaves of its cache was not looked up.
- **A flush of another user of the drive**, a file system on another partition, may be the one refused: its error goes to that user alone.

So a driver may see a cache lost only by reading: after a flush the read of a block written before it comes from the medium if the
cache was lost, and from the cache if the drive lied.

### The price of D61 and of the read back, measured, 2026-12-23

For item 3 of [the step](../../plan/steps/K10i-sync-and-format.md#before-the-matrix-the-fua-of-a-drive-that-has-none-and-the-price-of-d61-the-user-2026-12-22). A
program with no driver made the writes of the driver of today and those of [D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it),
[D63](DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack) and [D64](DECISIONS.md#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header),
in their order: a file of 4 GiB on XFS, written once before and laid out as four groups of 1 GiB, `O_DIRECT`, asynchronous. A write with FUA is one
with `RWF_DSYNC`, and the count of flushes of the drive tells how Linux carries it out. Every kind went in every round, each from an empty cache of the drive;
medians, nothing else at work on the host.

- **NVMe SSD** (990 PRO, LVM), with a FUA of its own: no flush was counted but those of the program. 340 rounds. Two more runs gave 33 of the 38 medians within
  10%; the other five, small writes and a flush, went from 1.0 to 1.5 ms.
- **HDD** (ST4000VX015, 5900 rpm), with no FUA: each is a flush of the whole drive, and several at once share one. 37 rounds, one run.

| A write back of 4 KiB, ms | NVMe, 1 | NVMe, 8 at once | NVMe, 32 | HDD, 1 | HDD, 8 at once | HDD, 32 |
| --- | --- | --- | --- | --- | --- | --- |
| The data alone, no FUA: the control | 0.016 | 0.042 | 0.10 | 0.34 | 1.81 | 6.34 |
| One copy with FUA, then the data: the driver today | 3.82 | 3.89 | 2.99 | 9.6 | 50.6 | 162 |
| Both copies with FUA at once, then the data: D61 | 3.81 | 2.85 | 3.05 | 15.6 | 90.5 | 337 |
| Both with FUA in turn, then the data: `strict` | 7.34 | 7.46 | 5.50 | 21.4 | 103 | 318 |
| Both with no FUA, one flush for all under way, then the data | 1.11 | 1.04 | 1.23 | 14.5 | 86.3 | 278 |

| Without a pause, write backs a second | NVMe, 4 KiB, 1 | NVMe, 4 KiB, 32 | NVMe, 256 KiB, 1 | NVMe, 256 KiB, 32 | HDD, 4 KiB, 1 | HDD, 4 KiB, 32 | HDD, 256 KiB, 1 | HDD, 256 KiB, 32 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| The data alone, no FUA: the control | 67,590 | 336,878 | 14,807 | 26,640 | 336 | 335 | 177 | 184 |
| One copy with FUA, then the data: the driver today | 266 | 11,736 | 270 | 8,427 | 57 | 117 | 48 | 83 |
| Both copies with FUA at once, then the data: D61 | 265 | 11,516 | 270 | 8,526 | 47 | 70 | 39 | 60 |
| Both with FUA in turn, then the data: `strict` | 132 | 5,918 | 132 | 4,135 | 40 | 76 | 34 | 65 |
| Both with no FUA, one flush for all under way, then the data | 799 | 24,544 | 807 | 4,983 | 46 | 85 | 40 | 70 |

| To the ack of a flush from above, ms | NVMe, 1 write | NVMe, 32 | HDD, 1 write | HDD, 32 |
| --- | --- | --- | --- | --- |
| A rewrite, today | 4.86 | 3.87 | 16.8 | 311 |
| A rewrite, D61, D63, D64 | 6.11 | 5.35 | 33.3 | 486 |
| A rewrite, today, to the end of its sync | 6.19 | 5.03 | 27.7 | 482 |
| A first write, today | 6.19 | 5.25 | 26.3 | 313 |
| A first write, D61, D63, D64 | 2.50 | 2.54 | 33.1 | 410 |

| A publication, ms | NVMe, 1 block | NVMe, 16 | NVMe, 256 | HDD, 1 block | HDD, 16 | HDD, 256 |
| --- | --- | --- | --- | --- | --- | --- |
| The three places of each block in one header, a flush | 1.11 | 1.04 | 3.04 | 9.5 | 32.9 | 78.2 |
| One place of each read back | 0.059 | 0.12 | 0.86 | 0.32 | 1.20 | 16.7 |
| The three places in the headers of three groups, a flush | 1.41 | 1.38 | 3.44 | 21.5 | 166 | 1000 |
| One place of each read back | 0.058 | 0.12 | 0.76 | 0.34 | 21.0 | 137 |

What it says:

- **Two copies at once cost no more than one on the NVMe drive; on the HDD each is one more place to go to**: 15.6 ms against 9.6 alone and twice as long with 32 at
  once, 40% fewer write backs of 4 KiB without a pause and 28% fewer of 256 KiB. The driver of today writes its second copy too, but after the ack, and that is not in these
  two tables.
- **The ack of a rewrite comes later**: by 26 to 38% on the NVMe drive; on the HDD 33 ms against 17 alone and 486 against 311 with 32 at once. Of the 16 ms alone about 6 are
  the second copy and 10 the publication with its flush, both of them before the ack now. **To its end the sync takes a fifth longer than today's alone**, 33 ms
  against 28, and as long with 32 at once, 486 against 482. What either writes of the log is not in it.
- **The ack of a first write** comes in less than half the time on the NVMe drive, as the pair and the data go at once with no FUA, and 26 to 31% later on the HDD.
- **The read back is small on both**: 1% of the time to the ack for one block, a fifth to a quarter of the publication for 256.
- **The three places of a publication** cost much the same on the NVMe drive wherever they are. On the HDD, in the headers of three groups in place of one, they take 21 ms
  against 9.5 for one block, five times as long for 16 and thirteen for 256. Where they lie is not decided yet (D57): in one header one local damage may take all three.
- **The pair in turn**, as `strict` writes it for 114, takes up to twice as long on the NVMe drive, for nothing, as its FUA is its own. On the HDD, which needs it, 38% longer
  alone and no longer with 32 at once, as the write backs share the flushes.
- **One flush for all write backs under way in place of a FUA for each**: on the NVMe drive a write with FUA is dearer than a write and a flush of the whole cache, 3.0 to 3.8 ms
  against 1.0 to 1.5, so that gives two to three times as many of 4 KiB; of 32 of 256 KiB as many or fewer, 5.0 and 8.0 thousand a second in two runs, as the flush writes
  their data out too. On the HDD it saves less, 7% of the time alone and 18% with 32 at once. What the driver could make of it is in
  [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md#write-back-and-flushes).

### The price of a rewrite in one batch, measured, 2026-12-24

For [R4](../../plan/steps/K10i-sync-and-format.md#r4-a-rewrite-in-one-batch-2026-12-24), dropped the same day, and for [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), taken in its place, further down. A program with no
driver again, on the drives and by the rules of [the measurement before](#the-price-of-d61-and-of-the-read-back-measured-2026-12-23), but with the parities, which that one left out: 30 + 2 columns, D = 0,
the old data and both old parities read first, the pairs of the chunk and of its parities, the publication in three places and one of them read back. Rewrites of 4 KiB at random and one flush from above, to its ack;
the log is left out, as it is the same in every order. NVMe: two runs of 1042 and 971 rounds, within 6% of each other, the first given. HDD: one run of 17 rounds, 5 with 512, so a difference under a tenth says
little there.

| To the ack, ms | NVMe, 1 | NVMe, 32 | NVMe, 512 | HDD, 1 | HDD, 32 | HDD, 512 |
| --- | --- | --- | --- | --- | --- | --- |
| D61 | 14.4 | 15.4 | 127 | 126 | 2044 | 28,970 |
| One batch, the parities after a flush: R4, the first half | 7.2 | 9.1 | 32.3 | 105 | 1890 | 25,500 |
| The parities beside the publication: R4, both halves | 5.1 | 7.2 | 33.2 | 115 | 1875 | 29,430 |

At the level `strict`, with everything written read back (D63, point 2) and the publication split under two flushes in both; two more runs on the NVMe drive, of 468 and 373 rounds, each order in every round. The drive took about 1.4 ms for a
flush in the first and 2.4 in the second, for all orders alike, so both are given:

| To the ack, ms | 1 | 32 | 512 |
| --- | --- | --- | --- |
| D61 as below `strict`, for comparison | 10.0, 15.0 | 11.6, 17.6 | 47, 142 |
| D61 with each pair in turn, seven waits | 18.9, 27.5 | 19.0, 33.4 | 121, 265 |
| R4 with its batch in two parts, five waits | 6.8, 12.9 | 8.4, 15.7 | 40, 48 |

What it says:

- **On the NVMe drive the first half of R4 halves the time to the ack** of one rewrite, 7.2 ms against 14.4, takes 41% off it with 32 and three quarters with 512, 15,900 rewrites a second against 4050. The writes with FUA were two
  thirds of the time of one, 9.5 ms of the 14.4, and nine tenths with 512; each flush is 2.1 ms.
- **On the HDD it takes 17% off one rewrite, 8% off 32 and 12% off 512.** There the time goes into the places the head visits, and those are the same in both orders; what is saved is flushes, 3 for 6 with one
  rewrite.
- **The second half takes a further 30% off one rewrite on the NVMe drive and 21% off 32, and nothing off 512**, where to read the parities back costs what the flush saved. On the HDD it gave nothing: 115 ms against 105, 1875 against
  1890, 29 s against 25.
- **To read back the blocks of entries** took 0.11 ms for one rewrite on the NVMe drive, 0.40 for 32 and 4.9 for 512, a sixth of the time there at most; on the HDD 0.45 ms, 96 ms and 2.6 s, a
  tenth at most.
- **At `strict` the batch in two parts takes a fifth to a half of the time of the pairs in turn**, and less than D61 takes below that level today. The HDD was not measured for it.

**Every pair before any data**, the order of [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush): measured the same day at noon by the same program with that order in it, the NVMe drive alone, two runs of 55 s in turn, 282 to 537 rounds with
one rewrite and 32, 71 to 135 with 512, each order in every round. In one form the pairs of the chunk and of its parities go under one flush and one copy of each is read back; in the other each has a FUA, all of a write back at once. Both runs are given, as the drive took longer for a flush in some of them:

| To the ack, ms | 1 | 32 | 512 |
| --- | --- | --- | --- |
| Two parities: D61 | 14.9, 15.0 | 20.9, 20.5 | 148, 150 |
| R4, the first half | 7.7, 7.7 | 9.7, 9.8 | 42.4, 38.9 |
| Every pair first, one flush | 7.8, 7.7 | 9.8, 9.8 | 41.9, 39.0 |
| Every pair first, a FUA for each | 10.1, 10.2 | 15.4, 15.3 | 113, 117 |
| One parity: D61 | 10.1, 14.9 | 11.4, 20.4 | 53, 125 |
| Every pair first, one flush | 4.2, 7.7 | 5.1, 9.1 | 19.8, 25.1 |
| Every pair first, a FUA for each | 6.6, 10.0 | 8.7, 15.7 | 35, 105 |

With one flush it takes the time of R4, to a hundredth or two, and half the time of D61 with one parity too, which R4 did not cover below `strict`. With a FUA for each pair, and nothing of D61 given up but a wait, it takes a third off one rewrite and a quarter off 32. The HDD was not measured for it.

**At the level `strict`, and on the HDD**: measured in the night of 2026-12-25 by the same program with the two orders of that level, D61 with each copy of a pair in turn and D68 with two flushes wherever it has one. The NVMe drive with nothing else running, two runs of 55 s, 213 to 283 rounds with one rewrite and 32, 54 to 71 with 512.
The HDD once, beside checkers that write to the other drive: 9 rounds with two parities and 16 with one, 3 and 4 with 512, so a difference under a tenth says nothing there.

| To the ack, ms | NVMe, 1 | NVMe, 32 | NVMe, 512 | HDD, 1 | HDD, 32 | HDD, 512 |
| --- | --- | --- | --- | --- | --- | --- |
| Two parities: D61, below `strict` | 14.9, 14.9 | 20.7, 20.8 | 143, 148 | 132 | 2,001 | 29,692 |
| `strict`, D61 in turn | 27.3, 27.3 | 34.9, 35.0 | 264, 272 | 132 | 3,271 | 40,220 |
| `strict`, D68 | 15.3, 15.2 | 18.0, 18.1 | 50.9, 53.6 | 131 | 2,577 | 31,357 |
| One parity: D61, below `strict` | 14.5, 15.0 | 16.3, 20.3 | 132, 127 | 88 | 1,348 | 18,592 |
| `strict`, D61 in turn | 26.6, 27.5 | 29.6, 34.5 | 229, 252 | 106 | 2,223 | 26,319 |
| `strict`, D68 | 14.7, 15.2 | 16.8, 17.4 | 38.3, 41.9 | 95 | 1,831 | 20,642 |

- **On the NVMe drive D68 makes `strict` as cheap for one rewrite as D61 is below it**, and takes 1.8 times less than D61 at `strict`, five to six times less with 512.
- **On the HDD it takes a fifth off `strict`** with 32 and with 512, and still 5 to 36% more than D61 below that level: there the head decides, and `strict` sends the copies of a pair, and the places of a publication, in two goes. For one rewrite these few rounds tell no difference.

And below `strict` on the HDD, the same night, by the program of the table before that one, once: 9 rounds with two parities and 21 with one, 3 and 6 with 512.

| To the ack on the HDD, ms | 1 | 32 | 512 |
| --- | --- | --- | --- |
| Two parities: D61 | 104 | 2,067 | 30,175 |
| Every pair first, one flush (D68) | 114 | 1,873 | 25,585 |
| Every pair first, a FUA for each | 104 | 2,001 | 29,611 |
| One parity: D61 | 89 | 1,417 | 19,382 |
| Every pair first, one flush (D68) | 78 | 1,292 | 16,636 |
| Every pair first, a FUA for each | 78 | 1,399 | 19,228 |

- **Below `strict` D68 takes 9 to 15% off 32 rewrites and 512 on the HDD**, with one parity 13% off one; with two the few rounds of one rewrite say nothing. The head visits the same places in either order: what is saved is flushes, 3 in place of 6, and 5 to 7 in place of some 200 to 270 with 512, as a FUA for each pair is a flush of its own there.

**The floor: the data alone with a flush**, no pair, no parity and no publication, for the same rewrites. On the NVMe drive 2.5 ms for one, 2.6 for 32 and 3.7 for 512, by a short run of 3 rounds beside checkers, so rough. On the HDD about 11 ms, 0.16 s and 3 s: not measured by itself but taken from the phase in which D68 with one parity writes its parities and flushes, as
many writes of 4 KiB at random. So D68 with two parities takes 3 times the floor for one rewrite and 11 times for 512 on the NVMe drive, and 8 to 12 times on the HDD. One small rewrite goes to twelve places in place of one: the old data and both old parities read, the three written, and both copies of the entry of each. The first six are what any two parities cost at a small write, the other six are the format.
Long writes in a row have little of it: 1.13 times their data in bytes at 30 + 2 ([TODO_OPTIMIZATION](TODO_OPTIMIZATION.md)), as the stripe is written whole and a block of entries serves 56 chunks.

### Faults are what is counted

For faults, unlike crashes, there are counts, from distributed systems: f processes that stop need 2f + 1 replicas, f
Byzantine ones 3f + 1; Disk Paxos needs a majority of its disks. In the crash-recovery model,
[Guerraoui and Levy][guerraoui-levy] and the [thesis of Levy][levy-thesis] bound how many writes to stable storage an atomic
storage needs per operation, the log complexity [to check: the bounds themselves not read].

On one drive this carries over only as an intuition, not a theorem: to see a write lost in silence, a witness written at
another time is needed. Two copies with generations see one lost copy, not two lost writes of one cause: the data of a chunk
and its leading copy both lost, silent in the models of the step, needs a third witness, which the driver does not keep.

## Redundancy on a single drive

Read on 2026-11-17, to place the driver among what exists: what other systems give on one drive, and at what
cost. Unlike the sections above, this one comes from documentation, not from sources.

Sources: the documentation of [`dm-integrity`][int-doc], [`dm-verity`][verity-doc] and [data integrity in the
block layer][bi-doc] in Linux v7.2, [`lvmraid(7)`][lvmraid], [`zfsprops(7)`][zfsprops] and [the checksums of
OpenZFS][zfs-sum], [`mkfs.btrfs`][btrfs-mkfs], [ReFS integrity streams][refs], [par2cmdline][par2].

### Comparison of the ways on one drive

| System | Level | Detects | Corrects on one drive | Cost |
| --- | --- | --- | --- | --- |
| `dm-integrity`, standalone | Block device | A tag per sector, [silent corruption on the disk or in the I/O path][int-standalone] | No | The tags; [the journal writes everything twice][int-modes] |
| LVM RAID with `--raidintegrity` over partitions of one drive | Block device | `dm-integrity` under each image | Yes: [dm-raid reads another image and writes the good data back][lvmraid-int] | A full copy for raid1, half again for raid5 over three partitions; [the journal of integrity by default][lvmraid-mode]; on an HDD a stripe lies in partitions far apart |
| `dm-verity` with FEC | Block device, [read only][verity-ro] | A tree of hashes | Yes: [Reed-Solomon interleaved over the whole device, the hashes give the places of the erasures][verity-fec] | [About 0.8% with `fec_roots=2`][verity-roots] |
| T10 PI (DIF, DIX) | Drive and HBA | [8 bytes per sector with a 16-bit CRC][bi-dif] | No | Drives formatted [with 520 or 4104 byte sectors][bi-dif] |
| ZFS, `copies=2` or 3 | Filesystem | [A checksum per block, in its block pointer][zfs-sum] | Yes, [from another copy][zfs-sum] | [Space ×2 or ×3; the copies go to different disks when possible][zfsprops] |
| btrfs, data in `DUP` | Filesystem | crc32c by default, see [Other systems](#other-systems) | Yes, from the other copy | Space ×2; [an SSD may keep the two copies once, or in one unit that dies with both][btrfs-mkfs] |
| ReFS, integrity streams | Filesystem | A checksum of the data of a file | [Only on a mirror or parity space; on a bare drive an error][refs] | [Every write is allocated anew, so files fragment][refs] |
| par2 | Files, by hand | Its own checksums | Yes: [Reed-Solomon recovery files of the size chosen][par2] | The size chosen; made and used by hand, over files that no longer change |
| `dm-dcorr` | Block device | CRC64 per 512 B sector, two copies, with the place and the salt | Yes: [Reed-Solomon between chunks of one stripe far apart, the CRCs give the places of the erasures](ARCHITECTURE.md#rebuild) | By default about 3% for the metadata and 6.25% for the parity |

### What follows

- **Correction on one writable drive, below any filesystem, at less than a full copy** can be assembled today
  only by hand: LVM raid5 with integrity over three partitions of one drive. It is not made for it: three
  members of a stripe far apart on an HDD, writes multiplied by RAID and by the journal, and detection only after
  the tags of the whole device are [initialized][lvmraid-init]. Filesystems give it at a full copy, and only for
  themselves.
- **`dm-verity` is the closest model for the correction stage**: it corrects with Reed-Solomon over blocks
  interleaved across the device, and uses its hashes for the places of the erasures, as point 1 of
  [the section above](#what-the-failures-mean-for-this-driver) plans with the CRCs. It is read only, so it never updates
  its parity, which is the hard thing for us.
- **Copies on one drive share its fate.** btrfs warns that an SSD may deduplicate the copies or keep them in one
  unit, as point 9 of [the section above](#what-the-failures-mean-for-this-driver) says for our metadata; and nothing on
  one drive survives the loss of the whole drive.
- **Crash consistency without a journal** sets the driver apart from `dm-integrity`, which [either journals
  every write or, with a bitmap, loses detection in the regions dirty at a crash][int-bitmap]: two copies of the
  CRCs and the settle cost one FUA metadata write per write back, and nothing is left unchecked, see
  [A write cut short by a crash](#a-write-cut-short-by-a-crash-two-crcs).

[wc]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-writecache.c?h=v7.2
[wc-doc]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/Documentation/admin-guide/device-mapper/writecache.rst?h=v7.2
[wc-wm]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-writecache.c?h=v7.2#n22
[wc-neighbours]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-writecache.c?h=v7.2#n2029
[wc-read]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-writecache.c?h=v7.2#n1349
[wc-err]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-writecache.c?h=v7.2#n1443
[wc-keep]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-writecache.c?h=v7.2#n1729
[wc-copy]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-writecache.c?h=v7.2#n1381
[wc-commit]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-writecache.c?h=v7.2#n793
[wc-resume]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-writecache.c?h=v7.2#n1066
[wc-flush]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-writecache.c?h=v7.2#n1502
[wc-wait]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-writecache.c?h=v7.2#n1476
[int]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2
[int-doc]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/Documentation/admin-guide/device-mapper/dm-integrity.rst?h=v7.2
[int-jsize]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n4850
[int-commit]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n2820
[int-writer]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n3066
[int-merge]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n2960
[int-copy]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n2208
[int-tag]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n1412
[int-jread]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n2158
[int-err]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n380
[int-fail]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n2299
[int-bit]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n3445
[int-bitflush]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n3463
[int-skip]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n2480
[int-recalc]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n3218
[int-recheck]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n1795
[int-sleep]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n2375
[buf]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-bufio.c?h=v7.2
[buf-h]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/include/linux/dm-bufio.h?h=v7.2
[buf-size]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-bufio.c?h=v7.2#n2509
[buf-limit]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-bufio.c?h=v7.2#n38
[buf-wm]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-bufio.c?h=v7.2#n1737
[buf-shrink]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-bufio.c?h=v7.2#n2419
[buf-bio]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-bufio.c?h=v7.2#n1337
[buf-read]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-bufio.c?h=v7.2#n1871
[buf-clean]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-bufio.c?h=v7.2#n1460
[buf-release]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-bufio.c?h=v7.2#n2065
[buf-async]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-bufio.c?h=v7.2#n2194
[buf-map]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-bufio.c?h=v7.2#n1956
[buf-hold]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/include/linux/dm-bufio.h?h=v7.2#n51
[ebs]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-ebs-target.c?h=v7.2
[ebs-write]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-ebs-target.c?h=v7.2#n227
[bbr-patch]: https://evms.sourceforge.net/patches/2.5.0/kernel/dm-bbr.patch
[bbr-list]: https://listman.redhat.com/archives/dm-devel/2007-February/004562.html
[md-doc]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/Documentation/admin-guide/md.rst?h=v7.2#n625
[raid1-narrow]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/raid1.c?h=v7.2#n2517
[jbd2-log]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/fs/jbd2/commit.c?h=v7.2#n752
[jbd2-flags]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/include/linux/jbd2.h?h=v7.2#n1399
[jbd2-commit]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/fs/jbd2/commit.c?h=v7.2#n153
[jbd2-abort]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/fs/jbd2/commit.c?h=v7.2#n892
[pinheiro]: https://www.usenix.org/legacy/events/fast07/tech/full_papers/pinheiro/pinheiro.pdf
[bb-smart]: https://www.backblaze.com/blog/what-smart-stats-indicate-hard-drive-failures/
[schroeder]: https://www.usenix.org/conference/fast16/technical-sessions/presentation/schroeder
[maneas]: https://www.usenix.org/conference/fast20/presentation/maneas
[bairava]: https://www.usenix.org/legacy/event/fast08/tech/full_papers/bairavasundaram/bairavasundaram.pdf
[krioukov]: https://www.usenix.org/legacy/event/fast08/tech/full_papers/krioukov/krioukov.pdf
[zheng]: https://www.usenix.org/conference/fast13/technical-sessions/presentation/zheng
[bairava07]: https://pages.cs.wisc.edu/~remzi/Classes/739/Fall2015/Papers/latent-sigmetrics07.pdf
[schroeder10]: https://static.usenix.org/events/fast10/tech/full_papers/schroeder.pdf
[iron]: https://research.cs.wisc.edu/wind/Publications/iron-sosp05.html
[afraid]: https://www.usenix.org/conference/usenix-1996-annual-technical-conference/afraid-frequently-redundant-array-independent
[paritylog]: https://pdl.cmu.edu/PDL-FTP/ParityLogging/ISCA93.abstract.shtml
[schroeder07]: https://www.cs.utoronto.ca/~bianca/papers/fast07.pdf
[jiang]: https://www.usenix.org/legacy/events/fast08/tech/full_papers/jiang/jiang_html/paper.html
[han]: https://www.usenix.org/conference/fast21/presentation/han
[meza]: https://users.ece.cmu.edu/~omutlu/pub/flash-memory-failures-in-the-field-at-facebook_sigmetrics15.pdf
[lu]: https://www.usenix.org/conference/atc22/presentation/lu
[cai]: https://arxiv.org/abs/1706.08642
[zheng16]: https://www.ece.iastate.edu/~mai/docs/papers/2016TOCS-SSDFault.pdf
[zhang]: https://static.usenix.org/events/fast10/tech/full_papers/zhang.pdf
[gunawi]: https://www.usenix.org/conference/fast18/presentation/gunawi
[gunawi-tos]: https://ucare.cs.uchicago.edu/pdf/tos18-failSlowHw.pdf
[hpe]: https://www.hpe.com/us/en/services/sas-ssd-advisory.html
[ahmadian]: https://arxiv.org/abs/1805.00140
[tseng]: https://cseweb.ucsd.edu/~swanson/papers/DAC2011PowerCut.pdf
[zheng-tocs]: https://www.ece.iastate.edu/~mai/docs/papers/2016TOCS-SSDFault.pdf
[chen-tos]: https://rubaolee.github.io/paper_pdfs/2016-ssd.pdf
[kang]: https://files.usenix.org/s3fs-public/cdn/hotstorage14-paper-kang.pdf
[schlosser]: https://www.usenix.org/legacy/event/fast05/tech/schlosser/schlosser_html/
[huang]: https://msstconference.org/MSST-history/2007/Papers/14.Huang.pdf
[aghayev]: https://www.usenix.org/system/files/conference/fast15/fast15-paper-aghayev.pdf
[lightnvm]: https://www.usenix.org/conference/fast17/technical-sessions/presentation/bjorling
[btrfs-mkfs]: https://btrfs.readthedocs.io/en/stable/mkfs.btrfs.html
[bcachefs]: https://lwn.net/Articles/1040120/
[int-seed]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n1668
[int-salt]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-integrity.c?h=v7.2#n4170
[int-standalone]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/Documentation/admin-guide/device-mapper/dm-integrity.rst?h=v7.2#n23
[int-bitmap]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/Documentation/admin-guide/device-mapper/dm-integrity.rst?h=v7.2#n28
[int-modes]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/Documentation/admin-guide/device-mapper/dm-integrity.rst?h=v7.2#n75
[verity-doc]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/Documentation/admin-guide/device-mapper/verity.rst?h=v7.2
[verity-ro]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/Documentation/admin-guide/device-mapper/verity.rst?h=v7.2#n7
[verity-roots]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/Documentation/admin-guide/device-mapper/verity.rst?h=v7.2#n119
[verity-fec]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/Documentation/admin-guide/device-mapper/verity.rst?h=v7.2#n223
[bi-doc]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/Documentation/block/data-integrity.rst?h=v7.2
[bi-dif]: https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/Documentation/block/data-integrity.rst?h=v7.2#n45
[lvmraid]: https://man7.org/linux/man-pages/man7/lvmraid.7.html
[lvmraid-int]: https://man7.org/linux/man-pages/man7/lvmraid.7.html#DATA_INTEGRITY
[lvmraid-mode]: https://man7.org/linux/man-pages/man7/lvmraid.7.html#DATA_INTEGRITY
[lvmraid-init]: https://man7.org/linux/man-pages/man7/lvmraid.7.html#DATA_INTEGRITY
[zfsprops]: https://openzfs.github.io/openzfs-docs/man/master/7/zfsprops.7.html
[zfs-sum]: https://openzfs.github.io/openzfs-docs/Basic%20Concepts/Data%20Storage/Checksums.html
[refs]: https://learn.microsoft.com/en-us/windows-server/storage/refs/integrity-streams
[par2]: https://github.com/Parchive/par2cmdline
[guerraoui-levy]: https://infoscience.epfl.ch/record/83824/files/paper.pdf?version=1
[levy-thesis]: https://infoscience.epfl.ch/items/e7415266-cef6-445f-aa09-78889951ac73?ln=en
[fua-read-patch]: https://patchwork.kernel.org/project/linux-block/patch/20250311201518.3573009-14-kent.overstreet@linux.dev
[fua-read-reply]: https://patchwork.kernel.org/comment/26289691
[fua-libata]: https://lore.kernel.org/all/Y7QnXs7ztFdTfChd@x1-carbon/T/
[blk-flush]: https://github.com/torvalds/linux/blob/v6.18/block/blk-flush.c#L10-L52
[libata-fua]: https://github.com/torvalds/linux/blob/v6.18/drivers/ata/libata-core.c#L123-L125
[dm-fua]: https://github.com/torvalds/linux/blob/v6.18/drivers/md/dm-table.c#L2076-L2077
[md-fua]: https://github.com/torvalds/linux/blob/v6.18/drivers/md/md.c#L6110
[scsi-ua]: https://github.com/torvalds/linux/blob/v6.18/drivers/scsi/scsi_lib.c#L809-L824
[scsi-por]: https://github.com/torvalds/linux/blob/v6.18/drivers/scsi/scsi_error.c#L489-L560
[ata-flush]: https://github.com/torvalds/linux/blob/v6.18/drivers/ata/libata-eh.c#L3536-L3580
[openzfs-checksums]: https://openzfs.github.io/openzfs-docs/Basic%20Concepts/Checksums.html
[btrfs-trouble]: https://btrfs.readthedocs.io/en/latest/trouble-index.html
