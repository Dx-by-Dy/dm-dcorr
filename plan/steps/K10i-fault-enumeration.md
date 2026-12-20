# K10i, the enumeration of faults

Under way, branch `fault-enumeration`.

## Now

2026-12-20. Nothing of the step committed yet. Written: the engine, the checker of completeness, the docs, findings 74 and 75
(preliminary). The run of the night, 14 hours, was not whole: 89 of its 954 parts out of time or diverged; the reasons are fixed, and those
parts run again since 16:20 (258 parts as they are cut now).

Left, in this order:

1. The checker on the three runs together (`20261220-014503`, `20261220-160149`, the one of 16:20) says whole.
2. The controls: the driver before `e0ad959` gives 45, 66 and 70 again; 54 is out of the bounds, as it needs a write while a flush waits.
3. The wrong reads sorted once more, 74 and 75 looked at again, the results into TESTS, the hours into DEPLOY.
4. The farm, not slow; the commit.

| | Expected | Real |
| --- | --- | --- |
| The whole volume on the farm | 13 hours, by its first parts | 14 hours, and not whole: the parts again |
| Runs of the driver | Not counted before | 288,128, and 345,957 losses of power |

## The log

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- PLAN OF THE ENUMERATION, AGREED 2026-12-19, branch `fault-enumeration` from e0ad959, commits without review as in models-cde; step 1 (the
  measurement, a scratch script in ~/.cache/dcorr-tla/enum, outside the tree) goes first, its results to the user before step 2. The drive asks an oracle at each request
  (a choice point); a run is a path of choices, the next runs go through the tree depth first, with at most 2 faults; the second fault is
  looked for in the run that had the first, not in the clean one. Alphabet: read refused / damaged; write refused, refused but
  landed, refused and torn, lost; flush refused keeping all, refused dropping sectors, lying. Crash: any sectors of the cache kept. Which
  sectors are dropped or kept is chosen at their first read after it (never read = no difference); the same medium, history and
  rest of the scenario after a crash = one run. Complete for a scenario IF it is deterministic given the choices: requests named by
  place and occurrence, not by arrival; a replay that differs is an error, not a pass. The tree goes to a log, a small checker of
  its own proves every node has all its children. NOT covered: orders of concurrent requests (the models), other scenarios, 3+ faults.
  Nondeterminism known: CACHE_AGE_MS 1000 (worker), io_wq and the metadata wq (WQ_UNBOUND). Judged by D49: one fault + crash = nothing
  acknowledged lost, two = no silent wrong data; known findings expected, and each must be met. Controls: the driver before e0ad959 (45, 54,
  66, 70 found again), the mutants of the batch, the checker given a log with a branch cut out.
  AGREED 2026-12-19, more than one stripe: chunk C, the neighbour of A in its region (the next stripe, the same metadata block, street, blocks of
  the bitmap and the log); "write C" joins the operations of the single faults (819 sequences up to 3, not 584); 3 or 4 of the 10 scenarios
  of pairs on two stripes (A C F; A F C F; C, discard A, F); defer_parity in 1 or 2 scenarios of pairs, a second pass of singles if cheap; a
  whole stripe written in one scenario, singles only. Stripes of two groups left out.
  THE BOUNDS ARE WRITTEN DOWN (the user, 2026-12-19): a section of the docs with the enumeration, a table: what is covered, what is not, why,
  and what else covers it (a model, a test, nothing = a dark place). To go in: the orders of requests within an epoch; the moment of a next operation
  against the background part of a sync (found by the measurement: a restart without a pause has the resync run, with one it has not);
  an older version of a sector landing when the cache holds two; torn writes; stripes of two groups; the pools; faults outside the
  alphabet; 3+ faults; sequences over 3; concurrent operations from above; runs whose trace the projection refuses.
  STEP 1 DONE 2026-12-20, NOT IN THE TREE (script and results in ~/.cache/dcorr-tla/enum: test_measure.py, go.sh, results.jsonl, ana2.py, ana3.py), ordinary
  pools. Determinism: 23 of 24 groups of 20 repeats the same requests and data in each epoch (only the arrival within an epoch differs); the
  24th is a restart without a pause (the moment of the restart must be a choice). 503 single faults run twice each: all repeated. 28 requests
  a scenario (median of 584; max 102), 2.15 s a run, 1.25 of it the reset (remove 0.3, copy of the medium 0.27, create 0.4).
  With 2/4/3 outcomes for a read/write/flush: 48 000 single faults on the 584 sequences, 28.6 h of one VM, with chunk C about 1.4 times; pairs 3 400 to
  16 000 a scenario (my guess was 2 800). Loss of power: 10 to 19 points a scenario, 36 to 88 states by 4 KiB block, at most 64 at a point; by
  sector up to 2e7 at a point: torn blocks one at a time only.
  FOUND, to be 74 when step 2 is committed: one refused flush that drops the data AND both parities of a write (all the cache) leaves the chunk a
  read error for good (also after a good flush, a reload, a loss of power), until it is written again, though the old data, acknowledged before, is
  still on the medium. D51 refuses it (the trailing copy does not count), the next sync then writes the trailing copy over. Never silent.
  The models drop ONE item at a refused flush, so they cannot see it: a hole of their bounds. Idea, not decided: after a refused flush read the
  fresh chunks back before the next sync (a rare path).
  STEP 2 AGREED 2026-12-20, TO RUN OVERNIGHT: the enumerator, the check of the reads by the history, the check of completeness, the bounds in the docs in
  the same commit. Volumes: single faults on all 819 sequences up to 3; a loss of power after a fault on the sequences up to 2 and the 10
  scenarios of the pairs; pairs on the 10 scenarios without a loss of power. Torn blocks one at a time. Nothing fixed on the way.
  STEP 2 WRITTEN, NOT COMMITTED (2026-12-20, 02:00): tests/enumeration.py (the engine, a worker per device), tests/enumerate_faults.py (the volumes, not
  collected with the tests, named by hand), tests/test_enumeration.py (6 tests, passed in the VM), tools/check-enumeration.py (completeness and
  the sum of wrong reads), conftest: slow(seconds=...). RUNNING since 01:45: farm run 20261220-014503, 954 parts, about 13 hours by its first
  parts (singles, then pairs, then deferred, then losses); then: tools/check-enumeration.py on its directory, sort what is
  SILENT into the known findings and the new, the controls (the driver before e0ad959 by farm mutate), farm not slow, docs, commit.
  DOCS WRITTEN, not committed: TESTS (the section "The enumeration of faults" with its bounds, 665 tests), glossary, README, DEPLOY. LEFT: FINDINGS (74 and
  what the night gives, a row for the new way), the results into TESTS, the count of hours in DEPLOY, farm not slow, commit.
  FARM RUN 20261220-014503 ENDED 15:49 (14 h): 865 of 954 parts passed, NOT WHOLE: 34 out of time, 15 hung (lose() did not look at the clock),
  40 diverged. Why they diverged: of two faults one kept the other from happening (the run is that of the one alone), and in WS F a read in the
  background moves between epochs. Fixed in the tree (uncommitted): records "only", "drift", "e"; parts of a job; the checker joins several runs
  and knows the promised volumes. Trial run 20261220-160149 (good
  but for WS F, fixed after it). RUNNING since 16:20: the parts in /tmp/rerun.txt, output /tmp/farm-rerun.txt, --keep (farm.py stop at the end). Then
  tools/check-enumeration.py on 20261220-014503, 20261220-160149 and the new run together, which must say whole.
  Control ready: ~/.cache/dcorr-tla/enum/controls/before-the-batch.patch (the driver before e0ad959), for farm.py mutate.
  SORTED SO FAR (one fault, no loss): silent only where a suspend of a RELOAD fails to write (a write not flushed yet is lost, the suspend and
  the next flush say nothing): to be 75, against D49 point 1, the decision is the user's; errors only from a refused flush that drops all (74).
  One fault + loss: 36 (also the first copy of the bitmap lost in the ack window: zeros, or the old data after a discard), 46, 60, lying flush;
  a lost write of the leading copy and a crash in that pass: EIO of flushed data, to check against the findings, perhaps 76.
  Pairs: with no dropping flush silent only data + its metadata lost, or both copies of the bitmap (known limits); with a dropping
  flush silent by the cause of 60 (the trailing copy old after the ack), not of 74, which alone gives errors only.
  WRITTEN, PRELIMINARY (2026-12-20, uncommitted): 74, 75 in FINDINGS with the counts (75), two items in TODO, REQUIREMENTS (also 45, 54, 66, stale
  since e0ad959). To look at again once the enumeration is whole.
  SEEN SO FAR: 74 (above); a write refused once at the suspend of a reload loses the chunk, by decision (DECISIONS, "a suspend cannot fail"),
  though the next table would have written it: to be told to the user. 60 with a crash and lying flushes found again, as they should.
  Steps: 1 measure (requests a scenario, determinism, seconds a run); 2 the oracle, the enumeration, the checker; 3 single faults, scenarios all
  sequences up to 3 operations; 4 singles with a loss of power; 5 pairs on about 10 chosen scenarios; 6 findings, docs. Faults found are
  collected, not fixed on the way. Our guess, not measured: 30 requests, 75 singles, 2800 pairs a scenario, 2 s a run. docs/ru still behind (D52, D53 too).
