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

The work, its plan presented first:

- the table of D60 settled: every defence of K10i by what it guards against and what it costs, measured where it can be;
- the levels in the models, as constants, with the known faults each level gives up; `tools/tlc.py` checking each level;
- the levels in the driver, with the defences of D54 to D59 as they go in: how a level is given (an argument of the table and a
  message, as `defer_parity`), what a change of level at run time does, the status telling it;
- the tests of each level on the farm, and the requirements telling what each level gives.

## Open questions

- Whether a level changes at run time or only with a new table.
- Whether the defences of a lie of a flush hold their ground at all, as a drive that ignores a flush may ignore the next one too
  (the user, 2026-12-22): what `strict` promises is to be written so that it does not promise more.

## Expected

Not estimated yet: depends on how much of D54 to D59 is in the driver by then.
