# K10j. The levels of reliability

To come, after [the faults in the recovery and under load](K10i-enumeration-more.md) and before [the first baseline](B1-baseline.md),
so that the baseline measures each level. Decided by the user on 2026-12-22: [D60](../../docs/en/DECISIONS.md#d60-three-levels-of-reliability-over-one-format-above-a-floor-of-guarantees).

## Agreed

On 2026-12-22, the user's answers to the draft of the table of D60:

1. Three levels, `strict`, `balanced` and `optimize`; `balanced` the name of the one by default, not `default`, which would lie
   once the default changes.
2. A floor: no level gives wrong data without an error with one fault and crashes ("the minimal guarantees must be").
3. What `optimize` leaves off of D55 point 1 and D56: left as in the draft for now; the table is settled again at the end of K10i,
   with what the rest of K10i adds to it.
4. The D of each level, and how a level and `defer_parity` given at once combine: to be seen, too early to say.
5. Every level checked: the slice whole for each, the farm for each; not a fearful cost of the development, the user's word.
6. The table of generations of D59 published at every level in every sync that wrote entries, at `optimize` too, where the draft had it only
   with a change of a bit: D61 takes the CRC before out of force by it (the user, 2026-12-23).
7. At `strict` only (the user, 2026-12-23): what was written since the last good flush read back after the first flush of a sync, against a cache lost with
   nothing told ([D63](../../docs/en/DECISIONS.md#d63-the-publication-read-back-after-its-flush-before-the-ack), point 2); and the pair written in turn, a flush for each copy, against a lie of the flush
   of an emulated FUA (114), unless [the matrix](K10i-fault-matrix.md) finds a way with no flush more. Both run in copies of the slice. The publication is
   read back at every level. Since 2026-12-24 the pairs of all that is written to stripes at rest have there one flush after each copy, and the data one before the parities ([D68](../../docs/en/DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), `Split` in the models).

The work, its plan presented first:

- the table of D60 settled: every defence of K10i by what it guards against and what it costs, measured where it can be;
- the levels in the models, as constants, with the known faults each level gives up; `tools/tlc.py` checking each level;
- the levels in the driver, with the defences of D54 to D59 as they go in: how a level is given (an argument of the table and a
  message, as `defer_parity`), what a change of level at run time does, the status telling it;
- the tests of each level on the farm, and the requirements telling what each level gives.

## The checks of the guarantees, with the driver (the user, 2026-12-22)

`balanced` and `optimize` leave some defences off. In their place not the defence, but a check now and then that the drive keeps what
the level takes for granted; past a threshold the driver advises `strict`. `strict` has the same checks, for the statistics.

| What is seen | What it tells | Seen where |
| --- | --- | --- |
| At a resume, a copy of the entries below the table (D59), or another block older than what was published after its flush | a write acknowledged and flushed is not there: a lost write, or a flush that lied | the driver, after a crash |
| The same after a clean suspend and a loss of power | the same, with no crash to blame | the driver |
| A canary gone after a flush | the cache lost while the host runs | the driver, one write and one read a check |
| A read that fails its CRC and passes when read again | the path or the drive's memory, not the medium | the driver |
| The errors of the link, the power cycles of the drive against the boots of the host | a bad cable, a drive that restarts | SMART, so a program beside the driver |

What it must not promise:

- A lie of a flush does not show while the drive has power, as its cache answers the reads (D54): only after a loss of power. So a count
  of zero is no proof that the drive is honest.
- It tells after the fact. The floor of D60 holds at every level all the same, and what a level gives up is still given up the first time.
- The advice is `strict` only where `strict` helps, as against a lie (96, 114; 98 is closed at every level since 2026-12-24). For a bad cable or a drive that restarts it is the cable,
  the power or the drive; which level helps against which is taken from the matrix.

Counters in `dmsetup status`, a line in the kernel log and an event once at the threshold; the driver never changes the level by itself.
The rate of the checks and the thresholds are open: the cost is measured at the baseline. Each check has a test with a drive that
does what it looks for, on the emulated drive, and one with an honest drive, where it stays silent, also after an ordinary crash.

## Open questions

- Whether a level changes at run time or only with a new table.
- Whether the defences of a lie of a flush hold their ground at all, as a drive that ignores a flush may ignore the next one too
  (the user, 2026-12-22): what `strict` promises is to be written so that it does not promise more.

## Expected

Not estimated yet: depends on how much of D54 to D59 is in the driver by then.

## How `optimize` is to be chosen, and whether it is needed (the user, 2026-12-25; only planned, nothing measured for it)

Each step of a mechanism taken out by itself, and two things asked of it: what breaks without it, and what it costs on a drive.

1. **What breaks.** Every step has its mutation, with the question it breaks and the faults the configuration needs for it. From these a table by step: a crash alone, one fault, two; and wrong data with no error, a read error, a protection lost, or only a wait. A step with no mutation gets one first.
2. **What it costs.** With no driver, by a program that sends the writes of the order, as for the price of D68: the whole order less one step, and the data alone with one step more, as two steps may share a flush and then neither costs anything by itself. For 1, 32 and 512 rewrites under a flush, with one parity and two, on the NVMe drive and the HDD, all in turn in every round. The program is written, `price10.c` in `~/.cache/dcorr-tla/price-r4`, not used but for a trial of six seconds.
3. **Together**: rule, what breaks without it, what it costs. A step may leave `optimize` only if it saves time that is worth having and guards against no more than the floor of D60 allows.

The steps with a cost on the drive before the ack:

| Step | What it guards against, by the table of D60 | May it go |
| --- | --- | --- |
| The flush between the pairs and the data | a crash alone | no |
| The second copy of a pair | one fault | no |
| The pairs read back | one fault, the cache lost | no |
| The publication, its flush | a crash alone, as it takes the CRC before out of force | no |
| Two of its three places; its read back | one fault | no |
| The log: a wait for both copies of the bit, at the first write to a stripe clean in it | a protection lost, one fault | yes; with a drive that writes both at once it may save nothing |
| The parity before the ack, deferred in place of it | the protection of the stripe until the catch-up | yes, `defer_parity` does it already |

**What it looks like now**, reasoned: under the floor `optimize` can leave off almost nothing on the drive beside what `defer_parity` leaves off at any level. Then either there are two levels, `strict` and `balanced`, and that parameter; or the floor is lower at `optimize`, a read error or a protection lost after one fault allowed there, wrong data without an error never. The user decides once the table is there.

Open: whether the kept entries (D56), which cost memory and not time on the drive, belong to the same choice; and whether a level nobody would choose is worth its runs of the models and of the farm.
