# The plan of the work

What we agreed to do, in which order, and what came of it. It is kept to look back at: what was planned and what it took,
the options turned down, the runs, the traps. What is true of the driver today is in [docs/en](../docs/en/ARCHITECTURE.md): the
decisions in [DECISIONS.md](../docs/en/DECISIONS.md), the errors in [FINDINGS.md](../docs/en/FINDINGS.md), the open problems and the
stages in [TODO.md](../docs/en/TODO.md). The plan links there and does not say it again.

## Now

- **Under way:** [the protocol and the format finished](steps/K10i-sync-and-format.md), every open finding with them, branch `sync-and-format`, at `df2b073` since 2026-12-22 (the night branch `night-lost-metadata` fast-forwarded into it); then towards the first baseline. In `model/`, none in the driver yet: the order of the sync, D54 (its read backs blind, so dropped); the log, D55; kept entries, D56; the bitmap of written chunks published, D57, six places a block; a cancel in two writes with FUA, D58; the generations of the entries, D59, in the slice only, a generation in every sector of a block of entries (56 chunks a block) and their table published with the bitmap, so 76 fails a read instead of passing in silence. The device of the models keeps a lost write in its cache for reads, a flush may lie once (one fault of its batch), a lost write may land elsewhere (misdirected), a write of a copy of the entries may tear by sectors. Decided, not built: three levels of reliability, D60, the table of the defences a draft to settle again at the end of K10i. Findings to 101; open in the models: 83, 91 to 94 (94 a question of the contract, for the user), 96 a limit below `strict`, 97 and 98 (fixes not tried), 99 in the model of the copies (the identity of the copy in every sector, as D59 has it, tried in a copy only). The night and the day after it: [the night report](steps/K10i-sync-and-format.md#night-report-the-night-of-2026-12-22-to-23) and "After the night" below it. Next, at the user's word: what is left of the open findings, then the format (34, 40, the six places, D59), the driver, the local findings.
- **After it:** [faults in the recovery and under load](steps/K10i-enumeration-more.md), then [the levels of reliability](steps/K10j-reliability-levels.md) (D60), then the [first baseline](steps/B1-baseline.md), before K11.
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
| [K10i, the sync and the format](steps/K10i-sync-and-format.md) | The protocol and the format finished, every open finding | Under way |  |
| [K10i, more faults](steps/K10i-enumeration-more.md) | Faults in the recovery, and under load | To come |  |
| [K10j](steps/K10j-reliability-levels.md) | The levels of reliability, in the models and the driver | To come |  |
| [B1](steps/B1-baseline.md) | The first baseline | To come |  |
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
