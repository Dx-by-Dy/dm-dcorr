# The plan of the work

What we agreed to do, in which order, and what came of it. It is kept to look back at: what was planned and what it took,
the options turned down, the runs, the traps. What is true of the driver today is in [docs/en](../docs/en/ARCHITECTURE.md): the
decisions in [DECISIONS.md](../docs/en/DECISIONS.md), the errors in [FINDINGS.md](../docs/en/FINDINGS.md), the open problems and the
stages in [TODO.md](../docs/en/TODO.md). The plan links there and does not say it again.

## Now

- **Under way:** [the protocol and the format finished](steps/K10i-sync-and-format.md), every open finding with them, branch `sync-and-format`; then towards the first baseline. The order of the sync, D54, in `model/` since 2026-12-21, not in the driver; its read backs weighed again on 2026-12-22: blind to a write the drive keeps in its cache, which the device of the models now does, so one copy of the bitmap lost and the other torn is open again (37, 80, 81); 76 a limit by D49. The log, D55, in `model/` since 2026-12-21, not in the driver; 89 a limit. What a refused flush drops (53, 74), D56, in `model/` since 2026-12-22, not in the driver. A check of availability in the slice since 2026-12-22 found 91 to 93 and 83 again, one lost write and a crash; the research from sources done the same day (nothing can be checked at a write; a lost write is found at a read by a witness written apart); 94 found once the device kept a lost write in its cache. The outside reviewer's answer to question 8 (a shared page, too dear as a whole) taken in parts: the bitmap of written chunks published by its rule, D57, in `model/` since 2026-12-22, six places a block. **The night of 2026-12-22 to 23**, branch `night-lost-metadata` from `3607f0b`, four commits without review; NIGHT REPORT
in [the file of the step](steps/K10i-sync-and-format.md#night-report-the-night-of-2026-12-22-to-23): a lying flush as one fault
(`de81526`, 96 to 98, 96 giving wrong data: the publication of the bitmap of written chunks under the one flush before the ack;
a split under two flushes closes it in a copy), the misdirected write in four models (`74b0a79`, one new finding, 99, wrong
data: a block of entries taken at its other copy; a header closes it in a copy), D58, a cancel in two writes with FUA
(`136dfa5`, `KnownWrittenUnreadLost` closed), and D59, the generations of the entries in the slice (`f1b85b2`, last, to be
taken or left: 76 no longer silent; 83, 91 to 94 not closed; 100 found in its first design). 94 weighed: a question of the
contract. After the night: the cost of D59 counted again (the table two generations a block, too large for the header at groups of 4 GiB), two flushes in a row against 96 not taken; D59 against a write torn by sectors: 101, the generation in the header only, so a generation in every sector (56 chunks a block, 0.4% of the slots; 36 MiB of RAM per TiB for the table), and the table given the least generation of the sectors of a copy (`2ce54a4` and the commit after it). Three levels of reliability decided (D60): the split of 96 for `strict` only, the table settled again at the end of K10i, the levels before the baseline (K10j). For the user: D59, the header of 99, the contract of 94. Then the format (34, 40), the driver, the local findings.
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
