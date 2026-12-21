# K10i, the protocol and the format finished

To come, right after the [enumeration of faults](K10i-fault-enumeration.md).

## Agreed

2026-12-20, the user: every open finding is closed now, also those that change the format, with the same sync. A change of the format costs
nothing before the release. So the protocol and the format are finished, what is left is checked to be local, and the work goes on to
the first baseline, as the speed of the driver is the one serious thing nobody knows.

Turned down the same day: the new order now and the versions in the format only after the first baseline (proposed by me, as the choice of the
format was put into stage 2 by D46). The versions are weighed now, beside the orders, on equal terms.

The 17 findings open on that day, sorted by reading the documents, not on the models:

| What the fix changes | Findings |
| --- | --- |
| The format | 34 (the CRC is linear), 40 (the short last group) |
| The order of the sync, or the format by versions | 36, 37, 49, 60 |
| The sync and a refused flush, the protocol | 39, 51, 52, 53, 74 |
| Neither: local | 35, 44, 46, 47, 48, 75 |

## The steps, proposed

1. Krioukov et al., "Parity Lost and Parity Regained", FAST 2008
   ([USENIX](https://www.usenix.org/legacy/events/fast08/tech/krioukov.html)), read whole, not by its abstract, and put into RESEARCH.md. Agreed
   on 2026-12-20. They checked the protection of real RAID systems with a model checker, one error at a time, and found holes in every scheme;
   theirs that stands them joins checksums, the identity of a block and a version mirrored beside the parity. To find there: which errors
   they took, whether a crash is among them, how the version is kept and what it costs, and which of our findings they had.
2. On paper, three candidates on equal terms, what each closes, its flushes and writes (D47):
   - a new order of the sync;
   - versions in the blocks of the metadata and of the bitmaps;
   - **a copy of the version of each data member beside the parity** (the user, 2026-12-20: to be weighed for certain), alone or with either of the
     two. The idea: the parity slot says which version of each member it encodes, so data the drive kept old is told from the new by a place
     written apart from it. To answer: what it gives where the parity is deferred (D39) or still in RAM at the crash, as the version then comes no
     sooner than the parity; what it does beside the two CRC copies and the log; its room in the metadata of a parity slot.

   Beside it the latency of two and of four flushes in a row on an NVMe drive and on an HDD, without the driver.
3. The user's choice, the models, the outside review of it.
4. The format in one change: what the choice of 3 needs, 34, 40.
5. The driver: the sync, then the local ones. The enumeration of faults again, whole.
6. Checked that what is left open changes neither the format nor the protocol.

## Questions

None. Answered by the user on 2026-12-20:

- The choices of the format made for speed (the place of the trailing copies, the unit of the log, the interleave unit, c and m by default,
  the size of a group) come after the first baseline, as D46 has it: they are the tuning of parameters and need its numbers.
- The first baseline (B1) comes before the scrub (K11), so before T6 and K12 too: what it shows is better known before the refactoring.
