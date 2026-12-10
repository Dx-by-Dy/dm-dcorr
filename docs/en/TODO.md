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
  bitmap in the module by UUID for the next table, with a check that the device did not change in between.
- **After a failed sync of a suspend, the entries of the chunks discarded before it are not zeroed.** By decision
  on 2026-11-30 (D26, D27): the marks are in the metadata areas, which the suspend drops, so in a range read only
  later those chunks read their old data. Fix, if it matters: keep the marks with the bitmap.
- **The device cannot grow.** By decision on 2026-11-15: the size of the lower device must be the one it was
  formatted for. Fix: a feature of its own, adding groups of the same size, as `xfs_growfs` does, rewriting
  every superblock and one trailing copy of the bitmap.
- **A parity slot has no CRC defined.** By decision on 2026-11-16: the CRC of a data sector takes its logical
  sector, which a slot of a parity column does not have. Fix: chosen in D33, the salt and the sector of the lower
  device, to be written with the parity in the correction stage.
- **A crash together with a lost metadata block of the other copy fails the chunks that were in flight.** By
  decision: between the write back of a chunk and the flush after it, only the trailing copy has the CRC of the
  old data and only the leading one that of the new. Fix, if the threat model asks for it: a third copy, or ECC.
- **A lost write passes as the old contents until the flush after its write back.** Confirmed by
  `test_lost_writes.py`, by decision of the threat model: until then the trailing copy holds the old CRC, and the
  read accepts it; after it the old data fails its CRC and the new is rebuilt from the parity, which the write back
  updated (D42). A write lost together with both copies of its metadata passes for ever, which a test pins; read
  before the table is replaced, it is rebuilt in place from the CRC the driver holds in RAM, and the old CRCs on the
  device then fail it.
  Fix, for the correction stage: parity computed from the data in RAM, not from what is read back, would make
  such a stripe disagree, and P+Q can tell which member is wrong, so a scrub could find the chunk and rebuild
  it.
- **No write zeroes over a lower device without it.** By decision (D23): device mapper offers write zeroes only
  where every device below has it, so over such a device `blkdev_issue_zeroout` writes zero pages through the
  cache. Correct, only slower. Fix, if it matters: device mapper has no flag for a target that zeroes by itself.
- **A discard is not durable until the next flush.** By decision on 2026-11-16, as for writes: the cleared bits
  reach the device with the next sync, so after a crash before it the chunks may hold their old data.

- **A read during a discard may return data older than the last write.** From reading, at `77863db`: the worker drops
  the entry of a chunk and clears its bit under two holds of the lock (`cache_discard_part`, `cache_clear_region`), so
  a read between them finds neither the new data in the cache nor the bit clear, and reads the data below, from before
  the last write. Only until the discard completes. Fix: drop the entries, clear the bits and mark the stripes under
  one hold.
- **A metadata block failed in both copies fails 64 chunks.** By design of the layout (D34): a metadata block
  holds the entries of 64 chunks, so when neither copy reads, the reads of all of them fail, and so do the write
  backs, which need the other entries. Fix: the scrub of the correction stage rebuilds them, as the 64 chunks lie in
  one column (D33); not the rebuild at a read, which has no CRC left to check it (D42).
- **The trailing copy of the metadata of a region lies in the next region.** By decision (D10, D31): about 4 MiB
  from the leading copy in a group of 1 GiB, so a burst of errors longer than a region can take both copies of a
  metadata block, and with them 64 chunks. An idea of the user on 2026-12-01, to think over: put the trailing copy
  into the region of the same number in the next column, G / c from the leading one whatever the size of a region;
  it changes D10 and the layout.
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
- **Nothing tells the user in person of a failing drive.** By decision (D22): the driver counts the errors and
  raises a device mapper event at the first one, but something has to wait for it. An idea of the user, to think
  over: a daemon that reads SMART and the counters of the driver and warns.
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
  Next: the rest of the rebuild; the stripe cache is postponed until a measurement asks for it.
- **A rebuild takes a discarded member as zeros while the parity still encodes its old data.** Confirmed by
  `test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again`: with a member X discarded and another, Y,
  damaged, the parity on the device encodes the data of X from before until the resync, but X, its bit clear, counts
  as zeros (D42, D43), so the value solved for Y fails its CRC, and the resync leaves the stripe stuck: Y is lost
  though the parity holds it. Only a deferred X is an unknown, as the parity of new data kept until the resync tells
  (D43). Fix, the idea of the user on 2026-12-10, in a marked stripe, the CRC of Y deciding each time: solve with the
  discarded members among the unknowns, if the parities suffice for them and the erasures; if not, read the discarded
  members, whose data stays below, and whose CRCs stay until the sync that makes the clear durable, and take as known
  those their CRCs accept. The data below of a member deferred before its discard is what the parity of new data
  encodes, not the parity on the device, so there it helps only another deferred member. The model first: it gives the
  parity of new data up as it marks a stripe, so a rebuild with it there is `Outside` now.
- **The code of parity against its model:** trace validation, D40: tracepoints in every build, off by default, are
  to emit the events of the protocol of D37 and D39, and the model checker to check that the trace of each test of parity is a
  behaviour of `model/Parity.tla`, each stripe apart, so that the code cannot drift from the model unseen. The
  model side is done: `model/Trace.tla`, the projection in `tools/tlc.py --trace`, and the traces of
  `model/traces`, written by hand, as its positive control; so are the tracepoints of `src/trace.h`, the fixture
  of the tests, `--trace-dir`, and `deploy/farm.py trace`, which runs the tests of parity and of the rebuild with
  the trace and checks each. Left out: the tests marked `untraced`, which change the log on the lower
  device behind the driver.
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

