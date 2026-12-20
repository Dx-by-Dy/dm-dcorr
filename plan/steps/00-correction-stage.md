# The correction stage: what was settled, and the order

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

**Working plan**

Temporary and not tracked by git (listed in `.git/info/exclude`). Delete it when the stages are done. It holds
the front of work only: where things stand, what comes next, what is open, and the traps to keep in mind. What
was done is not kept here: the decisions are in [DECISIONS.md](../../docs/en/DECISIONS.md), the problems in
[TODO.md](../../docs/en/TODO.md), the tests and the mutation checks in [TESTS.md](../../docs/en/TESTS.md), the rest in git.
The rules of our work are in `CLAUDE.md`, also local.

**State**

On 2026-12-01: branch `dev-correction` from `main` at `a0b2212`, nothing pushed. Done: K0 (`8b5a134`, D31 to D36 on
paper) and K1 (`1b75e33` context analysis, `1b87bff` lockdep pseudo-locks and the run failing on a report outside the
tests, `8afecc2` the smallest pools and the stress test). 409 tests, 368 not slow, 18 of them `normal_pools`.

**Settled for the correction stage (2026-12-01, the user's choices)**

In [ECC.md](../../docs/en/ECC.md), D29, D30 already: an erasure code between chunks written from scratch; our own
Reed-Solomon over GF(2^8) with a Cauchy matrix whose first row is all ones; a stripe of k + m, the redundancy r (ECC
only, metadata on top) and the width c chosen per device at the format, `dcorrsetup format` takes r and c and
derives k and m; 30+2 by default, chosen again later; the CRC of a parity slot takes its physical place; a slot
whose bit is clear is zeros for the parity; parity only from verified data; a member damaged in a stripe left dirty
by a crash is only detected; a scrub in the stage; a write costs 1 + m until the stripe cache; the format stays
version 1 until the release 1.0.0 and changes without compatibility.

Agreed, to write into the docs in K0 (ECC.md, ARCHITECTURE.md, DECISIONS.md):

- F1 columns cut over the group, of equal length, the slots left over unused; groups stay powers of two (D24 holds).
- F2 a street no longer than a column, so it never holds two members of one stripe.
- F3 a log of dirty stripes as a third bitmap in the header, the block format of the written bitmap, leading copy
  in the group and trailing in the next, a bit per stripe; set by a FUA write before the first write back to a clean
  stripe, cleared by the sync once its parity is durable; the first resume after a crash recomputes the dirty
  stripes. A rebuilt chunk is always checked by the CRC of the lost member, so the write hole can only turn a
  rebuildable chunk into a detected error, never return wrong data.
- F4 two copies of the metadata of parity slots, as for data; one copy goes to TODO_OPTIMIZATION.md.
- F5 the CRC seed of a parity slot: the salt and the sector of the lower device.
- F6 parity slots have bits in the written bitmap; a clear bit means zero parity; the log covers bits of one
  stripe in different blocks of the bitmap.
- F7 c and m in the existing fields `columns` and `parity_columns` of the superblock; k = c - m; plus the size of
  the log.
- F8 a metadata block lost in both copies: its chunks are in one column, so in different stripes, each rebuilt as
  an erasure, then the metadata rewritten.
- F9 c from 3 to 64 for now, m >= 1, k >= 1, a column not shorter than the longest street.
- F10 the constant distance G / c between members and the bumps of Schroeder FAST'10: left open.
- F11 regions aligned to columns: a column is L whole regions; the region size R is derived at the format from G
  and c (992 chunks at G = 1 GiB for c = 32, 16, 8, 4; 1056 for c = 20 or 10, 512 chunks unused) and kept in
  `region_chunks`; a region holds data only or parity only; a band, the c regions of one index, holds whole stripes
  and is the unit of the stripe cache, of a coarser log, of locks and of the scrub. A whole stripe in one region was
  rejected: it loses the distance between members.
- Metadata written in blocks of 4 KiB (64 chunks a block), the metadata areas padded so that areas and data stay
  aligned to 4 KiB (R = 992 gives areas of 124 sectors otherwise); lower devices with 4 KiB logical blocks.
- A parity slot is discarded to the lower device once its stripe holds no data.
- The cache keyed by the physical slot; a parity entry holds an accumulated delta, written back by a
  read-modify-write of verified parity, many updates merged into one.
- Tools against deadlocks (the user's choice of 2, 3, 4, 5 of the options): Clang context analysis in v7.2
  (`CONFIG_WARN_CONTEXT_ANALYSIS`, Clang 23 or later, opt-in per file with `CONTEXT_ANALYSIS_x.o := y`, see
  `Documentation/dev-tools/context-analysis.rst`), done once; lockdep pseudo-locks on the waits lockdep cannot see,
  as `dma_fence_begin_signalling()` in `drivers/dma-buf/dma-fence.c`, plus `WARN_ON(current->bio_list)` before
  waiting for a lower bio of our own; a debug build with the smallest pools (a few cache entries, one job, one
  metadata area) under the whole suite, fault injection and a short hung task timeout, with a deliberate deadlock as
  the positive control; a TLA+ model of the protocol of parity and of the log, checked by TLC, before their code.
  Not chosen: a written table of all waits; DEPT (not in v7.2). Check whether the VM has Clang 23.

**Steps of the correction stage (K0 to K12)**

Runs (the user's rule of 2026-12-01, changed at T1 on 2026-12-04): all runs go on the farm, `deploy/farm.py`, both
pools at once, every VM from a fresh boot, lockdep reported for each at the end. Every step that changes code ends
with `deploy/farm.py run -m "not slow"`. A step with a large change of code ends with a **full run** instead,
`deploy/farm.py run`, slow ones included. Steps marked **[full]** below. After a fix, `deploy/farm.py run --failed`
first, then the run of the step again. No tier of runs during a step (the user's word).

K0 done (`8b5a134`). K1 done: K1a `1b75e33`, K1b `1b87bff`, K1c `8afecc2`. K2 done (`fb1a1c0`). K3 done: K3a `3c683e1`, K3b `4698c89`. K4 done (`ceaa02c`). K5 done (`49ff948`). K6a done (`b9afa8f`). **Next: K6b.**

- THE ORDER, agreed on 2026-12-10, K10d2b added on 2026-12-11, K10f on 2026-12-12, K10g on 2026-12-13: K10d1, K10d2, K10d2b, K10d3, K10e (what a write costs), K10f (D45 in the driver, the matrix again), K10g (cost tests and the paper in write-cost.py, D47), T5
  (documentation; at its end docs/ru catches up, then the slides, 2026-12-12), K10h (the models, D48, after the presentation, 2026-12-13), K10i (the fixes of the reviews of silent wrong data, on those models), K11, the models and every check whole, T6 (tests), K12 (refactoring), T7 (site), the merge, B1 (first
  baseline), then stages 2 to 9 of TODO.md. The K12 of before, the members of a stripe apart in time, went to
  TODO_OPTIMIZATION.md, "Kinds of drives", on 2026-12-10, and the refactoring, K13 until then, is K12.

- Around the driver (2026-12-10): 16 items in a section of TODO.md and a stage of its own, 7, after the optimization and
  before the release, all of them, the check of foreign filesystems in `dcorrsetup format` too; no step of correction. The
  root filesystem after 1.0.0 (stage 9), the guide to move `/home` off it before.
  These docs (TODO, D41, README, the site) committed as `ea5facf` on 2026-12-10, apart from K10d1. docs/ru
  (README, DECISIONS D41, TODO) catch up at the end of K10. The row of DEMO.md
  is out of README.md while it is frozen: out of docs/ru/README.md too then, and back in both once it is not.

**Global plan (TODO.md, stages)**

1. Correction (above). 2. The requirements that change the format, a protocol or a hot path, the first baseline before
them. 3. The baseline. 4. The optimization, and the choices of the format. 5. The models joined. 6. The other requirements.
7. Around the driver. 8. The release 1.0.0. 9. After it. The contents are in TODO.md, "Stages", and only there.
