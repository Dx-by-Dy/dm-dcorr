# The plan of the work

What we agreed to do, in which order, and what came of it. It is kept to look back at: what was planned and what it took,
the options turned down, the runs, the traps. What is true of the driver today is in [docs/en](../docs/en/ARCHITECTURE.md): the
decisions in [DECISIONS.md](../docs/en/DECISIONS.md), the errors in [FINDINGS.md](../docs/en/FINDINGS.md), the open problems and the
stages in [TODO.md](../docs/en/TODO.md). The plan links there and does not say it again.

## Now

- **Under way:** [the protocol and the format finished](steps/K10i-sync-and-format.md), every open finding with them, branch `sync-and-format`, with D61 ported to the models on 2026-12-23, after `8b5446d`. In `model/`, none in the driver: the order of the sync, D54 (its read backs dropped, its trailing copies replaced by D61); the log, D55; kept entries, D56; the bitmap of written chunks published, D57, six places a block; a cancel in two writes with FUA, D58; a generation in every sector of a block of entries (56 chunks a block) and their table published with the bitmap, D59; the publication read back before the ack, D63; the bits and the table in one block of the header, D64; both copies of the CRC before the data, with the CRC before beside it, D61; what a suspend failed to write taken over by the next table, D65; a stripe operation that waits for a sync after a write back that failed, D66; the search of a rebuild over the discarded members, D67; every pair before any data under one flush, in a stripe at rest, D68, taken by the user on 2026-12-24 in place of a rewrite in one batch ([the step](steps/K10i-sync-and-format.md#every-pair-before-any-data-in-place-of-r4-2026-12-24)); a flush from above held back while a chunk waits for its settle whose version a table shut gave (157, point 5 of D61); a stripe given up by its resync alone and tried again once kept data of it is written (159, point 7 of D37). Findings to 172; 164 and 171 open, both for the change after the commit. Counted on the last text by 2026-12-26, 16:09, on two hosts: of 503 configurations 468 whole, 25 broken by a limit as they should, nine simulated only as before, one not whole (`SyncGivenThreeWritesDamage.cfg`); each of the 306 mutations caught. [Where it stands and what is left, in order](steps/K10i-sync-and-format.md#where-it-stands-2026-12-25-0228-to-wait-for-the-runs), 2026-12-25. D61 closed 83, 92, 93, 94, 97, 99, 102 to 104 in the models. Open there: what is left of 91 (a write lost that the cache of the drive still gives as a rewrite begins); 34, for which a choice is open; 96 by the level `strict` of D60 (98 needs no flush of its own, seen on 2026-12-24); 40 with the format; 39 and 44 in the driver. Since 2026-12-23 the models have the FUA of a drive that has none and a cache lost with nothing told ([what came of it](steps/K10i-sync-and-format.md#the-two-faults-added-an-emulated-fua-a-cache-lost-2026-12-23)): 112, 113 and 116 closed there by D62, the wrong data of 115 by D63, whose first form had no end (117), and 118 by D64; 114 and the read error of 115 limits below the level `strict`, but for the rewrites of D68. The runs of the port: [the step](steps/K10i-sync-and-format.md#the-port-of-d61-to-the-models-2026-12-22-and-23). The night of 2026-12-23 sorted the findings by kind and read the sources on what cannot be better (`K10i-findings-by-kind.md`, `K10i-lower-bounds.md`, `K10i-night-questions.md` in `steps/`); [what was decided of it](steps/K10i-sync-and-format.md#what-was-decided-on-2026-12-23).
- **After it:** first the check of the syntax of the models in `tools/tlc.py`, a commit of its own ([item 9](steps/K10i-sync-and-format.md#where-it-stands-2026-12-24-1920-to-stop-once-the-runs-end), the user, 2026-12-24); then [what is left open of the findings](steps/K10i-sync-and-format.md#what-is-left-open-before-the-matrix-2026-12-23), 75 and 120, found with it, closed in the models on 2026-12-23 ([how](steps/K10i-sync-and-format.md#75-and-120-closed-in-the-models-2026-12-23)), and [35](steps/K10i-sync-and-format.md#35-closed-in-the-models-2026-12-23) the same day; then [what the models leave out and the driver needs](steps/K10i-model-gaps.md) in its order (the user, 2026-12-25): one queue of the tool over several hosts; the rest of 91 with 164, a place spoiled as it was written; a write back in its steps, with requests under way; memory that ends; a chunk of two sectors; [every limit taken anew](steps/K10i-limits.md) (the user, 2026-12-26); then the format, 34, 40, 39 and 77 (the price of D61 on the drives was measured and accepted on 2026-12-23); [the matrix of faults of the models](steps/K10i-fault-matrix.md), once every finding is closed in the models; then the driver takes the protocol and the format, but [the test disks of the VMs out of RAM](steps/K10i-sync-and-format.md#the-steps-proposed) before the first VM is started; then [faults in the recovery and under load](steps/K10i-enumeration-more.md), then [the levels of reliability](steps/K10j-reliability-levels.md) (D60), then the [first baseline](steps/B1-baseline.md), before K11.
- **Behind:** the Russian documents, since `276c2d8`: they catch up after K10i.

## The steps

In the order they were done or are to be. The dates are those of the commits, of 2026.

| Step | What | State | Commits |
| --- | --- | --- | --- |
| [K0](steps/K00-format.md) | The format on paper | Done | 12-01 |
| [K1](steps/K01-deadlock-tools.md) | Tools against deadlocks | Done | 12-01 |
| [K2](steps/K02-metadata-blocks.md) | Metadata in blocks of 4 KiB | Done | 12-01 |
| [K3](steps/K03-layout.md) | The layout | Done | 12-01 |
| [K4](steps/K04-slot-key.md) | The cache keyed by the physical slot | Done | 12-01 |
| [K5](steps/K05-parity-model.md) | The model of parity | Done | 12-03 |
| [K6](steps/K06-parity.md) | Parity | Done | 12-03 |
| [T1](steps/T1-farm.md) | Faster tests: the farm | Done | 12-05 |
| [K7](steps/K07-dirty-log.md) | The log of dirty stripes | Done | 12-05 |
| [T2](steps/T2-mutate.md) | Mutations of the driver on the farm | Done | 12-05 |
| [K8](steps/K08-deferred-parity.md) | Deferred parity and the traces | Done | 12-05 to 12-07 |
| [T3](steps/T3-tlx.md) | tlx instead of TLC | Done | 12-08 |
| [K9](steps/K09-rebuild.md) | The rebuild at a read | Done | 12-08 to 12-09 |
| [T4](steps/T4-reuse.md) | The farm reused, the trace check faster | Done | 12-09 |
| [K10a, K10b](steps/K10a-discard.md) | Discard and write zeroes | Done | 12-10 |
| [K10c, K10d](steps/K10c-discarded-member.md) | The rebuild with a discarded member | Done | 12-10 to 12-11 |
| [K10e](steps/K10e-write-cost.md) | What a write costs | Done | 12-12 |
| [K10f](steps/K10f-interleave.md) | Chunks interleaved by stripes | Done | 12-13 |
| [K10g](steps/K10g-cost-tests.md) | Cost tests | Done | 12-13 |
| [T5](steps/T5-documentation.md) | The documentation | Done but for the slides | 12-13 to 12-15 |
| [K10h](steps/K10h-models.md) | The models of the protocols | Done | 12-16 to 12-17 |
| [K10i, A and B](steps/K10i-review-fixes.md) | The fixes of the reviews: the plan, the flush at a resume, a fresh chunk | Under way | 12-17 to 12-18 |
| [K10i, C to E](steps/K10i-pin-marks.md) | Pin marks, a table read only, a failed pass | Done | 12-19 |
| [K10i, the enumeration](steps/K10i-fault-enumeration.md) | The enumeration of faults | Done | 12-21 |
| [K10i, the sync and the format](steps/K10i-sync-and-format.md) | The protocol and the format finished, every open finding | The protocol done in the models but for 164, 91 and 171, which go with the gaps; the format after the limits | 12-22 to 12-26 |
| [K10i, the open findings](steps/K10i-open-findings.md) | Research beside the step, in a tree of its own: what is left of 91, the witness of a loss, the format, the pairs of faults | Written, to be read before the gaps | 12-25 |
| [K10i, the gaps of the models](steps/K10i-model-gaps.md) | A place spoiled as it was written with the rest of 91, a write back in its steps, memory that ends, a chunk of two sectors | To come |  |
| [K10i, the limits](steps/K10i-limits.md) | Every limit accepted so far, looked at again on the protocol of now, before the format | To come |  |
| [K10i, the matrix of faults](steps/K10i-fault-matrix.md) | Every single fault and pair of faults in the models, before the driver | To come |  |
| [K10i, more faults](steps/K10i-enumeration-more.md) | Faults in the recovery, and under load | To come |  |
| [K10j](steps/K10j-reliability-levels.md) | The levels of reliability, in the models and the driver | To come |  |
| [B1](steps/B1-baseline.md) | The first baseline | To come |  |
| [B2](steps/B2-fault-bench.md) | A bench of faults on the emulated drive, the driver beside md RAID, dm-integrity, btrfs, ZFS and bcachefs | To come |  |
| [K11](steps/K11-scrub.md) | The scrub | To come |  |
| [T6](steps/T6-test-gaps.md) | The gaps of the tests | To come |  |
| [K12](steps/K12-refactoring.md) | The refactoring | To come |  |
| [T7](steps/T7-site.md) | The site of the documentation | To come |  |

Beside the steps: [what was settled for the correction stage, and the order](steps/00-correction-stage.md), [the outside
reviews](steps/outside-reviews.md), [what is postponed](POSTPONED.md), [the traps, and how to check things](TRAPS.md).

## How it is kept

- A file for each step, `steps/<number>-<name>.md`, in the same commit as the work of the step. The form of a new one is below.
- **A file of a step done is not rewritten.** What turns out wrong later is added at its end, with the day.
- The files up to K10i were cut on 2026-12-20 out of one file, word for word, so they have no common form, name things as they
  were named on the day, and may contradict a later file. `[local]` marks what is left out.
- Nothing of the machines, of people or of anything outside this repository: that goes into `LOCAL.md`, which git does not track.
- `tools/check-docs.py` checks the links here, not the names of tests and functions: those are of the day.

```
# K99. Its name

State, branch, commits.

## Agreed          what, why, the bounds, the options turned down; the questions and the user's answers, with the day
## Expected        the time, the runs, what it should find; written before the work
## What came of it as it went: results, decisions made on the way, holes found; links to D.., findings
## Runs            each with its name and what it showed
## Looking back    expected against real; what to do otherwise; the traps, copied to TRAPS.md
```