By decision of the user on 2026-12-03, for stage 2.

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
- **No site of the documentation.** Fix: MkDocs with the theme Material, or Zensical, its successor, whichever is
  alive then, or another generator from Markdown, published on GitHub Pages by an action: `mkdocs-static-i18n` for
  the pairs of `docs/en` and `docs/ru`, `pymdownx.superfences` for the mermaid diagrams, `mkdocs build --strict` with
  the other checks. Two traps: the anchors are written for the slugs of GitHub, with Cyrillic, `⁸` and double
  hyphens, which MkDocs builds otherwise by default, so the site needs a slugify of the same scheme and
  `tools/check-docs.py` a check that both agree; and the links out of `docs/`, to `README.md` and to the tests, need
  to become links to the repository on the site.

## Models of the protocols

- **Only the protocol of parity and of the log has a model.** `model/Parity.tla` (D37, D39, with the rebuild at a read
  of D42 and discard of D43) is checked whole by the model checker within small bounds, and the traces of the tests of
  parity against it (D40); the other protocols where the order of the writes to the device and a crash meet are
  checked by tests alone. Their models, each a protocol apart, small enough to check whole: a model of the copies of
  the metadata and their CRCs with the sync, a write back over a chunk written since the last flush and the trailing
  copies, the next by risk; the superblock and the resume; the scrub. Each writes down what it assumes of its
  neighbours, as a contract the model of the neighbour must keep as an invariant: `model/Parity.tla` assumes that a
  read checked by its CRCs tells damaged data from good, and that the data is durable once the lower device flushed.
  The layout, the arithmetic of the code and the pools stay with the tests.
- **One configuration is only simulated.** Since D40 lets more steps interleave, `M2d.cfg` takes hours whole: TLC did
  not end it in 10 h (see [DEPLOY](DEPLOY.md#checking-the-model)); the other three simulated until then, `M2.cfg`,
  `Live.cfg` and `Lived.cfg`, are checked whole by tlx since 2026-12-08. `M2d.cfg` is checked whole once, at the end of
  the correction stage, when its changes to the model are in (the user's choice of 2026-12-07), and so is every
  configuration by TLC, the reference (the user's choice of 2026-12-08).
- **The models are not joined.** Each checks its own protocol against what it assumes of the others, not the device
  as a whole. To join them, an abstract specification of the device, as: after a crash every stripe is consistent
  or marked, which the models refine, checked by the model checker on the smallest constants; and an inductive invariant, `LogCovers`
  first, checked by the model checker or Apalache, for a guarantee at any length of a behaviour, not only to the bound of a check;
  TLAPS only if ever. After the optimization stage, which may change the protocols (the user's choice of
  2026-12-06).

## Optimization

Moved to [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md).

## Stages

A functional requirement that changes the format, a protocol or a hot path comes before the numbers, the others
may come after the optimization (D41); the format stays version 1 until the release (D30).

1. **Correction.** The erasure code of [ECC.md](ECC.md), in steps, each its own commit: the format on paper; tools
   against deadlocks (Clang context analysis, lockdep annotations on the waits lockdep cannot see, a debug build with
   the smallest pools under stress); the metadata in blocks of 4 KiB and lower devices with 4 KiB logical blocks; the
   layout of stripes; the cache keyed by the physical slot; a TLA+ model of the protocol of parity, of the stripe
   cache and of the log of dirty stripes; parity at write back; the log and the resync after a crash; the stripe
   cache (D35), replaced by deferred parity (D39); the rebuild at a read; discard with parity; the scrub; the members
   of a stripe written apart in time; the models of the other protocols, see
   [Models of the protocols](#models-of-the-protocols); at its end, every configuration of the models checked whole.
2. **Refactoring.** The structure of the code once parity has settled: the worker, the long functions
   (`cache_write_back_parity`, `cache_write_back_rmw`, `cache_worker`, `dcorr_ctr`), `src/cache.c`; the new
   requirements go into these places.
3. **The requirements that change the format, a protocol or a hot path.** Growth; the functions turned off where
   the stack has them; the kinds of drives told apart, with a place for their policies; a choice on the metadata
   of the sector of NVMe and SAS drives for the CRCs, if only no; the repair of a superblock.
4. **Baseline.** Formalize the benchmarks and take numbers on a non-debug kernel, with the memory a load takes
   through the driver against the lower device: on the debug kernel KASAN and kmemleak hold freed bios back, 100
   to 535 MiB under `fio` with 1 MiB requests, as device mapper makes a clone per 4 KiB.
5. **Optimization.** The items of [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md), guided by the baseline, local changes
   before those of a protocol; the tuning for the kinds of drives; the choices of the format taken together: the
   CRC, the proportions of the metadata, the unit of the log, the copies of the metadata of parity.
6. **The models joined**, as their protocols have settled, see [Models of the protocols](#models-of-the-protocols).
7. **The other functional requirements**, which touch no hot path, after the optimization or beside it: the status
   in words and `dcorrsetup status`, IMA, a daemon for SMART, a new UUID for a copy, the checks of the documentation
   and its site.
8. **Release 1.0.0.**
