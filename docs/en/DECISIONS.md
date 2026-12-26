# Decisions

Why dm-dcorr is built the way [ARCHITECTURE.md](ARCHITECTURE.md) describes. Each decision says why a choice was
needed, which options were on the table, what was chosen and why, with the reading behind it in
[RESEARCH.md](RESEARCH.md). A decision is changed only by a new one that says it supersedes it; superseded
decisions stay here for their reasoning. "The user" is the author of the project, who settles each design point.

| # | Date | Decision | Status |
| --- | --- | --- | --- |
| [D1](#d1-tests-run-in-a-vm-crashes-are-replayed-from-a-log) | stage 1 | Tests run in a VM; crashes are replayed from a log | In force |
| [D2](#d2-device-mapper-splits-requests-at-chunk-boundaries) | 2026-11-09 | Device mapper splits requests at chunk boundaries | In force |
| [D3](#d3-nothing-on-the-io-path-can-fail-to-allocate) | 2026-11-09 | Nothing on the I/O path can fail to allocate; waits only in `dcorr_map` and the worker | In force |
| [D4](#d4-a-write-back-cache-of-our-own-in-ram) | 2026-11-10, 11-11 | A write back cache of our own in RAM, before the format | In force |
| [D5](#d5-a-write-cut-short-by-a-crash-two-crcs) | 2026-11-11 | A write cut short by a crash: two CRCs | Realized as D10 |
| [D6](#d6-a-failed-write-back-stays-in-ram) | 2026-11-11 | A failed write back stays in RAM; flushes fail meanwhile | In force |
| [D7](#d7-simplest-first-in-the-cache) | 2026-11-11 | Simplest first in the cache: FUA as a flush, waits for an entry under write back | In force, for optimization |
| [D8](#d8-reads-in-flight-instead-of-chunk-locks) | 2026-11-11 | Reads in flight in the tree of the cache instead of chunk locks | In force |
| [D9](#d9-metadata-in-an-area-per-region) | 2026-11-11 | Metadata in an area per region | In force |
| [D10](#d10-the-two-copies-of-the-metadata-are-the-two-crcs) | 2026-11-14 | The two copies of the metadata are the two CRCs | In force |
| [D11](#d11-metadata-in-ram) | 2026-11-14 | Metadata in RAM, a pool of its own | In force |
| [D12](#d12-streets-after-the-format) | 2026-11-14 | Streets after the format, their shape decided | In force, order changed by D21; metadata sectors are blocks since D34 |
| [D13](#d13-the-threat-model) | 2026-11-15 | The threat model, after the reading on drive failures | In force |
| [D14](#d14-the-crc-stays-per-512-byte-sector) | 2026-11-15 | The CRC stays per 512-byte sector | In force |
| [D15](#d15-no-reserved-area) | 2026-11-15 | No reserved area for failed write backs | In force |
| [D16](#d16-a-superblock-written-by-a-utility-in-userspace) | 2026-11-15 | A superblock written by a utility in userspace | In force; its two copies superseded by D17 |
| [D17](#d17-groups) | 2026-11-15 | Groups, a superblock in each, parity reserved in columns | In force; its 30+2 columns to be superseded by D29 |
| [D18](#d18-a-bitmap-of-written-chunks) | 2026-11-15 | A bitmap of written chunks, a bit on the device meaning durable data | In force |
| [D19](#d19-the-seed-salt-logical-sector-data) | 2026-11-15, 11-16 | The seed: salt, logical sector, data | In force |
| [D20](#d20-discard-through-the-bitmap) | 2026-11-16 | Discard through the bitmap; no write zeroes yet | In force; write zeroes superseded by D23 |
| [D21](#d21-device-mapper-integration-and-docs-before-streets) | 2026-11-16 | Device mapper integration and docs before streets | In force |
| [D22](#d22-errors-as-a-signal-counters-one-event-the-name-of-the-device) | 2026-11-16 | Errors as a signal: counters, one event, the name of the device | In force |
| [D23](#d23-the-limits-of-the-lower-device-and-write-zeroes) | 2026-11-16 | The limits of the lower device, and write zeroes | In force; supersedes the write zeroes of D20; its refusal of 4 KiB logical blocks superseded by D34 |
| [D24](#d24-the-probe-starts-from-the-largest-size-of-a-group) | 2026-11-30 | The probe of group 1 starts from the largest size of a group | In force |
| [D25](#d25-one-device-of-the-driver-per-format) | 2026-11-30 | One device of the driver per format, by the UUID of its superblock | In force |
| [D26](#d26-a-discard-zeroes-the-metadata-of-its-written-chunks) | 2026-11-30 | A discard zeroes the metadata of its written chunks, at the sync that makes it durable | In force; a tombstone instead of zeros while the stripe is not recomputed, by D44 |
| [D27](#d27-a-reload-takes-the-bitmap-the-old-table-failed-to-write) | 2026-11-30 | A reload takes the bitmap the old table failed to write | In force |
| [D28](#d28-correction-before-the-baseline) | 2026-12-01 | Correction before the baseline; no numbers for the driver before the cache | In force; the stages after correction ordered by D41 |
| [D29](#d29-the-redundancy-is-chosen-at-the-format-k--m-both-per-device) | 2026-12-01 | The redundancy is chosen at the format: k + m, both per device | In force for the choice at the format and the parity written with each write back; its stripe cache moved to correction by D35 |
| [D30](#d30-the-format-stays-version-1-until-the-release) | 2026-12-01 | The format stays version 1 until the release, 1.0.0 | In force |
| [D31](#d31-stripes-columns-over-the-group-regions-inside-a-column) | 2026-12-01 | Stripes: columns over the group, regions inside a column, bands | In force for the layout, c and m per device; the bands as units of the stripe cache and of the scrub to come; the order of the logical chunks superseded by D45 |
| [D32](#d32-the-write-hole-a-log-of-dirty-stripes) | 2026-12-01 | The write hole: a log of dirty stripes | In force |
| [D33](#d33-parity-slots-two-copies-of-their-metadata-a-crc-of-their-physical-place) | 2026-12-01 | Parity slots: two copies of their metadata, a CRC of their physical place | In force but the discard of a parity slot, moved to optimization by D43 |
| [D34](#d34-metadata-in-blocks-of-4-kib) | 2026-12-01 | Metadata in blocks of 4 KiB, lower devices with 4 KiB logical blocks | In force |
| [D35](#d35-the-cache-keyed-by-the-physical-slot-and-the-stripe-cache-in-the-correction-stage) | 2026-12-01 | The cache keyed by the physical slot, and the stripe cache in the correction stage | In force for the key of the cache and parity entries of a delta or of a whole parity, in a pool of their own; the stripe cache postponed by D39 |
| [D36](#d36-tools-against-deadlocks) | 2026-12-01 | Tools against deadlocks | In force; the TLA+ model is that of D37 |
| [D37](#d37-the-protocol-of-parity-and-of-the-log) | 2026-12-03 | The protocol of parity and of the log | Checked by TLC; in the code but the reconstruct-write and the full stripe of the stripe cache in point 5, postponed with it; point 9 reworded on 2026-12-05; extended by D39; points 1, 5, 6 and 8 brought to the code on 2026-12-06 (D40) |
| [D38](#d38-the-code-reed-solomon-over-gf2⁸-with-a-cauchy-matrix) | 2026-12-03 | The code: Reed-Solomon over GF(2⁸) with a Cauchy matrix | In force |
| [D39](#d39-deferred-parity) | 2026-12-05 | Deferred parity: up to D members of a stripe written without its parity, the parity of their new data kept in RAM | Checked by TLC; in the code; point 5 reworded on 2026-12-05 |
| [D40](#d40-trace-validation-of-the-driver-against-the-model) | 2026-12-06 | Trace validation: the events of the protocol a run of the driver gives, checked by TLC as a behaviour of the model, each stripe apart | In force; `deploy/farm.py trace` checks the tests of parity |
| [D41](#d41-the-order-of-the-stages-after-correction) | 2026-12-06 | The order of the stages after correction: the requirements that change the format or a hot path before the optimization, the others after it | In force; the choices of the format moved into stage 2 by D46; the models joined in correction by D48, only their proof at any bounds after the optimization |
| [D42](#d42-the-rebuild-at-a-read) | 2026-12-07 | The rebuild at a read: erasures per sector, deferred members as unknowns, the CRC of the member checked, in both copies in a stripe to recompute, written in place without parity | Checked by TLC; in the code, its trace checked; point 5 reworded on 2026-12-08 |
| [D43](#d43-discard-and-write-zeroes-with-parity) | 2026-12-09 | Discard and write zeroes with parity: the bit of the stripe in the log before the clear of a member written, the stripe marked for its resync | Checked by TLC; in the code, its trace checked |
| [D44](#d44-the-rebuild-with-a-discarded-member) | 2026-12-10 | The rebuild with a discarded member: until the resync, the members cleared tried as zeros, as unknowns and with their data below; a tombstone in the entry of one whose clear is durable before its stripe is recomputed | Checked by the model checker; in the code |
| [D45](#d45-the-logical-chunks-interleaved-by-stripes) | 2026-12-12 | The logical chunks interleaved by stripes, in units of u slots of a region, the physical layout of D31 kept | In the code |
| [D46](#d46-the-choices-of-the-format-with-the-requirements-that-change-it) | 2026-12-12 | The choices of the format taken with the requirements that change it, in stage 2, after the first baseline | In force |
| [D47](#d47-what-a-mechanism-costs-is-tested-the-benchmark-only-measures) | 2026-12-13 | What a mechanism costs in bytes and requests below is tested as its correctness is, against what its design says; a benchmark only measures | In force since K10g |
| [D48](#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them) | 2026-12-13 | The models: the contract on top as a monitor of the history, a model per mechanism with interface guarantees stated over that history, slices across the mechanisms | Chosen; to be done in K10h |
| [D49](#d49-how-many-faults-at-once-the-driver-stands) | 2026-12-16 | How many faults at once the driver stands: one with any crashes, two of one cause without silent wrong data, more only where it is cheap | In force; the faults open today are measured by it in K10i; two lost writes of one write back a limit since 2026-12-21 |
| [D50](#d50-a-table-flushes-the-lower-device-before-it-reads-anything) | 2026-12-17 | A table flushes the lower device at every resume before it reads anything; if that is refused three times it is shut: it reads, and writes nothing until the next resume | Checked by the model checker; in the code, its traces checked |
| [D51](#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only) | 2026-12-18 | A fresh chunk, written back since the last sync, is accepted by its leading copy only; a discard writes back the parity entries of its stripes before it marks them | Checked by the model checker; in the code |
| [D52](#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds) | 2026-12-18 | The pin marks stay until the last flush of a sync succeeds: kept by a suspend whose sync failed and handed to the next table as the bitmap is, and kept by a sync whose last flush is refused | Checked by the model checker; in the code, its traces checked |
| [D53](#d53-a-table-read-only-writes-nothing-to-the-lower-device) | 2026-12-18 | A table read only writes nothing to the lower device: it marks the stripes of the log in RAM, settles nothing and gives what it rebuilds to the read alone | Checked by the model checker; in the code |
| [D54](#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back) | 2026-12-21 | The order of the sync: the trailing copies and both copies of the bitmap of written chunks before the ack, each copy read back after its flush; a resume takes the bit from the copies alone and writes the copy chosen over the other before it serves | Checked by the model checker; not in the code |
| [D55](#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block) | 2026-12-21 | The log: a write back waits for both copies of its bit, a second copy refused writes the block again; a block of the log with a copy invalid is taken with every bit set and a generation above any, from the clock | Checked by the model checker; not in the code |
| [D56](#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them) | 2026-12-21 | Kept entries: the data and the parity written back stay in RAM until a flush covers them, are written again by the next sync after a refused flush, and are let go after three refused in a row | Checked by the model checker; not in the code |
| [D57](#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups) | 2026-12-22 | The bitmap of written chunks published: a new generation into three places of the other of two groups, the group before left as it is; a resume takes the largest generation read, writes it over the places of its group that do not read as it and cancels the unread places of the other; no read back, but for one place since D63 | Checked by the model checker; not in the code |
| [D58](#d58-a-cancel-is-two-writes-with-fua-in-turn-the-mark-t-then-end) | 2026-12-22 | A cancel of D57 is two writes with FUA in turn, the mark T then End, each waited for; a resume that reads T in the other group writes both again | Checked by the model checker; not in the code |
| [D59](#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks) | 2026-12-22 | A generation in every sector of each copy of a block of entries, telling the copy too; their table published with the bitmap of written chunks in every sync that wrote entries; a copy below the table, or not its own, is stale and accepts nothing | Checked by the model checker in the slice; not in the code |
| [D60](#d60-three-levels-of-reliability-over-one-format-above-a-floor-of-guarantees) | 2026-12-22 | Three levels of reliability, strict, balanced by default and optimize, choosing which defences are on, never the format; no level gives wrong data without an error with one fault and crashes; a defence that costs only at a resume is on at every level | Not in the models nor in the code: a step before the first baseline |
| [D61](#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) | 2026-12-22 | Both copies of a block of entries are written at once before the data, each with the new CRC and the one in force before it; the table of generations takes the one before out of force (in the models only) |
| [D62](#d62-a-write-with-fua-that-fails-counts-as-a-refused-flush-and-a-block-it-may-have-dropped-is-written-again) | 2026-12-23 | Any write with FUA that fails counts as a refused flush: the kept entries are written again, the other copy of a pair alone, and a block of entries last written with no FUA before its generation is published | Checked by the model checker; not in the code |
| [D63](#d63-the-publication-read-back-after-its-flush-before-the-ack) | 2026-12-23 | One place of each block published is read back after the flush, before the ack, at every level, as the drive may have lost its cache with nothing told; not there, the block is published again once, then the sync fails; at `strict` also what was written since the last good flush | Point 1 checked by the model checker, point 2 in a copy of the slice; not in the code |
| [D64](#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header) | 2026-12-23 | The bits of the chunks and the generations of their blocks of entries are in one block of the header, for the same whole regions, so that no crash parts them; its layout byte by byte; the generations of 4 bytes compared by their difference | Checked by the model checker but for the widths; not in the code nor in the format |
| [D65](#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write) | 2026-12-23 | A reload takes over the entries its suspend failed to write, those that failed and the kept ones, beside the bitmap and the pin marks, whatever the next table may do; one read only or shut fails the flushes from above while it holds any; a removal still loses them | Checked by the model checker; not in the code |
| [D66](#d66-a-stripe-operation-waits-for-a-sync-after-a-write-back-that-failed) | 2026-12-23 | A stripe operation that reads the members, the resync among them, waits for a sync while a write back of one of them has failed since the last one, as the drive may have taken that data into its cache alone; then the member is settled in place first | Checked by the model checker; not in the code |
| [D67](#d67-a-rebuild-tries-each-discarded-member-both-ways) | 2026-12-23 | In a stripe to recompute a rebuild tries each discarded member as zeros and by its data below, in every choice of them, one with a tombstone also as an unknown, the CRC of the member lost deciding; how many values it may try is set with the driver, once the CRC and its width are chosen | Checked by the model checker; not in the code |
| [D68](#d68-every-pair-goes-before-any-data-all-under-one-flush) | 2026-12-24 | In a stripe at rest every pair, of the chunks and of their parities, goes before any data, all with no FUA under one flush, one copy of each block read back; then the data with the parities; at `strict` a flush after each copy, and one over the data. With it, for every order: both CRCs of a parity in force while its stripe waits for its resync, the bits of parity slots by slot, and every other chunk of a stripe marked tried as an unknown | Checked by the model checker; not in the code |

## D1. Tests run in a VM; crashes are replayed from a log

**Why a choice was needed.** A kernel driver under development can take the machine down, and its hardest
property, what survives a crash, cannot be checked by pulling the plug.

**Options.** Tests on the host; a VM per run with virtme-ng; a QEMU VM with a debug kernel and SSH. For crashes:
real power cuts, or a log of the writes below the driver replayed to a clean device.

**Chosen.** Everything runs in a QEMU VM with a debug kernel (KASAN, lockdep, kmemleak), driven by
`deploy/vm.sh`, never on the host ([DEPLOY.md](DEPLOY.md)). Crash consistency is tested with `dm-log-writes`
below the driver: replaying a prefix of its log to a clean device gives the state after a crash at that point.
Failures of the lower device are made with `dm-dust`, `dm-flakey` and `dm-delay` ([TESTS.md](TESTS.md)).

**Why.** The user already had the VM; a debug kernel finds memory and locking bugs the tests would not see. A
replay checks every point between two flushes, which no number of power cuts does. Its limit: the log is in the
order writes complete, so an order inside one flush is checked in the log itself, not by replays.

## D2. Device mapper splits requests at chunk boundaries

**Why a choice was needed.** The first version paired every upper bio with lower bios by hand, and synchronizing
overlapping upper bios with lower bios in flight was the main source of complexity and bugs, a use-after-free
among them.

**Options.** Point fixes to that pairing; or letting device mapper split each bio at chunk boundaries
(`max_io_len`) and keeping the state of a piece in its per-bio data.

**Chosen.** Device mapper splits; a piece lives in the per-bio data of its bio.

**Why.** It removes the pairing bugs at once. It is an interim step: a large request becomes many 4 KiB pieces,
which costs throughput, and the cache (D4) and streets (D12) were planned to take the aggregation over, so no
complex machinery was to be built around the pairing.

## D3. Nothing on the I/O path can fail to allocate

**Why a choice was needed.** Workers that waited for memory or a lock hung the device, as they also run the
completions that give those back; and a bio-based device has no request queue to bound the load.

**Chosen.** Nothing on the I/O path allocates in a way that can fail: per-bio data, embedded structures, pools
allocated with the target. All waiting happens in `dcorr_map` or in the worker of the cache; the workers of
`io_wq` never wait. `dcorr_map` never waits for a lower bio of its own. At most 4096 lower reads and jobs in flight per
device, waited for in `dcorr_map`, counted in `dmsetup status`.

**Why.** The rules make a hang under memory pressure impossible by construction, and `test_memory.py` checks it
with fault injection. 4096 of them are 16 MiB of data, more than any disk queue, so ordinary load never waits.

## D4. A write back cache of our own in RAM

**Why a choice was needed.** With requests cut at chunks (D2) every 4 KiB is its own metadata request, and the
pages of the layer above may change after their CRC is computed (the stable page problem). The cache also
changes the I/O path, the unit of the format and how flushes work, so it had to come before the format.

**Options**, from [RESEARCH.md](RESEARCH.md#caches-and-integrity-in-device-mapper): `dm-bufio` for the data;
a structure of our own in the shape of the pmem mode of `dm-writecache`; keeping clean data too or only dirty.

**Chosen.** On 2026-11-10: the cache copies the data of an upper bio into pages of the driver and aggregates
writes; CRC and ECC are computed only towards the lower device; it comes right after the test base. On
2026-11-11: a structure of our own (a pool allocated up front, a tree by chunk, a list by age, two watermarks
and an age for write back), the chunk as its unit, only dirty data kept, no `dm-bufio`.

**Why.** Copying ends the stable page problem and separates the bios from above from the bios below, so the
driver can build its own large requests. `dm-bufio` is made for metadata: it refuses to run from `map`, lets a
thread hold one buffer, and `dm-ebs` writes the dirty buffers before completing each batch, so nothing would be
deferred. A structure of our own keeps write back under the control of the driver. Unlike `dm-writecache`, a
flush has to reach the lower device, as RAM is volatile.

## D5. A write cut short by a crash: two CRCs

**Why a choice was needed.** Point 3 of the contract: after a crash each sector reads its old or its new
contents. Data and metadata are separate writes, and a drive is atomic only per sector, so a crash between them
leaves data that does not match its CRC.

**Options** ([RESEARCH.md](RESEARCH.md#a-write-cut-short-by-a-crash-two-crcs)):

| Option | How | Cost |
| --- | --- | --- |
| A bitmap, as in `dm-integrity` | Mark the regions of a write back dirty, flush, write; after a crash recompute their CRCs | No detection in the regions dirty at the crash |
| Two CRCs | Metadata holds the old and the new CRC, made durable before the data; a read takes either | Keeps detection; ECC needs the old and the new redundancy |
| A journal | Every write goes to a journal first | Every write twice; `dm-integrity` loses half its throughput |

**Chosen.** Two CRCs, no journal of the cache.

**Why.** No blind spot and no double write, and it fits the format. What it requires: the metadata durable
before the data, the old CRCs known, a way to tell which CRC is current after a crash. How it was realized is
D10.

## D6. A failed write back stays in RAM

**Why a choice was needed.** With a write back cache the bio has completed before its write back fails, so the
error has to reach the layer above some other way, and the data must not be lost.

**Options.** One error for the whole device, as `dm-writecache` and `dm-integrity` do (writes or everything
fail); an error per chunk; a reserved area to put the chunk elsewhere (D15).

**Chosen.** The error is per chunk: the data stays in RAM, every flush fails while such a chunk remains, and it is
retried on a flush, a suspend, or a new write to it; when such chunks fill the cache, new writes are refused and
reads go on. A suspend cannot fail, so a chunk that still fails then is lost, named in the kernel log. Since
[D65](#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write), in the models only, a removal alone
loses it: a reload takes it over.

**Why.** A flush that succeeds promises that the data is on the device, so it must fail; but one bad place must
not stop the whole device, whose purpose is to keep the rest readable. Retrying only at those moments needs no
timer of its own.

## D7. Simplest first in the cache

**Why a choice was needed.** Several behaviours of the cache had a simple and a fast form.

**Chosen**, each left for the optimization stage ([TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md)):

- **A FUA write goes the way of a flush**: everything dirty is written back and the lower device flushed. One
  path of code.
- **A partial chunk keeps a mask** of its dirty sectors; write back writes only those, without reading the
  rest.
- **A write to a chunk under write back waits** in `dcorr_map`, counted. A second copy of the chunk, as in
  `dm-writecache`, is the likely final answer.
- **Defaults are constants:** 64 MiB of cache, write back from 50% used down to 45%, an age of 1 s.

**Why.** Correctness first, with counters to show where the simple form costs; the numbers of the baseline
decide what to optimize.

## D8. Reads in flight instead of chunk locks

**Why a choice was needed.** A piece of I/O locked its chunk, and pieces waited on a list of the lock. A street (D12) spans
many chunks, and a piece may not hold many chunk locks; with the cache there were two state machines, the locks and
the entries.

**Options.** Keep chunk locks and take them for every chunk of a street; or register the reads of the lower device
in flight in the tree of the cache, as `dm-integrity` keeps its ranges in flight.

**Chosen**, on 2026-11-11, before streets: a read of the lower device is in the tree of reads of the cache while in
flight; a write back waits for the reads in flight on its chunk, and new reads of its clean sectors wait for the
write back. The jobs of the chunks of one metadata sector go one at a time.

**Why.** A read that met a write back could see the data of one version and the CRC of another; this rule is all
that is needed to prevent it, and the node lives in the per-bio data of the read, so nothing is allocated. One
state machine in the driver instead of two.

## D9. Metadata in an area per region

**Why a choice was needed.** On 2026-11-10 the metadata stayed next to its chunk, a metadata sector after every 8
data sectors, until the proportions were measured. Two CRCs (D5) then made the metadata a write that must
complete before the data, and the driver is meant for SSDs and HDDs both.

**Options.** Metadata after each chunk; one area for the whole device; an area per region, as in `dm-integrity`.

**Chosen**, on 2026-11-11, an idea of the user: regions of 1024 slots, each with its metadata area in front of
the slots, entries of 64 bytes packed 8 to a sector, and room for a copy of the area in the next region.

**Why.**

- **Two CRCs**: with metadata after every chunk a street became a row of scattered metadata writes, then the data;
  with an area per region it is two sequential requests.
- **Alignment**: chunks at `9k` were not aligned to 4 KiB, so a drive with 4 KiB physical sectors did a
  read-modify-write for every chunk, and a lower device with 4 KiB logical blocks could not work at all.
- **Density**: a sector per chunk used 64 of its 512 bytes, 12.5% of the device; packed, 1.6%, 3.1% with the
  copy, small enough to keep what is hot of it in RAM.
- **Locality**: a region of 4 MiB keeps the metadata near its data on an HDD; one area for the device would put
  a seek between them.
- **The copy** guards a failed metadata sector, which now covers 8 chunks.

## D10. The two copies of the metadata are the two CRCs

**Why a choice was needed.** D5 asked for an old and a new CRC per sector; a pair in one entry would double the
entry, and the copy of D9 would cost a second write for every change of metadata anyway.

**Options.** A pair of CRCs in one entry, with an epoch to tell which is current after a crash; or the two copies
of the metadata as the two slots.

**Chosen**, on 2026-11-14, an idea of the user: the leading copy gets the new CRC with a FUA write before the
data; the trailing copy keeps the CRC of the durable data until a flush makes the new data durable, and is
written then. A chunk written back since the last flush waits for a flush first (a barrier). A chunk whose
copies differ in the sectors to be written, after a crash or a failed write back, is read first (settled): a
sector matching the leading copy has that CRC written into the trailing one with FUA.

**Why.** The entry and the layout stay as they are, and in the steady state both copies are equal, so the copy
still guards a lost metadata sector. The barrier comes from a trap found on the way: a completed write is not
durable, so two write backs between flushes may leave any of three versions, with two slots. The settle replaces
the epoch: in the steady state the copies are equal, so a difference marks a chunk left by a crash, and the read
is valid as it comes after the flush. Not covered: a crash in the window together with a lost sector of the
other copy, two faults at once.

## D11. Metadata in RAM

**Why a choice was needed.** A write of the metadata of one chunk needs the other 7 entries of its sector, and a
read needs both copies of its entry; reading them from the device each time doubles the requests.

**Options.** `dm-bufio` or a structure of our own; one pool shared with the data cache or a pool of its own; which
unit to read.

**Chosen**, on 2026-11-14: the metadata area of a region as the unit, both copies, read whole the first time the
region is used; a structure and a pool of our own, 32 areas, 4 MiB; clean areas dropped by LRU and on a suspend;
a write back changes the entry in place just before it writes the sector; an area with chunks written back since
the last flush pinned until their trailing copy is written; when half the areas are busy, the worker syncs by
itself.

**Why.** The next request is likely near the last one. Two pools, the choice of the user after the trade-off: a
shared pool brings a deadlock, a write back needing room for its metadata among dirty data, and policies whose
gain is not measured. Dropping on a suspend is needed as the lower device may change across a reload.

## D12. Streets after the format

**Why a choice was needed.** A write back is one job per street of dirty sectors inside a chunk, so a sequential
1 MiB is 256 FUA writes and 256 data writes. Streets across neighbouring chunks as one bio change no logic or
guarantee, while the format could change what a write back writes.

**Chosen**, on 2026-11-14, proposed by the user: streets move after the format stage and before the baseline, so
that the cache is measured with them. Their shape is decided: a street is a contiguous range of dirty sectors
inside one region, one FUA write of its range of leading metadata sectors, then one data bio; a clean hole breaks
it, with no read to fill it; dirty neighbours join before they are due by age; the longest street comes from
`max_sectors` of the lower device; streets that share a metadata sector at their ends go one after another; a
failed street fails all its chunks. The limits and a scheme without the queue are tuned in the optimization stage.
On 2026-11-16 device mapper integration was put before them (D21).

On 2026-11-30, the choices of the user before they were written: the longest street is the smaller of `max_sectors`
of the lower device and 128 chunks, cut at the border of a chunk, and a split of its bios further below is let
be, as each piece of the metadata stays FUA and the data waits for all of it; only a dirty neighbour that carries
the street on joins, not a failed one; the jobs in flight are kept in a tree of ranges of metadata sectors that do
not overlap, and a job that overlaps one waits on it and is placed again when it ends; a street takes one place
among the reads and jobs in flight; its CRCs are computed when its job starts, straight into the leading copy in
RAM; a street with a leading sector that may not be written from RAM fails whole; a chunk waits for its reads and
is settled once, at its first street, and a street takes one barrier for all its chunks; `write_errors` counts
streets, and a 27th counter, `streets`, counts the streets written back.

## D13. The threat model

**Why a choice was needed.** Whether zeroed ranges, lost and misdirected writes are real threats for a degrading
drive decided whether the format needed a seed, a "never written" state and a reserved area; on 2026-11-10 these
waited for a reading of field studies.

**Chosen**, on 2026-11-15, after [the reading on drive failures](RESEARCH.md#drive-failures): the threat table of
[ARCHITECTURE.md](ARCHITECTURE.md#threat-model). Zeroed ranges and misdirected writes are in scope; lost writes
where the layout detects them; deliberate modification, loss of the whole device, memory errors, drives that
ignore flushes or hang are out.

**Why.** Latent sector errors are common and come in consecutive blocks; SSDs tore writes at 512 bytes and lost
completed writes at power faults; the first error strongly predicts the end of a drive. The consequences are D14,
D15, D18, D19, and ECC between chunks, far from the data, updated only from verified data, for the correction
stage.

## D14. The CRC stays per 512-byte sector

**Options.** A CRC per 512-byte sector, or per 4 KiB chunk, which would halve the metadata.

**Chosen.** Per 512-byte sector; per 4 KiB only for a drive known to write 4 KiB atomically.

**Why.** SSDs were seen to tear a 4 KiB write at a power fault in units of 512 bytes
([RESEARCH.md](RESEARCH.md#power-faults)), so a CRC over 4 KiB would turn a crash into a read error, against point
3 of the contract.

## D15. No reserved area

**Why a choice was needed.** An idea of the user on 2026-11-11: a small area set aside, where a chunk whose write
back failed is put, with a table redirecting it, as `dm-bbr` once did. It needed a superblock, so it waited for
the format.

**Chosen.** Rejected on 2026-11-15. Data rebuilt by ECC is written in place.

**Why.** By the time a write error reaches the host the spare of the drive is gone, and on an SSD an LBA says
nothing about the place on flash, so moving the chunk elsewhere buys little. The reasoning is kept in
[RESEARCH.md](RESEARCH.md#a-failed-write-back-a-reserved-area).

## D16. A superblock written by a utility in userspace

**Why a choice was needed.** The seed, the bitmap and the layout needed a place on the device, and a fresh device
had to be zeroed by hand.

**Options.** The constructor formats a device; or a utility in userspace, as `integritysetup format`. One copy of
the superblock, or two.

**Chosen**, on 2026-11-15: `dcorrsetup`, in C without libraries, formats; the constructor refuses a device
without a valid superblock and never writes one. All layout parameters live in the superblock, and version 1
accepts only the current values, so the I/O path keeps its constants. The layout is computed by one header,
`dcorr-format.h`, shared by the driver and the utility; the tests keep a copy of their own as the independent
check. At run time the utility talks to the driver through `dmsetup message`, `status` and events, as targets
have no sysfs of their own. The size of the lower device must be the formatted one, and the table length the
capacity. The two copies, at the start and in the middle, were superseded by D17 the same day.

**Why.** Formatting in userspace keeps the constructor simple, and a format open to change needs no variables on
the I/O path now.

## D17. Groups

**Why a choice was needed.** Two copies of the superblock, at the start and in the middle, survive one lost range
but not growing the device, and the parity of the correction stage needed a place decided before data is written.

**Options.** Two copies (D16); a header per group of a fixed size; a header sized to its contents; parity rotated
over the stripes or in fixed columns; short regions or only whole ones.

**Chosen**, on 2026-11-15, an idea of the user: the device is a sequence of groups of one size, a power of two
from 16 MiB to 4 GiB, 1 GiB by default; each has a fixed header of 1 MiB with a full copy of the superblock
naming its group, and as many whole regions as fit. The bitmap of a group leads in its header and trails in the
next. P+Q parity over 30 + 2 in fixed columns at the end of each group, without rotation, the space reserved now.
The constructor takes the superblock from groups 0 and 1, and probes the start of group 1 for every size when
group 0 is damaged.

**Why.** A superblock in every group survives any lost range, and growing adds groups of the same size, as
`xfs_growfs` does. The fixed header, chosen by the user, keeps the groups aligned to 1 MiB and leaves room for
later versions; whole regions, also the user's choice, keep the mapping simple, the rest of a group left for the
optimization stage. Parity in columns lies far from its data: a damaged range shorter than a column takes at most
one member of a stripe, two across a column boundary, which two parity members cover, and data stays contiguous in
the first 30/32 of a group. Reserving the space now means ECC will not change the layout.

## D18. A bitmap of written chunks

**Why a choice was needed.** A fresh device holds garbage, so either it is zeroed, or the driver knows which
chunks were never written; discard needs the same state, and a range that reads back as zeros must not pass as a
chunk never written.

**Options.** Zero the device at format; a "never written" mark in the metadata, lost together with it; a bitmap
apart from the data it describes.

**Chosen**, on 2026-11-15, the bitmap the choice of the user: one bit per chunk, in blocks of 4 KiB with a header
(generation, CRC from the salt, group, index, role), in the headers of the groups and whole in RAM. A bit reaches
the device only after the data is durable: the sync writes the first copy of the changed blocks after the flush
of the data, flushes, completes the flushes from above, then writes the other copy with the trailing metadata.
Details agreed the same day:

- the first write back of a chunk with its bit clear writes it whole, zeros around what was written, without a
  settle, and sets the bit in RAM once it succeeds;
- a block valid in one copy is repaired by the next flush; a block invalid in both makes its range read only,
  its chunks read as written so that the CRC decides, never silent zeros, and writes there fail;
- the header of every group is read on the first resume, one request each, the simple way; not in the
  constructor, as on a reload the constructor of the new table runs while the old one still writes, found by
  `test_table_reload_under_load`;
- the CRC of a block does not take its place: group, index and role under a CRC from the salt are enough;
- the first copies are written without FUA and flushed once: libata turns FUA off by default (its parameter
  `fua`, 0 in Linux 7.1 as well), and an emulated FUA costs a flush per block.

**Why.** A bit on the device then means durable data, so a fresh device needs no zeroing, and a crash leaves a
first write as zeros or new data. Lying apart from the data, the bitmap still says a chunk held data when its
range is lost with its metadata. It costs 32 MiB per TiB on the device and in RAM.

## D19. The seed: salt, logical sector, data

**Why a choice was needed.** With a zero seed the CRC of zeros is zero, so a zeroed chunk with zeroed metadata
passed, and so did a chunk copied with its metadata, a misdirected write of equal data, or a table off by a whole
number of regions.

**Options.** The place as the chunk or as each sector; a salt or not; a new version of the format or not.

**Chosen.** On 2026-11-15: a nonzero seed with the logical sector and a random salt per device, kept in the
superblock. On 2026-11-16: as in `dm-integrity`, the CRC runs over the salt, the logical sector as `le64`, then
the data; the CRC of the salt is computed once per table; the logical number of each sector, not of its chunk;
the format stays version 1, as no device is in use; parity slots, which have no logical sector, get their CRC in
the correction stage.

**Why.** A sector has no header for its place, unlike a block of the bitmap, so the place goes into the seed, and
per sector catches sectors swapped inside a chunk with their CRCs. As a CRC is linear, equal data in two places of
one device gives different CRCs for certain, not by chance. The salt catches data from another device. The cost,
a CRC over 8 bytes more per sector, is measured in the baseline stage.

## D20. Discard through the bitmap

**Why a choice was needed.** The device refused discard. A discard should make its chunks read as zeros, cost
nothing below, and keep the guarantees of the bitmap.

**Options.** For the trap below: a sync per batch of discards; a second bitmap of the bits on the device; a
generation of clears. For write zeroes: leave it out, add `iterate_devices` now, or an `iterate_devices` that
names no device.

**Chosen**, on 2026-11-16: discard in whole chunks, not passed down, with no limit of its own on the length; the
worker of the cache drops the entries of the chunks and clears their bits, not `dcorr_map`; a generation of clears,
the choice of the user; no write zeroes until `iterate_devices`, in the stage of device mapper integration.

**Why.**

- Device mapper does not split a discard at `max_io_len`, checked in the source of 7.2.15; the block layer cuts an
  unaligned head into a bio of its own.
- A sync writes a block of the bitmap from its page in RAM after computing its CRC, so a bit cleared meanwhile
  would leave a copy whose CRC does not match: only the worker, which runs the syncs, may clear bits.
- The trap: the first write back of a chunk skips the settle, right only while its bit is clear on the device
  too; after a discard the bit is clear in RAM and still set on the device until the next sync. So such a write
  back syncs first. The generation costs no memory, and only first writes between a discard and the next flush
  pay; if that sync fails, the write back is given up, as for any barrier since 2026-11-21, when a failed flush
  stopped forgetting the trailing copies.
- Device mapper offers write zeroes only through `iterate_devices` with every device below capable; there is no
  flag for a target that emulates it. Until then `blkdev_issue_zeroout` writes zero pages, correct and slower.
- A discard and a write racing on one chunk may land in either order: concurrent I/O, the business of the layer
  above.

## D21. Device mapper integration and docs before streets

**Chosen**, on 2026-11-16, the choice of the user after the format stage closed: the interface of the driver
(status, table, queue limits, write zeroes) and its documentation come before streets, which stay before the
baseline (D12).

**Why.** The documentation describes the driver as it is now, and the interface is what a user of it sees first.

## D22. Errors as a signal: counters, one event, the name of the device

**Why a choice was needed.** By the threat model (D13) the first error is a strong sign that a drive is failing,
and the purpose of the driver is to keep the data readable long enough to move it. Until stage 5 an error was only
a line in the kernel log, with no rate limit for a mismatch, the physical sector and no name of the device.

**Options.** For the shape of the status: positional counters appended, or `key:value` pairs. For the event: at
every error, at the first one, or at the first of each kind. For the name in the log: major:minor, as
`dm_table_device_name` gives it and `dm-verity` prints it, or the name of `dmsetup`. For a mismatch: count reads
or sectors.

**Chosen**, on 2026-11-16, the choices of the user: five counters appended to the positional status
(`read_errors`, `crc_mismatches` in sectors, `write_errors`, `metadata_read_errors` in sectors, `flush_errors`),
more later if needed; a device mapper event at the first error since the table was created, of any kind; the
name the user knows, from `dmsetup`, in every message of a device, with the logical sector; every message that
I/O can repeat rate limited.

**Why.**

- Positional counters are what other targets give, and `key:value` pairs are a convention of table arguments,
  not needed now; a new counter goes at the end, so readers by position keep working.
- One event is enough to wake `dmsetup wait` or `dmeventd`, which then read the counters; an event per error
  would keep them busy while a failing drive floods the driver with errors. A new table starts over.
- The check of a lower read takes every sector, so `crc_mismatches` counts damaged sectors: the size of the damage,
  not how often it was read.
- `dm_copy_name_and_uuid` takes only a mutex of device mapper that guards the name, never held while waiting for
  I/O, so it is safe from the workers; the completion of a bio cannot take it, so a failed read is logged by
  `lower_read_complete` and a failed write back by the cache. `dm_table_event` takes a mutex too, so the event is
  raised from a work item.

## D23. The limits of the lower device, and write zeroes

**Why a choice was needed.** Without `iterate_devices` the device took none of the limits of the lower device,
and device mapper offers write zeroes only through it. A lower device with logical blocks of 4 KiB was taken,
although the metadata is written in sectors of 512 bytes.

**Options.** For write zeroes: offered only where the lower device has it, or always, with an `iterate_devices`
that names no device. For a lower device with 4 KiB logical blocks: refuse it, or write the metadata in blocks of
4 KiB, a question of the format (see the open questions of [ARCHITECTURE.md](ARCHITECTURE.md#open-questions)).

**Chosen**, on 2026-11-16, the choices of the user: `iterate_devices` over the range of the lower device the layout
uses; a lower device whose logical block is not 512 bytes refused by the constructor; the physical block and the
minimal I/O a chunk; write zeroes only where the lower device has it, the whole chunks cleared as by a discard and
the partial ends written as zeros through the cache, `REQ_NOUNMAP` ignored; the target version stays 1.0.0.

**Why.**

- Without a device below, `iterate_devices` would hide the device from what device mapper checks, and write zeroes
  would be offered over a device where zeroing is slow; with it, the area of the lower device is checked, and the
  limits that do not depend on the layout, as the largest request, are taken.
- What the target does itself overrides what is stacked: discard and write zeroes are not passed down, so the
  limits of the lower device for them do not matter; the optimal I/O and the alignment of the lower device say
  nothing of the logical sectors on top, as groups and regions move the data; every request completes from a
  workqueue, so polling gives nothing; a write is copied into the cache, so stable pages are not needed.
- A zoned lower device is refused by device mapper itself, as the target does not declare zones.
- A FUA write zeroes is carried out as a FUA write, through the flushes of the worker; nothing in userspace sends
  one, so it is not tested.

## D24. The probe starts from the largest size of a group

**Why a choice was needed.** With group 0 damaged, the constructor probed the start of group 1 for every size of a
group from the smallest and took the first valid copy. The start of group 1 of a size smaller than that of the
format lies in the data of group 0, so the image of a superblock stored as data, as a dump of the lower device kept
on the device would hold, won over the true copy, and the device was refused, its length not the capacity of the
layout of the image. Found by the review of `src/` on 2026-11-17.

**Options.** Prefer the copy that agrees with the copies of the other groups; let the length of the table name the
size; probe from the largest size.

**Chosen**, on 2026-11-30: the probe goes from 4 GiB down to 16 MiB, in the driver and in `dcorrsetup`;
`dcorrsetup format` still wipes the starts of group 1 of the smaller sizes.

**Why.**

- The start of group 1 of a size larger than that of the format is the start of group k of the format, k = the
  larger size over the smaller, both powers of two. A larger size that gives at least two groups on the device
  leaves room for group k of the format, so the format wrote its header there, with a copy of the superblock that
  holds k, never valid as group 1. Checked against the model of the layout in `tests/harness.py` for every size of
  a group on every lower device of whole MiB from 32 MiB to 20000 MiB: no exception.
- Agreement with other groups decides nothing on a device of two groups, which has no third copy; the length of
  the table does not name the size either, as two sizes often give the same capacity: 138 MiB does with groups of
  64 and 128 MiB.
- The wipe stays: with both copies of the format damaged, a stale copy of group 1 of a smaller size, left by an
  older format, would still be taken.

## D25. One device of the driver per format

**Why a choice was needed.** Device mapper opens a lower device for all its devices with one holder, so a second
table over a lower device already in use was taken. Each device keeps its cache, its metadata and its bitmap in RAM
and writes them from there, so a chunk first written through one read as zeros through the other, and each
overwrote the bitmap of the other. Found by the review of `src/` on 2026-11-17.

**Options.** A list of the module by the lower block device; a list by the UUID of the superblock.

**Chosen**, on 2026-11-30: a list of the targets of the module, under a mutex, by the UUID of their superblock. A
target whose UUID another target holds is refused with `-EBUSY`, unless the other belongs to the same mapped device
and another table, as in a reload; a second target of the same table is refused too. The constructor claims the
UUID once the superblock is read and checked, before it allocates the bitmap and the caches, and gives it back on
a failure after that and in the destructor.

**Why.**

- The UUID covers what the block device misses: the same lower device under another path or through a linear
  device over it, and a copy of it made with `dd`. The cost is that a copy cannot be used beside its original, an
  item of [TODO.md](TODO.md).
- A reload builds the new table while the old one is live, and device mapper suspends the old one before it
  resumes the new, so the two never take I/O at once.
- The claim comes as soon as the UUID is known, so a refused table allocates nothing more and never reaches its
  first resume, where the bitmap is read and repaired.
- The message of the refusal names the other device by its number, not by the name `dmsetup` gives: that name is
  looked up under a lock of device mapper, which is never taken under the mutex of the list.

## D26. A discard zeroes the metadata of its written chunks

**Why a choice was needed.** A discard or a write zeroes cleared the bits of its whole chunks and wrote nothing
below, so the old data and both copies of its CRCs stayed. Once both copies of a block of the bitmap are invalid,
its range is read only and its chunks are read as written, so that the CRC decides (D18): the old data of a zeroed
chunk passed, and came back with no error where zeros were promised. Found by the review of `src/` on 2026-11-17.

**Options.** Make the entries of a cleared chunk in both copies match no data, at the cost of writes of metadata
per discard: for discard and write zeroes, or for write zeroes only, as Linux does not promise zeros after a
discard; keep the cleared ranges apart from the bitmap; or leave it as a limit, as it needs both copies of a
block lost.

**Chosen**, on 2026-11-30, the choice of the user: zero the entries for discard and write zeroes. Details:

- only the chunks whose bit was set: a discard over chunks never written, as a `fstrim` of free space, reads and
  writes no metadata;
- zeros, as a format leaves them: the CRC of a sector starts from the salt, so no data matches them but by a chance
  of 2⁻⁶⁴;
- both copies are written by the sync that makes the clear durable, once the first copy of the block of the bitmap
  is on the device after a flush, not at the discard; until then the area of the region stays pinned, and the reads
  in flight of the chunks are waited for at the discard;
- a leading sector that may not be written, or fails to write, counts in `write_errors`, a trailing one in
  `trail_errors`, as for a write back.

**Why.**

- Zeros where they were promised are the point of a write zeroes, and D20 promises them after a discard too; an
  error is right in a range read only, the old data is not.
- Zeroing at the discard would break a crash before the sync: the bit is still set on the device, and the chunk must
  read its old data, which may match only one copy, the leading one after a crash in its write back. Once the clear
  is durable the chunk reads as zeros whatever its entries hold, so both copies may change, in any order.
- The cost is paid only for data written and then discarded: about 0.4 to 0.8 % of it in writes of metadata, and a
  read of the area of a region not in RAM. The regions are handled one at a time by the worker, an item of
  [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md).

## D27. A reload takes the bitmap the old table failed to write

**Why a choice was needed.** On a reload device mapper suspends the old table, swaps in the new one, runs its
first resume, which reads the bitmap from the device, and only then destroys the old table. The suspend of the old
table writes its bitmap; when that sync fails, a flush or a block of the bitmap, the bits of the chunks first
written since the last good sync, and those discards cleared, are only in its RAM. The new table read the device,
so those chunks read as zeros under it though their data was there, and discarded ones read their old data. Found
by the review of `src/` on 2026-11-17.

**Options.** Hand the bitmap in RAM from the old table to the new one; refuse the resume, which saves nothing, as
the old table is destroyed all the same. For when to hand it: only when the old table left blocks unwritten, or at
every reload. For a removal after such a suspend, with no table to take it: say so in the log, or keep the bitmap
in the module by UUID for the next table. For `dcorr_postsuspend`, which dropped the metadata as the device "may
change" but kept the bitmap: explain it, or read the bitmap again at each resume.

**Chosen**, on 2026-11-30, the choices of the user:

- the first resume of the new table takes the bitmap of the old one, its blocks to write, those whose trailing
  copy goes first and those read only, when the old one read its bitmap, left blocks unwritten and sits on the same
  lower device, and the new one may write; otherwise it reads the device, as before;
- the cache of the new table then counts a clear as not synced, so that the first write back of a chunk with its
  bit clear takes a barrier, as after a discard (D20);
- a removal after such a suspend says in the log how many blocks of the bitmap are lost;
- `dcorr_postsuspend` keeps what it does, with the reason told: the bitmap stays, as after a failed sync it holds
  bits the device does not; the metadata is read again, and copies that differ are settled.

**Why.**

- Reading the device after a good suspend keeps a reload seeing the device as it is; the bitmap is handed over only
  when it holds what the device does not.
- The old table is suspended and never takes I/O again, and it takes itself out of the list of the module first
  thing in its destructor, so the lock of the list keeps it while its pages are swapped.
- Keeping a bitmap in the module beyond its table would apply it to whatever the device holds when the next table
  comes, which may have changed in between; the loss is told instead, an item of [TODO.md](TODO.md).
- The trailing copies of the metadata and the marks of D26 are not handed over: copies that differ are settled before
  a write back, as after a crash, and the entries of a discarded chunk stay, an item of [TODO.md](TODO.md).

**Since [D52](#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds)** the pin marks go with the bitmap, and **since [D65](#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write)**, in the
models only, the entries that failed to write back and the kept ones too, and all of it also to a table read only.

## D28. Correction before the baseline

**Why a choice was needed.** The stages put the baseline before correction: benchmarks on a non-debug kernel for
the commit before the cache, `7337848`, and for the cache, then correction, then the optimization guided by those
numbers. Correction changes what a read and a write back do, and the format, so numbers taken before it would
describe a driver that no longer exists.

**Options.** Keep the order; or close every functional requirement first, correction included, and measure after.
For the commit before the cache: mark it and measure it, or leave it.

**Chosen**, on 2026-12-01, the choice of the user: correction comes next, then the baseline, then the
optimization. The test base stage is closed as it is: the commit before the cache is not marked or measured, as it
differs from the driver of now in too much for a comparison to say anything.

**Why.** The optimization needs numbers of the driver it optimizes, which is the driver with correction; the
numbers of the first version, which had no cache, stay in its documentation.

## D29. The redundancy is chosen at the format: k + m, both per device

**Why a choice was needed.** The format reserves 2 parity columns of 32, 6.25%, and the user asked for a redundancy
of about 10% to 50%, chosen per device. The setting may add parity members to a stripe of a fixed width, narrow the
stripe around a fixed P+Q, or choose both.

**Options**, weighed with tables in [ECC.md](ECC.md#options): a width of 32 with m growing; P+Q with the width
shrinking, which keeps the cheap writes and the `raid6_pq` of the kernel; k + m with both chosen. Set aside:
Reed-Solomon interleaved over bytes as in `dm-verity`, local segments of contiguous sectors, and copies.

**Chosen**, on 2026-12-01, the choices of the user: a stripe of k + m, with the redundancy r = m / (k + m), for the
ECC alone, and the width k + m both chosen per device at the format, and the size of a group staying a parameter of
the format; the layout of stripes defined over the group, not over the region; a write costs 1 + m reads and writes
until the stripe cache of the optimization stage. `dcorrsetup format` takes r and c and derives k and m; 30+2 is
the default, to be chosen again later. The code is our own Reed-Solomon over a Cauchy matrix whose first row is all
ones, and the CRC of a parity slot takes its physical place instead of a logical sector. The other requirements of
the stage are in [ECC.md](ECC.md#requirements).

**Why.**

- On an SSD the LBA says nothing about where the data lies, so only more members lost per stripe help (point 1 of
  [What the failures mean for this driver](RESEARCH.md#what-the-failures-mean-for-this-driver)); P+Q loses a stripe to 3 at any level.
- Against a burst in LBA every split of the same redundancy survives the same length, about r times the size of a
  group, so the width is free to trade the cost of a write against scattered damage, and the user keeps it open.
- At a fixed share of the space a wider MDS stripe protects better (Schroeder FAST'10, 4.1.2).

**In the code**, on 2026-12-01: `dcorrsetup format` takes c with `--columns` and r with `--redundancy`, and keeps c
and m in the superblock, see D31; the parity is not written yet.

## D30. The format stays version 1 until the release

**Why a choice was needed.** Correction changes the format: the width of a stripe and the number of parities in the
superblock, the columns cut over the group, the size of a region, the CRC of a parity slot, the log of dirty stripes,
the metadata in blocks of 4 KiB; and the optimization stage may change it again. A new version would ask for a
migration or a refusal of the old one.

**Chosen**, on 2026-12-01, the choice of the user: the format stays version 1 and changes without compatibility while
the driver is in development, through the optimization stage; the first release is 1.0.0.

**Why.** Nothing has been released, so no device of a user holds version 1; compatibility would cost code and tests
for formats that only the tests ever wrote, and would freeze knobs of the format before the numbers of the baseline.

## D31. Stripes: columns over the group, regions inside a column

**Why a choice was needed.** D17 cuts the slots of a group, numbered across its regions, into 32 columns, each 32
slots long per region of 1024, and D29 lets c and m vary per device. A region of 1024 slots does not divide into c
columns for most c, and when the number of regions of a group does not divide by c, as 248 at 1 GiB by 32, the ends
of a column fall inside a region, where a street could cross into the next column and hold two members of one
stripe.

**Options.** A whole stripe inside one region, which keeps the metadata of a stripe together but puts its members a
few chunks apart, where one burst takes them all. Columns cut over the group with the regions left as they are,
which lets a region and a street straddle two columns. Columns cut over the group with the regions fitted into them.

**Chosen**, on 2026-12-01, the choices of the user:

- **Columns over the group**: the slots of a group are cut into c columns of equal length, and the slots left over
  are not used; the size of a group stays a power of two, so D24 holds.
- **Regions aligned to columns**: a column is L whole regions. The size of a region R is derived at the format from
  G and c and kept in `region_chunks`: L is the smallest number of regions to a column for which R is at most 1024,
  and R the largest that fits, the metadata areas padded (D34): 991 chunks at G = 1 GiB for c = 32, 16, 8 and 4, 975
  for c = 20, 1015 for c = 10. Numbers corrected on 2026-12-01, when the rule was chosen: 992 and 1056 left the
  padding and the header out. A region holds data only or parity only.
- **A band** is the c regions of one index, one per column: it holds whole stripes, and it is the unit of the stripe
  cache, of the locks of a stripe, of the scrub, and of a coarser log if one is chosen.
- **A street stays inside a region**, as now, so inside a column, and never holds two members of one stripe.
- **c and m are kept in the fields `columns` and `parity_columns` of the superblock**, which reserve 32 and 2
  today; k = c − m. The superblock also gives the size of the log of dirty stripes (D32).
- **The ranges**: c from 3 to 64 for now, m ≥ 1 and k ≥ 1. A column is never shorter than the longest street, as a
  street stays inside a region, which the user noted on 2026-12-01, so that needs no check.
- Left open: whether the constant distance G / c between the members meets the bumps in the distances between
  errors of some HDD (Schroeder FAST'10), and whether to vary it from group to group.

**Why.** The members of a stripe stay G / c apart, so a burst in LBA shorter than about r × G takes at most m of
them (D29). A region that holds one kind of slot keeps its metadata area and its streets as they work today, and a
band gives the stripe cache, the log and the scrub a unit of whole stripes.

**In the code**, on 2026-12-01, the choices of the user when it was written: the regions are as large as the bound
allows, as the regions closer to it keep the two copies of their metadata farther apart, and a larger bound costs RAM
and reads of metadata, see [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md); up to groups of 128 MiB a column is one
region, R = 116 at 16 MiB. The short last group is cut into c columns of fewer regions of the same size, at least one
each, so only groups of 256 MiB and more have one. R, c and m are in the superblock and checked against the layout
the driver computes. The jobs go one at a time per metadata block numbered by region, and a street cut by its limit
ends at the border of a block counted from the start of its region, as R need not be a multiple of 64.
`dcorrsetup format --columns C --redundancy R` takes c and r, 32 and 6.25% by default, and m is r × c rounded half
up, at least 1; c out of its range, and an r that leaves no column for data, are refused, and so is a superblock
with c or m out of their ranges. The bitmap of dirty stripes takes as many blocks as its L × R bits need, kept in
the field `dirty_blocks` of the superblock: up to 11 at 4 GiB with 3 columns, still zeroed. The bands as units of
the stripe cache, of the locks and of the scrub, and the log, are not in the code yet.

## D32. The write hole: a log of dirty stripes

**Why a choice was needed.** A crash between the write of a data member and the write of its parity leaves a stripe
whose parity does not match its data, so a member lost later cannot be rebuilt from it.

**Options.** Nothing: every rebuild is checked by the CRC of the lost member, so a stale parity only turns a
rebuildable chunk into a detected error; but it stays so until the stripe is written again. A journal of data and
parity, as the journal of RAID 5 in Linux, which writes everything twice. Recomputing all the parity after a crash,
hours on a large device. A log of the stripes in flight, recomputed after a crash, as the bitmap of `md` does.

**Chosen**, on 2026-12-01, the choice of the user:

- **A log of dirty stripes, a bit per stripe**, as a third bitmap in the header of a group, where the format reserves
  it today, in the block format of the bitmap of written chunks: the leading copy in the group, the trailing copy in
  the next.
- **Set by a FUA write before the first write back to a clean stripe**, cleared by the sync once the parity of the
  stripe is durable. The first resume of a table recomputes the parity of the stripes whose bit is set, as after a
  crash (D37, point 9).
- **Parity slots have bits in the bitmap of written chunks**, and a clear bit means zero parity. The bits of the
  members of one stripe lie in different blocks of that bitmap, which reach the device at different syncs: a stripe
  stays dirty in the log until all of them are durable, so the log covers that window too.
- A rebuilt chunk is always checked by the CRC of the lost member, so the write hole can only turn a rebuildable
  chunk into a detected error, never return wrong data.

**Why.** The log costs one FUA write when a clean stripe is first written back, and a resync of the dirty stripes
only; a bit per stripe is about 1 KiB per group of 1 GiB at c = 32. A coarser bit, per band, is left to the
optimization stage.

## D33. Parity slots: two copies of their metadata, a CRC of their physical place

**Why a choice was needed.** The CRC of a data sector takes its logical sector (D19), which a parity slot does not
have; and its metadata, if lost in both copies, fails all the chunks of a block.

**Options.** For the seed: the group, the stripe and the index of the parity, as D29 put it; or the sector of the
lower device. For the metadata of parity: two copies as for data, or one, as parity can be recomputed from its data.

**Chosen**, on 2026-12-01, the choices of the user:

- **The seed of the CRC of a parity slot is the salt and the sector of the lower device**, which names the same place
  as the group, the stripe and the index, with the function of data and another number.
- **Two copies of the metadata of parity slots**, as for data; one copy is left to the optimization stage.
- **A metadata block lost in both copies**: its chunks lie in one column, so in different stripes, and each is
  rebuilt as an erasure, then the block is written again; by the scrub, as a read has no CRC left to check the
  rebuild (D42, point 6).
- **A parity slot is discarded on the lower device** once its stripe holds no data. Not done: moved to the
  optimization stage by [D43](#d43-discard-and-write-zeroes-with-parity), point 6, on 2026-12-09.

**Why.** The sector of the lower device is unique and needs nothing new to compute, and the same code serves both
kinds of slot. Two copies keep the metadata code as it is; the saving of one copy is a question of numbers.

## D34. Metadata in blocks of 4 KiB

**Why a choice was needed.** The metadata is written in sectors of 512 bytes, which a lower device with 4 KiB
logical blocks cannot write; and with R = 992 a metadata area would be 124 sectors, which leaves the areas and the
data out of alignment with 4 KiB.

**Options.** Refuse lower devices with 4 KiB logical blocks; read, modify and write a block of 4 KiB for each
sector of 512 bytes; write the metadata in blocks of 4 KiB.

**Chosen**, on 2026-12-01, the choice of the user: the metadata is written in blocks of 4 KiB, 64 chunks a block,
with the two copies of D10; the metadata areas are padded so that areas and data stay aligned to 4 KiB; lower
devices with 4 KiB logical blocks are supported, and tested on a loop device with `--sector-size 4096`.

**Why.** It is the one option that serves both kinds of device with one code. A block lost in both copies now
fails 64 chunks instead of 8, but they lie in one column and are rebuilt (D33).

**In the code**, on 2026-12-01, the choices of the user when it was written: with R = 1024 the areas are 16 blocks
and stay where they were, so the layout does not change, only the unit of I/O; what was per metadata sector is per
block, the failed and the filled copies, the reads one at a time after a failed read of an area, the checks before
a write from RAM, the jobs that go one at a time (D12), and the counters `trail_errors` and `metadata_read_errors`;
a street cut by its limit ends at the last border of a metadata block inside it, so that the next one shares no
block with it, as otherwise the jobs of a sequential write would wait for each other in a chain; logical blocks
larger than 4 KiB are refused by `dcorrsetup` and by the constructor; the device on top takes the logical block of
the lower device, so over 4 KiB every request from above is whole chunks. An entry never crosses a sector, so a
block torn at the border of a sector leaves each entry old or new, which D10 covers; the CRC stays per sector (D14).
The tests of 4 KiB are in `tests/test_4k.py`; a run of the whole suite over such a device is in
[TODO.md](TODO.md). Since D31 is in the code, R is chosen at the format, and an area is R / 64 blocks rounded up,
the last one padded, so the areas and the data stay aligned to 4 KiB.

## D35. The cache keyed by the physical slot, and the stripe cache in the correction stage

**Why a choice was needed.** The cache is keyed by the logical chunk, which a parity slot does not have. And a write
costs 1 + m reads and 1 + m writes (D29) until the stripe cache, which the stages put after correction.

**Options.** A second cache for parity beside the cache of data; one cache keyed by the physical slot. The stripe
cache in the stage of the other functional requirements, as planned; or in the correction stage.

**Chosen**, on 2026-12-01, the choices of the user:

- **One cache keyed by the physical slot.** A parity entry holds an accumulated delta, written back by a
  read-modify-write of verified parity, many updates merged into one.
- **The stripe cache is part of the correction stage**, a step of its own after the log and the resync and before
  the rebuild at a read, and the TLA+ model of D36 covers it from the start. Its policies: a full stripe whose k data
  members are dirty in the cache is written with parity computed in RAM, without reads; a partial stripe chooses
  between read-modify-write and reconstruct-write, whichever needs fewer reads; write back by bands, so that stripes
  fill before they are written; parity kept in the cache, accumulating its delta. Sizes and parameters are tuned in
  the optimization stage. This supersedes the stripe cache of the optimization stage in D29.

**Why.** With one cache a write back sees all the members of its stripe. The stripe cache changes the path of write
back, so the rebuild, discard and the scrub are written over the final path, and the 1 + m cost of a wide stripe
does not shape the steps that follow.

**In the code**, on 2026-12-01, the choices of the user when it was written: the key is the slot number, the number of
a slot on the device, parity slots included. The cache, the tree of reads, the chunks handed to settle, the metadata
and the bitmap of written chunks all go by it, and a logical sector becomes a slot number once, as it comes in; a slot
of data goes back to its logical sector only for the CRC of its data and for the log. A message about a chunk of data
names both its logical sector and its sector on the lower device, so that the place is found without the driver.
Parity entries and the stripe cache are not written yet.

**Postponed**, on 2026-12-05, the user's choice: the stripe cache is not built until a measurement asks for it, as
the layout of D31 almost never gives it a full stripe; deferred parity brings down the cost of a write instead
([D39](#d39-deferred-parity)).

## D36. Tools against deadlocks

**Why a choice was needed.** Correction adds waits: for the old data at a write back, for parity entries, for the
FUA write of the log, for the members of a stripe; lockdep sees none of the waits for a bio or a completion, and the
rules of D3 and of the traps of the cache are kept by hand.

**Options**, offered to the user on 2026-12-01: a written table of all waits; Clang context analysis; lockdep
pseudo-locks on the waits it cannot see; a debug build with the smallest pools; a TLA+ model of the protocol; DEPT.

**Chosen**, on 2026-12-01, the choices of the user:

- **Clang context analysis** of kernel v7.2 (`CONFIG_WARN_CONTEXT_ANALYSIS`, Clang 23 or later, enabled per file with
  `CONTEXT_ANALYSIS_x.o := y`, see `Documentation/dev-tools/context-analysis.rst`), set up once.
- **Lockdep pseudo-locks on the waits lockdep cannot see**, as `dma_fence_begin_signalling()` in
  `drivers/dma-buf/dma-fence.c` does, and `WARN_ON(current->bio_list)` before waiting for a lower bio of our own.
- **A debug build with the smallest pools** (a few cache entries, one job, one metadata area) under the whole suite,
  with fault injection and a short hung task timeout, and a deliberate deadlock as the positive control.
- **A TLA+ model of the protocol of parity and of the log**, checked by TLC before their code: no deadlock, every
  write back ends, a stripe is clean in the log only once its parity is durable.
- Not chosen: the written table of waits; DEPT, which is not in v7.2.

**Why.** Each covers what the others miss: the analysis the locks held, lockdep the order of locks and waits at run
time, the small pools the exhaustion that makes a wait a deadlock, the model the protocol before any code. Whether
the VM has Clang 23 is checked in their step.

## D37. The protocol of parity and of the log

**Why a choice was needed.** D29, D32 and D35 say what the parity, the log of dirty stripes and the stripe cache
are, not in what order a write back, a sync and a crash meet them. The order decides whether a stripe whose bit is
clear in the log has the parity of its data, whether a parity is ever updated by a delta it does not belong to, and
whether a write back can wait for something only it would free. D36 asks for a model of the protocol checked by TLC
before its code.

**Options.** For each point below the model was checked with the alternatives that come to mind first: the delta
added when the old data is read, or once the data is written; parity entries from the free entries, from a
reserve, or from a pool of their own; a failed write back retried with its delta, or its stripe recomputed; the clear of a bit written lazily,
or in order with the sets.

**Chosen**, on 2026-12-03, the user's choice to write the order down as a decision; K6 to K8 implement it:

1. **The log.** Before the first write back to a stripe whose bit is clear in the log, of data or of parity, the
   worker sets the bit in RAM, writes its block with FUA and waits for it. A block of the log has one write at a
   time: a set waits for the write of a clear, and the sync waits for its own write. Each change writes the leading
   copy with FUA, which the write back waits for, then the trailing copy, and the next change of the block waits for
   both, so a crash leaves the old log or the new one. A block whose write failed is written again by the next sync,
   unless a set has written it since: at first by the next sync whatever came between, until a trace of 2026-12-10
   showed that the code does not write it twice.
   Only the writes wait for the bit: the old data of a read-modify-write, a member deferred already and the members a
   stripe operation reads may be read before it.
2. **Parity entries.** A parity entry holds the delta of its parity, the changes of its data members multiplied by
   their coefficients, or a whole parity. Parity entries are a pool of their own, at least m, apart from the entries
   of data, and writes from above never take one. Before a write back of data the worker takes the parity entries
   its stripe lacks from the pool, so the completion never waits for one; with none free, it writes back the dirty
   parity entries, which needs no entry, and the pool comes back. At first a reserve of m entries of the cache; the
   user chose the pool on 2026-12-03, with the deltas, so that writes and parity never share entries.
3. **Read-modify-write of data.** The old data is read and checked by its CRC, zeros without a read if its bit is
   clear; the data is written; and only once the write succeeded is its delta added to the parity entries, in its
   completion.
4. **The write back of a parity entry.** A whole parity is written as it is; a delta by read-modify-write of the
   parity, checked by its CRC, zeros if its bit is clear. Deltas that come meanwhile gather in the entry for its next
   write back.
5. **The stripe operation** computes the whole parity of a stripe from its data members: those dirty in the cache
   from there, the others read and checked by their CRCs. It is the recompute of a stripe to resync, and the
   reconstruct-write and the full stripe of the stripe cache, chosen by the number of reads. Nothing else of the
   stripe is in flight meanwhile: it waits for the write backs of the stripe, and they wait for it. The whole parity
   goes into the parity entries, then the members taken from the cache are written back, and the parity with them,
   not after them. A read that completes after its operation was given up is dropped.
6. **A stripe is recomputed, never repaired by a delta**, when the device holds data or parity no delta can be built
   on: a write back of data or of parity failed, or old data or old parity failed its CRC. The stripe is marked to
   resync, its parity entries drop what they hold, read-modify-write of the stripe stops, and a stripe operation
   recomputes it, a member whose old data failed taken from the cache. A delta is never retried. A write back given
   up before its job, after a failed sync or write of the log, marks its stripe too, as its delta or the parity of
   new data may hold it already, and a stripe operation of the stripe is given up with it. A stripe to recompute
   whose data members all have their bit clear has zeros for its parity: the bits of its parity slots are cleared,
   as by a discard, and nothing is written. Since 2026-12-25 (163) one old parity that fails its CRC does not take the change from the
   others: each parity whose old value is good is written first, with its pair, then the stripe is marked for the sake of the bad one, and only with
   none good is the change dropped. Dropped for all, the good ones stay as the stripe was before, and a write gone astray onto a parity, one fault
   that takes two places, leaves a member nothing gives, though the stripe has two parities.
7. **A stripe that cannot be recomputed**, as a member not in the cache fails its CRC and cannot be rebuilt from
   the parity on the device (D42, point 4), writes its data back without parity, keeps its bit set, and is tried
   again after one of its members is written. A write back without parity taken while the stripe was stuck goes on
   if another ends and unsticks it first: the stripe stays marked, and its resync recomputes it. A reconstruct-write
   chosen for speed that meets such a member falls back to read-modify-write.
   Since 2026-12-25 (159) a stripe is given up by its resync alone, a catch-up that cannot compute it only marking it, and not
   before the resync has tried once more without the parity of new data, if the stripe has any: its member, discarded since or
   written again with the same data, is an unknown with it, and the parity on the device may encode it as it is. A stripe marked
   again is always one to be tried: after a discard and any write back of a member, also one refused, as the drive may have taken
   the data all the same. So is one of which a sync has written kept data or a kept parity, after a refused flush or a lost cache
   ([D56](#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them)), as RAM alone may have had what was missing; and one whose table resumes, the same table too, as the CRCs are
   read anew then. *Left*: where the kept entries were let go, after a third refusal in a row, a sync that ends well puts the CRC before of a parity in force again (point 6 of [D68](#d68-every-pair-goes-before-any-data-all-under-one-flush)), and with two parities
   that may give a chunk damaged besides; the stripe is not tried again for it, until it is written or the table resumes. No data is lost by it. One rule in place of the one on the kept entries would cover both, a stripe given up tried again at the end of each sync that covered a write of it: with the next change of `Sync.tla`.
8. **The sync**, after the flush of the lower device and the first copies of the bitmap of written chunks (see
   [Flushes](ARCHITECTURE.md#flushes)), clears the bits of the stripes that wait for nothing: nothing to recompute,
   no parity entry, no stripe operation and no dirty data entry. Clearing the bit of a stripe about to be written back
   would only cost a write of the log to set it again. A sync may come between the reads of a stripe operation and its
   writes, nothing being in flight, and between the take of a parity entry for its write back and the send of its job
   (`ParSend` in the model): the deltas of new writes already wait for the next one, and none of its I/O is sent while
   the worker syncs. If the bitmap fails to write, the sync stops there, and the next one does it all.
   These four additions, to points 1, 5, 6 and 8, bring the model to what the code does, found on 2026-12-06 when the
   events of the code were set against the model for D40.
9. **The first resume of every table** marks the stripes whose bit is set to resync before any write back, and the
   worker recomputes them at once, without waiting for a flush. The driver cannot tell a crash from a table
   replaced, and after a clean suspend only the stripes stuck or whose clear failed keep their bit, which are to be
   recomputed too; so the marks of stuck stripes survive a reload. At first "the first resume after a crash"; the
   user's choice of 2026-12-05 for every first resume, and for the resync at once, as crashes are rare.

Deferred parity extends this protocol: a write back that leaves the parity of its stripe to a later stripe
operation, the parity of its new data kept in RAM meanwhile ([D39](#d39-deferred-parity)).

**What the model checks.** `model/Parity.tla` holds a stripe of k + m members whose data are abstract values and
whose parity is the vector of data it encodes, so that a delta applied to a parity it does not match gives a wrong
parity, and a damaged member reads as a CRC failure. The lower device has a volatile cache, and a crash keeps for
each slot its durable value, its cached one or a write in flight. The log is one block, written whole, which its two
copies make it; the bitmap of written chunks reaches the device whole at the second step of a sync, as its own
protocol is tested on the driver. The worker does one step at a time; completions of lower requests and writes from
above come between them; writes from above, crashes, failures and damage are bounded. TLC checks:

- **LogCovers**: after a crash, each stripe whose bit is clear on the device has the parity of its data there;
- **AtRestConsistent**: a stripe with nothing pending has the parity of its data, so a lost member can be rebuilt;
- **NoGarbage**: no parity is ever updated by a delta it does not belong to;
- **NoBadInParity**: parity only from data that passed its CRC;
- **LogKnownDurable**: the worker relies on a bit of the log only once it is on the device;
- **LogFresh**, since 2026-12-10: with no write of the log in flight and none failed since the last that succeeded, the
  device holds the log of RAM;
- no deadlock, and under the fairness of the worker and of the device every write back ends and the device settles,
  every entry written back and every bit of the log clear but those of stripes that cannot be recomputed.

The configurations, run by `tools/tlc.py` (see
[Checking the model](DEPLOY.md#checking-the-model)): one stripe of 2 + 1 with two lower requests in flight
(`M1.cfg`), one of 2 + 2 (`M2.cfg`), two stripes of 2 + 1 in one block of the log sharing a pool of one parity
entry, with fewer entries of data than data slots (`S2.cfg`), the first with two crashes and two failures (`Faults.cfg`), and the liveness of the first
(`Live.cfg`). Three stripes of 3 + 2 with three lower requests in flight and more writes, crashes, failures and
damage (`Sim.cfg`) are too many states to check whole: TLC simulates them, following 200,000 random behaviours of up
to 300 steps and checking each. Each mutation of `model/MUTATIONS` breaks one point
above, and TLC finds it.

**Why.** Each point is what the model needed. Adding the delta only after the data is written, and recomputing the
stripe after any failure, keeps a delta from being counted twice or built on data the device may not hold. The
pool and the entries taken before the write keep the completion from waiting and the worker from waiting for an
entry only it could free. One write of a block of the log at a time keeps an older copy of the log from landing
after a newer one. TLC found three holes in the first draft. A failed write of a clear left the bit on the device for
good, so the stripe was recomputed after every crash; point 1 closes it. And a sync cleared the bit of a stripe whose
dirty data was about to be written back, so each sync could cost a write of the log, and a worker that synced
between the set and the write back never wrote it back; point 8 closes it. Only the simulation found the third:
with two parity members, a failure drops the parity entries of a stripe while one of them is being written back,
and that one stays until its write completes, so a stripe may hold one entry of two; the first draft took the
entries of a stripe only all at once, and a write back of data waited for good. Point 2 takes only those the stripe
lacks. TLC also showed that a read may complete
after its stripe operation was given up, which point 5 now covers.

## D38. The code: Reed-Solomon over GF(2⁸) with a Cauchy matrix

**Why a choice was needed.** D29 chose a code of our own, Reed-Solomon over GF(2⁸) with a Cauchy matrix whose first
row is all ones, but not the field, the points of the matrix or how a parity runs over a chunk. These are the format:
another choice gives other parity for the same data, so the driver, the tests and any tool that rebuilds a chunk must
agree on them exactly.

**Options.** The field: the polynomial 0x11d, the one of `raid6_pq` and of most Reed-Solomon codes, or another
primitive one. The matrix: a Cauchy matrix of any distinct points, scaled to make its first row ones, or a
Vandermonde matrix, which in systematic form is not MDS for every k and m without an inversion. The symbols: down a
whole chunk, a byte of each member at the same offset; across a codeword as `lib/reed_solomon` does (see
[ECC.md](ECC.md#the-code)); or the Cauchy matrix as a matrix of bits, each coefficient a matrix of 8 × 8 bits over
GF(2) and each member cut into 8 packets, so that a parity takes only XORs of packets (Cauchy Reed-Solomon of Blömer
and others, as in Jerasure of Plank).

**Chosen**, on 2026-12-03, the user's choice:

- **The field** GF(2⁸) with the polynomial x⁸ + x⁴ + x³ + x² + 1 (0x11d); addition is XOR.
- **The points.** Parity member i, from 0 to m − 1, has the point xᵢ = i, data member j, from 0 to k − 1, the point
  yⱼ = m + j, as bytes; k + m ≤ 64, so they are distinct and no xᵢ + yⱼ is zero.
- **The coefficients** aᵢⱼ = (x₀ + yⱼ) / (xᵢ + yⱼ) = yⱼ / (i ⊕ yⱼ): the Cauchy matrix 1 / (xᵢ + yⱼ) with each column
  multiplied by x₀ + yⱼ, so that the first row is all ones. Multiplying a column by a non-zero element keeps every
  square submatrix regular, so any m members lost of a stripe can be rebuilt.
- **A parity** is computed byte by byte down the chunk: byte b of parity i is the sum over j of aᵢⱼ times byte b of
  data member j. Parity 0 is the XOR of the data. A data member whose bit in the bitmap of written chunks is clear
  counts as zeros.
- **An update by a delta**: parity i changes by aᵢⱼ times the XOR of the old and the new data of member j.
- **In the driver** the product is a table of 256 × 256 bytes built from tables of logarithms when the module loads,
  and the loops go byte by byte; SIMD is left to the optimization. The tests compute the same parity in Python
  from this definition, not from the code of the driver.

**Why.** 0x11d is the field of `raid6_pq` and of the literature, so its results can be checked against them. The
points are the simplest distinct ones and need no table of their own; the scaling makes the commonest case, one lost
member, a plain XOR, as D29 asked. Symbols down the chunk keep each byte of a parity a function of the bytes at the
same offset, so a sector of a parity depends only on the same sector of its data, and a delta of a few sectors
changes only those sectors of the parity. The matrix of bits needs no multiplication, but a byte of its parity
gathers bits from 8 packets spread over the chunk, so a delta of one sector changes 8 places of each parity; its
gain is speed without SIMD, while a product by a constant down bytes takes SIMD well, as two tables of 16 bytes
and `PSHUFB`, which the optimization can add without a change of the format.

## D39. Deferred parity

**Why a choice was needed.** D35 put the stripe cache into the correction stage to bring down the cost of a write,
1 + m reads and 1 + m writes (D29). But the data columns hold the logical sectors in order (D31), so the data
members of a stripe lie a column apart on the device, 32 MiB in a group of 1 GiB with c = 32, and a sequential write
dirties one member of each stripe (see [Cost](ECC.md#cost)). With w members of a stripe dirty, a full stripe needs
w = k, and a reconstruct-write reads less than a read-modify-write only when k − w < w + m; at 30 + 2, in a cache of
64 MiB, neither almost ever happens. The user asked instead whether a write could leave the parity alone until the
members it changed would no longer let the stripe be rebuilt.

**Options.** The stripe cache of D35; deferred parity, its bound D fixed at the format or set at run time; the new
data deferred protected by nothing until the catch-up, or by a parity of their own kept in RAM, in the parity pool
or in a pool of its own; the catch-up bound in time, or only ordered.

**Chosen**, on 2026-12-05, the choices of the user; K8 implements it:

1. **Deferred parity.** A write back of a data member may leave the parity of its stripe for later: the data is
   written alone, its old data not read, and the bit of the stripe in the log stays set, set before the write as in
   point 1 of D37. A stripe holds at most D deferred members. A stripe operation catches its parity up later: it
   reads the k − w members not deferred, checked by their CRCs, and takes the w deferred ones from the parity of new
   data, without reading them. A member deferred already is read first when written again, checked by its CRC, so
   that its previous value can be taken out of the parity of new data.
2. **The parity of new data** of a stripe is its m parities computed over its deferred members alone, the others
   counted as zeros, kept in RAM: m pages per stripe with deferred members, in a pool of its own, apart from the
   cache and the parity pool, its size configurable. With the pool full, a write back goes as with D = 0, by
   read-modify-write, so that a short burst, one picture, gains, and a long sequential write does not blow the pool
   up. The catch-up frees it once the whole parity is computed.
3. **D** goes from 0 to m inclusive, per device, set at run time: a parameter of the table and a `dmsetup message`,
   not the format. D = 0 is the protocol of D37. A stripe that holds more deferred members than a lowered D is
   caught up first.
4. **Two levels of protection**, new terms. Strict protection: m − D for the data a stripe held before its deferred
   writes, as its parity on the device still encodes the old values of at most D members; the new data is protected
   by the parity of new data while RAM lives, and after a crash only detected by its CRC. Eventual protection: m,
   once the stripe is caught up. So a deferred member whose write the drive has lost has neither its new data after a
   crash nor the data before, which is still on the device under a CRC no longer in force (seen on 2026-12-24,
   `KnownSyncDeferLost.cfg`); to hold its generation back in a sync of a barrier (103, 154) would not close it, as the sync
   that acknowledges publishes it all the same.
5. **At the first error of a group** (a failed write, a read that fails, a CRC mismatch met by the protocol) the
   group goes to D = 0 until the table is replaced, a resume of the same table keeping it: no new member is
   deferred, and the stripes deferred already are caught up first, so strict protection rises to m. New term: group
   under guard. The errors are those the event of the first error counts, each on the group of the slot, the
   metadata area or the block of a bitmap that failed; a failed flush, in no group, puts every group under guard.
   Reworded on 2026-12-05, the user's choice: it said "until the next resume of the table".
6. **No bound in time.** The catch-up runs in the background, the oldest stripe first, and before any write that
   would take a stripe over D. The sync does not clear the bit of a stripe with deferred members.
7. **Failures** follow points 6 and 7 of D37: a failed deferred write, or a previous value that fails its CRC,
   drops the parity of new data of the stripe and marks it to resync; a stripe that cannot be recomputed drops it
   too.

**Cost**, for a stripe of k + m with w members written, each once:

| Stripe | Read-modify-write, at the write | Deferred, at the write | Catch-up, later |
| --- | --- | --- | --- |
| Any | from w + m reads and writes, the deltas gathered in the parity entries, to w (1 + m) each | w writes, and a read for each member written again | k − w reads, m writes |
| 30 + 2, w = 1 | 3 reads, 3 writes | 1 write | 29 reads, 2 writes |
| 4 + 2, w = 1 | 3 reads, 3 writes | 1 write | 3 reads, 2 writes |
| 4 + 4, w = 1 | 5 reads, 5 writes | 1 write | 3 reads, 4 writes |

The write itself always gains: one write instead of 1 + m reads and 1 + m writes, so flushes and `fsync` come
sooner. Deferred parity reads less in all only on narrow stripes: when k − w < w (1 + m), w > k / (2 + m), if each
member is written back apart, and w > (k − m) / 2 if the deltas gather; 4 + 2 from w = 2 and 4 + 4 from w = 1 either
way. At 30 + 2 it moves the work to idle time but reads about ten times more, so D = 0 there.

**Threats.** Deferral weakens the protection of the new data against the threats at the moment of a write: a lost
or misdirected write, an SSD page that fails soon after it was written; the parity of new data covers them while RAM
lives. It does not weaken the protection against decay at rest, which comes long after the catch-up. A write lost at
a power fault takes RAM with it, so the new data is only detected there, as in point 4. The idea is that of AFRAID
(Savage and Wilkes, 1996), which defers parity to idle time; the parity of new data keeps the new data protected
meanwhile, as parity logging (Stodolsky, Gibson and Holland, 1993) keeps its updates apart; both in
[RESEARCH.md](RESEARCH.md#parity-put-off).

**What the model checks.** `model/Parity.tla` holds the deferred writes, the rewrite read of a member deferred
already, the parity of new data in a pool of its own, D set at run time and the group at D = 0 after an error until
the table goes, which in the model is a crash; the catch-up is the stripe operation of D37, point 5. Besides the properties of D37, TLC checks:

- **DeferWithinD**: no stripe holds more deferred members than the D in force when the last of them was deferred,
  none after an error;
- **DeferTracked**, strict protection: in a stripe with nothing but deferred writes pending, every data member that
  differs from what a parity on the device encodes is deferred;
- **NewMatches**, the protection of new data: the parity of new data holds what was written to each deferred member,
  whatever the device holds since;
- under fairness, every deferred stripe is caught up and its bit cleared.

The configurations of D37 run with D = 0; five more run with deferral: `M1d.cfg`, `M2d.cfg`, `S2d.cfg`, whose pool
of new data holds one stripe of two, `Faultsd.cfg` and `Lived.cfg`, and `Sim.cfg` simulates D up to 2 of 3 + 2.
Seven more mutations of `model/MUTATIONS` each break one point above, and TLC finds them.
Rebuilding a member from the parity of new data is left to the rebuild at a read, which must tell whether a member
that differs holds new data or old: D42 takes the deferred members as unknowns.

**Why.** The layout gives full stripes almost never, while deferral gains at any layout during the write, and in
all on narrow stripes, which the user may choose at the format; a stripe cache without a measurement that asks for it
is not built. D at run time lets the user trade the protection for the speed of a burst without a new format, and
the switch to D = 0 at the first error spends no protection on a drive that has started to fail. The pool of its own
keeps the parity of new data from taking the parity entries a write back needs (D37, point 2), and its size bounds
the RAM. TLC found one hole in the first draft: a deferred member could be read for its rewrite after a failure of
another member had dropped the parity of new data; point 7 has the write go on, the stripe being recomputed anyway.

## D40. Trace validation of the driver against the model

**Why a choice was needed.** TLC checks the protocol of parity and of the log in `model/Parity.tla` (D37, D39), and
the tests check what the driver does, but nothing checks that the code does what the model does: a write back that
starts before its bit of the log is durable, or a deferral in a group under guard, may pass every test whose data
comes back right. The user moved trace validation into the correction stage on 2026-12-03, once the code would hold
the whole protocol, deferred parity with it.

**Options.** Where the events come from: tracepoints in every build, off by default, or only in the debug build. How
much of a trace TLC takes at once: the whole run, the stripes together and the pools bounded as in the driver, or
each stripe apart, with the steps of the others that touch it and the pools unbounded. How the check is run: in every
run of the tests on the farm, or by a command of its own.

**Chosen**, on 2026-12-06, the choices of the user; K8c implements it:

1. **Tracepoints in every build**, off by default, so that the code checked is the code shipped; a fixture of the
   tests turns them on for a test and takes the trace, and a trace that lost events fails its test.
2. **An event is the step of an action of the model**, with its parameters and what the driver saw: a write from
   above into an entry of the cache (`Write`), the write backs (`StartRMW`, `StartDefer`, `StartPlain`,
   `StartParity`, each saying whether it reads first), their reads and writes done (`RmwRead`, `DeferRead`,
   `ParRead`, `DataDone`, `ParDone`, each saying whether the read passed its CRC or the write succeeded), a stripe
   operation (`StartOp` with the members it writes, `OpRead`, `OpReadDone`, `OpCompute`, `OpWrite`), a stripe with
   no data written recomputed by clearing the bits of its parity (`ResyncEmpty`), a stripe marked when a write back
   is given up before its job (`MarkResync`), a rebuild at a read and its write in place (`Rebuild`, `RepairDone`,
   D42), a discard of a chunk (`DiscardReq`, `Discard`, `DiscardFails`, D43), the log (`LogSet` of a stripe whose bit is not known on the device,
   `LogWrite` and `LogDone` of a block, `LogClear` of a stripe by the sync), the sync (`SyncStart` and `SyncBits`
   with the result of their flush and of the write of the bitmap, `SyncClear`, `SyncLog`), `SetD`, `Guard` of a
   group or of all, and at the first resume of a table `Resume`, with k, m, D and the stripes a group and a block of
   the log hold, then `Loaded` for each stripe its log holds. A test writes `Crash` where it takes the copy of a
   crash. The events of a write back that succeeds are emitted when its job is sent, after the bit of the log; a
   failure where the code finds it; the end of a write where the code counts it, under the lock of the cache; one
   for each stripe when the code handles several at once. The end of a stripe operation is no event: the projection
   puts `OpEnd` after its last write of data, or after `OpCompute` if it writes none. A trace is a file of these
   events, one JSON object a line, each naming its table (`dev`) and its stripe, member (`m`, 1 to k for data,
   k + 1 to k + m for parity) or block.
3. **Each stripe apart**: `tools/tlc.py --trace` projects a trace on each stripe it touches, and TLC checks each
   projection, with one stripe, k and m of the table, the pools and the requests in flight unbounded. A projection
   holds the events of its stripe and of the table, and of the other stripes the steps that touch it: a write of its
   block of the log, which carries its bit as it is in RAM, an error of its group, a sync started or a log written
   by the sync for them. `model/Trace.tla` adds these steps to the actions of `model/Parity.tla`, which gains
   `SyncFlush` and `SyncClearAs` for them, their meaning unchanged.
4. **One table at a time**: a `Crash` ends the table followed; the first resume of another table takes its place,
   a crash at that point if no `Crash` came before, its D set by `SetD` if it differs; its `Loaded` events give
   whether the log holds the stripe. The first table is on a new device, the start of the model.
5. **The values** of the model are the writes from above in the order of the projection: TLC follows which value
   each slot and each parity holds without the data. What the driver does not see is left to TLC, which follows
   every choice: what a crash kept, whether a failed write landed, when the job of a write back of parity taken
   before is sent, and a damage of a slot just before a read that fails its CRC, as if the device had written its
   cache back first, which it may do at any time.
6. **The verdict**: a trace passes if some behaviour of the model takes all its events in order; otherwise
   `tools/tlc.py` names the first event no behaviour takes, with its line. The invariants of the model are checked
   on every state on the way.
7. **A command of its own**, `deploy/farm.py trace`, for the tests of parity, not every run of the tests;
   `tools/tlc.py --traces` checks the traces of `model/traces`, written by hand: each `ok-*` passes, and each
   `bad-*` breaks one rule and fails at the line it names, the positive control of the check.

Since 2026-12-16 a trace also has the events of the blocks of the bitmaps, checked against `model/Bitmaps.tla`, and
since 2026-12-17 those of the copies of the metadata, checked against `model/Copies.tla`, each by a projection of its
own ([D48](#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them)); the projections on a stripe
pass over them.

**What it does not check.** Each stripe apart, it misses what only the stripes together show: the bounds of the
pools, of the cache and of the requests in flight, which the tests check. The model writes whole chunks: a read of the rest of a chunk written in part, or of a deferred member a stripe operation
writes again, that fails is the event `Outside`, which ends the check of its stripe there, the trace checked up to it;
so is a rebuild the model, which counts erasures by member, cannot follow (D42). Neither is a test that changes the log on the lower device behind the driver, as some tests of the log do.

Setting the events of the code against the model found where they differ, on 2026-12-06, and the user chose: the
model takes what the code does in points 1, 5, 6 and 8 of D37, and the code gives up the stripe operations by choice,
which met a member failing its CRC unlike point 7.

**In the code**, on 2026-12-06: three tracepoints of the system `dcorr` in `src/trace.h`, `dcorr_stripe`,
`dcorr_log` and `dcorr_table`; the fixture `protocol_trace` of `tests/conftest.py` turns them on with `--trace-dir`,
in an instance of tracefs with the global clock, so that the events of the CPUs merge in the order they happened,
and a test that copies the lower device marks the crash through `trace_marker`. The path that takes a write back
sets the event that starts it; a batch given back after a failed read emits the failed reads only, and goes again.
A write back given up before its first job is `MarkResync` only if it marked its stripe or wrote for a stripe
operation: a stripe marked already has no step to take. A stripe operation emits its start, its reads and its
compute once its parity is computed, as its reads may come before the bit; one cut short by a failed sync emits
nothing. A member it rebuilt (D42) is its `OpReadDone` with the other members its rebuild found erased, then its
`RepairDone`; one it could not rebuild, its `OpReadDone` that failed with them. It emits the start of the write back
of its parity of a column under the lock before the streets of that column, and gives back unwritten the parity of
a stripe marked meanwhile, by a failed write of its data or of its parity in a column before: the model drops a
parity entry whose write back has not started, and refused the next column written after a failed one, found on
2026-12-08 with the writes of the first parity failing in dm-dust; the user chose that the code do as the model. A deferred write back whose read fails emits it before the error puts the group under guard, as the
member was deferred before: the model defers nothing under guard. A write back of parity emits its start as its
entry is taken, under the lock, as from then the deltas of new writes wait in its pending page: the step
`StartParity` takes what the entry holds then; its read comes with its first job, or fails at its end, given up
too. A write back of data without parity is taken while its stripe is stuck, but another member written back
without parity may end and unstick the stripe before its street is sent, found on 2026-12-09 with two members of a
stuck stripe written again: `StartPlain` wanted the stripe stuck. Its start cannot come with the kind either, as a
sync may come before the street, which the model lets only a write back of parity wait across. The user chose that
the model take what the code does: `StartPlain` wants the stripe marked, which it stays until its resync. `LogSet`
is emitted only for a bit newly set: a bit set before reaches the device with its block, in the model a write of the
log for another stripe. The blocks of the log go group by group, as the driver numbers them, and
the projection finds the block of a stripe the same way. A driver that sends a street before the bits of its
stripes are durable passes its tests, and the check of the trace refuses its first `StartRMW`.

**Why.** The events are the actions of the model, so the projection and `model/Trace.tla` stay small, and a rule of
the protocol the code breaks shows as the first event the model refuses. A stripe apart keeps the state of TLC to one
stripe whatever the size of the run; the stripes together can come later if a bug between them asks for it. The
tracepoints cost nothing while off, and checking the build that ships leaves no second build to keep. The hand-
written traces show that the check refuses a write back before the log, a deferral at D = 0 or under guard, a
read-modify-write that skips its read, a bit cleared before the parity is written, a table that forgets the log and
a catch-up that reads a deferred member; since D42, a rebuild with parity pending, a value taken in a stripe to
recompute, a rebuild that fails or is refused with no reason, a stripe to recompute refused, and a member not
deferred rebuilt with a deferred one taken as read; since the rebuild in a stripe operation, a catch-up that does
not rebuild a member it could, and the parity of a stripe operation started after a column before it failed.

## D41. The order of the stages after correction

**Why a choice was needed.** The stages put every functional requirement left after correction before the baseline
and the optimization. An optimization done early is wasted if a requirement later changes the path it tuned; one
done late leaves the protocols to change after their models and tests have gone cold. And the speed of the work
itself hangs less on the speed of the driver than on its structure, the debug kernel and the waits of the tests.

**Options.** Every functional requirement before the numbers, as the stages said; the optimization right after
correction; or the requirements split by whether they change the format, a protocol or a hot path.

**Chosen**, on 2026-12-06, the choice of the user: correction; then the refactoring of the structure of the code;
then the requirements that change the format, a protocol or a hot path: growth, the functions turned off where the
stack has them, the kinds of drives told apart with a place for their policies, a choice on the metadata of the
sector of NVMe and SAS drives for the CRCs, the repair of a superblock; then the baseline; then the optimization,
the tuning for the kinds of drives and the choices of the format, CRC, proportions of the metadata, the unit of the
log, the copies of the metadata of parity, taken together; then the models of the protocols joined; the other
requirements, the status in words, `dcorrsetup status`, IMA, a daemon for SMART, a new UUID for a copy, the site of
the documentation, which touch no hot path, after the optimization or beside it; then the release. On 2026-12-10 the
user made the refactoring the last step of correction, with its documentation and its full run, not a stage of its own,
and moved the site of the documentation into correction too, published once the stage is merged into `main`. The same
day the user put what is needed around the driver, the installation, the device after a reboot, the move of a
filesystem in use and the way back, the warning of a failing drive, the daemon for SMART with it, into a stage of its
own after the optimization, the last before the release; the root filesystem on the driver comes after the release. A
first baseline comes right after correction, its benchmarks run again at the baseline. But what a write costs in bytes
below is counted inside correction, before the scrub: a write in a row is reckoned to move 5 to 6 times its data at 30
+ 2 in groups of 1 GiB, and if the stripe cache (D35) is needed, the steps after it are to be written over its path.
The members of a stripe written apart in time, a step of correction until then, went to the optimization, as neither
the format nor the protocol depends on it. On 2026-12-20 the user had every open finding closed at once, also those that change the
format or the order of the sync, and the first baseline moved before the scrub: with the protocol finished, the speed of the driver is
what nobody knows, and better known before the refactoring than after it.

**Why.** A requirement that changes what is hot or what is on the device comes before the optimization of it, so
that none of it is wasted; one that does not can come at any time. The optimization goes by the numbers of the
baseline, local changes before those of a protocol, which the models and the traces check while they are fresh.
The format stays version 1 until the release (D30), so its choices cost nothing until then, and are best made once.

## D42. The rebuild at a read

**Why a choice was needed.** The driver keeps the parity of every stripe (D37, D39), but a data member that fails its
read or its CRC still gives the read an error. To rebuild it, the driver must know when the parity of a stripe can be
trusted: a parity entry not written back yet, a deferred member, whose old data the parity on the device encodes, a
stripe to recompute after a crash or a failure. A value rebuilt from a parity that lags behind its data may pass the
check of D32, as the trailing copy of the CRC still accepts the data before the last write.

**Options.** The rebuild in the completion of the read, or by the worker; the parity trusted only at rest, or tried
always and checked by the CRC; the rebuilt data written in place through an entry of the cache, or by a job of its
own; erasures counted per chunk or per sector; a chunk whose metadata is lost in both copies rebuilt without a check,
or not.

**Chosen**, on 2026-12-07, the choices of the user:

1. **An erasure** is a data member that fails its lower read or its CRC. A read from above with an erasure is
   handed to the worker, which rebuilds as a stripe operation: nothing else of the stripe in flight and no parity
   entry of it pending. It reads the other members and the parities it needs, each checked by its CRC, and solves
   the code.
2. **Erasures are counted per sector**, by the offset of the sector in the chunk: the code works byte by byte, so up
   to m members may be lost at each offset, whatever the others.
3. **Deferred members are unknowns** too, as the parity on the device encodes their old data: a member not deferred
   is rebuilt while its erasures, the lost parities and the deferred members are at most m, the strict protection
   m − D (D39). A deferred member is rebuilt from the parity of new data while RAM lives; after a crash only the bit
   of the log is left, and its stripe is recomputed.
4. **A value rebuilt is taken only if it passes the CRC of the member.** In a stripe to recompute, whose parity may
   lag behind its data, only if both copies of the CRC agree on it, or if the leading copy accepts it and the member
   was written back since the last sync in this table (2026-12-11, the user's choice): the leading copy then holds
   the data on the device, while after a crash it may hold data that never reached it. With one copy lost, the copy
   left cannot show that the other agrees, and the read fails until the scrub, as in point 6, unless it is the
   leading one of a member written back since the sync. A stripe operation, a resync or a catch-up, that
   meets an erasure may rebuild it the same way instead of leaving the stripe stuck, and writes it in place before it
   computes the parity.
5. **The value is given to the read and written in place** by a write of the worker of its own, not a job of the cache,
   with no parity and no bit of the log: the parity encodes it already, so a crash or a failed write leaves the member
   damaged or rebuilt, and the stripe consistent either way. Through an entry of the cache it would be written back by
   read-modify-write, which would read the damaged data. A failed rebuild gives the read an error, as before. An erasure
   is an error as any: it is counted, raises the event of the first error and puts the group under guard.
6. **A chunk whose metadata is lost in both copies** gives an error until the scrub: its CRCs are lost, so nothing
   would check its rebuild.
7. **Counters** of `dmsetup status`: `rebuilt`, the sectors rebuilt, and `rebuild_failed`, the reads that could not
   be.

**What the model checks.** `model/Parity.tla` holds the erasures, the rebuild at a read, its write in place, and the
rebuild in a stripe operation, and the values each copy of the CRC of a data member accepts: the last written,
and the one durable at the last sync until the next sync ends. The code is abstract: a parity read with the data
of the other members gives the value it encodes for the member if it encodes the data read of each of them, a wrong
value otherwise, which no CRC accepts: a collision of the CRC is left out, see D44 (the CRC is linear). The model
checker checks, besides the properties of D37 and D39:

- **CrcCovers**: the copies of the CRC of a member accept its data;
- **RebuildRight**: a value rebuilt at a read, which it writes in place, is the data of the member;
- **OpDataRight**: a stripe operation computes parity from the data of each member it does not take from the cache,
  read, rebuilt or from the parity of new data;
- **StrictRebuild**: a lost data member of a stripe with nothing but deferred writes pending is rebuilt while its
  erasures, its lost parities and its deferred members are at most M, and a deferred one always.

Every configuration checks them; `R2d.cfg`, one stripe of 2 + 2 with D up to 1, two members damaged and a crash,
checks two unknowns. Five more mutations of `model/MUTATIONS` each break one point above, and the model checker finds them: a
rebuild with parity pending, a deferred member from the parity on the device, deferred members taken as read, and a
value taken without the check of its CRC, or with either copy in a stripe to recompute. OpDataRight finds two
mutations of D37 and one of D39 before the property they were written for: a member that failed its CRC taken by a
stripe operation, a read-modify-write during it, and a catch-up that takes the deferred members as zeros.

**Its trace** (D40), on 2026-12-08. A rebuild emits `Rebuild` once the worker has decided: whether it read the stripe
or refused it before, whether it took a value, and the other members it found erased at the offsets it solved,
parity included; its write in place emits `RepairDone` with its result. `model/Trace.tla` takes a value rebuilt as
the step Rebuild of the model, each member found erased damaged in it; a rebuild that read the stripe and took
nothing only where the model has no value either; a refusal only for a chunk whose entry in the cache failed to write
back. A stripe operation, on 2026-12-08, has its rebuild in `OpReadDone`, with whether it read the stripe, whether it
took a value and the members found erased, then `RepairDone`: a value taken is the step OpReadDone of the model that
rebuilds, each member found erased damaged in it, and none taken only where the model has no value either. The model
counts a member damaged anywhere as an erasure, and gives each write a value of its own, which both
copies of the CRC hold apart until the next sync: a value taken with more members erased than parities, at different
offsets, a chunk whose CRCs are lost in both copies, a chunk of a stripe to recompute that fails with a copy lost, and a value
taken in a stripe to recompute where a data member written back since the last sync has copies of its CRC that agree
at an offset solved, as the same data written again (since 2026-12-11, before any data member written back), are `Outside`, and so is a rebuild of the member a stripe operation writes back, which the model does not read; a member damaged at another offset, which the model still holds as lost,
may make it refuse a right trace, and so may a value taken in a stripe to recompute at an offset where its parity
holds while it lags at another. Fifteen traces of `model/traces` show the check takes a rebuild, a failed write in
place, a rebuild of a stripe to recompute that takes nothing, a deferred member rebuilt from the parity of new
data, a member rebuilt by a catch-up and one it cannot rebuild, and the parity of a stripe operation started before
a column before it fails, and refuses a rebuild with parity pending, a value taken in a stripe to recompute, a
rebuild that fails or is refused with no reason, a stripe to recompute refused, a deferred member refused, a member
not deferred rebuilt with a deferred one taken as read, a catch-up that does not rebuild a member it could, and the
parity of a stripe operation started after a column before it failed.

**Why.** The worker already orders the stripe operations, so the rebuild needs no lock of its own, and it waits
only for what the stripe has in flight. Per sector, as the CRC is, the stripe rebuilds more than per chunk at no
cost. The write in place needs no log, as it changes no parity. In a stripe to recompute the check of D32 is not enough,
as the trailing copy accepts the data before the last write: TLC finds a wrong value taken unless both copies
agree, or the member was written back since the last sync, which a variable of the model, `fresh`, tells
(FreshRight: it holds the data of the member), reset at a sync and at a crash; two mutations, `fresh` kept at a crash
and set by a failed write, break FreshRight. A stripe operation that rebuilt a member without writing it in place left it damaged: the next
read-modify-write met it again and marked the stripe to recompute, without end, and the simulation of `Live.cfg`
found the loop (Settles). In steps: the stripes without deferred members at a read, then the deferred ones, a stripe to recompute and the
stripe operations.

**Since [D68](#d68-every-pair-goes-before-any-data-all-under-one-flush)**, in the models only, a rebuild in a stripe marked tries every other member as an unknown too, as far as there are parities, whether it passes its CRC or not and whatever its bit says: a crash
between the data of one and its parities leaves new data beside parities of the old, or none beside parities of the new (144).

## D43. Discard and write zeroes with parity

**Why a choice was needed.** A discard, and the whole chunks of a write zeroes, clear the bits of their chunks in the
bitmap of written chunks, and the next sync zeroes their metadata (D20, D26): a member cleared reads as zeros, while
the parity of its stripe encodes its old data. The driver marks the stripe for its resync, but the model left
discards out (D40), and set against it on 2026-12-09 the driver showed a hole: the discard marks the stripe without
setting its bit in the log of dirty stripes. A sync before the resync, the crowded flush of the discard itself or that
of a first write back after it, makes the clear durable; a crash then leaves a stripe whose bit is clear in the log
and whose parity encodes the old data of a member that reads as zeros. Nothing recomputes it: the stripe has lost its
protection silently, a rebuild of another member fails its CRC, until the scrub.

**Options.** For the hole: (a) the bit of the stripe set in the log before the clear, as before a write back; (b) the
sync not writing the clear of a member of a marked stripe until the bit of the stripe is on the device; (c) a limit
until the scrub, LogCovers weakened. For the parity slots of a stripe with no data left: discarded on the lower device,
as the last point of D33 said, or not.

**Chosen**, on 2026-12-09, the choices of the user:

1. **The worker carries discards out**, as D20 says, once no write back is in flight and no stripe operation is under
   way: it drops the entries of their chunks, their data not written back. A write zeroes is a discard of its whole
   chunks, and its partial ends are writes.
2. **The log first.** For a chunk whose bit is set, the worker first sets the bit of its stripe in the log of dirty
   stripes and waits for its write, as point 1 of D37 for a write back; only then it clears the bit of the chunk. If
   the write of the log fails, the discard fails with an I/O error, and clears nothing of that stripe; it stops there,
   chosen on 2026-12-10, as a large `fstrim` would otherwise repeat the failing write for every region after it, and
   what it cleared before stays cleared. A discard over chunks never written, as a `fstrim` of free space, writes
   nothing.
3. **The stripe is marked for its resync**, as by point 6 of D37: its parity entries drop what they hold, and its
   resync takes the member as zeros, and none from the parity of new data (D39), which is kept until then for a
   rebuild (D44); a stuck stripe is tried again. A stripe whose data members are all clear gets the bits of its parity
   slots cleared, and nothing written. The bit of the log is cleared by the sync after the resync, as for any stripe
   (point 8 of D37); a sync leaves it while a discard of a member written waits for the worker, which takes the
   discards before anything else.
4. **The copies of the CRC of the member stay** until the sync that makes the clear durable zeroes them (D26): a crash
   before it keeps the old data, its bit set on the device and its stripe in the log.
5. **A member whose bit is clear is known as zeros** at a rebuild, not an erasure (D42); in a stripe to recompute D44
   has it tried otherwise too.
6. **The parity slots of a stripe with no data are not discarded** on the lower device: the last point of D33 goes to
   [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md). The discards of data are not passed down either (D20), a discard of
   parity would be safe only after the sync that made the clear of its bits durable, and the gain is a trim of
   m/(k + m) of the space of stripes discarded whole.

**What the model checks.** `model/Parity.tla` holds a discard from above of a whole chunk, waiting for the worker and
counted among the writes (`DiscardReq`); its step in the worker (`Discard`), which needs the bit of the stripe known
on the device for a member written; and a discard that fails with its write of the log (`DiscardFails`). A sync zeroes
the copies of the CRC of a member whose bit is clear (`Synced`), or since D44 leaves a tombstone there, and
`CrcCovers` holds for the members whose bit is set, as the others read as zeros unchecked. Every configuration checks
discards among its writes, with the properties of D37, D39 and D42. Four more mutations of `model/MUTATIONS` each
break one point above, and the model checker finds them: a discard that does not mark its stripe (AtRestConsistent),
one that clears before the bit of its stripe is on the device, the hole above (LogCovers), one that keeps the parity
of new data for the resync (OpDataRight; since D44 it is the resync that takes it), and the copies of the CRC zeroed
at the discard, not at the sync (CrcCovers). A delta kept in a parity entry at the discard is no mutation: a marked
stripe writes back no parity entry, and its resync replaces them all, so the model checker finds nothing, which it
showed.

**The trace** (D40), since 2026-12-10. The worker emits `DiscardReq` for each chunk written before it sets the log, and
`Discard` under the hold of the lock that drops the entry of the chunk, clears its bit and marks its stripe, one step
as in the model: at first the bit was cleared under a hold after it, and a read between the two returned the data
below, older than the last write, which no trace shows, as a read that needs no rebuild has no event. A chunk never
written with an entry in the cache has both at once, one without an entry none, so a `fstrim` of free space emits
nothing. `DiscardFails` is for each chunk written of the part whose write of the log failed. Two places, found from
reading the code against the model, are not steps of `model/Parity.tla`; the choices of the user:

- **A write of the log is of a block**, so it may fail for the bit of one stripe while that of another stripe of the
  discard is on the device already, and the driver gives both up. `model/Trace.tla` has a step for it that asks only
  for a failed write of the log: it takes the request away and changes nothing else.
- **The parity of new data is kept until the resync.** The model gave it up as it marked the stripe, until D44; the
  driver, whose resync does not take the deferred members from it either, still reads in it which members were
  deferred: their data from before is what the parity on the device encodes, so a damaged member not deferred is
  rebuilt with them among the unknowns, also once one of them is discarded. The model had no value there, so any
  rebuild in a marked stripe whose parity of new data is kept is `Outside`, until the driver follows D44. To give it
  up in the driver too would lose that member.

**Why.** (a) is the order the protocol has already: the log covers every stripe whose parity may not match its data,
so LogCovers holds again, at the cost of one write of a block of the log with FUA for a discard of chunks written,
which covers the stripes of the block at once. (b) would put a rule of the stripes into the writes of the bitmap,
which are per block of the bitmap while a stripe spans several; (c) leaves a write hole open for a common operation.

## D44. The rebuild with a discarded member

**Why a choice was needed.** A discard clears a member X, which reads as zeros from then on, but until the resync the
parity on the device encodes its old data (D43). A rebuild of another member Y of that stripe counted X as zeros: the
value failed the CRC of Y, and the resync, which reads every member and so is the first to meet a latent error, left the
stripe stuck. Y was lost though everything to rebuild it was on the device: a discard is not passed down (D20), so the
old data of X stays below until X is written again. And D26 zeroes the CRCs of X at the sync that makes the clear
durable, which may come before the resync: a barrier, a sync of crowded areas, as during a large `fstrim`, or a crash
after either. A flush from above recomputes first.

**Options.** For X: zeros, as before; an unknown of the code; its data below, checked by its CRC, or not. For its CRCs
once the clear is durable: zeros, as D26 has it; kept while the stripe holds other data; or a value of their own.

**Chosen**, on 2026-12-10, from two ideas of the user, to use the old data of X, and not to zero its CRCs while it is
of use:

1. **Only in a stripe marked for its resync**, for each sector, a rebuild of Y tries in order: the members cleared as
   zeros; all of them among the unknowns, if the parities suffice for them, the erasures and the deferred members; each
   by its entry: zeros as zeros, known with its data below where a copy of its CRC accepts it, known unchecked with a
   tombstone, an unknown where its CRC accepts nothing; and the same with the tombstones among the unknowns too (the
   tries by the entries chosen by the user on 2026-12-11, in place of the data below of all those written once). No
   subsets of the members cleared are tried: each try is fixed by the entries.
2. **The CRC of Y decides**, both copies of it, as in any stripe to recompute (D42, point 4): a try with the wrong
   data of X gives a value they reject, but for a collision of the CRC (its limits below). So the data of X needs no check of its own, only a sign that X was written:
   never written, its slot holds anything while the parity encodes zeros.
3. **The entry of X tells**: until the clear is durable its CRCs accept the data below. The sync that makes the clear
   durable puts a **tombstone** there, a value that matches no data, as the zeros of D26, if the parity of the stripe on
   the device may still encode the data of X; and zeros if the parity recomputed is durable, or if the stripe has no
   data left to rebuild. Computed is not enough: a crash before the parity is written leaves the old one.
4. **After the resync the tombstone is replaced by zeros**, by a later sync. One that stays is safe: at worst a later
   rebuild in that stripe, marked again, takes data for X that the parity no longer encodes, and fails, but for a
   collision of the CRC.
5. **The parity of new data** is kept until the resync, as the driver does since D39, but for a rebuild alone: it tells
   the deferred members, unknowns for the parity on the device, and gives a deferred Y, the deferred members cleared
   since among the unknowns, which its m parities always suffice for. The resync reads every member that has its bit.
6. **A discarded member that fails to read is no error**: nobody can ask for its data any more, so it is not counted,
   and puts no group under guard.

**Its limits.** The parity on the device must have caught up with the data at the discard, as a discard drops the
deltas in the parity entries of its stripe; after a crash nothing tells the deferred members; and a tombstone left
from a resync before, or more unknowns than parities in every try, fails the rebuild. Since
[D67](#d67-a-rebuild-tries-each-discarded-member-both-ways), in the models only, each discarded member is tried both ways, and a tombstone
from before no longer fails it.

**The CRC is linear**, found by an outside review on 2026-12-12 and checked by hand. With a zero start, the salt and
the place of D19 add the same constant to the CRC of every value of a sector, so a wrong value y ⊕ e passes the CRC of
y exactly when `crc64_be(0, e)` is zero, whatever the salt and the place. Here e is fixed by the data, not drawn: at the
first try with X discarded and its data d still in the parity, e is d itself; with a tombstone left from a resync
before, again the data of X; at a rebuild of a member Y after a crash, the difference between two of its versions. For
data unrelated to the CRC that is a chance of 2⁻⁶⁴ for each distinct value tried, but a sector that ends with a
CRC-64/ECMA of its own bytes, not reflected, whatever its start and final XOR, has e = d with a zero CRC, and so has the
difference of two such sectors: a wrong value passes for certain. No common format of such sectors is known to us, and
the model holds the CRC ideal (D42), so RebuildRight and OpDataRight hold up to a collision of the CRC. A real CRC that
is zeros, 2⁻⁶⁴, makes the third try take its sector as zeros, and the rebuild fails. The copies of the CRC add
nothing against a collision: in the steady state they are equal, one value of 64 bits. Kept as it is: the choice of the
CRC goes to stage 2 (D46), see [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md#crc).

**What the model checks.** In `model/Parity.tla` the copies of a CRC may hold the tombstone, and the sync leaves it or
zeros, for each slot apart, as a crash between its writes of the metadata may zero some and not others; the rebuild has the four tries; the parity of new data stays in a marked stripe. **DiscardRebuild**: in a
stripe that met nothing but discards since it was at rest, or had only deferred writes pending, a lost member whose
copies of the CRC agree is rebuilt, also after a sync or a crash, within the limits above, those discarded since
with their data below damaged among the unknowns. Every configuration checks
it, with RebuildRight and OpDataRight as before, which say that no try gives wrong data; `R2d.cfg` has three writes
now, as the second try needs. Five new mutations break a point each, and the model checker finds them: the members
cleared never unknowns, or never read below, no tombstone, a tombstone replaced once the parity is computed and not
yet written, and the parity of new data given up at a discard; a sixth, a resync that takes the deferred members from
it, replaces that of D43 which kept it. Four traces of `model/traces` show that the check takes a rebuild with a
discarded member before and after the sync and after a crash, and one of a deferred member in a marked stripe, and
refuses one that takes nothing. On 2026-12-11 the tries by the entries replaced the third: the mutation of the members
cleared never unknowns is no longer found, as those tries cover what the invariant asks, and two new ones are, on
`R3.cfg`, a stripe of 3 + 2, where only they rebuild: a member damaged below taken with its data, and no fourth try.
A trace of the driver names a member cleared whose data below failed among the members found erased, and the model
may damage it then.

**In the driver**, since 2026-12-11, the four tries in `cache_rebuild_chunk` of `src/rebuild.c`. The data of X below
is checked by its CRC all the same, one copy enough: a sector of X whose CRC is not zeros, not the tombstone, and
accepts nothing, damaged below, unreadable or with its metadata lost, is an unknown of the third try at that offset,
and the event of the trace names X among the members found erased, which the model then damages; one with the
tombstone in a copy is taken unchecked at the third try and is an unknown of the fourth, not named. The tombstone is
`DCORR_METADATA_TOMBSTONE` of `src/dcorr-format.h`, in each CRC of the entry, format 1 as before: a driver without it
sees a CRC that accepts nothing, as zeros. The sync puts it in place of zeros by `cache_tomb` of `src/parity.c`, for
a data member of a stripe marked, or with a parity entry in the cache or parity of new data, which is more than the
model asks, unless the stripe has no data left; it keeps those stripes in a bitmap in RAM, set too at the first resume
for every stripe of the log, and `cache_zero_tombs` has the next sync once they are settled put zeros in the entries of
their members whose bit is clear and whose entry holds the tombstone, area by area, as the data columns may be more
than the areas. A tombstone that fails to be replaced stays, which point 4 allows. A rebuild taken by the second try,
or the fourth, with more unknowns than parities at different offsets is outside the model, and so is a third or
fourth try with X unknown for its metadata lost, which the model may hold as zeros.

**Why.** To keep the CRCs of X would bring back what D26 closed: old data with no error where zeros were promised,
once a block of the bitmap is lost in both copies. And after the resync the parity encodes zeros for X, so its old
data rebuilds nothing: what matters is not whether the stripe holds other data but whether it has been recomputed. The
tombstone keeps both, survives a crash, and costs one more write of metadata only where a sync came before the resync.

## D45. The logical chunks interleaved by stripes

**Why a choice was needed.** By D31 the data columns of a group take its first slots in order, so the logical chunks
of a group run down one column, then the next, and the members of a stripe lie a column apart in logical sectors too:
7928 chunks, 31 MiB, at 30 + 2 in a group of 1 GiB. A write in a row fills no stripe. Counted on 2026-12-12 by
`tools/write-cost.py` (K10e, [DEPLOY.md](DEPLOY.md#counting-what-a-write-costs)), 2 GiB written in a row move 3.1 times
their data below at 30 + 2 and at 4 + 2, groups of 1 GiB, D = 0 or D = m: every chunk goes by read-modify-write and
writes the m parities of its stripe, 4096 MiB of parity for 2048 of data. Only at 30 + 2 in groups of 32 MiB, where a
column is 240 stripes and fits the parity pool, do the deltas gather, to 1.58 times, and to 1.22 with a flush every
16 MiB, as each sync writes the parity entries out (D37); at 4 + 2 in groups of 32 MiB a column is 1280 stripes, more
than the 512 of the pool, and it stays at 3.1. The stripe cache of D35 would save the reads of the old data, not these
writes: to gather a stripe it would have to hold a whole group.

**Options.** Groups of 32 MiB, with or without the stripe cache: 1.2 to 1.6 times at 30 + 2 only, and a damaged range
that takes at most m members of a stripe shrinks from about 64 MiB to 2 MiB. The logical chunks in the order of the
bands, a region of each data column in turn: a band is 116 MiB of data at 30 + 2 in groups of 1 GiB, more than the
cache and than the syncs leave to gather; regions of 128 slots to make it small would bring the two copies of the
metadata of a region within 0.5 MiB of each other instead of 4 MiB. The logical chunks interleaved by stripes in units
smaller than a region.

**Chosen**, on 2026-12-12, the choice of the user, the size of the unit left to the author of the step, to be tuned
in stage 2 with the other choices of the format (D46):

1. **Only the order of the logical chunks changes.** The physical layout of D31 stays: the columns, the regions, the
   metadata, the members of a stripe G / c apart on the lower device, so a burst in LBA takes at most m of them as
   before. A slot holds the same kind of data in the same place; only which logical chunk it holds changes.
2. **An interleave unit** is u neighbouring slots of a region in one column, counted from the start of the region,
   the last unit of a region shorter, R mod u slots; a u of R or more makes the unit the whole region. The logical
   chunks of a group go band by band, and in a band unit by unit: unit j of data column 0, of column 1, up to column
   k − 1, then unit j + 1. So k units of one index hold whole stripes, a write in a row of k × u chunks fills u of
   them, and a unit never crosses a region, nor, with u a multiple of 64, a metadata block: a unit written whole is
   one street, its leading metadata blocks and its data.
3. **u is chosen at the format** and kept in the superblock, as the field `interleave_chunks`, `dcorrsetup format
   --interleave`, 128 by default: the longest street, two metadata blocks, and k × u of 15 MiB at 30 + 2 and 2 MiB at
   4 + 2, which the cache of 64 MiB holds and the syncs leave time to gather. The format stays version 1 (D30): the
   field is required, and every device is formatted again.
4. **The device on top tells its stripes**: `io_opt` is k × u chunks, so that `mkfs` aligns to them; it was 0.
5. **A request that spans units is cut at their borders** where the driver takes a range of slots for a range of
   logical sectors: a discard, a write zeroes, the refusal of a range read only. A read or a write from above is one
   chunk at most (D2), so it needs no cut.

**What it does not change.** Small random writes, where the metadata costs most; the log of dirty stripes and the
bitmap of written chunks, kept by slot and by stripe; the model of `model/Parity.tla`, which knows slots and stripes,
not logical sectors.

**Its price.** A read in a row moves to another column every u chunks, G / c away on the lower device: nothing on an
SSD, a seek on an HDD, by a rough count 40 to 60% of a read in a row at u = 128; a u of R or more reads a region of
4 MiB at a time. Measured at the first baseline.

**Counted on paper**, at u = 128: a write in a row at 30 + 2 about 1.3 times its data without the stripe cache, as
each sync still writes the parity entries of the stripes it finds, and about 1.1 with it; at 4 + 2 about 1.55.

**Measured** on 2026-12-13 with it in the code, likewise, u = 128: a write in a row at 30 + 2 in groups of 1 GiB moves
1.13 times its data at D = 0 (3.11 before), 1.12 at a rewrite, 1.17 with a flush every 16 MiB, and 1.73 at D = m; in
groups of 32 MiB 1.11 at D = 0. At 4 + 2, 1.58 to 1.68 at D = 0 and 2.07 at D = m. Counted first with the worker
gathering a column over its next units at once, 4 + 2 at D = 0 stayed at 3.1, see below; see
[TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md#parity). With u = 1024 it stays at 3.11, as before.

**In the code**, since 2026-12-12: `dcorr_chunk_slot` and its inverse `dcorr_slot_logical` of `src/dcorr-format.h`,
the only places where a logical sector becomes a slot and back, `dcorr_unit_left` for the runs, and the field
`interleave_chunks` of the superblock, from 1 to 1024, checked by the driver and by `dcorrsetup`. A discard and a write
zeroes are cut at the borders of the units in `cache_discard_bios`, and the check of a read only range goes unit by
unit in `dcorr_refused`. The worker gathers the chunks of data for a write back inside the interleave unit of the
chunk it picked (`cache_gather`): gathered over the region, a column ran over its next units at once, k units of the
logical order ahead of the other columns, and where that was more stripes than the parity pool holds, at 4 + 2 and
8 + 2, each parity was written back once for each member, as before D45. The tests format with u = 128 on the ordinary pools, where the groups of 16 MiB of most of
them hold regions of 116 slots, so the order is that of the regions, and with u = 1 on the smallest, where each chunk
of a run goes to another column, so to another region and metadata area, and the few entries of the cache are
members of one stripe; the tests that address regions, streets or metadata blocks by logical sectors are marked
`region_order` and format with a unit of a whole region.

**Why.** It is the only option that lets a write in a row fill whole stripes in any configuration, and it keeps both
what D31 chose the physical layout for and the regions as large as the metadata areas allow. The stripe cache of D35,
decided after it, would then gather whole stripes in units the cache holds.

## D46. The choices of the format with the requirements that change it

**Why a choice was needed.** D41 put the choices of the format, the CRC, the proportions of the metadata, the unit
of the log and the copies of the metadata of parity, into the optimization stage, after the baseline, and the
requirements that change the format into stage 2, before it. So the format would change twice, and the baseline would
measure a format about to change. And the bytes counted inside correction (D45) have already changed it once.

**Options.** As D41 has it; the first baseline and the choices of the format brought into correction, before the
scrub; or the choices of the format joined to stage 2, after its first baseline.

**Chosen**, on 2026-12-12, at the question of the user whether the baseline should come earlier, the place left to the
author of the step: stage 2 begins with the first baseline, as before, and takes the choices of the format together
with the requirements that change it, guided by that baseline and by the bytes `tools/write-cost.py` counts: the CRC,
the proportions of the metadata, the unit of the log and how long its bits stay set, the copies of the metadata of
parity, the size of a group by default, the interleave unit (D45), the place of the log. The baseline of stage 3 then
measures the format of the release, and the optimization changes no format unless that baseline asks for it, by a
decision of its own. Inside correction only D45, and the stripe cache decided after it.

**On 2026-12-20** the user took what a right protocol needs out of these choices and into correction: the CRC (finding 34), the short last
group (finding 40), and versions in the metadata if they are chosen over a new order of the sync. What is chosen for speed stays here,
after the first baseline, which now comes before the scrub (D41).

**A criterion for these choices**, found on 2026-12-14 at a question of the user while the layout was drawn: a region
of whole interleave units. Today R = 991 at 1 GiB with c = 32, 7 units of 128 and a last one of 95, so `io_opt`,
k × u, no longer falls on the borders of the units after the first band; what that costs a filesystem aligned to it
is not measured. 64 slots with their metadata take 66 blocks of 4 KiB, 2 × 3 × 11, and a column of a group of 1 GiB
(1023 MiB) / c, with 1023 = 3 × 11 × 31, so a column holds whole regions of 64·n slots only for some c:

| Columns, group of 1 GiB | R | Units of 128 in a region | Unused |
| --- | --- | --- | --- |
| c = 32, as now | 991 | 7 and 95 slots | 0 |
| c = 32, R a multiple of 128 | 896 | 7 | 9.7% |
| c = 32, R a multiple of 64 | 960 | u = 128 impossible; 64, 192 or 320 | 3.2% |
| c = 32, small regions | 256 | 2 | 0, the two copies of the metadata 1 MiB apart instead of 4 |
| c = 31 or 62 | 1024 | 8 | 0 |

At 4 GiB R = 1024 for c = 31 to 33 already. A group of 1 GiB with its header of 1 MiB outside, 1025 MiB, does not
help: a column of a power of two never holds whole packs of 66 blocks, and at c = 32 R would be 992, 7.75 units; the
header inside the group is what puts 3 × 11 into the column. So the choice of c and m by default weighs 29 + 2 and the
multiples of 31 too.

**The metadata: how far apart, and in what unit**, reasoned on 2026-12-14 with the user, from the plain idea of all
the metadata in two copies, cut into pieces large enough to read at once and small enough not to be lost together.
Two questions, not one:

1. *How far apart the two copies lie* is what protects them from a range damaged as a whole. The bound is m times
   the distance P between neighbouring members of a stripe, P = G / c: a range of P + 1 takes two members, which
   m = 2 still rebuilds, and only a range longer than m × P takes more than m, the data then lost whatever the
   metadata; so the copies should lie at least m × P apart, 64 MiB by default (at first written here as P, corrected
   by the outside review of 2026-12-14; with unequal distances, the smallest span of m + 1 members of a stripe). Today
   the copies of a region are about 4 MiB apart, so the metadata is the weak point for ranges of 4 to 64 MiB, see
   [Integrity and durability](TODO.md#integrity-and-durability).
   The trailing copy is written by the sync, in a batch, so its distance costs a seek a sync, not a write; the leading
   copy, written with FUA before the data, is best beside it.
2. *The unit read at once into RAM* is a matter of speed, not of damage: one damage cannot take both copies of a unit if
   they are far enough apart, and metadata lost in both copies describes one member of each of its stripes, so the
   parity can still check those members against the others (the scrub, K11). The unit is bounded below by the cost of a
   read, a seek on an HDD for anything up to some hundreds of KiB, and above by the RAM a load keeps in use: a write in
   a row holds c units at once, 2c across the border of two bands. With the cache of 32 areas, both copies, that is at
   most 32 KiB a copy; an area today is a region, 64 KiB a copy, and a write in a row fills the cache with one band.
   Counted on 2026-12-13 at 30 + 2, groups of 1 GiB, D = 0: 2 GiB written in a row made 277 crowded flushes, two a row
   of units, and 836 loads of areas for the 576 regions it touched, 104 MiB of metadata read. The metadata of an
   interleave unit lies in u / 64 neighbouring blocks of each copy, 8 KiB at u = 128: an area in RAM per unit, or a few,
   fits what a write in a row touches; so does reading the leading copy alone and the trailing one only where they
   differ. Then the bound of 1024 slots on a region is no longer one of RAM, and regions may grow.

So the place of the trailing copy is a choice of the format, for stage 2, and the unit of the metadata cache a change
of RAM only, for stage 4, whose conclusion stage 2 needs.

**Three layouts for stage 2**, from the outside review of 2026-12-14 (its answer and its script, which we ran, are
kept outside the repository), at 1 GiB, 30 + 2, u = 128, a write in a row of 2 GiB counted by the script:

- **A**, today: regions of 991 slots, the trailing copy in the next region.
- **B**, a region is an interleave unit: R = u = 128, its leading copy of 2 blocks in front of it, 61 regions to a
  column, and the trailing copies of half a band together at the start of a column far away, 8 P or more; the metadata
  cache by region, 16 KiB both copies. The review would take it.
- **C**, both copies of a band together, at the start of other columns; the leading copy leaves its data; the cache by
  band, 512 KiB both copies.

| Layout | The copies apart | Unused | Data a group | Loads, metadata read | Crowded flushes | Seeks on an HDD, a write back hit / miss; ranges of trailing copies a sync |
| --- | --- | --- | --- | --- | --- | --- |
| A | 4 MiB | 0 | 929 MiB | 836 measured (576 counted), 104 MiB | 277 measured (264 counted) | 1 / 3; 18 |
| B | 284 MiB or more | 1.6% | 915 MiB | 4370, 68 MiB | 32 | 0 / 2; 2 to 5 |
| C | 480 to 512 MiB | 0 | 930 MiB | 137, 68.5 MiB | 45 | 1 / 3; 3 to 4 |

Both B and C change D9, D31 and D45, and give up the short last group for a longer last full group, which keeps P at
G / c or more. The review takes B: the copies far apart, the leading copy beside its data, the cache by unit, 8 times
fewer crowded flushes, a miss of a random read 16 KiB; and it would take C if, on a home HDD, 2 GiB in a row then 4096
random rewrites of 4 KiB, with a flush every 32, took at least 10% less time in the median of seven runs. Its
loads, 4370, read as many bytes as the others in more requests, about 8700 of 8 KiB, and each reaches the trailing
copy far away: on an HDD some 35 to 45 s of seeks for a write that takes 10 to 15 s. So B is to be weighed with two
changes of the cache that take that away, ours of 2026-12-14: the trailing copies of a row of units read at once, as
in B those of half a band lie together, 2 reads a row instead of 32; and no read of the metadata blocks a write back
rewrites whole, as a unit is u / 64 whole blocks and a first write of a whole unit checks no old CRC. Decided in
stage 2, on the first baseline.

**Why.** The format is settled once, before the numbers that tune the driver over it, and its choices come with the
requirements that change it, as both need the same steps: the format, `dcorrsetup`, the tests of the layout. The
first baseline stays after correction: the steps left in it, the scrub, the models checked whole, the tests, the
refactoring and the site, choose nothing of the format, and the speed of the driver before its refactoring says less
than after it.

## D47. What a mechanism costs is tested, the benchmark only measures

**Why a choice was needed.** D45 went into the driver through the model, the tests, the traces and the farm, and
only the counts of `tools/write-cost.py`, 3.5 hours later and after the documentation, showed that at 4 + 2 with
D = 0 a write in a row cost what it did before: the worker gathered a column over its next units at once, and each
parity was written once for each member. Each check before did what it is for: the model fixes no order of the write
back, the tests and the traces check that the parity is right and the protocol followed, and both were. What a
mechanism costs was checked by none of them, while the paper had counted 1.55 times at 4 + 2, and no one compared
the counts with it but by eye. And the bytes below, unlike the speed, depend on the protocol alone, not on the
machine.

**Options.** What it costs looked at only in the benchmarks of the baselines, as the plan had it; a budget of the
cost set now, with thresholds that fail a run, which the user put off to the baseline of stage 3 as the numbers to
set it by are not known yet; or what each mechanism costs checked against what its design says, apart from any
budget.

**Chosen**, on 2026-12-13, the user's choice:

1. **A benchmark is a measurement only**: the speed, the latency, the memory, numbers to compare between versions,
   with no answer that is right. It stays at the baselines (stages 2 and 3), on a non-debug kernel.
2. **A cost test** is a test of the ordinary suite that checks what a mechanism costs below, in bytes and requests of
   the lower device or by the counters of the driver, against what its design says: a write in a row of k × u chunks
   writes each parity once, a rewrite of one chunk reads 1 + m and writes 1 + m, a deferred write writes its chunk
   alone. It is exact as a test of correctness is, runs on the farm with the others, and needs its positive control
   as they do. It says that the mechanism works as it is understood, not that its cost is acceptable: the budget of
   the cost stays for the baseline of stage 3.
3. **What the paper counts is written next to the counts.** `tools/write-cost.py` takes, for each configuration and
   workload, the cost counted on paper when a step is planned, and its report prints the cost counted beside it. The
   paper and the counts rarely agree to the percent, as the paper leaves things out, so what is compared is how far
   the counts are from the paper, x / paper, against how far the runs of clean versions were, by the mean deviation
   of their series, not by a fixed tolerance (the user, on 2026-12-13): a run of a committed version only, in a mode
   of its own, joins the statistics. A row out of its series is left out of it, and a change meant, as when a step
   makes a write cheaper, is accepted with its reason and starts a new series, so that the runs before no longer
   count. A difference is a question for the step to answer before it is done, by a fix or by a count on paper made
   again with the reason, not the failure of a run.
4. **A step that changes what a write costs** counts it on paper when it is planned, and before its commit compares
   that count with the counts of `tools/write-cost.py` on the configurations the paper covers: what the paper does
   not cover is not run, and a step that leaves the path of a write alone has neither. The whole matrix is counted at
   the steps of a full run. What the comparison finds, once understood, becomes a cost test, written from the count
   on paper with the other cost tests of the step.

**Why.** What a mechanism costs is a property of its design as its correctness is, and as cheap to check where it
is counted in bytes: a cost test takes seconds on the farm, where the counts of a matrix take hours, and it says
where the design is not understood, which no measurement of speed does. The two checks complement each other: a
cost test checks one mechanism exactly, in a small case whose answer is known, and finds only what its author
thought of; the counts of `tools/write-cost.py` take the whole driver at scale, the mechanisms together, against the
paper within a tolerance, and find what no one expected. The bug of D45 at 4 + 2 showed only at scale, with 8192
chunks dirty when the write back began: a cost test written from the design before it, over one row of units, would
have passed, and the comparison with the 1.55 of the paper would have shown it without knowing the mechanism. Kept apart from the budget, it needs no
thresholds before the baseline: the expected numbers come from the design, not from what the drive allows.

**In the code**, since K10g (2026-12-13): `tests/test_cost.py`, the cost tests, each caught by a patch on the farm
([TESTS.md](TESTS.md#test_costpy-what-a-mechanism-costs-below-9-tests)); `Places`, `Cost` and `BioTrace` of
`tests/harness.py`, the places of the layout shared with `tools/write-cost.py` and the bios of the lower device as the
driver sends them; `tools/write-cost.json`, the paper and the runs of clean versions in series, and the commands
`clean` and `accept` of `tools/write-cost.py` ([DEPLOY.md](DEPLOY.md#counting-what-a-write-costs)). The paper there
is that of D45 at D = 0, and at D = m the cost of a write in a row as K10g found it: a stripe holds at most D
deferred members (D39), so ⌈k / (D + 1)⌉ catch-ups of each stripe, of m parities each.

## D48. The models: one contract on top, a model per mechanism, slices across them

**Why a choice was needed.** The plan was a model per protocol, each writing down what it assumes of its neighbours
as an invariant the model of the neighbour keeps, joined later under an abstract specification of the device. Two
outside reviews of 2026-12-13 showed what that misses. Every fault they found lies between mechanisms, the copies of
the metadata, the bitmaps, the log and the order of the sync, while `model/Parity.tla` with a monitor of the contract
holds on its own. And it held because what it assumes of its neighbour was too coarse: "a read checked by its CRCs
tells damaged data from good". A copy of a CRC tells a version of a sector that once was from garbage, not the
right version from a wrong one, and the faults found are old versions with a valid CRC. Stated so, no model alone
could find them. The model never checked the contract either: it had no read from above.

**Options.** Everything in one model, `model/Parity.tla` grown with the copies, the bitmaps and the sync, whose
state space grows with each; a model per mechanism with the assumptions as they were; or a model per mechanism with
the assumptions stated over the history of the contract, the contract on top, and models across the mechanisms on a
small scale to check where they meet.

**Chosen**, on 2026-12-13, the user's choice:

1. **The contract on top.** A contract monitor, a history of the writes acknowledged by a flush or FUA, of the
   values a sector may read after a crash and of the value a read has fixed, with an invariant that no read from
   above succeeds with another value (`NoSilent`, from the second review). It is the abstract specification of the
   device: every model and every slice is checked against it, and each model that serves reads has a read from
   above.
2. **A model per mechanism**, each with its own actions in full and its neighbours replaced by their interface
   guarantees: what a mechanism promises the others, stated over the history of the contract, not as good or damaged
   data. As the copies of the metadata: a copy that accepts a value for a slot accepts only a value the history
   allows there; the bitmap of written chunks: a clear bit only where zeros are allowed; the log: `LogCovers`; the
   sync: the order in which the writes of each mechanism become durable, under crashes and the faults of the threat
   model. A neighbour is modelled as any behaviour within its guarantee, and each model proves its own guarantee
   under those of its neighbours. For safety that reasoning in a circle is sound (Abadi and Lamport, "Conjoining
   Specifications", ACM TOPLAS 1995, to be checked as the other sources).
3. **The mechanisms modelled**: the protocol of parity and of the log, `model/Parity.tla`, with a read from above
   and its acceptance by a CRC taken as the guarantee of the copies; the copies of the metadata and their CRCs; the
   bitmap of written chunks and the bitmap of dirty stripes, each block in two copies with generations, and their
   choice at the first resume; the sync, as the order of the writes of all of them; the superblock and the resume.
   The scrub gets its model in its own step, on the same frame. Each model of the driver as it is reproduces the
   faults found in it: those configurations fail until the step that fixes them, as the mutations do.
4. **Slice models across the mechanisms**: one chunk, or one stripe, through all the mechanisms at once, with the
   faults of the threat model, small enough to check whole in minutes. A model per mechanism checks its logic at
   scale, a slice checks where they meet, and finds a guarantee stated too weakly; the model of one chunk of the
   second review is the first.
5. **The traces.** The driver is checked against each model whose events it gives (D40): the models of the
   mechanisms by their projections as today, a slice by a projection on one chunk; new tracepoints come with the
   models that need them.

**As built.**

- The contract monitor (2026-12-16) is a module of its own, `model/Contract.tla`, the history alone. `model/Parity.tla`
  stays as it is: `model/ParityContract.tla` takes its steps, adds the read, the flush and the FUA write from above, and
  is checked on configurations of its own, as those of `model/Parity.tla` would take hours more with the history beside
  them.
- A lost write may read as the data before only until a flush from above is acknowledged (the user's choice of
  2026-12-16), not until the trailing copies are written after it: what a flush acknowledged is not given back older.
  Today's order of the sync breaks that also without a crash, for as long as the ack window lasts.
- The superblock gets no model: the driver never writes it. In its place (the user's choice of 2026-12-16) the change of
  the table: a suspend, one that fails, a reload that takes the bitmap of the old table (D27), a removal, the first
  resume.
- The slice of one chunk (2026-12-16), `model/ChunkSlice.tla`, comes before the models of the mechanisms, so that the
  guarantees are tried on it first. It is written from `src/`, after the slice of the second review, and checks two
  things of a read from above: `NoSilent`, and `Available`, that with no damage, no lost write and no unread copy of a
  bitmap a read does not fail, which `NoSilent` cannot see. It reproduces the faults of the review that today's order
  has, and found one more, after a failed last flush of a sync. Trace XI of the review is not among them: it needs the
  trailing copy on the device before the bitmap of written chunks, which only the other orders weighed allow.
- The guarantee of the copies as point 2 gives it, "only a value the history allows", does not hold in a driver that is
  right, without any fault: in the ack window, and after a crash until the settle, the trailing copy accepts the value
  before. What holds (`CopiesSound`): of the versions of a chunk the device can still give, in its place or by its
  parity, a read takes only one the history allows. With it `WrittenSound`, a clear bit only where zeros are allowed,
  and `LogSound`, a stripe whose bit is clear has the parity of its data.
- The model of the copies (2026-12-16), `model/Copies.tla`: the chunks of one metadata block, its two copies, the area
  in RAM, and what may befall a block, a copy unread for a while or for good, a write refused or lost, damage. The
  neighbours are their guarantees: a bit of the bitmap is after a crash as the last sync made it or as one under way
  was writing it; a stripe not marked has the parity of the last data written back, one marked may give any value at
  all. The copies answer with `CopiesSound`, with `Kept`, that a chunk is never left without a CRC of its data on the
  device or in RAM, and with `Served`, that its read does not fail while a copy on the device accepts it. `CopiesSound`
  holds also where any one request is refused; `Kept` and `Served` do not, and four faults came out of that and of a
  lost write after a discard. The tombstone counts as zeros there: what it tells a rebuild of another member is in
  `model/Parity.tla` (D44).
- The model of the bitmaps (2026-12-16), `model/Bitmaps.tla`: one block of either bitmap, its two copies with generations,
  in the order each bitmap writes them, and the choice of a copy at the first resume; with it what the slice leaves out, a
  copy torn by a crash and a refused write. A refused flush may drop what it was to make durable, the next one succeeding
  without it, as the manuals of some drives say. The bitmaps answer with `WrittenSound` and `LogSound`, with `Backed`, that
  a bit set has data, with `CopyLeft`, that crashes alone leave a valid copy, and with `Newest`, that no copy on the
  device has a larger generation than the block in RAM. All hold where any two requests are refused, but for a refused last
  flush that drops a copy of the bitmap of written chunks. Two faults of the driver came out of it.
- The model of the sync (2026-12-16), `model/Sync.tla`: one stripe of two members and a parity, as the slice of one chunk
  cannot show what one member does to another; the pass of the worker for a flush from above, with syncs amid it, and a
  refused flush that may drop one write. It promises the others an order, stated on what is durable: `FlushKept`,
  `TrailAfterData`, `CrcKept`, `ClearAfterParity`; and `Given` and `AckedGiven`, that a member, or what a flush acknowledged
  of it, passes its CRC or is rebuilt. Two faults of the driver came out of it.
- The device of the models (2026-12-17). That of the model of the sync writes its cache to the medium when it likes
  (`Destage`), without which a missing barrier went unseen there, and a refused flush may drop a write of it (`Dropping`),
  as in the model of the bitmaps before it. Both are in all the models since. `model/Parity.tla` takes the first only
  while another write of the slot is in flight: before that no read and no crash can tell the medium from the cache, and
  taken at any time it more than doubled the states of `M1.cfg`. A slot whose write was dropped fails its CRC there, as one
  damaged does, since that model does not tell the two copies of a CRC apart; that the trailing copy accepts the value
  before until the next sync is left to the slice and to the model of the sync. The slice and the model of the copies keep
  `NoSilent` with a write of the metadata dropped; with one of the data or of the parity the slice gave one more fault, 60
  in [FINDINGS.md](FINDINGS.md).
- The restart of the host (2026-12-17), from an outside review: the RAM is lost, and the device keeps its power and its
  cache. A crash in the models was a loss of power alone, after which what is read is durable; here a table reads what may
  be only in the cache. The contract has a step for it, `RamLost` (the user's choice): a read then gives what the device
  holds, and nothing has become durable by it, so a loss of power later may still give any value allowed before. That
  is what a bare drive does: what was not flushed is there after a reset and gone after a loss of power. Of the writes under
  way any may not have come to the device, and one with FUA may have come no further than its cache. The slice and the
  models of the copies, the bitmaps, the sync and the change of the table take the step; two faults of the driver came out of
  it, 61 and 65 in [FINDINGS.md](FINDINGS.md). `model/Parity.tla` does not (the user's choice): tried on a copy, `M1.cfg` with a
  restart in place of its crash passed, 73,841,505 states, and with both did not end in 10 minutes; its one bitmap is
  durable as it is written, so it cannot tell what is only in the cache.
- The table that may not write (2026-12-17) is in the slice as the code is, which settles and writes what it rebuilt in
  place under it: `ReadOnlyKept`, broken by a known fault, 62. Since 2026-12-19 the slice has it as D53 says, a table read
  only that marks its stripe by the log and writes nothing.
- The parity of the model of the sync (2026-12-17) stays the vector of the members it encodes, so that a wrong one shows,
  but a rebuild gives what the XOR gives, with the values 0 to 3, also where the others are no longer what the parity
  encodes, and only the CRC of the member can tell. It cost no states. With damage beside a lost write it gives 63.
- The status of a flush from above (2026-12-17), `StatusKept` in the model of the sync: a history of values cannot tell a flush
  acknowledged wrongly where the data refused equals the data before. The driver is right there.
- A sync in `model/Parity.tla` made the copies of every CRC one; since 2026-12-17 only those of the chunks written back since the
  last sync, as the driver does, 64. The settle is not there: the copies of a CRC are one set, which may hold a value longer
  than the driver does, never shorter.
- The model of the change of the table (2026-12-16), `model/Table.tla`, takes the steps of the model of the sync as they
  are, and adds the suspend, the same table resumed, a reload and a removal. What a table that failed to sync loses with it
  is no loss of power: the next table gives an older value, one a crash could have left, and it is no more durable than
  before. One fault of the driver came out of it. With it every mechanism of point 3 has its model but the scrub.
- The traces of the bitmaps (2026-12-16), point 5: `model/BitmapsTrace.tla` takes the steps of `model/Bitmaps.tla`, and
  `tools/tlc.py --trace` projects a trace on each bit of a block of either bitmap that changed. The events say what the
  driver did, not at which step of the sync, so that they outlive a change of its order: `BlockWrite` of a copy with its
  generation, `BlockDone` as the driver takes note of its end, `BitSet` and `BitClear` of the written bitmap (the log has
  `LogSet` and `LogClear`), `Flush` of the lower device with its result, `BlockTake` with the generations of both copies
  read and the choice between them, `TakeOver` of the bitmap of the old table (D27). The checker finds the step. A test
  that writes copies itself says `Altered`: from there the copies are what the next table reads, and only its choice is
  checked. A bit stands for all that change between the same events of their block, and of those that differ at most 16
  for each block are checked, spread over them, as every one of them holds all the writes and flushes of the block; the
  output says how many were left out. A copy whose refused write could
  have reached the device is followed only if a later table reads its generation, as else each refused write doubles the
  states. Not checked there: whether a bit may be cleared, which `model/Trace.tla` checks for the log, and the
  tests of the discard for the bitmap of written chunks.
- The traces of the copies of the metadata (2026-12-17): `model/CopiesTrace.tla` takes the steps of `model/Copies.tla`. A
  trace is projected on one sector of one chunk, as the driver writes and settles CRCs by sectors, with the CRCs themselves
  in the events, numbered as they come, so that a load and a settle are checked against what the device should hold, also
  after a crash. The driver changes an entry in RAM and sends its block apart, and another chunk may have the block sent, so
  the steps of the model that do both at once are taken in parts, `EntrySet`, `CopyWrite`, `CopyDone`, `ChunkWrite` and
  `ChunkEnd`, each asking by the operators of the model what the whole step asks. `ChunkRead` gives the data read by a
  settle, `CopyLoad` and `EntryLoad` a load, `CopyAgain` a copy that reads again, `CopyRefused` a block left unwritten,
  `ZeroMark` an entry to zero, `Suspend` the end of the last sync of a table. A test marks `Damaged` before it writes to the
  lower device itself, which ends the trace of the copies until a table next reads the block in both copies, so what the
  driver does with a copy that fails right after is not checked, and `Replaced` where it puts the whole device back to a state of its past, after which every projection starts afresh from what the next table reads. At most 16 chunks
  of a block are checked, as with the bits. Not checked there: a rebuild of a chunk, which `model/Trace.tla` checks, and a
  read from above, which gives no event; `Kept` and `Served` of the model, which do not hold once a request fails.
- The flush of the resume (2026-12-17), D50: the models of the slice, the copies, the bitmaps, the sync and the change of the table have it, and
  the table shut; the driver followed on 2026-12-18. So 56, 61, 65 and 67 are in neither any more.
- The deferred parity in the model of the sync (2026-12-18), with D51: one member of the stripe may be deferred, D = m = 1, with
  the parity of new data, the catch-up and the rebuild of that member from it; the catch-up of a suspend is in the model of the
  change of the table. The guard of a group after an error is left out, so a member may be deferred whatever came before, and
  `Given` does not ask for a member hit by a fault while another was deferred, beyond the protection of m - D, none there (D39).
- The pin marks (2026-12-19), with D52: the model of the change of the table keeps them over a suspend and hands them over,
  and what a reload gives a read of a member fresh by them follows its leading copy; the model of the sync refuses its last
  flush in a configuration for the first time, and with the slice takes the marks off at that flush only.
- A fault the models reproduce and the driver still has is a known fault: a configuration that names the invariant it
  breaks, and passes only while it is broken.

**What it does not change.** The models stay checked by the model checker within bounds; a proof at any bounds, an
inductive invariant, stays for after the optimization stage (D41). The layout, the arithmetic of the code and the
pools stay with the tests.

**Why.** It keeps each model small enough to check whole, puts the contract where every model answers to it, and
states each boundary in the one language in which the faults found are visible, the history of what was
acknowledged. The slices pay for the gaps a decomposition leaves, at a small cost.

## D49. How many faults at once the driver stands

**Why a choice was needed.** The models find what goes wrong under any faults they are given, and with each fault more
they find more: on 2026-12-16 those of D48 gave five new faults of the driver, each of a fault of the drive or two
together with a crash. The threat model names the faults, not how many of them at once the driver answers for, so
nothing said which of these are to be fixed, and at what cost.

**Options.** Stand whatever a model finds; stand one fault and leave every two as a limit; or go by whether faults that
come together have a cause in common, as that, not their number, decides how often they do.

**What the odds are.** Our estimate for one drive and one year, good to an order of magnitude at best. The rates of the
first kind are from [RESEARCH.md](RESEARCH.md#drive-failures); assumed by us, not measured: 10 crashes a year, an ack
window of 30 ms, a write refused on 0.1% of drives, 5 s from a write back to the flush after it.

| What | A year |
| --- | --- |
| A sector does not read | 1.5 to 3% of HDDs, 5 to 22% of SSDs |
| The whole drive dies | 2 to 4% of HDDs |
| A lost write | up to 0.03% of HDDs |
| A lost write and, independently, a crash in the ack window after it | about 10⁻¹² |
| The same, the write lost by the power fault itself | 10⁻⁴ to 10⁻² on a bad SSD, a guess: 8 of 15 SSDs lost or reordered completed writes under power faults in a laboratory, under load |
| A write of metadata refused and, independently, a crash in the next write back | about 10⁻⁹ |
| The same on a dying drive that hangs the machine | about 10⁻⁵, if 1 in 100 does so then |

Independent faults all but never meet; faults of one cause, a power fault or a dying drive, do, 4 to 10 orders of
magnitude more often.

**Chosen**, on 2026-12-16, the user's choice. A crash is no fault here, but an ordinary event, which comes with any of
the points:

1. **One fault, with any crashes:** no data a flush acknowledged is lost, and no wrong data is read.
2. **Two faults of one cause**, as a power fault or a dying drive: a read may fail, but no wrong data is read without
   an error. But for two lost writes of one write back, a limit since 2026-12-21: see 76 below.
3. **Two independent faults:** closed where that is cheap, else written down as a limit.
4. **Three and more:** not looked for. One found all the same is weighed by its cost: closed where that is cheap, else
   written down as a limit.

Two things the count does not show:

- A fault nobody has seen waits for the next one for months, so the two need not meet in a moment: that is what the
  scrub is for.
- Whatever the count, the driver must not lose what the bare drive would have kept, without weighing it.

**What follows for the faults open today**, in [Integrity and durability](TODO.md#integrity-and-durability), by their
numbers in [FINDINGS.md](FINDINGS.md):

- 45, 46, 47 and 49 are one fault with a crash, point 1: to be fixed. So is the ack window, 36. 49 is closed by
  [D51](#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only) on 2026-12-18 where its crash comes before the write back that is lost, not
  with a second crash after it. 45 is closed in the models by
  [D52](#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds) on 2026-12-19, in the driver the same day.
- 48 is two refused writes, as of a dying drive, and can read wrong data, point 2: to be fixed.
- 51, found after this decision, is one refused flush with a crash, and reads wrong data, point 1: to be fixed. 52 is one
  copy unread with two crashes: it loses no data by itself, but the protection of a stripe, unseen; it goes with the fix of
  37, as both are the choice of a copy. Both closed in the models, 37 by [D54](#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back) and, for the
  log, with 52 by [D55](#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block), on 2026-12-21. 53 is weighed in K10i, with the order of the sync; closed in the models by
  [D56](#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them) on 2026-12-21, with 74.
- 54, a refused write with a crash, and 55, a lost write beside a discard, are one fault each and lose what a flush
  acknowledged, point 1: to be fixed. Both fixes are cheap; that of 55, [D51](#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only), closes the ack window where there is no
  crash, and is in the code since 2026-12-18; that of 54, the pass that remembers a failure, is in the model of the sync and
  in the code since 2026-12-19.
- 56, a refused flush at a suspend with a crash after the same table is resumed, is one fault and loses what a flush
  acknowledged, point 1: fixed on 2026-12-18 by [D50](#d50-a-table-flushes-the-lower-device-before-it-reads-anything).
- 60 is one refused flush where it drops data, point 1, and that beside damage where it drops parity, point 3: closed where
  there is no crash by [D51](#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only) on 2026-12-18; with a crash, to be fixed with 53
  and the order of the sync.
- 66 is one refused flush, with no crash, and reads wrong data for good, point 1: to be fixed, after the rule of 55,
  [D51](#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only), which it needs; closed in the models by
  [D52](#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds) on 2026-12-19, and in the driver the same day. 70,
  found after this decision, is two refused flushes, as of a dying drive, and reads wrong data, point 2: closed by D52 too. 67 is one refused flush with a restart of the host and a loss of power, point 1; 68 was two refused flushes, point 2,
  and shaped D50 before any code.
- 61 and 65 need no fault at all, only a restart of the host and a loss of power, and 61 loses what a flush acknowledged,
  point 1: fixed, with 56 and 67, by the flush of [D50](#d50-a-table-flushes-the-lower-device-before-it-reads-anything). 62 is no fault of the drive either: a table that may not write must not; closed in the models by
  [D53](#d53-a-table-read-only-writes-nothing-to-the-lower-device) on 2026-12-19, with 38, and in the driver the same day.
- The fault 63 showed, a lost write and damage of another member, is two independent ones, point 3: closed where there is no
  crash by the fix of 55, [D51](#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only), which costs nothing.
- A flush that lies, one that succeeds with its writes still in the cache of the drive, is one fault, and today breaks
  point 1 (run on 2026-12-17 in the model of the sync, two members, three writes, a crash): as the first or the second flush
  of a sync it breaks every invariant there, `NoSilent` among them; as the last one it leaves data no copy of its CRC accepts,
  after a crash in the next write back, but gives no wrong data, and what a flush acknowledged is still rebuilt; as the flush before the first settle of a table it breaks nothing
  where the host was not restarted. The orders weighed for 36 are to be given the same.
  Run again on 2026-12-22 in the slice and the sync with the orders of D54 to D57, a lie counted as one fault of its batch:
  as the flush before the ack it gives wrong data, the publication of the bitmap of written chunks dropped whole (96); as the
  first flush of a sync, a read failing as with a lost write of the data, and a parity behind its data under a clear of the
  log (98); as the flush of a resume after a restart of the host, a read failing after a crash (97); as the last flush of a
  sync or the one after the writes of a resume, nothing. The copies of one thing under separate barriers, the publication in
  two batches with a flush between them, close 96 in a copy of the slice (TODO).
- A misdirected write is one fault: a lost write of its own place and damage where it lands (run on 2026-12-22 in the
  slice, the copies, the bitmaps and the sync). Landing on another member of its stripe it is two erasures of one cause,
  so of point 2 there: no wrong data, and none came. It gives wrong data where a block of entries lands on its other copy,
  which takes it as its own (99).
- The fix of the ack window is the dear one: four flushes before a flush from above completes instead of two. A drive
  that loses what it acknowledged at a power fault likely ignores flushes too, and then more of them may not help:
  before that fix is chosen, the orders weighed and versions in the format are to be tried on a model of such a drive.
- 76, found after this decision, is two lost writes of one write back, any two of its data, its leading copy and its
  trailing copy, as of a drive that loses what it said it wrote, then a crash, and reads wrong data: against point 2, and a
  limit by the user's choice of 2026-12-21. With the data and one copy lost, the device holds what a write back cut by a
  crash leaves with no fault, where the data must be read (shown by the model checker, `model/SliceImage.tla`); with both
  copies lost, data no copy accepts, as damage leaves it, which is to be rebuilt. No rule of a resume tells them apart,
  only a version of the copies, which the format does not have: weighed again with versions in the format, beside the read
  back after a flush, which does not reach the medium (TODO). Since
  [D59](#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks), in the
  slice on 2026-12-22, the copy lost reads stale by the table of generations once that generation is published: a read error, no
  wrong data, point 2 kept. A restart of the host before that sync leaves a case of it, seen in the model of the copies on 2026-12-24:
  neither copy has come to the medium, both lost, or one lost and one refused, the cache of the drive gives the lost one to the next
  table, a flush is acknowledged with nothing to publish, and the power goes. The old data is back then. Nobody can have read the new
  one, as a read of such a chunk waits for its settle, whose pair goes with FUA (run on 2026-12-25 in a copy of the contract where a value counts from the first read after the resume on: whole,
  589,982 states with both copies lost and 1,262,820 with one lost and one refused), so the limit stands and has no rule. In the slice since
  2026-12-25, at `strict` as below it: `KnownTwoLostRestart.cfg`, 60,517 and 77,568 states. A third road to it, below `strict` alone, was found on 2026-12-26 by two faults of two causes: a write with FUA of another chunk, refused, drops one copy from the cache, the other is durable and read back, and after the restart a write gone astray lands on it (`NoSilent` at 5,681,115 states). Asked by itself: 209,830 states to the same history; by what a reader can see whole, 1,377,441; at `strict` whole by both contracts, 1,195,916 and 1,340,736.
  Another case of the same kind, seen on 2026-12-25 in the copies: one copy of a pair lost, and the write that repairs the data in place gone astray over the other copy. The medium has the old data, a copy that accepts it and one that is invalid, as a crash amid the first
  rewrite leaves it, where the old data is right: no rule tells the two apart (1,041,226 states at `strict`, 2,074,805 below it).
- 91 to 93, found on 2026-12-22 by a check of availability, and 83: one lost write, of the data, of a copy of the CRC, and a
  crash make data a flush acknowledged unreadable, never wrong, against point 1. To decide after a research on what can be
  checked of a drive whose acknowledgements are not trusted (TODO).
- 75, found after this decision, is one write or flush refused at the suspend of a reload, and loses without an error what a
  flush then acknowledges, point 1: closed in the models by [D65](#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write)
  on 2026-12-23, not in the driver yet.
- 120, found with it, is a refused write of the data and a refused flush that drops what the drive had taken of it all the same, as of a
  dying drive: a parity that is not that of its stripe in a stripe clean in the log. No wrong data (run), so point 2 is kept, but the
  protection of the stripe is lost unseen: closed in the models by [D66](#d66-a-stripe-operation-waits-for-a-sync-after-a-write-back-that-failed)
  on 2026-12-23, not in the driver yet.
- 121, found on 2026-12-24, is the cache of the drive lost once with a block of entries in it that went with no FUA: every chunk of the block then fails its reads, those at rest among them,
  point 1. 143 and 144, found the day after, are one lost write and one crash that lose data a flush had acknowledged: the bits of the parity slots held back with the generation of their block, and a chunk whose first write a crash cut
  not tried as an unknown, in the order of [D61](#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) too. All three closed in the models by [D68](#d68-every-pair-goes-before-any-data-all-under-one-flush),
  not in the driver yet.
- 134, found on 2026-12-24 by a search over all 78 pairs of twelve faults in the model of the sync, two parities, one write and a crash: with the last flush of a sync lying a second fault gives
  the old data of a rewrite after its ack, with no error. In the order of [D61](#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) the second is the write of the data lost, the cache lost, or the
  first flush lying too, and in that of [D68](#d68-every-pair-goes-before-any-data-all-under-one-flush) the same, or a write gone astray: below `strict`, with one parity and one write, 169 configurations of pairs were run on 2026-12-25 and 26, 150 whole, 9 not broken in 200 s, 10 broken, each with a flush that lies; with two parities and a restart of the host 91, 13 whole, 73 not broken in 300 s, 5 broken, the same pairs. The publication is lost then, and the medium is as a crash right before it
  leaves it, so nothing on it tells. Against point 2; a limit below `strict`, whose publication split under two flushes stands all three. Run on 2026-12-25 with a write or a
  discard and a crash: with one parity whole, the lost write in 252,448 states, any two of the cache lost and the flushes that lie, but for the two of one publication, in 345,463 and 330,283; with two parities the lost write in
  1,874,632, the others by `SyncSplitLieTwice.cfg`. The two of one publication, both of its halves, leave nothing of it on the medium: a first write or a discard reads as before it, with no error, a rewrite does not (96, `KnownSyncSplitLieTwice.cfg`). A limit of `strict`, two lies in a row.
- *Every pair of faults asked of the models*, 2026-12-25, for wrong data with no error: each kind of fault with each other and with itself, by one write or discard (two in the bitmaps and the copies) and a crash, with a restart of the host and without. The counts are in [the table below](#the-pairs-of-faults-asked-2026-12-25); what broke:
  two lies over the two halves of one publication (96, `KnownSyncSplitLieTwice.cfg`), at `strict` the only pair a reader can see in the slice, the sync and the change of the table; in the copies, with two writes and a restart of the host, at both levels, one copy of a pair lost and the repair of the data gone astray over the other (beside 76, above), and 171; below `strict` the last flush of a sync lying, alone (96) or beside a second fault (134); the cache lost with one place of a publication on the medium, which then does not read or is overwritten ([D63](#d63-the-publication-read-back-after-its-flush-before-the-ack));
  the flush of a resume lying and then what was published before it lost (172); both writes of one change of the log lost (89, next). 167 to 172 were found so.
- 172, found on 2026-12-25 by those pairs, below `strict`: a first write or a discard is published, all three places still in the cache of the drive as the host restarts; the flush of the resume lies, and a read gives what was published. Then the cache is lost, or the next flush lies or is refused: nothing is left to publish, so the next flush from above is acknowledged, and after a crash the chunk is as before the write.
  It is 96 with the flush of a resume in place of that of a sync, and takes a second fault. Against point 2; a limit below `strict`, which stands it (run). A way, reasoned alone: the first sync after a resume publishes the bitmap once more.
- *What a reader can see.* The contract of the models has a value promised as soon as the table is up after a restart of the host (`RamLost`, the user's choice of 2026-12-17), though nobody can know which value the device holds before a read, and a read of a chunk with both CRCs in force waits for its settle. In a copy of the contract where a value counts from the first read on, 76 with a restart holds, above, and so do the pairs at `strict` that broke by `RamLost` alone, the flush of a resume lying before the cache is lost or a flush refused or lying.
  So by what a reader can see `strict` stands any two of these sixteen kinds, by one write or discard, but for two lies over one publication (96), as far as the runs went: 47 of 392 pairs had not broken as their time was up. The stricter contract stays the one of the models, as with one fault all holds by it.
- 89, of the same kind: both writes of one change of a block of the log lost leave the log as before the change, so after a
  crash a stripe written to is not marked; its protection lost, not wrong data, by
  [D55](#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block). A limit too.
- Limits decided earlier fall short of point 1: a crash and a metadata block lost for good in the other copy fail the
  chunks in flight, and damage in a stripe a crash caught being written is not always rebuilt (D42, point 4). They
  stay limits until K10i weighs them again, with [every other limit](../../plan/steps/K10i-limits.md), before the format.

#### The pairs of faults asked, 2026-12-25

For wrong data with no error, by the last answer of each configuration; the times are of the processor, the states in millions. What has not broken in its time has not passed. In copies of the models, by the other session; the scripts and the answers are with [the research of the open findings](../../plan/steps/K10i-open-findings.md).

| Asked | Level | Pairs | Whole | Not broken as the time was up | Broken |
| --- | --- | --- | --- | --- | --- |
| The slice, one parity, fourteen kinds | `strict` | 392 | 337 | 47, 120 to 300 s, 1.3 to 11.7 | 8: 96 by two lies |
| The same, the flush of a resume or an emulated FUA lying beside each | `strict` | 120 | 111 | 5, 120 to 240 s, 1.8 to 6.4 | 4: by `RamLost` alone |
| The same, each two lies | `strict` | 112 | 108 | | 4: 96 by two lies |
| The slice, one parity, fourteen kinds, no flush of a sync lying | below | 338 | 286 | 43, 200 to 300 s, 1.0 to 8.5 | 9: D63 (8), 76 by `RamLost` alone (1) |
| The same, a flush of a sync lying | below | 54 | 19 | 1, 120 s, 2.8 | 34: 96 alone (27), 134 (7) |
| The same, the flush of a resume or an emulated FUA lying beside each | below | 120 | 100 | 6, 120 s, 1.0 to 2.0 | 14: 96 and 134 (8), 172 (6) |
| By what a reader can see, those that broke by `RamLost` or were left out as 76 | `strict` | 41 | 26 | 15, 200 to 300 s, 4.6 to 7.9 | |
| The same | below | 44 | 21 | 15, 200 to 300 s, 2.7 to 6.8 | 8: 172 (6), 96 (1), 134 (1) |
| The sync, one parity | `strict` | 169 | 147 | 16, 200 s, 2.4 to 5.2 | 6: 96 by two lies |
| The same, each two lies | `strict` | 42 | 40 | | 2: 96 by two lies |
| The sync, one parity | below | 169 | 150 | 9, 200 s, 2.3 to 5.7 | 10: 134 |
| The sync, two parities, a restart of the host; it says little | below | 91 | 13 | 73, 300 s, 1.9 to 5.7 | 5: 134 |
| The sync, the flush of a resume lying beside each of thirteen | both | 63 | 45 | 5 | 13: 134 (3), by `RamLost` alone or by one entry for a whole publication in that model (10) |
| The change of the table, one parity, thirteen kinds | `strict` | 91 | 91 | | |
| The same | below | 91 | 86 | | 5: 134 |
| The bitmap of written chunks, two writes | | 56 | 47 | 4, 120 s, 1.5 to 3.8 | 5: D63 (4), the limit of [D57](#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups) beside 170 (1) |
| The same, three writes, one chunk | | 56 | 51 | 2, 200 s, 5.2 and 5.4 | 3: D63 (2), that limit of D57 (1) |
| The log, two writes | | 56 | 50 | | 6: 89 |
| The log with 89 left out, three writes, two crashes | | 50 | 48 | 2, 8.3 and 10.1 | |
| The copies, one chunk, two writes, a crash | both | 150 | 149 | | 1: no kept entries in that model |
| The same with a restart of the host | both | 150 | 57 | 76, 120 s, 1.0 to 4.0 | 17: that one, by `RamLost` (16) |
| Of them by what a reader can see, a write lost or astray | both | 66 | 29 | 29, 120 s, 1.4 to 5.0 | 8: beside 76, above (6), 171 (2) |

One fault with a block of entries torn by sectors at the crash, every question of the slice: 112 configurations, 99 whole, 13 not broken in 300 s at 0.7 to 9.1 million states.
*On which text*: all of it is of the models as they are here, but for one line in the slice, the rule of 170, which it gets with its next change. A third had first been answered on a text of the days before, which was seen only once the table was made. Some 890 were asked again in the night of 2026-12-26: 735 passed or broke as they had, 62 that had not ended are whole, and one of them broke, by 76. Of the 2,370 there are 1,935 whole, 146 broken as the table says, and 289 not ended.
Hardly asked: pairs with two writes, 127 of 392 in the slice, 60 whole, 65 not broken in 120 to 300 s at 0.5 to 9.3 million states, and 2 broken, by two lies over one publication (96); and 122 of 676 in the sync, 52 whole and 70 not broken at 0.9 to 10.7 (2026-12-26, 16:20). The copies on two chunks at random alone, 20 s each, which proves little, and with no write astray: with a crash 125 pairs gave an answer, 1 broken, by what that model leaves out, the kept entries; with a restart of the host 165, 11 broken, all by 76 under the contract of the models.

**Why.** The models cost seconds and go on giving what they are asked; the fixes, and the code they leave, are what
costs. The rule spends them where faults do meet, and keeps the rest written down instead of forgotten.

## D50. A table flushes the lower device before it reads anything

**Why a choice was needed.** What a table reads at its resume, the bitmaps, the copies of the CRCs and the data, may be only
in the cache of the drive, after a restart of the host or a suspend whose sync failed, and a loss of power later takes it
back. The driver flushes before the first settle of a table and before its first write back of a chunk whose bit is set. That
leaves out the first write back of a chunk whose bit is clear and the first bit of the log (61, 65 in
[FINDINGS.md](FINDINGS.md)), and the same table resumed (56).

**Options.**

1. A flush before the first write of a table, whatever it writes: the smallest change of the code. It does not do once that
   flush may be refused and drop what it was to make durable: the retry succeeds, but the table acts on what it had read
   before (67; the slice finds it with one flush refused).
2. A flush at every resume, before anything is read: what a table reads is durable then, so no later step has to ask.

For a flush of the resume that is refused again and again, with the second option:

- fail the resume: the data of a dying drive could not be read any more;
- read on, write nothing, and, once a later flush succeeds, read the bitmaps and the CRCs again and write: agreed at
  first. The flush refused in between may drop a copy the table has read already: a chunk discarded reads as zeros, and then, with
  no loss of power, as its old data (68, found by the slice);
- keep what is in RAM as the right one and merge it with what is read again: more code beside the reads in flight; not checked;
- read on, and write nothing until the next resume.

**Chosen**, on 2026-12-17, the user's choice:

1. A table flushes the lower device at every resume, its own resumed again too, before it reads the bitmaps, an area of the
   metadata or data. The two flushes before the first settle go.
2. If the flush is refused, it is sent again at once, three times in all: a drive names one bad sector with each refusal, and
   goes on without it. Nothing is read in between.
3. If all are refused, the table is **shut**: it serves reads, from the marks of the log as after a crash, so that a rebuild
   takes the strict rule (D42, point 4); it writes nothing to the lower device, no settle and no repair in place either, and
   writes, discards and flushes from above fail.
4. The next resume, after a `dmsetup suspend`, starts again with the flush. A table that was shut read its bitmaps while the flushes were
   refused, so it reads them again then, as a new table would. A bitmap that is its own, taken over from the table before
   (D27) or left to write by a suspend that failed, stays in RAM: it is newer than the device.

**What it costs.** One flush for a resume. A drive that refuses three flushes and then recovers takes writes again only after a suspend
and a resume by hand.

**What it does not close.** Data a refused flush drops in the sync of a suspend: the next table does not know that the chunk was not durable,
and takes the old data by the trailing copy for good (66); and what 53 and 60 say of a refused flush of any other sync.

**Why.** It puts the question in one place, where the answer holds for all that follows, instead of a condition at
each first write; and the shut table keeps a dying drive readable, the one thing it still has to give, with no state that
changes under reads in flight.

**Checked.** The slice and the models of the copies, the bitmaps, the sync and the change of the table take the flush of the resume, a
refusal of it that may drop writes, and the table shut, with any number of refusals before it is; seven mutations break it.
`model/Parity.tla` has no restart of the host, and is as it was. In the driver since 2026-12-18: `test_resume.py` shows 56, 61
and 67 on the driver before it and not after, on the emulated drive, with a loss of power at every request that makes anything
durable; a trace is refused where a table reads a bitmap or a copy of the metadata before it has told the device to flush.

## D51. A fresh chunk is accepted by its leading copy only

**Why a choice was needed.** Until the sync after a write back, the trailing copy of the CRC of a chunk holds that of the
data before it, and the driver takes a sector that either copy accepts: in a read from above (`lower_read_check`), as a
member of a stripe operation or the old data of read-modify-write (`cache_member_mismatches`), and in a rebuild in a stripe
not marked (`cache_rebuild_take`). When the drive lost the write back, or a refused flush dropped it, the data before passes,
with one fault and no crash, against point 1 of [D49](#d49-how-many-faults-at-once-the-driver-stands)
([FINDINGS.md](FINDINGS.md)):

- a read gives it after a flush from above covered the new data, in the ack window (60);
- a discard of another member marks the stripe, which drops the parity entry with the delta of the write; the resync then
  computes the parity from the data before, and after the sync nothing gives the new data (55);
- a refused flush drops the parity, the chunk is damaged after a read gave the new data, and the rebuild gives the data
  before (60);
- a member lost beside another damaged by the same change gives the old data of the damaged one (the fault 63 showed).

**Options.**

1. The trailing copies written before a sync completes the flushes from above, the order weighed for 36: four flushes for a
   flush from above instead of two, to be weighed in K10i; alone it closes neither 55, whose resync comes before the sync,
   nor a rebuild before the sync.
2. Each write back read back before the sync: a read for each write.
3. A **fresh chunk**, written back since the last sync with a write back that did not fail, accepted by its leading copy
   only. The barrier lets no second write back of a chunk come before the sync, so its leading copy holds the CRC of what
   that write back put below: nothing more is read or written.

Of the parity entry that a mark drops: the mark kept from dropping it, which a delta cannot follow, as the parity is
recomputed; or the entry written back before the mark.

**Chosen**, on 2026-12-18, the user's choice:

1. The sectors of a fresh chunk are accepted by its leading copy only: in a read from above, as a member of a stripe
   operation or the old data of read-modify-write, as a member a rebuild reads, the parities among them, and for the value a
   rebuild takes in a stripe not marked. In a stripe marked, a rebuild asks that already (D42, point 4). A chunk whose write back failed may hold either version below, and both copies still
   accept it.
2. A discard of a member written waits until the parity entries of its stripes are written back, then marks them. The parity
   of new data of a stripe with a member deferred stays until the resync, as it does, and the rebuild of that member takes
   it: the cheaper way, until a case needs more.

**What it closes.** With no crash: 55; both parts of 60; the fault 63 showed; 49, where the crash comes before the write back
whose data is lost, as the chunk is fresh until the sync; and one of the two parts of the fix of 66. A lost write is found at
the first read after its write back, and the new data rebuilt from the parity, instead of after the sync.

**What it does not close.** A crash: the next table does not know which chunks were fresh, so in the ack window the data before
passes by the trailing copy again (60 and 36 with a crash, 49 with a second crash after the write back).

**What it costs.** Nothing at a read, which compares with one copy fewer. A discard into a stripe whose parity entry holds a
delta writes that entry back first, m writes the resync then overwrites; only while a write back of the stripe is not
followed by its parity yet.

**What it changes in the checks.** The zeroing of the entries of a chunk discarded has no positive control in the models any
more: without a crash the leading copy of its next write back rejects the data discarded, and with one 60 lets it pass
anyway. It is still needed for a range read only after both copies of a block of its bitmap are lost, which no model has.
In a rebuild the rule has two halves, the parity read and the value taken, and against one fault, a parity a refused flush
dropped, either is enough alone: a mutation of one half is caught neither by the model nor by the tests, both together are
(69 in [FINDINGS.md](FINDINGS.md)). The value taken still guards two faults, as that parity read by a copy of its CRC that
failed and was replaced by the other.

**Checked.** The model of the sync, with a member deferred now, of the change of the table, the slice and the model of the
copies take the rule; six known faults of them pass as ordinary configurations, seven mutations break the rule, and two
more the deferred parity of the model of the sync. In the driver since 2026-12-18: `test_fresh.py` shows 55, with the parity
entry written back or still in the cache and with a member deferred, and the parity a refused flush dropped (60), on the
emulated drive, and `test_lost_writes.py` a lost write rebuilt at its first read, all failing on the driver before it. Five
mutations of the driver are caught, on the ordinary pools: the rule taken out of a read, of a member of a stripe operation, of
the members a rebuild reads, of the parity and the value of a rebuild together, and the wait of the discard; the parity alone
and the value alone are not, as above. On the smallest pools only the discard is caught, as the driver syncs by itself there
before the reads that would show the others.

**Since [D54](#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back)**, in the models only: point 1 guards nothing in a read any more, as the trailing copy is durable
before the ack; it still does for a member of a stripe operation.

## D52. The pin marks stay until the last flush of a sync succeeds

**Why a choice was needed.** The **pin marks** of an area say which of its chunks were written back since the last flush,
of them which write backs failed and which sectors succeeded, and which chunks a discard cleared, whose entries wait to be
zeroed: what a sync needs to write the trailing copies and zero the entries, and what tells a fresh chunk
([D51](#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only)). Two places dropped them before the device had made their
writes durable ([FINDINGS.md](FINDINGS.md)):

- a suspend whose sync is refused unpins every area and drops it (`metadata_unpin_all`): when the drive dropped the data of a
  chunk with that flush, no later sync writes its trailing copy, which accepts the data before for good, and the next table,
  or the same one resumed, acknowledges a flush and then reads that data, without an error and with no crash (66); the
  entries of the chunks discarded before it are not zeroed either;
- a sync takes the marks off as it writes the trailing copies, before the last flush (`metadata_write_trails`): refused, the
  copies may not be on the device, the next write back of the chunk takes no barrier, and a crash in it leaves data no copy
  accepts (45); with the data dropped by a refused flush before it, a suspend and a resume, the trailing copy dropped with the
  last flush accepts the data before, without an error: two refused flushes, as of a dying drive (70), against point 2 of
  [D49](#d49-how-many-faults-at-once-the-driver-stands).

**Options.** For a suspend whose sync failed: keep the marks alone, the CRCs read again by the next resume; or keep the pinned
areas whole, their CRCs in RAM. For what the next table does with them: hold them as its own, so its chunks with a mark are
fresh and its first sync writes their trailing copies (V1); or write the trailing copies at the resume, after its flush (V3).
For the last flush: take the marks off once it succeeds, as after a refused first flush, or write the trailing copies again
at once.

**Chosen**, points 1 and 2 on 2026-12-18, the user's choice, the marks alone and V1; point 3 in the night of 2026-12-19, once
70 was found, under the user's leave to decide what the models find, to be confirmed:

1. A suspend whose sync failed keeps the pin marks of every area it drops, the parity slots among them; the CRCs go, and the
   next resume reads them again. The same table resumed holds them as before; a reload hands them to the new table as the
   bitmap is handed over ([D27](#d27-a-reload-takes-the-bitmap-the-old-table-failed-to-write)), also to a table read only,
   which goes by them and writes nothing. A removal loses them, as it loses the bitmap, and the destructor says how many
   chunks they were.
2. The next table holds them as its own: a chunk with a mark of a write back that did not fail is fresh, accepted by its
   leading copy only; its write back waits for a sync, and that sync writes its trailing copy and zeroes the entries of the
   chunks discarded. A table shut by its resume keeps them for the next resume, as it keeps a bitmap taken over.
3. A sync takes the pin marks off only once its last flush succeeds. Refused, they stay, so the next write back of such a
   chunk waits for a sync, which writes the trailing copies and zeroes the entries again. A chunk whose entries wait to be
   zeroed takes that barrier too, so that the zeroing does not come over a write back after the discard.

**What it closes.** 66, with D51, which it needs; 45; 70; the entries of the chunks discarded before a suspend whose sync
failed, which are now zeroed by the next sync.

**What it does not close.** A removal after such a suspend, a limit as for the bitmap. A crash: RAM loses the marks, so in
the ack window the data before passes by the trailing copy again (60 and 36 with a crash).

**V3, tried on a copy of the model of the change of the table.** The trailing copies written by a sync before the table does
anything else passes every configuration of the change of the table, with 2 to 5% fewer states, as it is one of the orders
V1 allows. It does not spare the marks: the entries of the chunks discarded wait for the bitmap to be durable, so the marks
are handed over all the same, and the resume gets a sync of its own.

**What it costs.** The records of the marks: 3 bits and a byte per chunk, 1.4 KiB for an area of 1024 chunks, 45 KiB for the
32 areas of the metadata cache, allocated with each table, so that a suspend never fails to keep them (the user's choice of
2026-12-19, rather than allocated by the suspend that needs them). A refused last flush keeps the areas pinned until a sync
succeeds, as a refused first flush does; on a drive that goes on refusing, the crowded flush comes sooner.

**What it changes in the checks.** The mark of the parity written since the last flush has no positive control within the
bounds of D49: what a rebuild takes, the fresh member checked by its leading copy, stands its loss, as in 69; it is kept as
the mark of any slot. The marks of the entries to zero have none either, as D51 says. A reload gives the layer above, for a
chunk fresh by the marks, what its leading copy accepts, so the history of the model of the change of the table follows the
marks too.

**Checked.** The model of the change of the table keeps the marks over a suspend and hands them over; the model of the sync
and the slice take them off at the last flush only, and a chunk whose entries wait to be zeroed takes the barrier.
`KnownForgotten.cfg` and `KnownLastFlush.cfg` pass as ordinary configurations, `TableForgotten.cfg` and `SliceLastFlush.cfg`;
new are `TableDropped.cfg`, `TableLastFlush.cfg`, two refused flushes, and `SyncLastFlush.cfg`, the first configuration of
the model of the sync with its last flush refused, which breaks CrcKept on the model before (45). Nine mutations break it:
the marks forgotten, whole or which were written back or failed, not handed over, the removal not counted, taken off before
the last flush in the model of the sync and in the slice, and the barrier of an entry to zero in both. Three mutations
before it moved: a new table that does not write the bitmap it took over now breaks TrailAfterData first, as the entries
handed over are zeroed under a bit still set; a resume without its flush is shown by a reload, as the same table resumed
settles none of its chunks written back since the last flush; and the barrier of a clear is broken together with that of
an entry to zero, which covers every discard of a chunk written. So the model of the change of the table no longer shows
the flush of D50 needed where the same table is resumed; it does for a reload, a new table and a restart of the host, and
D50 stays. The model of the copies of the metadata and its trace follow D52 too, before the driver: `CopiesLastFlush.cfg`,
two refused flushes that may drop a write of data or of the trailing copy, and a reload, breaks on the model before; four
mutations break it there, the marks taken off before the last flush, forgotten at a refused one, not handed over, and not held
by the next table. The barrier of an entry to zero has no positive control in that model: its sync puts the chunks whose
entries it zeroes among those written back since the last flush, which take the barrier anyway, unless the leading block may
not be written. A table that takes the marks of the one before tells it to the trace (`MarksTaken`), and the projection on the
copies goes on from the old table then, as after `TakeOver`.

**In the driver**, 2026-12-19. A suspend whose sync failed keeps the marks of each area pinned in records of the metadata
cache (`metadata_keep_marks`), allocated with it, one for each area, as each record is of an area pinned when the suspend
came. An area read takes the marks of its region (`metadata_take_kept_locked`), and is pinned then if the table may write;
a table read only or shut holds them in the record alone, as it never syncs, so they never take its areas. A table that may
write reads the areas of all its records at its resume, once the lower device has flushed (`metadata_load_kept`), so its
first sync writes their trailing copies; a reload hands the records over with the bitmap (`metadata_take_marks_over` in
`dcorr_take_bitmap`), and the trace says so with `MarksTaken`. The sync writes the trailing copies of the areas pinned and
takes the marks off only once its last flush succeeds, or it had nothing to write (`metadata_unpin_synced`); the barrier of
a write back asks for a chunk whose entries wait to be zeroed too. A removal says how many chunks lose their marks. One
exception, decided while the code was written: the areas the sync pins only to replace tombstones by zeros
([D44](#d44-the-rebuild-with-a-discarded-member), point 4) are written and unpinned at once
(`metadata_write_tombs`), as before, since a band may have more data columns than the cache has areas; their chunks have
their bits clear, and the tombstone and zeros accept no data, so a refused last flush leaves at worst a tombstone. Tests on
the emulated drive: [`test_pin_marks.py`](../../tests/test_pin_marks.py); thirteen of fourteen mutants of the driver fail them,
the barrier of an entry to zero alone has no positive control here either. The trace of the copies showed that a table shut,
which drops and reads again an area whose marks it holds in a record alone, was refused by the model of the copies, which kept
such an area pinned: the model is wrong there, not the driver ([FINDINGS.md](FINDINGS.md), 73).

**Since [D54](#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back)**, in the models only: point 3 guards nothing any more, as the trailing copies are durable before
the last flush of a sync, which covers only the entries of the chunks discarded and the clear of the log.

## D53. A table read only writes nothing to the lower device

**Why a choice was needed.** A **table read only**, loaded without the right to write to the lower device, is what one loads
to look at a device without changing it, after a crash among others. Only the bitmaps ask `dm_table_get_mode`; the rest of
the driver goes on as in any table ([FINDINGS.md](FINDINGS.md)):

- it writes to the lower device: the trailing copy of a chunk a read found with copies that differ (`cache_settle_reads`), and
  the sectors it rebuilt, in place (`cache_rebuild_chunk`) (62);
- it marks no stripe of the log, as it cannot run the resync (`cache_resync_logged`), so after a crash a rebuild in a stripe
  dirty in the log takes what either copy of the CRC accepts, not what the rule of a stripe marked asks
  ([D42](#d42-the-rebuild-at-a-read), point 4): after damage, or a lost write of a trailing copy and a deferred write cut by
  a crash, the data before is rebuilt, without an error (38).

**Options.** Refuse to load such a table; let it write the metadata, a settle, but not the data; or let it write nothing
and keep in RAM what it would have written: the marks of the stripes by the log, and the values it rebuilds, given to the
read alone.

**Chosen**, on 2026-12-18, the user's choice: a table read only writes nothing to the lower device. It reads the log and marks
its stripes in RAM, so that a rebuild there takes the rule of a stripe marked; it settles nothing; it gives the reader what it
rebuilt and writes it nowhere. With [D52](#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds) it goes by the
pin marks and the bitmap it takes over, and writes neither.

**What it closes.** 62; 38, both of its cases.

**What it does not close.** Nothing is repaired: a chunk whose copies differ is settled, and a damaged one rewritten, by the
next table that may write, and each read of a damaged chunk rebuilds it again.

**What it costs.** Nothing below; a rebuild for each read of a damaged chunk instead of one.

**Checked.** The slice: a table read only marks its stripe by the log, settles nothing and writes nothing it rebuilds.
`KnownReadOnly.cfg`, `KnownReadOnlyWrites.cfg` and `KnownLostTrail.cfg` pass as ordinary configurations: `SliceReadOnly.cfg`,
`SliceLostTrail.cfg`, and `SliceTables.cfg`, which had the same constants as the second and now checks `ReadOnlyKept` too.
Three mutations break it: the stripe not marked, a settle and a rebuild in place under such a table.

**In the driver**, 2026-12-19. A table loaded without the right to write is read only (`cache->read_only`), and writes
nothing as a table shut does (`cache_writes_nothing`): the worker settles nothing and only rebuilds reads, a rebuild is not
written in place, the crowded flush and the sync of a suspend do not come. It marks the stripes of the log at its first
resume, without the resync (`cache_resync_logged`), and a flush from above goes to the lower device as it is, as there is
nothing of its own to make durable. Tests on the emulated drive: [`test_read_only.py`](../../tests/test_read_only.py).

**Since [D65](#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write)**, in the models only: such a table takes over all that the one
before failed to write, gives it to reads, and fails a flush from above while it holds any of it.

## D54. The order of the sync: both copies of the bitmap and the trailing copies before the ack, each copy of the bitmap read back

**Why a choice was needed.** A sync completes the flushes from above before it writes the trailing copies and the second
copies of the blocks of the bitmap of written chunks (`cache_sync`), and a resume takes one valid copy of a block as it is.
With one fault and a crash that leaves data older than a flush acknowledged, or zeros for it, to be read without an error
([FINDINGS.md](FINDINGS.md)): a write lost and a crash in the ack window (36), one copy of a block of the bitmap the newer and
unreadable (37), a write back with one copy of its CRC on the device (46), two crashes after a discard (49), the second copy
dropped by a refused last flush (51), and a refused flush that drops data, with a crash (60). The rules of a resume weighed
on the way, the bits rebuilt from the entries, were refuted by an outside review: one lost write and a copy torn by the next
change of its block leave the same image of the device where the contract wants the data in one behaviour and zeros in the
other (80, 81), so no rule by which a resume chooses from the image can serve, and a sync has to learn that its writes of the
bitmap landed before the ack. That holds for a resume that writes the block of the bitmap and the zeroed entries in one batch,
as that of the day did; whether another order of its writes would do was not shown (noted on 2026-12-23).

**Options**, each in the slice of one chunk with one fault and crashes (K10i, `plan/steps/K10i-sync-and-format.md`):

- the order of an outside review of 2026-12-13: four flushes before the ack, every copy in turn; closes 36, 37, 49 and 60,
  not two crashes with no flush from above;
- generations of the syncs in every block of the metadata, with a record of the last: a change of the format, with no room
  for it in a block of entries today; the version of a block put into its CRC instead costs no room but holds only where
  what is compared is a sync or two apart, which neither a trailing copy left by a cut sync nor a block of the bitmap is;
- a copy of the version of each member beside the parity (Parity Lost and Parity Regained, FAST 2008): nothing where the
  parity is deferred or still in RAM at the crash;
- the trailing copies before the ack, in the batch of the first copies of the bitmap (no flush more), then the second copies
  before the ack too (one flush more), with a first write back that zeroes its trailing copy: B6 of the step, which closes all
  but a copy of the bitmap torn by a crash and its other copy lost;
- B6, with a resume that takes the bit from the copies of the bitmap alone and both copies read back after their flushes
  (variant 1 of the outside review of 2026-12-21), or with the copies written in turn, only the one not in use, read back and
  then taken (variant 2): both pass every case of that review, with a control for each part. Variant 2 has a flush and a write
  less a sync and nothing to do at a resume, but a copy that stays unreadable keeps the table from opening.

**Chosen**, on 2026-12-21, the user's choice: B6 with variant 1. Replaced since, in the models: the read backs by
[D57](#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups); the trailing
copies in the sync, in point 1, and point 2 by [D61](#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it), which writes both copies before the data.

1. A sync: a flush; the trailing copies of the chunks written back since the last flush and the first copies of the changed
   blocks of the bitmap of written chunks, in one batch; a flush; each first copy read back and, if it differs, written
   again and flushed; the second copies; a flush; each read back; the flushes from above completed; the entries of the chunks
   discarded zeroed, as today ([D26](#d26-a-discard-zeroes-the-metadata-of-its-written-chunks)), and the first copies of the log cleared; a flush; the second copies of
   the log with FUA. Three flushes before the ack, one more than today; two reads of a changed block.
2. A first write back, its bit clear, zeroes the trailing copy of its entry with FUA beside the leading one, as a trailing copy
   left by a sync a crash cut may accept data a read gave as zeros.
3. A refused flush after the second copies leaves each block to be written again, the copy of unknown fate first (51).
4. A resume takes the bit from the copies of the bitmap alone, the newer by its generation. A block whose copies are not both
   read or not equal has the copy chosen written over the other with its generation, a flush and a read back before the table
   serves; refused, the table opens again. With no copy read it opens again; a table shut opens only if the copies agree.

**What it closes**, in the models: 36, 37, 46, 49, 51, 60 with a crash, 79 and 82; and two crashes after a write lost
(the case of the review of 2026-12-13), a restart of the host and a crash after a write lost, and both copies unread at one
resume and read at the next (`SliceNoWritten.cfg`, of [D18](#d18-a-bitmap-of-written-chunks)). 39 and 77, entries left under a
bit clear that a block with no valid copy would read as written, where a copy reads again, see the last point below.

**What it does not close.**

- **A read back does not reach the medium**: Linux fails a read with FUA, and an HDD answers a block just flushed from its
  cache ([RESEARCH.md](RESEARCH.md#a-read-back-after-a-flush-measured-2026-12-21)). So point 1 sees a write lost before the
  cache of the drive or dropped from it by a refused flush, not one lost between the cache and the medium. A limit, by the
  user's choice of 2026-12-21, until versions in the format are weighed (TODO).
- **Weighed again on 2026-12-22, at the user's word: the read backs close nothing they were taken to close.** A drive that lies
  about a flush answers the read from its cache too ([RESEARCH.md](RESEARCH.md#what-can-be-checked-of-a-drive-whose-acknowledgements-are-not-trusted-2026-12-22)),
  and what a refused flush drops D56 writes again. The device of the models now keeps a write it lost in its cache for reads,
  the read back too, until it lets it go or a crash comes, never on the medium. So one copy of a block of the bitmap of written
  chunks lost and the other torn by a crash or by the next change of the block is open again: zeros or the old data for data a
  flush acknowledged (37, 80, 81, the cases of the review of 2026-12-21; `KnownLostWritten.cfg`, `KnownTornLostBitmap*.cfg`,
  `KnownTornWritten.cfg`), and a copy unread at a resume with its fix lost leaves a copy of a larger generation
  (`KnownWrittenUnreadLost.cfg`). Two copies cannot stand it: a loss is silent, so the next change does not know which copy is
  the good one, and a crash may tear that one. With every read back made to pass, nothing more breaks in the slice; in the
  model of the bitmaps it stands for writing a second copy again after its write was refused, an error the driver sees without
  a read. The rest of the order holds: the trailing copies and both copies before the ack, a first write back zeroing the
  trailing copy. What replaces the read backs is to be one way for the bitmap and the entries alike (83, 91 to 94, 76), asked
  of the outside reviewer; the read backs are not in the driver, and whether any goes in is decided with that way.
  Since 2026-12-23 one read back is there again, for a fault they were not taken for, a cache lost with nothing told ([D63](#d63-the-publication-read-back-after-its-flush-before-the-ack)).
  For the bitmap of written chunks the reviewer's rule of publication took their place on the same day,
  [D57](#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups): points 1 and 4
  of this decision hold in the models for the trailing copies only.
- Two lost writes of one write back (76): a limit, see [D49](#d49-how-many-faults-at-once-the-driver-stands).
- The log (52), what a refused flush drops from the cache of the drive (53, 74), a lost trailing copy and a rewrite cut short
  (83): the next items of K10i. The log closed in the models the same day by
  [D55](#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block), what a refused
  flush drops by [D56](#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them).
- **Open: a block of the bitmap whose copies stay invalid.** The models know a copy torn by a crash and one unread for a
  while; with neither read the resume opens again, taking it as one that will read. A block invalid for good in both copies
  has its range read only by D18 today, which reads its chunks as written and so brings 39 and 77 back; what point 4
makes of it is to be decided with the driver.

**What it makes needless, in the models.** With the trailing copies durable before the ack, the old data no longer passes
after it, so two rules of before guard nothing there: that a fresh chunk is accepted by its leading copy only in a read
([D51](#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only), point 1; it is still needed for a member of a stripe
operation, in the model of the sync), and that the pin marks stay until the last flush of a sync succeeds
([D52](#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds), point 3), as that flush now covers only the
entries of the chunks discarded and the clear of the log. Neither the slice, the model of the copies nor that of the sync
finds their removal in any configuration, and their six mutations were dropped. A copy of a block refused written first at
the next change is now needed for the log alone, and since [D55](#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block) not there either. Whether the driver keeps them is decided with the driver.

**What it costs.** One flush and two reads of a block of the bitmap more for each sync that changes the bitmap of written
chunks, a write with FUA more for each first write back; at a resume, the writes of the blocks whose copies differ. A flush
on the drives of the host took 1.6 ms on the NVMe and 8.9 ms on the HDD, a read back 0.05 ms and 0.23 ms.

**Checked.** In the models, `model/ChunkSlice.tla`, `model/Copies.tla`, `model/Bitmaps.tla`, `model/Sync.tla` and
`model/Table.tla`, since 2026-12-21: every configuration passes but the known faults left; the nine known faults it closes
are ordinary configurations, and the cases of the outside reviews have configurations of their own (`SliceTorn*`,
`SliceLostTwoCrashes*`, `CopiesLostAck.cfg`, `CopiesLostNew.cfg`). Ten mutations of `model/MUTATIONS` break its parts: the
trailing copy after the ack, a first write back that keeps it, the second copy of the bitmap after the ack, either copy not
read back, a resume that serves without its fix or does not read the fix back, one that opens with no copy read, a second
copy dropped and taken as written, and in the model of the copies a trailing entry not zeroed. Not in the driver yet: 11 traces of the
bitmaps of `model/traces`, written for the order of today, fail against the models, and those of the driver are not run
against them until it takes the order.

## D55. The log: a write back waits for both copies of its bit, a copy invalid sets every bit of its block

**Why a choice was needed.** A write back to a stripe waits for the first copy of the block of its bit in the log of dirty
stripes, written with FUA, not for the second (`stripe_log_set`), and a resume takes one valid copy of a block as it is, and a
block with none from generation 0 (`bitmap_blocks_choose`). So one fault and crashes leave a stripe written to, whose parity
may not be that of its data, with its bit clear: the newer copy unreadable at a resume, or its write lost, with a crash before
the second (37, which the slice found for the log); the write of the second copy lost, unseen, and a crash that
tears the first at the next change of the block; a block with no valid copy whose copy unread comes back with a larger
generation than the new one (52). The stripe loses its protection, unseen: a rebuild in it checks the member by its CRC, so it
fails rather than returns wrong data ([D32](#d32-the-write-hole-a-log-of-dirty-stripes)), but for an exact mix of old and new data.

**Options**, from an outside review of 2026-12-16, both checked then in a copy of the model of the bitmaps: a write back that
waits for both copies of its bit; one valid copy taken with every bit set; a generation that starts far above any other. One
valid copy taken as all set alone did not pass; with either other part it did. Narrower than every bit set: a generation that
tells which copy was being written, so that only a block whose newer copy is not known recomputes, a change of the format for
a case this rare (below).

**Chosen**, on 2026-12-21, the user's choice, on top of [D54](#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back):

1. A write back to a stripe whose bit was set by a write of its block waits until both copies of that write are done, not the
   first only; a second copy refused leaves the block to be written again before it, as the first may have been lost.
2. A resume takes a block of the log with one valid copy, or none, with every bit set: all its stripes are recomputed, and the
   block is written again.
3. Its generation then starts above any a copy not read could hold, which the driver takes from the clock: the real time in
   nanoseconds is far above any count of writes of a block, and later at a second such resume. With a clock set back it is no
   worse than today. No change of the format.

**What it closes**, in the models: 52, and 37 for the log (`SliceLostLog.cfg`, `SliceOneLog.cfg`, `BitmapsLogTorn.cfg`,
`BitmapsLogUnread.cfg`, known faults until then), and two faults of a dying drive found while it was checked: a copy unread
with a write of the other lost (87), a write of the first copy lost with the second refused (88).

**What it does not close.** Both writes of one change of a block lost leave the device as if it was not written, as 76: the
protection of a stripe lost, not wrong data (89), a limit by [D49](#d49-how-many-faults-at-once-the-driver-stands).

**What it makes needless, in the models.** With a write back waiting for both copies and a copy invalid setting the block
whole, two rules of the log guard nothing: a copy refused written first at the next change of the block, and the reading of
a table shut dropped at its next resume, which the model of the bitmaps checks for the log by opening it as it is. No
configuration finds either removed, and their mutations were dropped. Taking the older of two valid copies needs a write of
the log lost to do harm since. Whether the driver keeps them is decided with the driver.

**What it costs.**

- The first write back to a clean stripe waits for a second write with FUA, about one write more of latency (by our flushes
  1.6 ms on the NVMe of the host, 8.9 ms on its HDD), once a stripe between two clears of the log; more often under a load of
  fsync, as each sync clears the bit.
- A copy torn or unread recomputes the whole block: by default a group of 1 GiB has about 7 000 stripes (L = 7, R = 991), one
  block of the log. Our estimate in the assumptions of D49, to an order at best: it needs a loss of power while a copy is
  written to the medium (at a panic the drive finishes what it began; before the write or between the copies both stay
  valid), so about 10⁻³ a year on a desktop with an HDD, next to none on a good NVMe, whose write of one block of 4 KiB is
  atomic at a loss of power, up to 10⁻¹ on a bad SSD under a load of fsync. Each time the data stays readable; the resync takes
  seconds on an NVMe, from tens of seconds to tens of minutes on an HDD (not measured), and until it ends the whole group takes
  the rule of a stripe marked in a rebuild.

**Checked.** In `model/Bitmaps.tla` and `model/ChunkSlice.tla`, since 2026-12-21; the models of the sync and of the change of
the table keep the log as one value, with no copies. The bitmaps pass with a copy torn, unread at one resume or two, a write
lost, refused, or two of these of a dying drive (`BitmapsLogUnreadLost.cfg`, `BitmapsLogUnreadTwice.cfg`,
`BitmapsLogLostRefused.cfg`), and the slice with a write lost and a copy unread, then damage (`SliceLostUnreadLog.cfg`).
Eight mutations of `model/MUTATIONS` break its parts in either model: a write back after the first copy only, a second copy
refused taken as written, one valid copy taken as it is, a generation from 0 or from the copy read. Three mutations of before
were written again to break the wait for both copies as well (`write-before-the-log`, `refused-log-taken`,
`log-not-written-again`), and two moved to a configuration with a write of the log lost (`older-log-chosen`,
`older-copy-chosen`). A part of point 1, the wait
of a block made dirty by a resume or a refused first copy, is caught by no configuration, as the copy written first is the one
that lacks the bits; kept, as the plain form of the rule. Not in the driver yet: it goes with D54.

## D56. Kept entries: the data and the parity written back stay in RAM until a flush covers them

**Why a choice was needed.** A drive that refuses a flush may drop what its cache holds, and the next flush then succeeds
without it, as the manuals of drives say of an unrecoverable error (53). The driver frees an entry of data or of parity once it
is written back (`cache_finish_entry`), so it takes what was dropped for durable after the next good flush: a chunk whose data
and parity were dropped at one refused flush reads as an error for good, though a flush acknowledged it, with no crash (74);
data dropped amid a pass is acknowledged with its parity still in RAM, and a crash loses it; a parity dropped leaves its
stripe clean in the log, its protection lost unseen. The trailing copies and the zeroed entries are kept by the pin marks
([D52](#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds)), the copies of the bitmap by
[D54](#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back),
the log by [D55](#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block), and the
leading copies are written with FUA: the data and the parity were left.

**Options.** Marking for a resync the stripes written back since the last good flush (tried on 2026-12-17): it drops the
parity entries that alone may hold the data, a loss with no crash. Reading the data and the parity back after the flush: a read
back does not reach the medium (D54), and what was dropped has nothing left to rebuild from. Keeping them in RAM until a flush
covers them.

**Chosen**, on 2026-12-21, the user's choice:

1. An entry of data or of parity written back since the last good flush stays in the cache, clean, a kept entry, until a flush
   that succeeds covers it. A write from above over a kept entry goes into an entry of its own, as a flush from above may
   cover what the kept one holds; a read takes a kept entry as any other; a discard drops it.
2. After a refused flush, or a write with FUA that fails (since 2026-12-23, [D62](#d62-a-write-with-fua-that-fails-counts-as-a-refused-flush-and-a-block-it-may-have-dropped-is-written-again)), the next sync first writes every kept entry again, the same data and the same parity, no parity
   computed anew (a write back would read the old data the drive may hold and make a wrong delta), and only then flushes.
3. Kept entries filling the cache make the worker sync by itself, as a crowded flush does. Refused three times in a row, as
   the flushes of a resume ([D50](#d50-a-table-flushes-the-lower-device-before-it-reads-anything)), the kept entries are let go,
   with a counter and a warning in the kernel log naming the chunks, and their stripes are marked for a resync, so that the
   bit of a stripe whose parity was dropped stays until its parity is made anew. The flushes from above that covered them
   failed already; no later one is failed on purpose (TODO, to think over).

**What it closes**, in the models: 53 and 74, with one refused flush or two, each dropping any of the cache of the drive,
and a crash (`SyncDroppedData.cfg`, `SyncDroppedParity.cfg`, known faults until then, `SyncDroppedAll.cfg`,
`SyncDroppedTwice.cfg`), and in the model of the change of the table with it.

**What it does not close.**

- Kept entries let go: data a later flush from above acknowledges may be lost, a read of it failing, never wrong
  (`KnownLetGo.cfg`, `SyncLetGo.cfg`). A limit of three refused flushes in a row.
- A suspend whose sync is refused, then a removal: the kept entries go with the table, as the entries that failed
  do, which the kernel log tells. A limit. Until [D65](#d65-a-reload-takes-over-the-entries-its-suspend-failed-to-write) of 2026-12-23 a reload
  lost them too.
- A write lost by the drive with no refused flush: the drive says nothing, so nothing is written again (76, D54).

**What it costs.** The cache of 64 MiB holds the kept entries beside the dirty ones: under a stream of writes they fill half
of it faster than a flush from above comes, so the worker flushes by itself, about once for each 32 MiB written back, of the
order of the crowded flushes of today (about once for each 64 MiB): up to twice as many flushes, not measured, to be measured
at the baseline. A write over a kept entry takes a second entry until the next flush. In return the cache holds data nearly
clean, which a read can take.

**Checked.** In `model/Sync.tla`, which `model/Table.tla` extends, and in `model/ChunkSlice.tla`, since 2026-12-21; a refused
flush drops any of the writes of the kinds a configuration names, no longer one. Five mutations of `model/MUTATIONS` break its
parts in the model of the sync: the kept entries not written again, their data or their parity alone not, a write over a kept
entry that takes it, and kept entries let go with the stripe left unmarked. The model checker found the first form of point 1,
a write over a kept entry that took it, losing what a flush from above then acknowledged (90). In the slice the rewrite changes
nothing that its configurations check, as with a flush that drops it checks no wrong data only, which D51 and D54 keep; the model
of the copies keeps no data, and the rewrite gives back the device it would have had with nothing dropped (reasoned). Not in the
driver yet: it goes with D54 and D55.

## D57. The bitmap of written chunks published: a new generation into three places of the other of two groups

**Why a choice was needed.** The read backs of
[D54](#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back)
close nothing where the drive answers a read from its cache (weighed again on 2026-12-22): with two copies of a block a write of
one lost unseen and the other torn by a crash or by the next change of the block give zeros or the old data for data a flush
acknowledged (37, 80, 81), as the next change does not know which copy is good. The outside reviewer, asked on 2026-12-22 for one
way against a lost write of the metadata (question 8), proposed a page holding the bits, the CRCs and where the data is,
published by a rule of three copies in two groups, the data written out of place while its parity is deferred: it closes every
place of that question and 76 too in its models, at 9.5% of the space for metadata against 3.1%, up to 11 writes of 4 KiB for
one written, and an open that reads every page. Too dear for the drives of home users (D49); its rule of publication alone
fits the blocks of the bitmaps, which have a generation and are few, one for 127 MiB of data.

**Chosen**, on 2026-12-22, the user's choice, for the bitmap of written chunks; the log stays as
[D55](#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block) has it:

1. A block of the bitmap of written chunks has six places, two groups of three; a generation lives in the group its parity
   tells.
2. A sync publishes a changed block with a new generation into the three places of the group that does not hold the one last
   published whole, in the batch of the trailing copies, then a flush, then the ack; the other group is left as it is. The new
   generation is above any the device may hold and of the other parity than the one last published whole, so after a
   refused write or flush the next publication goes into the same group again and the last whole one stays untouched. No
   read back and no second copy: one flush less before the ack than D54. Since 2026-12-23 one place of each block is read back
   after the flush, against a cache lost with nothing told ([D63](#d63-the-publication-read-back-after-its-flush-before-the-ack)).
3. A resume takes the block of the largest generation among the copies read, even of one, and since 2026-12-25 (170) counts a block only at a place of the group its generation tells, as by point 1 it lives nowhere else: one of a write gone astray may lie there. If its group is not whole or a copy
   did not read, before the table serves it writes that block, with its generation, into every place of its group that does
   not read as it, an unread one too, as it may hide a refused publication of a larger generation, leaving those that match;
   and it cancels every place of the other group that did not read, with a block that never passes, as it may hide one too;
   then a flush, refused, the resume opens again, and since 2026-12-25 one place of the block read back
   ([D63](#d63-the-publication-read-back-after-its-flush-before-the-ack), point 3). With no copy read it opens again; a table shut opens only with nothing to
   write.

**What it closes**, in the models: one copy lost and the other torn (37, 80, 81 again, `SliceLostWritten.cfg`,
`SliceTornLostBitmap*.cfg`, `BitmapsTornWritten.cfg`, known faults until then), with the cases of D54 that held before; and two
copies unread at one resume, two faults of one cause, which two places a group do not stand (`SliceNoWritten.cfg`).

**What it does not close.**

- A copy unread at a resume and the write that cancels it lost, two faults of two causes: the larger generation it hides
  stays (`KnownWrittenUnreadLost.cfg`, `Newest`; closed by [D58](#d58-a-cancel-is-two-writes-with-fua-in-turn-the-mark-t-then-end) the same day). The reviewer closes it by two writes with FUA in turn, a cancel then an end,
  the next resume writing both again where it reads the first: cheap, as it comes at a resume with a copy unread only; to be
  decided.
- Three lost writes of one publication: the old group stays, the bits of the last one unseen.
- A place that does not read at a resume, whose write the drive had lost and lands on another place of its group after the resume has read that and before the cancel, two faults: zeros or the data of before (the bitmaps, 3,013,057 states, 2026-12-25). To be closed with the next change of the resume in the models, for four writes more at such a resume alone: the cancel of [D58](#d58-a-cancel-is-two-writes-with-fua-in-turn-the-mark-t-then-end) goes to every place of that group, not to the one that did not read, and after the flush of the resume and the read back of [D63](#d63-the-publication-read-back-after-its-flush-before-the-ack), not before
  them, as it takes the last whole publication away. Run in a copy of the bitmaps: the smallest whole in 264,334 states, broken at 84,701 without it; the order before the flush loses what a place unread and a lost write leave today (1,466,219).
- The entries (83, 91 to 94, 76), the next part of the work: a generation in each block of entries, its copy in a table
  published by this rule.

**What it costs.** Six blocks of 4 KiB for each block of the bitmap of written chunks, against two: 16 KiB more for 127 MiB of
data, about 0.012%. Three writes of a changed block for each sync against two, in one batch, and one flush fewer before the ack
than D54, two reads of a block fewer. At a resume six reads of a block against two, and the writes of a block not whole.

**Checked.** In `model/ChunkSlice.tla` and `model/Bitmaps.tla`, since 2026-12-22 (`Copies = 3` in every configuration): every
configuration of both passes but the known faults left. On the way the model checker refuted a resume that published the
block chosen into the other group (it lost a block of one copy once that copy went unread), two places a group (two copies
unread took the old group and cancelled the new one), and a resume that left the unread places of its group (a refused
publication of a larger generation hid there); `Newest` of the bitmaps leaves out a table shut, which writes nothing and opens
again as a new one. Mutations of `model/MUTATIONS` break its parts: the publication into the group of the last whole one, the
next publication after a refusal into the other group, a resume that takes any copy, one that leaves the unread places of its
group, one that cancels nothing, one that serves before its flush, and one that serves without its writes. A generation taken
from a clock after a copy unread guards nothing within the faults of the models and was dropped. Not in the driver, nor in the
format yet: six places a block are a change of the layout, with 34 and 40.

## D58. A cancel is two writes with FUA in turn, the mark T then End

**Why a choice was needed.** A resume of
[D57](#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups) cancels every
place of the other group that did not read, as it may hide a larger generation, a publication refused. That cancel was one write
in the batch of the resume: lost unseen, as a drive may lose a write and still give it to reads from its cache, the place keeps
the larger generation on the medium, and a later resume may take it, with bits of before (`KnownWrittenUnreadLost.cfg`,
`Newest`). Two faults of two causes, a copy unread and a write lost, which D49 asks to stand where it is cheap.

**Chosen**, on 2026-12-22 at night, from the answer of the outside reviewer to question 8, by the plan the user agreed for the
night, in the models only:

1. A cancel writes the mark T into each place to cancel with FUA and waits for it, then the mark End with FUA and waits for it:
   two blocks that read as empty, of two kinds. One of the two writes lost leaves the other on the medium, and either destroys
   the image below.
2. The places to cancel are those of the other group that did not read, as before, and those that show the mark T: a resume
   that reads T in the other group writes both again, as T may be a write lost in the cache, a restart of the host having come
   before End. End left there is a place cancelled.
3. A refused write of a mark is sent again; then the flush of the resume, as before.

**Cost.** Two writes of 4 KiB with FUA, one after the other, for each place of the other group that did not read or shows T,
at a resume only: nothing at a sync, nothing where every place reads.

**What it closes**, in the models: a copy unread and its cancel lost (`BitmapsWrittenUnreadLost.cfg`, a known fault until
then), also with a restart of the host between the two writes (`BitmapsWrittenUnreadRestart.cfg`). The slice has the same rule.
Mutations: [`cancel-without-the-end`](../../model/MUTATIONS) (Newest), a cancel of T alone; [`cancel-mark-not-redone`](../../model/MUTATIONS)
(Newest), a resume that takes a place showing T as cancelled; [`no-cancel`](../../model/MUTATIONS) (Newest) brought to it.

**What it does not close.** Both writes of one cancel lost: three faults. A place whose reads and writes both fail for good: a
resume does not end, as with D57.

**Not in the driver, nor in the format**: the two marks are kinds of blocks of the bitmap, with 34 and 40.

## D59. A generation in each block of entries, its copy in a table published with the bitmap of written chunks

**Why a choice was needed.** A write of a block of entries the drive lost leaves a valid older block, which a copy of the CRC
still accepts: the metadata has no parent to tell it stale, as the data has its CRC (the research of 2026-12-22). With two
writes of one write back lost, the data and one copy, the old data passes the copy left behind: wrong data, 76, a limit by
the user's choice of 2026-12-21 until versions are in the format. The outside reviewer's answer to question 8 has the page of
a group of chunks carry a generation published by a rule of three copies; the user's choice for the entries was a generation
in each block, with its copy in a table published by the rule of
[D57](#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups), version
mirroring, a stale block taken as lost.

**Chosen**, at night on 2026-12-22, by the plan the user agreed (item 2), in the slice only; since [D61](#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) in every model that has
the entries, with one generation for the two copies, written at once, in place of the two below:

1. Each copy of a block of entries has its generation, raised by every write of that copy: the leading one at a
   write back and when its entries are zeroed, the trailing one in a sync, at a settle, zeroed beside the leading one at a first
   write back, and when its entries are zeroed. It is in every sector of the block, with the copy and the block, so a block at
   another place is invalid there (99), and each sector is judged by its own: a write torn at 512 bytes, which the threat model
   has, may land the sector of a header without that of a chunk, and a generation in one header for the block took the old
   entry for current (101, found the day after the night; the first form of this point). The room of one entry in each sector:
   56 chunks a block.
2. A table of the generations of the blocks of entries of an area, as RAM has them, goes with the block of the bitmap of written
   chunks of the area by its rule, into the other group, in the batch of the trailing copies before the ack; it is published in
   every sync that wrote a block of entries of the area since the last publication, not only when a bit changed.
3. At a resume, the entries of a sector of a copy whose generation is below the table's, or which is not of its copy and
   block, are stale: they accept nothing, and the copy is written again by its next write. A sector above the table is newer
   than the last publication and counts as before. RAM takes for the next write of a copy a generation above every one its
   sectors show, and publishes for it in the table the least among its sectors not stale, as a crash may have torn its last
   write: the largest made a sector that write did not reach stale, and a plain crash failed a read (found by the slice on
   the way, `table-of-the-largest-sector`). A write of the copy that completes gives all its sectors its generation, which is
   published then.

**What it closes**, in the slice: two writes of one write back lost, of the data and a copy, give no wrong data any more, a read
fails instead (76: `SliceTwoLostNew.cfg`, `SliceTwoLostOld.cfg`, known faults until then); the copy lost is seen stale once the
sync publishes the table. So 76 is no longer silent; it stays a read error, two faults of one cause, point 2 of D49. Also with
a crash that tears a later write of that copy by sectors (`SliceTornEntriesNew.cfg`, `SliceTornEntriesOld.cfg`); a crash that
tears a write by sectors fails no read by itself (`SliceTornCrashesNew.cfg`, `SliceTornCrashesOld.cfg`), nor gives wrong data
with one lost write (`SliceTornEntriesOne.cfg`).

**What it does not close**: 83, the trailing copy lost and a rewrite cut, reads as an error still: the trailing copy is seen
stale, but nothing else tells which data is right. The agreement of the data with what the parity gives was tried as the second
witness and gave wrong data (100): a crash may keep the table and drop the trailing copy of its batch, which then reads stale
with no loss, and the data and the parity can agree on a version from before a discard. A value rebuilt in a stripe marked
taken by the leading copy alone where the trailing one is stale, D42 point 4 eased, was tried too: 76 closes without it, and
83 does not close with it alone; left out. 91 to 94 and the faults of the lying
flush: there the data is lost, or the table learns a leading copy only at the next sync.

**Since 2026-12-23** a block of entries last written with no FUA, which a refused flush may have dropped, is written again before
its generation is published ([D62](#d62-a-write-with-fua-that-fails-counts-as-a-refused-flush-and-a-block-it-may-have-dropped-is-written-again), point 3): published first, it left every entry of the block stale after a crash (116).

**What it makes guard nothing in the slice.** Point 2 of D54, a first write back zeroing the trailing copy beside the
leading one, as a trailing copy left by a sync a crash cut may accept data a read gave as zeros: such a copy now reads stale,
and the mutation that drops the zeroing (`first-write-back-keeps-the-trail`) is caught by no configuration of the slice, so it
was dropped; whether the driver keeps that write with FUA is decided with the driver. And the mark of the block of the bitmap
at a first write back (`bit-not-written`), as the slice carries the table in that block, and the format too since [D64](#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header).

**Cost**, counted again on 2026-12-22 after the night by the layout of `src/dcorr-format.h` (the night's count had the room
of the header and the size of the table wrong):

- *The room of the generation in every sector*, 56 chunks a block of entries instead of 64: 18 blocks a copy of an area
  instead of 16, 0.4% of the slots at every size of a group (R = 987 instead of 991 at 1 GiB), 0.5% at 4 GiB with 32 columns.
  A header in one sector, as first chosen, cost nothing up to 1 GiB, the last block of an area being padded, but did not stand
  a torn write (101).
- *The table*: two generations for each block of entries, of its leading and of its trailing copy (`lg`, `tg` in the slice), 4
  bytes each: 36 KiB for a group of 1 GiB, 10 blocks of the table of 28 regions each, about 108 MiB of slots, each block in six
  places by the rule of D57, so 60 blocks of 4 KiB in the header; one generation for both copies since [D61](#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it), and since [D64](#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header) in one block with
  the bits. The header of 1 MiB, 256 blocks, holds 19 today, 51 with
  D57, 111 with D59 at 1 GiB; at 4 GiB 195 with D57 and 417 with D59, which does not fit.
- *RAM*: the whole table, as the bitmap of written chunks is, since a publication writes a block of the table whole and the
  metadata cache holds 32 areas only: 36 MiB per TiB, a little more than the bitmap, so about 130 MiB for a drive of 4 TB.
- *Writes*: in a sync that wrote a block of entries, three writes of 4 KiB for each block of the table whose areas it wrote,
  mostly one, in the batch before the ack, no flush more; but that is every sync after a write back, not only one that changes
  a bit. On an NVMe tens of microseconds in the batch; on an HDD a pass of the head to the header of the group before the ack,
  one if the three places are in one header and up to three if they are apart (where the six places lie is not decided), of
  the order of a flush, 8.9 ms on the HDD of the host, an estimate; [measured](RESEARCH.md#the-price-of-d61-and-of-the-read-back-measured-2026-12-23) on 2026-12-23: 9.5 ms
  in one header, 21 in those of three groups.
- *Resume*: the header of each group is read in one request, 444 KiB at 1 GiB against 204 with D57 and 76 today; on an HDD
  about 1 ms more a group, some 4 to 5 s for 4 TB, an estimate.
- *Checking*: the slice holds three to five times the states it did, 46 minutes whole against 15, 60 with the configurations
  of the writes torn by sectors, and two of its
  configurations no longer fit the 30 GB of the host and are simulated.

**Not in the driver, nor in the format yet**: with 34 and 40.

## D60. Three levels of reliability over one format, above a floor of guarantees

**Why a choice was needed.** The defences of K10i cost unevenly: some only at a resume, some at a first write, some in every
sync, some in RAM, and they guard against faults of unequal weight, from a crash alone to a flush the drive lies about once.
The split of the publication under two flushes (96) costs a flush in nearly every sync once
[D59](#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks) publishes in
each, against a lie that a drive which ignores flushes would tell at the next flush too; two flushes in a row were turned down
for that reason. One choice for every user either pays that on every drive or leaves 96 open on every drive. Deferred parity
([D39](#d39-deferred-parity)) is such a knob already, `defer_parity <D>`, 0 by default.

**Chosen**, on 2026-12-22, the user's choice:

1. Three levels of reliability, `strict`, `balanced` and `optimize`, `balanced` by default. A level chooses which defences are
   on, never the format: the room, the places and the generations of
   [D57](#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups) and D59 are
   the same at every level.
2. A floor: no level gives wrong data without an error with one fault and any crashes, point 1 of
   [D49](#d49-how-many-faults-at-once-the-driver-stands); what guards against a crash alone or against such a fault is on at
   every level. The levels differ only in what guards against a read error or a protection lost with one fault, against two
   faults of one cause, and against a lie of a flush.
3. A defence that costs only at a resume or in a rare case is on at every level: a knob for what is free in ordinary work
   costs a test of it for nothing.
4. Each level is a set of constants of the models; the known fault of a defence that a level leaves off is what that level
   gives up, as `KnownLieSilent*.cfg` for 96, known at `balanced` and `optimize` and passing at `strict`. Every level is
   checked: the slice whole for each, and on the farm.

**The draft of the table**, by what a defence guards against, P0 a crash alone, P1 one fault and crashes against wrong data,
P2 one fault and crashes against a read error or a protection lost, P3 two faults of one cause against wrong data, P4 a lie of
a flush, once; and by what it costs, C0 the format, C1 a resume or a rare case, C2 a first write back or a discard, C3 every sync,
C4 RAM or writes in the background:

| Defence | Guards | Costs | strict | balanced | optimize |
| --- | --- | --- | --- | --- | --- |
| The barrier, the settle, the flush of a resume (D50), a CRC on the device before the data | P0 | — | on | on | on |
| Both copies of the CRC before the data, with the CRC before in force beside it (D61) | P1 (36, 83, 92 to 94, 99, 102) | C3, the second write with FUA at each rewrite; C0, 16 or 24 bits an entry | on | on | on |
| Every pair before any data, under one flush, in a stripe at rest ([D68](#d68-every-pair-goes-before-any-data-all-under-one-flush)) | P0, and P4 at `strict` (114) | C3, the waits before an ack: four with D61 | a flush after each copy of the pairs, and one over the data: six with the publication split | three | three |
| The parity of any write back but a deferred one waits for a flush after its data ([D68](#d68-every-pair-goes-before-any-data-all-under-one-flush)) | P4 (the data, and at a first write back a block of entries stale with the chunks at rest in it) | C3, a flush | on | off | off |
| A block of entries written with no FUA read back after its flush, before any data goes over it or its generation is published (D68, points 2 and 5) | P1 (121) | C3, a read of 4 KiB for each such block | on | on | on |
| The publication of the bitmap of written chunks (D57) | P1 (37, 80, 81) | C0, C2 | on | on | on |
| The writes of a resume (D57, point 3), the cancel (D58), a block of the log with a copy invalid set whole (D55, point 2) | P1, P3 | C1 | on | on | on |
| A generation in every sector of a block of entries (D59, point 1) | P3 (76), P1 (99) | C0 | on | on | on |
| The table of generations published in every sync that wrote entries (D59, point 2; D61 takes the CRC before out of force by it) | P1, P3 (76) | C3, C4 | on | on | on |
| One place of each block published read back before the ack (D63, point 1) | P1 (115) | C3, a read of 4 KiB for each block published | on | on | on |
| One place of each block a resume has written read back before the table serves (D63, point 3) | P3 (167) | C1 | on | on | on |
| A write with FUA that fails counts as a refused flush (D62) | P1 (112, 113, 116) | C1 | on | on | on |
| What was written since the last good flush read back after the first flush of a sync (D63, point 2) | P2 (115) | C3, as much read as written | on | off | off |
| The pair written in turn, a flush for each copy | P4 (114) | C3, a flush a street rewritten, on a drive with no FUA, 38% more time for one on the HDD of the host and none with 32 at once; on its NVMe drive, which has a FUA and needs it not, twice the time ([measured](RESEARCH.md#the-price-of-d61-and-of-the-read-back-measured-2026-12-23)) | on, where D68 leaves a pair with FUA | off | off |
| A write back waits for both copies of its bit in the log (D55, point 1) | P2 (52) | C2, C3 under fsync | on | on | to settle |
| Kept entries (D56) | P2 (53, 74) | C4 | on | on | to settle |
| The publication split under two flushes, two of its three places before the first (168) | P4 (96), one lie, not two in a row over both halves ([D49](#d49-how-many-faults-at-once-the-driver-stands)) | C3, a flush in a sync that publishes | on | off | off |
| The bit of a stripe leaves the log only in a sync that has published the generation of its parities (98; [D59](#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks), [D68](#d68-every-pair-goes-before-any-data-all-under-one-flush), point 8) | P4 | nothing: the flush of that publication is the second one over the parities. Until 2026-12-24 a flush of its own at `strict` | on | on | on |
| A resume that settles nothing before a second flush (97) | P4 | C1 | on | on | on |
| Deferred parity, D | the strict protection, m − D | saves writes | 0 | 0 | to settle |

A read that waits for a due settle (94) is on at every level, a part of D61. The table of generations was to be published at
`optimize` only with a change of a bit; since D61 takes the CRC before out of force by it, it is published at every level in every
sync that wrote entries (the user's choice of 2026-12-23), so `optimize` costs more than in the first draft. Left out until
decided: the rate of the scrub (K11).

**Open**: whether `optimize` leaves off D55 point 1 and D56, and its D with how a level and `defer_parity` given at once
combine, the user's word: to be seen; the table is settled again at the end of K10i. How a level is given, an argument of the
table and a message as `defer_parity`, is decided with the driver.

**Not in the models nor in the driver yet**: the step before the first baseline
([plan](../../plan/steps/K10j-reliability-levels.md)) settles the table, gives the levels to the models as constants and puts
them into the driver.

## D61. Both copies of the CRC before the data, with the CRC before beside it

**Why a choice was needed.** With the leading copy before the data and the trailing one in the sync, between the two only
one copy accepts the new data and only the other the old. One lost write of a copy and a crash then leave data a flush
acknowledged with no CRC (83, 92, 93), a fault D49 has to cover.

**Chosen** on 2026-12-22, the user's choice, in the models only:

1. *A rewrite* writes both copies of the block of entries at once with FUA, the pair, the same in both, then the data. An entry
   has the new CRC, the shortened CRC in force before it, a mark, and the generation of the block, one for the pair. With one
   copy refused the other is written again alone before it counts ([D62](#d62-a-write-with-fua-that-fails-counts-as-a-refused-flush-and-a-block-it-may-have-dropped-is-written-again), point 2; 113).
2. *The CRC before is in force* while the generation of the entry is above that of the table of
   [D59](#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks), or while
   the mark says so: the block written for another chunk before this one is settled. Every sync that wrote entries publishes
   the table before the ack, which takes it out of force; so the table is needed at every level of D60.
3. *At a resume* the newer copy not below the table decides alone. The table keeps its generation for the block until the
   pair is written again; the next generation is above every one the copies or the table show.
4. *A first write back*, its bit clear, sends the pair and the data in one batch with no FUA. After a refused flush the next
   sync writes the pair again too, and since 2026-12-23 any block of entries last written with no FUA ([D62](#d62-a-write-with-fua-that-fails-counts-as-a-refused-flush-and-a-block-it-may-have-dropped-is-written-again), point 3; 116).
   The next table gets the generation to publish with the pin marks: an entry of
   such a chunk below it is stale, as the pair was dropped and it may be of the data before a discard (106).
5. *A chunk with two CRCs in force* is settled before a read of it returns, before a stripe operation takes it and before a
   write back goes over it (109): the data
   read or rebuilt is written again in place with FUA, as it may be in the cache of the drive only, then the pair with its CRC
   alone (94, 97, 102). A table read only or shut writes nothing and keeps in RAM which version it gave. The next table lets a
   read pass by that version only, but keeps both CRCs of the entry in the block, which it writes for the neighbours too; a write
   over such a chunk takes the CRC its data passes as the one before (111). A sync completes no flush from above while a chunk waits for its
   settle whose version such a table gave a read (157, since 2026-12-25): the flush covers what was read, and until the settle both
   CRCs are in force on the device.
6. *A sync of a barrier* leaves a chunk whose parity is only in RAM as the last publication had it: fresh, its generation and,
   at its first write back, its bit not published (103). Since 2026-12-24 it does so with every chunk of the stripe written since the
   last sync, while a parity entry of the stripe is only in RAM, also with one whose own parity is written (154): the sync makes the data
   of the others durable, and the parity on the device is of the stripe no more. It costs no write; a chunk to be written back again
   may wait for one sync more. So before a sync that a write back waits for the worker writes the parity entries that wait, of every
   stripe with a chunk in the block of entries, as the generation held back is that of the whole block.
7. *The parity of a stripe operation* goes after the pair of its chunk is durable (104).
8. *The resync after a discard* waits until the clear of the bit is durable; a flush from above does not wait for that
   resync, a suspend does (91 in part). After a write back that failed every stripe operation waits for a sync, since
   [D66](#d66-a-stripe-operation-waits-for-a-sync-after-a-write-back-that-failed).
9. *Old data that fails its CRC* is rebuilt and written in place with FUA before a write back goes over it (91 in part). Since
    2026-12-25 the parity entries of the stripe that are in RAM only are written first, not dropped with the mark of the stripe (162): another
    chunk of it has been written since, the parity on the device is of the stripe before that, and the one in RAM may be all that gives the old
    data. Else one damage and a crash lose data a flush has acknowledged. No write more, only their order; the same in the order of
    [D68](#d68-every-pair-goes-before-any-data-all-under-one-flush).
10. *A write back that failed* does not publish its generation. Since 2026-12-24 the next sync writes its block again before its first
    flush, with a new generation and the mark for the chunks in doubt alone, and publishes that one (152): the block is on the device with the entries
    of the others written since, and until a generation above theirs is published both their CRCs stay in force there, after RAM has
    settled for one. So the next table would take the old data of one whose write the drive has lost. A block of entries of parities goes
    again in the same way after a refused write of a parity, so that the stripes of the 55 others do not wait in the log for a write that
    may never come. *Why a new generation*: with the one of the write that failed two blocks of one generation that differ by a mark may be on
    the device, one in each copy, and nothing tells which counts. A block written again after a refused flush ([D62](#d62-a-write-with-fua-that-fails-counts-as-a-refused-flush-and-a-block-it-may-have-dropped-is-written-again), point 3) gets a new one for the same reason.
11. *A clear of a bit read at a resume* counts as not durable until the first sync, as the flush of the resume may lie, so the
    first write to a chunk after a resume waits for one sync (109).

**Since [D68](#d68-every-pair-goes-before-any-data-all-under-one-flush)** what is written to a stripe at rest goes with every pair before any data, under one flush; points 1 and 4 are for the other stripes.

**It replaces** point 1 of D54 for the trailing copies, which no sync writes any more, and point 2 of D54; and in D59 the two
generations of a block, one for the pair now. Point 4 of D42 stays: eased, it gives the old data after the new (105).

**What it closes**: 83, 92, 93, 94, 97, 102, 103 and 104; 99 for the copies of the entries, as a copy on the place of the other
is the same. In the model of the copies the known faults of a refused or unread copy close too, with no rule for them.
**What it does not**: 91 where the drive still gives the lost data from its cache as the rewrite begins, a read error, never
silent; 96 and 98, the lying flush.

**Cost.** The writes before the ack of a rewrite are as many as before, and so are the waits. No room with a CRC of 48 bits and
24 of the one before; with 64 and 16, 4.17% for the CRCs instead of 3.57%. The table halves: 18 KiB a group of 1 GiB, 18 MiB of
RAM per TiB. A settle after a crash is three writes instead of one. The risk it takes: both copies of a block are in flight at
once. On the NVMe drive of the host the two at once take no longer than one; on its HDD 6 ms more alone, and twice as long with 32 write backs at once
([measured](RESEARCH.md#the-price-of-d61-and-of-the-read-back-measured-2026-12-23)). There today's second copy goes after the ack, so to its end a sync takes a fifth longer than now alone, and as long with 32. Accepted by the user on
2026-12-23.

**Where it is checked**: `ChunkSlice.tla`, `Copies.tla`, `Sync.tla`, `Table.tla`. `Parity.tla` has no lost write and no order of
the copies, so it shows none of points 5 to 8 and stays as the driver is. **Not in the driver nor in the format yet**:
`CopiesDriver.tla` keeps the copies as the driver writes them today, for its traces, until it follows.

## D62. A write with FUA that fails counts as a refused flush, and a block it may have dropped is written again

**Why a choice was needed.** A drive with no FUA, as any on SATA by default, has a write with FUA carried out by Linux as the write and a
flush of the whole cache ([RESEARCH.md](RESEARCH.md#what-linux-does-with-fua-and-with-a-drive-that-restarts-2026-12-23)). That flush refused, the write
fails, and the drive may drop writes of other chunks that had ended well; only a refused flush of its own had the driver write the
[D56](#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them) kept entries again, so the next sync acknowledged data that was nowhere (112). Of a pair ([D61](#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it)) the flush refused for
one copy may drop the other, said to be written (113). And a refused flush of any kind may drop a block of entries last written with no FUA, whose
generation the next sync then published before the block was written again, so that every chunk of it read stale after a crash (116).

**Options.** To ask the lower device whether it has FUA and apply the rule only where it has none: a device of dm or md says it has one
whatever is below it, so what stands over LVM cannot know. To flush after every failed write with FUA: that flush succeeds, as nothing is left. To
take the failure for a refused flush wherever it comes.

**Chosen**, on 2026-12-23, the user's choice, in the models only:

1. Any write with FUA that fails, of whatever and on whatever drive, counts as a refused flush: the next sync writes the kept entries again
   before its first flush.
2. Of a pair with a copy refused the other does not count by what was said of it: it is written again alone, and the write back goes on if
   that ends well, so that a copy that never takes a write does not stop those of the chunk. Else the write back is given up as a failed one:
   the stripe marked, both CRCs in force, the chunk not fresh, the generation of that pair not published.
3. RAM remembers of a block of entries that it was last written with no FUA, for a first write back or to zero entries, until a flush covers it.
   After a refused flush such a block is written again by the next sync before its generation is published, and the next table is told so.
   Since [D68](#d68-every-pair-goes-before-any-data-all-under-one-flush) a pair that went under one flush with others is none of them, as it has been read back by then.

**What it closes**, in the models: 112 in the slice, the sync, the copies and the change of the table (`SliceFuaRefusedOld.cfg`,
`SliceFuaRefusedNew.cfg`, `SyncFuaRefused.cfg`, `SyncFuaRefusedNew.cfg`, `TableFuaRefused.cfg`), 113 and 116 in the copies (`CopiesFuaRefusedNew.cfg`,
`CopiesFuaRefusedOld.cfg`, `CopiesZeroRefused.cfg`, `CopiesReload.cfg`).

**What it does not close.** That flush lying (114), and a cache lost with nothing told ([D63](#d63-the-publication-read-back-after-its-flush-before-the-ack)).

**Cost.** Nothing until a write or a flush fails; then the kept entries, which RAM holds already, written once more. One bit in RAM a block of entries.

**Not in the driver yet**: it goes with D56, D59 and D61.

## D63. The publication read back after its flush, before the ack

**Why a choice was needed.** A drive may lose its cache while the table runs, by its power, its firmware or a cable, or drop it as it refuses a
flush to another user of it; the next flush succeeds, as nothing is left, and Linux tells nobody who wrote (115). Between the publication of
[D57](#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups) and its flush that gives, after a crash, zeros or the old data for what a flush acknowledged, without an error: one fault, below the
floor of [D60](#d60-three-levels-of-reliability-over-one-format-above-a-floor-of-guarantees).

**Options.** The publication split under two flushes, as for 96: a flush more in nearly every sync. A canary, one sector read back for a whole batch:
the drive may have written it to the medium alone, so it lowers the odds and closes nothing. What was written read back.

**Chosen**, on 2026-12-23, the user's choice:

1. At every level a sync reads back one place of each block it published, after the flush and before the ack. A place that does not read, or is
   not the block written, gives way to the next of its group, as one is enough: a resume takes the block of the largest generation, even of one
   place. With none the block is published again, once; with none again the sync fails as by a refused flush, so that no flush from above waits
   for ever (117). In the models only.
2. At the level `strict` it also reads back what was written since the last good flush, after its first flush, and writes all of it again if any is
   not there. In the models of the sync and of the slice since 2026-12-25 (165).
3. At every level, since 2026-12-25 (167), a resume reads back one of the places it has written of each block, after its flush and before the table serves; one that was good before says nothing of those. The place it took the block from may be a write the drive has lost and gives from its cache alone: with the cache lost after the
   resume has written the others, the flush succeeds with nothing left, and the table would serve a publication that is nowhere. With none there the block goes again, once; with none again the resume opens again, as after a refused flush. A resume that fails gives nothing to anyone.

Since [D68](#d68-every-pair-goes-before-any-data-all-under-one-flush) one copy of each block of entries written with no FUA is read back too, at every level, after the flush that covers it, before any data goes over it and before its generation is published (121).

The read backs of [D54](#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back) were dropped as blind: a drive that lies about a flush, or lost one write, answers them from its cache. This fault is another:
the cache is gone, so the read comes from the medium and gives what was there before.

**What it closes**, in the models: the wrong data of 115 (`SliceCacheLostOld.cfg`, `SliceCacheLostNew.cfg`, `SyncCacheLost.cfg`), the cache lost twice too
(`SliceCacheLostTwice.cfg`, `SyncCacheLostTwice.cfg`, `BitmapsCacheLost.cfg`), and by point 3 with a write of one place lost before a restart of the host (167, `SliceMendCacheLostNew.cfg`, `SliceMendCacheLostOld.cfg`), after a discard with [D64](#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header) (118). Point 2 closes the rest, in a copy of the slice. That a place may not read
at the read back is not in the models: it counts as one that does not show the block, which they have (reasoned).

**What it does not close.** Without point 2 data a sync acknowledges may be lost with the cache before its first flush, a read of it failing
(`KnownCacheLost.cfg`, `KnownSyncCacheLost.cfg`), a limit below `strict`. A lying flush (96, 98, 114). The cache lost with one place of the three on the medium already, which then does not read at a resume, two faults of two
causes: zeros for data acknowledged (run in a copy of the slice). To read back all three places would close it, three reads for one; it goes with the
pairs of [the matrix](../../plan/steps/K10i-fault-matrix.md). At `strict` it is closed, as two places go before the first flush of a publication and the third after it, so a lost cache leaves two (`SliceMendCacheLostUnread.cfg`, 168).

**Cost.** Point 1: a read of 4 KiB for each block published, at once; one costs about 3% of a write and a flush on the drives of the host
([measured](RESEARCH.md#a-read-back-after-a-flush-measured-2026-12-21)). A sync publishes a block for each 77 MiB of
slots it wrote to ([D64](#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header)), so writes far apart have many:
0.06 ms for one block, 0.12 for 16 and 0.86 for 256 on the NVMe drive of the host, 0.32, 1.2 and 17 on its HDD, which is 1% of the time to the ack for one
and a fifth to a quarter of the publication for 256 ([measured](RESEARCH.md#the-price-of-d61-and-of-the-read-back-measured-2026-12-23)). Point 2: as much read as was written. Point 3: a read of 4 KiB for each block a resume has to mend, one caught amid its publication;
nothing in ordinary work, so at every level, by point 3 of [D60](#d60-three-levels-of-reliability-over-one-format-above-a-floor-of-guarantees).

**Not in the driver yet.**

## D64. The bits of the chunks and the generations of their entries in one block of the header

**Why a choice was needed.** A sync publishes the bitmap of written chunks ([D57](#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups)) and the table of the generations of the blocks of entries ([D59](#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks)) in one
batch. As D59 had the format they were two blocks, so a crash amid the batch could keep the bits and drop the table. After a discard, with the cache of the drive lost
twice or with two flushes that lie, that gave the data of before the discard, silent (118): two faults of one cause, which point 2 of [D49](#d49-how-many-faults-at-once-the-driver-stands) does not allow. The slice had
both in one block, and could not show it; the model of the sync had them apart.

**Options.** The zeroed entries read back after the last flush of a sync: that closes the cache lost twice, not the two lies, as the cache answers the read, and a TRIM of
100 GiB would read 1.8 GiB more. The table published under a flush of its own before the bits: a flush more in each sync that sets a bit. One block for both.

**Chosen**, on 2026-12-23, the user's choice, in the models only: one block of 4 KiB of the header has, for the same whole regions, the bits of their slots and the
generations of their blocks of entries. It is published, read back and cancelled as one ([D57](#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups), [D63](#d63-the-publication-read-back-after-its-flush-before-the-ack), [D58](#d58-a-cancel-is-two-writes-with-fua-in-turn-the-mark-t-then-end)). Torn, its CRC fails, and another of its places is
taken.

**The layout**, little endian, for a group of 1 GiB: 256 regions of 987 slots, each with 18 blocks of entries of 56 slots.

| Offset | Bytes | What |
| --- | --- | --- |
| 0x000 | 8 | The CRC, as today: `crc64_be` over the salt of the device, then over the block with this field zeroed |
| 0x008 | 8 | The generation of the publication; odd in the places 0 to 2, even in 3 to 5 |
| 0x010 | 8 | The group |
| 0x018 | 4 | The number of the block in the group, i: it has the regions 20 i to 20 i + 19 |
| 0x01c | 2 | The role: this kind of block, beside those of the bitmap of dirty stripes |
| 0x01e | 1 | The place, 0 to 5 |
| 0x01f | 1 | The mark: 0 for a block, 1 and 2 for the two writes of a cancel, T and End |
| 0x020 + 196 r | 72 | Of the region r of the block: the generation of each of its 18 blocks of entries, 4 bytes each |
| 0x068 + 196 r | 124 | Its bits, one a slot, the lowest of a byte first; the last 5 are zero |
| 0xf70 | 144 | Zeros |

*An example*: block 1 of group 3, published with the generation 1042 into the place 3. In region 20 the slots 0 to 63 are written but for 60, discarded, whose entry a
later sync zeroed; in region 21 only the last 35.

```
0x000  ed 5e 9a 36 05 d4 90 d9  the CRC, with the salt 00 01 ... 0f
0x008  12 04 00 00 00 00 00 00  generation 1042
0x010  03 00 00 00 00 00 00 00  group 3
0x018  01 00 00 00              block 1: the regions 20 to 39
0x01c  04 00                    the role
0x01e  03                       place 3
0x01f  00                       a block, no mark of a cancel
       region 20
0x020  09 00 00 00              entries block 0, slots 0 to 55: generation 9
0x024  03 00 00 00              entries block 1, slots 56 to 111: generation 3
0x028  00 ... 00                entries blocks 2 to 17, never written: 64 bytes
0x068  ff ff ff ff ff ff ff     slots 0 to 55: all written
0x06f  ef                       slots 56 to 63: 60 is not
0x070  00 ... 00                slots 64 to 986: none, 116 bytes
       region 21
0x0e4  00 ... 00                entries blocks 0 to 16: 68 bytes
0x128  01 00 00 00              entries block 17, slots 952 to 986: generation 1
0x12c  00 ... 00                slots 0 to 951: none, 119 bytes
0x1a3  ff ff ff ff 07           slots 952 to 986: all written
0x1a8  ...                      the regions 22 to 39
0xf70  00 ... 00                nothing, 144 bytes
```

A resume reads of slot 60 zeros, by its bit, whatever its entry says. Of slot 61 it takes the CRCs from entries block 1 if the sector they are in says generation 3 or a newer
one; an older one is of a write lost since, and accepts nothing.

**The generation of a block of entries is 4 bytes, compared by its difference from the table's**, modulo 2^32: older if that is negative as a number of 32 bits. Compared as
numbers, as D59 had it, they would go wrong when the count goes round, after 2^32 writes of one block of entries: 50 days of a thousand writes a second to one run of 224 KiB (119).
By the difference only the distance counts, a few dozen writes between two syncs; a sector could look newer wrongly only after 2^31 writes in a row that missed it. With 8 bytes
there would be nothing to compare so, but 18 blocks a group for 13.

**Cost.** The room is the same: 13 blocks a group of 1 GiB, 78 in their six places, against 8 for the bits and 5 for the table, 78 too. A sync publishes one block for each 77 MiB of slots
it wrote to: up to 2.6 times as many as of the table alone, at 216 MiB each, after rewrites far apart; one for two after first writes close together. At 4 GiB the header of 1 MiB does not
hold them, 318 blocks, nor did it the two kinds, 306.

**What it closes**, in the models: 118 (`SyncCacheLostTwice.cfg`, `SyncLieTwice.cfg`). Broken by [`bits-and-table-in-two-blocks`](../../model/MUTATIONS) (NoSilent). The model of the copies still
chooses the bits and the table apart after a crash, more than the device can do, so what holds there holds. The widths and the difference are in no model: their
generations have no end.

**Not in the driver, nor in the format yet**: with 34 and 40.

## D65. A reload takes over the entries its suspend failed to write

**Why a choice was needed.** A suspend cannot fail, so a chunk whose write back still fails then stays in the RAM of its table ([D6](#d6-a-failed-write-back-stays-in-ram)).
The same table resumed goes on with it, but at a reload device mapper destroys the old table once the next one has resumed, and the next one took over its
bitmap ([D27](#d27-a-reload-takes-the-bitmap-the-old-table-failed-to-write)) and its pin marks ([D52](#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds)), not its entries. One write or one flush refused
at that suspend was enough: under the next table the data before, or zeros, reads with no error, and the next flush from above succeeds, as that table knows of nothing that
failed; only the kernel log tells (75). It is one fault, against point 1 of [D49](#d49-how-many-faults-at-once-the-driver-stands). The kept entries of
[D56](#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them) went the same way, a limit until now, and a table read
only did not take the bitmap over either, so the chunks first written since the last good sync read as zeros under it.

**Options.**

1. The entries handed over, data and all, where the bitmap and the pin marks are.
2. Only which chunks they are: the next table fails their reads until they are written again, and its first flush. It tells, but it loses data that is there in RAM.
3. The resume refused: that saves nothing, as the old table is destroyed all the same (D27).

**Chosen**, on 2026-12-23: the first, the user's choice, and point 3, worked out on the model the same day, confirmed by the user.

1. The first resume of a table takes over from the one it replaces, beside the bitmap and the pin marks, every entry that failed to write back, still failed, and every kept
   entry, of data and of parity, with whether a flush was refused since. So from above a reload is no other than the same table resumed: a read gets the data; the next flush from
   above or suspend tries the failed ones again, and fails while one is left (D6); the next sync first writes the kept ones again (D56).
2. The CRC of a chunk first written back whose pair the refused flush dropped comes from its kept entry, not from the device, as it does for the same table resumed.
3. It does not matter what the next table may do. One read only or shut takes all of it as well, the bitmap too, which D27 gave only to a table that may write. It serves reads from
   it, writes nothing ([D50](#d50-a-table-flushes-the-lower-device-before-it-reads-anything), [D53](#d53-a-table-read-only-writes-nothing-to-the-lower-device)), and the next table takes it
   from there. A flush from above of a table read only fails while it holds any of it, as nothing makes that durable; with nothing held it goes to the lower device as it is (D53).
4. The parity entries and the parity of new data are not handed over. The bit of their stripes was in the log before the first write to them
   ([D55](#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block)), so the next table marks these stripes and computes their
   parity anew.

**What it closes**, in the models: 75, and the limit of D56 at a reload.

**What it does not close.** A removal: no table is left to take the entries, and the kernel log names the chunks lost, as D27 says of the bitmap. A next table over another lower device,
as a copy of the failing one: it takes nothing, as before, since nobody knows how old the copy is. That the lower device does not change between the suspend and the resume is
asked of a reload now as it was of the same table resumed ([TODO.md](TODO.md)).

**What it costs.** Nothing after a suspend that wrote everything. After one that did not, the pages of the entries change hands, with nothing copied nor allocated: the size of the cache
is fixed when the module is built (`CACHE_ENTRIES`), so the next table has room for all of them (from reading).

**Checked.** In `model/Table.tla`, 2026-12-23. The step of a reload leaves the history of the contract as it was, where until then it counted the chunks that had failed as lost, so
whatever the next table does not take breaks NoSilent. New are `TableHandedOver.cfg`, one refusal that may drop anything of the cache, and a crash; `TableReadOnly.cfg`, a table read
only between two others; `TableShut.cfg`, a table shut by its resume between them; and `TableThreeRefused.cfg`, up to three refusals, as of a dying drive. The older configurations of the
change of the table keep their invariants, and `Clean` says now that a suspend that wrote everything leaves nothing to take over. Seven mutations break the parts of the decision: the
entries that failed, the kept ones, the mark of the refusal or the CRC of a kept entry not handed over, a table read only that takes nothing, one that forgets at its suspend what it took,
and one that passes every flush down. The last one, with two refusals, found 120, which needs no change of the table, closed by [D66](#d66-a-stripe-operation-waits-for-a-sync-after-a-write-back-that-failed).
`model/Copies.tla` has no kept entries, so its next table lets go of what was written since the last good flush: more than the driver may do, so what holds there holds.

**Not in the driver yet**: it goes with D54 to D64.

## D66. A stripe operation waits for a sync after a write back that failed

**Why a choice was needed.** A write of the data may be refused though the drive has taken it into its cache, as when it answers too late: a read gives the new data, the medium has
the old. The chunk stays in the cache of the driver as one that failed, so no kept entry has what the drive took ([D56](#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them)),
and a refused flush drops it for good. The stripe was marked, and in the same pass its resync read the members from the drive and computed the parity from what it found, of data the
next refused flush then took from under it. The chunk was back at its old data and the parity was not; the next write back added to it the difference from the old data, and the sync took the
stripe out of the log with a parity of no data at all (120). Two faults of one cause, as of a dying drive. No wrong data comes of it, as the CRC of the member decides after a rebuild, so
point 2 of [D49](#d49-how-many-faults-at-once-the-driver-stands) is kept; but the stripe has no protection left, and nothing tells.

**Options.**

1. The stripe operations wait for a sync while a write back of a member has failed since the last one.
2. The stripe marked again once a flush is refused after that. It drops the parity entries of the stripe, which alone may give data the drive has lost, the reason D56 did not mark.
3. A limit, as point 2 of D49 allows.

**Chosen**, on 2026-12-23, the user's choice: the first. The resync, the catch-up and a write back in a stripe marked read the other members only once each is settled, as before
([D61](#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it), points 5 and 8), and now not while a write back of one has failed since the last sync either.
That sync either makes the data the drive took durable or finds it gone. The member has two CRCs in force then, so it is settled as any such chunk is: what the drive holds is
written again in place with FUA, and only that goes into the parity.

**What it closes**, in the models: 120.

**What it costs.** One sync more in a pass in which a write of the data failed, before the parity of that stripe; nothing in any other. A flush from above that waits for the pass
fails anyway, later by that sync (reasoned).

**What it changes in the checks.** The mark of a write back that failed ([D52](#d52-the-pin-marks-stay-until-the-last-flush-of-a-sync-succeeds)) now outlives a suspend only where three
are refused, the write and both syncs, as a good one of the two takes it off. So its mutation, `table-suspend-forgets-the-failed`, has moved from two refusals to three. More than two
faults is what D49 does not ask for, but a dying drive refuses them in a row, so the mark stays.

**Checked.** In `model/Sync.tla` (`NotSettled`), which `model/Table.tla` extends, 2026-12-23. `SyncParityDropped.cfg`, a known fault before, passes. `SyncFailsDropped.cfg` is the pair no
configuration had: any two refused of the writes of the data and the flushes, each flush dropping any of the cache, with discards and a crash. The rule only takes steps away. Broken by
[`sync-resync-after-a-failed-write-back`](../../model/MUTATIONS) and [`sync-operation-after-a-failed-write-back`](../../model/MUTATIONS) (ClearAfterParity). `model/Copies.tla` had it already: a
chunk whose write back failed counts there as one with two CRCs in force, which its resync does not take. In the slice no write of the data is refused, so it cannot show it.

**Not in the driver yet**: it goes with D56. The marks of an area say which write backs failed (`write_failed`, from reading).

## D67. A rebuild tries each discarded member both ways

**Why a choice was needed.** In a stripe marked for its resync the parity encodes, of a member discarded, its data of before or, once recomputed since, zeros
([D44](#d44-the-rebuild-with-a-discarded-member)). The entry of the member tells that it was written, not which of the two holds: until a sync after the resync its CRC still accepts the data below, or the
tombstone stays. The four tries of D44 take all such members alike: all as zeros, all as unknowns, all by their entries, and with every tombstone an unknown. With one member discarded
before the last resync and one after it no try had the first as zeros and the second by its data, so a third, damaged, was not rebuilt unless there were parities to spare (35). The finding
spoke of a tombstone; the model shows it with two discards, a resync between them and no sync at all. And a tombstone hides damage below, so with two of them, the data below one damaged, and a
third member lost, all the tombstones as unknowns were one more than two parities solve for, though two members were lost: an exception D44 named.

**Options.**

1. Every choice tried: each such member as zeros and by its data. It works after a crash, and only a rebuild pays.
2. RAM remembers which stripes were recomputed since their tombstones: one try more, but not after a crash.
3. A discard in a stripe with an old tombstone waits for the sync that takes it off: one try more, and a sync more on the path of a discard.

And of a member with a tombstone: an unknown only together with the others, or each by itself.

**Chosen**, on 2026-12-23, the user's choice: the first, and each by itself.

1. In a stripe marked, each member whose bit is clear and whose entry is not zeros is tried as zeros and by its entry, in every choice of them. By its entry it is known with the data
   below if a copy of its CRC accepts that, and an unknown if none does; with a tombstone it is either, each member for itself. The members with an entry of zeros are zeros. The tries of
   D44 are four of these choices.
2. As before the CRC of the member lost decides, by the rule of a stripe marked ([D42](#d42-the-rebuild-at-a-read), point 4), and each choice is solved with every choice of the parities.
3. **The bound is not set here.** T values tried for a sector let a wrong one pass a CRC of b bits at a rebuild of a chunk with a chance of at most 8T × 2⁻ᵇ. What T may be depends on the
   CRC, whose function and width are still to be chosen (34, D61), so the bound is counted and measured with the driver. It is to be one on the number of values, the likely choices first,
   not on the number of members: that takes in the choices of the parities, which have no bound today either.

Since [D68](#d68-every-pair-goes-before-any-data-all-under-one-flush) every other member is tried as an unknown as well, also one that passes its CRC and one whose bit is clear. That multiplies T: with none discarded, one member lost and both parities good it is 31 values a sector at 30 + 2 and 9 at 8 + 2,
in place of 2. The generation does not tell which of them need it: a member a crash left new beside parities of the old is settled, and the next sync publishes its generation
while its stripe still waits for the resync, so after a second crash it is not above the table any more (reasoned).

**What it closes**, in the models: 35, also after a crash, and the exception of D44 of a tombstone that hides damage. In a stripe that met only discards since it was at rest, a member lost is
rebuilt whenever the parities suffice for what is lost of what they encode.

**What it does not close.** With more members than the bound allows, once it is set, some choices are not tried. After a crash nothing tells the deferred members (D44). And a crash that
undoes a discard after a resync has taken the member as zeros leaves its data in no parity: the resync waits for the sync by [D61](#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it),
point 8, which the driver does not do yet.

**What it costs.** Nothing till a rebuild in a stripe marked whose first tries fail. Then the values for each sector, with t discarded members that have a tombstone, one member lost and all m
parities good, against what a CRC of so many bits allows for a chance of 10⁻¹⁵ a chunk, the aim of [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md):

| t | m = 1 | m = 2 | m = 3 |
| --- | --- | --- | --- |
| 3, the most at 4 + m | 8 | 28 | 66 |
| 7, the most at 8 + m | 128 | 704 | 2400 |
| 8 | 256 | 1536 | 5632 |
| 10 | 1024 | 7168 | 29952 |

| Bits of the CRC | A chunk with one value a sector | Values a sector for 10⁻¹⁵ |
| --- | --- | --- |
| 64 | 4.3 × 10⁻¹⁹ | 2305 |
| 60 | 6.9 × 10⁻¹⁸ | 144 |
| 56 | 1.1 × 10⁻¹⁶ | 9 |
| 48 | 2.8 × 10⁻¹⁴ | none: one is too many already |

So the width matters more than the bound: with 48 bits, one of the two layouts D61 leaves open, no rebuild at all keeps that chance, with this search or without. It is to be weighed with 34.

**Checked.** In `model/Parity.tla`, 2026-12-23, where DiscardRebuild lost its exceptions of an old tombstone and of one that hides damage. `R3t.cfg`, a full stripe of 3 + 1 with two discards and
a crash, breaks it on the model of before in 10 s. `R3u.cfg` is the same with two parities and two members damaged. A stripe of 4 + 1 with three discards was tried in a copy. Broken by
[`discarded-by-its-entry-alone`](../../model/MUTATIONS), [`tombstones-unknown-together`](../../model/MUTATIONS),
[`tombstones-never-unknown`](../../model/MUTATIONS), [`damaged-below-known`](../../model/MUTATIONS) and [`discarded-not-read`](../../model/MUTATIONS) (DiscardRebuild). A wrong choice gives a
value no CRC accepts in the model, as the CRC is ideal there.

**Not in the driver yet**: the four tries of D44 are in `cache_rebuild_chunk`. From one choice to the next one member changes, so walked in that order each costs one addition of its data and one CRC of the
sector (reasoned, not measured).

## D68. Every pair goes before any data, all under one flush

**Why a choice was needed.** Before the ack a rewrite in the order of [D61](#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it) waits four times: for its pair, both copies of its block of
entries, with FUA; for the pairs of its parities, with FUA; for the flush of the data and the parities; for that of the publication. On a drive with no FUA the first two are flushes of the whole cache
too. In random rewrites of 4 KiB at 30 + 2 they were two thirds of all writes with FUA, 176,009 of 258,061 for 65,536 rewrites, the log the
other third (counted on 2026-12-13 with the driver of that day, `tools/write-cost.py`). The pairs of the parities have a wait of their own only because they go after the data; and every write back waits for FUAs of its own, where one flush would do for all that a pass writes.

**Options.**

1. D61 as it is: four waits.
2. The pair, the data and the pairs of the parities in one batch with no FUA, where two parities on the device give the old data; the parities held back until a flush has covered it: three waits.
3. Every pair, of the chunks and of their parities, and a flush; the data with the parities, and a flush; the publication, and a flush: three waits.
4. As 3, with a FUA for each pair, all of a write back at once, in place of the first flush.
5. As 2, the parities in one batch with the publication: two waits.

**Chosen**, on 2026-12-24, the user's choice: the third, at every level of [D60](#d60-three-levels-of-reliability-over-one-format-above-a-floor-of-guarantees). The two sessions that worked on it that night had chosen the second first, and it stood in the models till noon. There a crash may leave data
without its CRC, and such a chunk then hangs on the parities, their entries, the CRC before in them, the generation of their block, their bits, and on a repair: six holes in half a day, 123, 124, 137, 138, 141 and 142, each in one of these ([the step](../../plan/steps/K10i-sync-and-format.md#every-pair-before-any-data-in-place-of-r4-2026-12-24)). In the third a CRC
in force is on the device before the data, always, as in D61. In place of points 1 and 4 of D61, where a stripe is at rest:

1. *A stripe is at rest* when it is in the log and not marked, nothing of it has been written that no flush has covered, none of its chunks is deferred, no parity entry of it waits, and the old data of the chunks to write and the old parities are read and accepted by their CRCs.
   It may have one parity or more, and one of its chunks or several may be written, first write backs among them. *Elsewhere*, in a stripe marked or with a chunk deferred, the order of D61 stays, each pair with FUA. *Why at rest*: the CRCs of the new parities go before any data, so
   these are computed before that; and a pair of a parity written over one no flush has covered would have as its CRC before that of a parity a crash may drop.
2. *The pairs*, of all the chunks that a pass of the worker writes back and of all the parities of their stripes, both copies of each block of entries, go in one batch with no FUA, then one flush. The CRC before in the pair of a parity is that of the parity on the device. Then one copy
   of each of these blocks is read back, the other if the first does not show it. Where the write of one copy is refused the write back goes on with the other, which the flush covers and the read back shows, and the next write of the block mends the first; with neither taken it is given up. Point 2 of [D62](#d62-a-write-with-fua-that-fails-counts-as-a-refused-flush-and-a-block-it-may-have-dropped-is-written-again) is for a pair with FUA alone, whose refusal may have dropped the other copy too. What is not there goes again, once; if it is not there again, or the flush is refused, the write backs are given up as with a FUA refused: their stripes marked, the generations not published (point 10 of D61). *Why
   the read back*: the drive may have lost its cache before the flush, with nothing told, and new data would go over the CRC before (121). It is no blind one: the cache is gone, so it reads the medium.
3. *The data and the parities* go then, in no order, the parities whole in RAM since point 2. The next sync covers them with its first flush, publishes, and flushes again before the ack.
4. *No sync comes between* points 2 and 3. The generation of a block of entries is published only once the data of every chunk written in it has been sent, and that of a block of entries of parities only once every parity has: its 56 parities, of 56 stripes, have one generation, so while
   any of them is in RAM only a sync leaves that block as the last publication had it. *Why*: a publication takes the CRC before out of force, and that is still the one of what is on the device.
5. *Any other block of entries last written with no FUA*, of a first write back in a stripe marked, or one whose entries were zeroed after a discard, is read back in the same way after the flush that covers it and before its generation is published (121). Not there, it goes again with all
   that is kept, once; then the sync fails as by a refused flush (117).
6. *The entries of the parities of a stripe that waits for its resync* keep both their CRCs in force, by the mark of point 2 of D61, whoever their block is written for (138). *Why*: after a crash the parity on the device may still be the old one, and it may be all that gives a chunk whose
   write the drive has lost; published for another stripe, the generation would leave it with no CRC. The mark, and not the generation held back, which would keep the 55 other stripes in the log as long, for good beside one that cannot be resynced.
7. *The bits of the parity slots* in the bitmap of written chunks go by slot, as soon as a flush has covered the parity, whatever becomes of the generation of their block (143). *Why*: held back with it they are clear on the device after an ack; the next table takes the parities for zeros,
   and a chunk whose write the drive has lost is given by nothing. A bit set over a generation held back does no harm, as both CRCs of the entry count then.
8. *The bit of a stripe leaves the log* only in a sync that has published the generation of its parities, so that two flushes stand over them before the clear (98).
9. *A rebuild in a stripe marked* tries every other chunk as an unknown, as far as there are parities, whether it passes its CRC or not and whatever its bit says, beside the choices of [D67](#d67-a-rebuild-tries-each-discarded-member-both-ways) (144). *Why*: a crash between the data of a
   chunk and its parities leaves new data that passes beside parities of the old, or a first write back dropped, its bit clear, beside parities that have it; taken for known, either spoils the rebuild of another. A discard in such a stripe waits for no resync then, as the chunk discarded is tried too (137).
10. *A parity that a flush has covered* is known to RAM by its new CRC alone, whether the generation of its block has been published or is held back (150). *Why*: the CRC before accepts only what is below a write the drive has lost. Taken for good, the old parity would go into the next one, a parity
   of nothing with a good CRC. *Not taken*: the mark of a parity written since kept until its generation is published; it holds back the next write of that parity, and two stripes of one block, each with a parity waiting, would hold each other back for good.
11. *The CRC before in the pair of a parity* is that of the parity on the device, in the order of D61 too. Where RAM has two, after a crash, a restart of the host or a refused write, the parity is read first, in a resync as well, which needs it for nothing else (151). *Why*: the newer of the two may be of
   a parity that never came to the device. The pair written with it takes the CRC of the one there out of force, and a crash before the parity itself is written leaves the stripe a parity short, though it may be needed for a chunk whose write the drive has lost. One that passes neither CRC is damaged and has none to keep.

Points 6 to 11 are not of this order: D61 needs them as well, all but 9 as soon as a parity has an entry of its own, 9 with two parities. 6, 7 and 9 were run in it with two parities, and without each of them one lost write and one crash lose acknowledged data. 8 was run in it with one parity and with two: without it the first flush of a sync lies, and the stripe leaves the log with its new parity in the cache alone (`ClearAfterParity` at 149,324 and 2,468,263 states). So were 10 with one parity, `ParityOfData` at 12,858 states after one lost write of a parity, and 11 with two, where one lost write, a restart of the host and a crash lose acknowledged data (79,127 states). Point 7 breaks with one parity too (run); for point 6 that is reasoned, as with one parity such a history often ends in the limit below. Point 9 narrows the limit of [REQUIREMENTS](REQUIREMENTS.md), damage in a
stripe written at a crash, at m ≥ 2, and does not end it: where a crash caught two chunks of one stripe a third is one unknown too many for two parities. How far that can be moved is for [the matrix](TODO.md#integrity-and-durability).

**At `strict`** each copy of the pairs has a flush of its own and is read back after it, each by itself (169: one read after both finds the second given by the cache alone, where the first went with it), the parities wait for a flush over the data, and the publication goes in two halves, two of its three places and a flush, then the third (96, 168): six waits for a rewrite, where D61 with each pair in turn has seven. No data goes after its pair, nor a table after data, on the word of one flush,
so one that lies leaves no data without a CRC. The parity of any write back but a deferred one waits so. And the first flush of a sync there has all that was written since the last good one read back, the data and the parities too (point 2 of [D63](#d63-the-publication-read-back-after-its-flush-before-the-ack), 165). *Not taken*: a flush sent twice, which the user turned down on 2026-12-22 for the publication: a drive that ignored one may well ignore the next, and with two copies the second flush has something to
write. *A limit*: a write back with its parity deferred has no such wait, so with D > 0 at that level (D60 has 0) one flush stands alone over it.

**Below `strict` one lying flush costs**, never wrong data by itself but by 96. Over the pairs: a crash may leave the chunks of that pass with no CRC, on a drive with a FUA of its own too, where with D61 that was a limit of drives with none (114). Over the data and the parities: they are gone together, as with D61.

**What it gives up against the second option.** After one loss of the cache with nothing told between the data and the next flush the data is gone with the parities, as with D61 (115); there they went after it, and gave it. And one wait at `strict`.

**What it closes**, in the models: 121; 98, for every stripe whose parity has its entry; and at a first write back in a stripe at rest a first flush of the sync that lies no longer makes stale the entries of the chunks at rest in the same block, as the pair has a flush of its own (`CopiesLieFirst.cfg`); in a stripe marked it still does (`KnownCopiesLieFirst.cfg`).

**What it does not.** 91. 164, a place the drive leaves neither old nor new as it writes it: the data that was there is lost, as in the order of D61 (both run in a copy of the model). The lying flush of 96. 114 and 115, as above. With the last flush of a sync lying and a second fault a read may give the old data with no error, as with D61 (134).

**What it costs.** Nothing in the format. The old parities are read before the data goes, the same reads at another time, and the new ones stay in RAM from point 2 to point 3. A block of 4 KiB is read back for each block of entries. A chunk of a stripe written since the last sync goes in the order of D61, or
waits for the sync: of rewrites at random over 2 GiB at 30 + 2 two meet in one of its 17,476 stripes about once in 165 writes (simulated). By point 11 the resync of a stripe left by a crash reads its parities too, where both their CRCs are in force: m chunks beside the k it reads anyway.

The time, [measured](RESEARCH.md#the-price-of-a-rewrite-in-one-batch-measured-2026-12-24) on the NVMe drive of the host with no driver, two runs, to the ack of a flush from above: 7.8 and 7.7 ms for one rewrite against 14.9 and 15.0 in the order of D61, 9.8 against 20.9 and 20.5 for 32, and 42 and 39 against 148 and 150 for 512.
With one parity 4.2 and 7.7 ms against 10.1 and 14.9, and for 512 20 and 25 against 53 and 125. At `strict`, measured in the night of 2026-12-25, 15.2 ms for one rewrite, 18 for 32 and 52 for 512 with two parities, against 27, 35 and 268 in the order of D61 at that level, so about what D61 takes below it; on the HDD no difference for one rewrite and a fifth less for 32 and for 512.
Below `strict` the HDD gains less than the NVMe drive, as there the places visited decide, the same in both orders: 9 to 15% off for 32 rewrites and 512, 1.9 s against 2.1 and 25.6 against 30.2 with two parities, and nothing sure for one.

**Not taken** beside options 1 and 2. *The fourth*, a FUA for each pair: it gives up nothing of D61, as 114 stays a limit of drives with no FUA, but takes 10.1 ms for one rewrite and 113 to 117 for 512. *The fifth*, two waits: 5.1 ms for one, and no gain at 512 nor on the HDD; every crash could leave old data under a
new table, which then stands only on the word of the parities. *For later*: a stripe marked under the same flush as the others ([TODO_OPTIMIZATION](TODO_OPTIMIZATION.md)).

**Checked.** In `model/ChunkSlice.tla`, `model/Copies.tla`, `model/Sync.tla` and `model/Table.tla`, 2026-12-24 to 26. A stripe at rest is written back so in every configuration of these, so all of them were run again. Of the 503 configurations of all the models 468 have ended whole on the text of now, with nothing broken, the
largest 492,159,882 states of the parity, 376,845,082 of the slice and 365,162,063 of the sync; 25 break by a limit that is named, as they should; and 9 are simulated only, as before, 7 of the parity and 2 of the slice. One is not whole: `SyncGivenThreeWritesDamage.cfg`, stopped at 220,537,658 states with a queue that grew. It is there for a hole of the second option (137) and waits for a larger host.
Made for this order are `SliceBatch*.cfg`, `CopiesBatch*.cfg`, `SyncBatch*.cfg` and `TableBatch*.cfg`, with one fault and crashes, some with two faults; `SliceGiven*.cfg` and `SyncGiven*.cfg`, which ask that every member is given, not one that was acknowledged alone; `SyncTrust*.cfg`, whether RAM trusts what is on the device only; and those of `strict`, `*Split*.cfg`.
Each rule of points 1, 2 and 4 to 11 and of `strict` has a mutation that breaks a configuration without it, named beside the rule in [PROTOCOL](PROTOCOL.md); point 3 asks for no order. *Seven configurations were narrowed* to end on the two hosts, six to values of the writes in turn and one to refusals within a suspend ([the plan](../../plan/steps/K10i-fault-matrix.md)). Pairs of faults: [D49](#d49-how-many-faults-at-once-the-driver-stands). No byte of the format is in these models, nor the driver.

**Not in the driver yet**: it goes with D54 to D67, in place of a part of D61. How the wait for a repair in place ends where the drive refuses it every time is open, as with the settle of D61 ([TODO](TODO.md#integrity-and-durability)); past two refusals no guarantee is owed ([D49](#d49-how-many-faults-at-once-the-driver-stands)).
