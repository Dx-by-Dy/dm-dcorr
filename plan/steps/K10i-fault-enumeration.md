# K10i, the enumeration of faults

Done 2026-12-21, branch `fault-enumeration`, committed for the review of the user.

What it does and its bounds: [TESTS.md](../../docs/en/TESTS.md#the-enumeration-of-faults).

## Now

2026-12-21. Nothing of the step committed yet. Written: the engine, the checker of completeness, the docs, findings 74 and 75
(preliminary). The run of the night, 14 hours, was not whole: 89 of its 954 parts out of time or diverged; run again cut finer (258 parts,
242 passed), the rest again in `20261220-204936` (53 parts, 27 done, then stopped: 16 of 16 failed only out of time, as my cuts were guesses and
the farm gave each part 15 minutes). `deploy/farm.py --timeout` gives a run more; the long parts got 45 minutes in `20261220-214858` (59 tests, 54
passed). Of the 5 left, 2 out of time again (`WA WC F`, cut finer by count: a part p of n is the parts p, p + n, ... of a multiple of n, so only
those covering the failed one are run again), 3 diverged on one run each, the error of the engine below; again in the last run.

Found on the way, in the tools and not in the driver: the checker compared the runs of one worker with the records of another, whose
checksums have another salt, and so missed what was there (fixed; controls: 69 of 69 records cut out or changed found); and in the write of a whole
stripe two flushes drop 16 blocks each, 2^16 choices each, which no cutting of the parts helps. Agreed with the user: there only the choices with
up to three blocks unlike all the others, 1394 a flush, the rest written down as dark in TESTS. Then the engine took the choice of the whole stripe
with every data chunk kept as diverged: the driver then reads no parity, so the choice names blocks the run does not read, and a single fault
whose requests before it moved to another epoch was taken as drifted only with every block read (fixed, with a test that fails on the engine
before). Neither goes into FINDINGS: errors of the tools that hid nothing, false alarms only.

2026-12-21, night. Of the 9 again (`20261221-002533`) 8 passed; the pair of both flushes dropping in `WA WC F` was out of time, 11 blocks open,
so under the bound too (464 of 2048 choices; told to the user as my decision, a dark place in TESTS). The checker over all runs found three more
errors of the engine, fixed, each with a test that fails on the engine or the checker before:
- the bound over the blocks of two flushes compared the requests until the last of them, though what was kept at the first changes what the
  driver sends before the second: 34 runs taken as diverged (a false alarm);
- a run that did not read a block it decided was written down and not gone on with, and the checker passed it: 28 cases of blocks never tried, in
  7 shards of pairs, where a read with a fault of D9 keeps the driver from reading it once kept (a gap of the tool, nothing of the driver hidden by
  what was tried since; the shards are run again);
- the losses of a run were given to a part by the name of the run, which differs between workers that read the blocks of one epoch in another
  order: 2 runs of `WB L` without losses (a gap of the tool; the checker now looks by the cases taken, and finds them tried).
Not in FINDINGS either: they hid no error of the driver, as the shards are run again before the step ends.

The weight of a pass (asked by the user 2026-12-21): a test of a part passes when it ends in time with no run diverged, and says nothing of
being whole; that is the checker over all records, and the controls. Of the errors of the tools, all but one were loud (false alarms, or found by
the checker); the one silent was shared by the engine and the checker. Agreed: (1) controls on the driver, wider; (3) an enumeration with no
shortcuts as a reference; (4) what the enumeration takes on trust, written down. Not done, by the user: mutations of the engine (they test what
we thought of), an outside review of the engine (its errors are too particular).

PLAN OF THE NIGHT 2026-12-21, agreed; decisions on the way are mine, written into a report here, section "Report of the night 2026-12-21";
nothing of `src/` changes, mutations are patches only; if something is not done by the morning, no commit, nothing cut, what is left written:

1. Farm: the run of `/tmp/rerun9.txt` (26 tests, `/tmp/farm-rerun9.txt`). Host meanwhile: (4) a section in TESTS on what is taken on trust: the
   alphabet of the emulated drive, the history after `model/Contract.tla`, the names of the requests (place and occurrence).
2. Host: the checker on all the runs (`20261220-014503`, `20261220-160149`, `20261220-161741`, `20261220-204936`, `20261220-214858`,
   `20261221-002533`, and the run of rerun9) says whole; what is missing run again alone, the decision written down.
3. Farm: (1) controls. First the driver before `e0ad959` (`~/.cache/dcorr-tla/enum/controls/before-the-batch.patch`, the ids in
   `/tmp/control.txt`): 45, 66, 70 again. Then 6 new mutations, patches made outside `src/` of the tree: data failing its CRC given up
   without a rebuild (`read.c`); no flush below between data and metadata (`sync.c`); no flush between the leading and the trailing copy
   (`metadata_trail.c`); a rebuild from a parity not checked by its CRC (`parity.c`/`rebuild.c`); a failed flush below not given up, the flush
   from above lying (`dm-dcorr.c`); a refused write below not remembered (`writeback.c`). Each on the same set of parts, about 40 minutes of
   the farm, chosen by the durations of the full run (single faults of sequences up to 2 operations, losses after a fault of some short
   ones). Caught: new wrong reads or errors against the driver of today on the same parts (time outs do not count). Not caught: a gap of the
   enumeration, into FINDINGS, not fixed in the night.
   Host meanwhile: (3) a mode of the engine with no shortcuts: every case of every block decided at the drop or the loss, not at its first
   read, and no states of a loss joined; small scenarios (single faults and losses of `WA F`, `WA WB F`, `WA F WA F`; pairs of `WA F`); the
   sets of results of the reads must be those of the ordinary enumeration; control: the ordinary one broken in one place differs. A slow test
   in `test_enumeration.py`. A difference on today's engine is an error of the engine: looked into, written down, parts run again.
   Also: the wrong reads sorted once more, 74 and 75 looked at again.
4. Farm: the reference and its control. Host: the hours into DEPLOY, results into TESTS, this file.
5. `deploy/farm.py stop`, `run -m "not slow"` from fresh boots, `tools/check-docs.py`, the commit in `fault-enumeration` (no push), plan/README
   and the memory, the report to the user.

### Report of the night 2026-12-21

- 01:40. (4) written: TESTS, "What the enumeration takes on trust".
- (3) the reference is not a test of fixed time, as the losses after a fault of `WA F` alone take tens of minutes of workers: it is parts of the
  farm in `enumerate_faults.py` (`test_without_shortcuts_*`: single faults of `WA F`, `WA WB F`, `DA F`, `WA F WA F`; losses after a fault of `WA`
  and `WA F`; pairs of `WA F`), the engine with `eager` (`Bench(eager=True)`, worker argument `eager`): every open block decided at the drop or
  the loss, no states of a loss joined, no bound, no reads of the next table reused. The checker keeps those enumerations apart and compares the
  reads, of the runs by their faults and after the losses by scenario. Its control: `~/.cache/dcorr-tla/enum/controls/reference/
  states-joined-without-promises.patch`, the ordinary enumeration joining the states of a loss by the drive alone, run through `mutate` on the
  losses of `WA` and `WA F`; the checker on that run and the reference must find reads that differ.
- My error in the counts: `enumerate_faults.py` is not among the tests (its name), so cutting it changes no count: 671 tests, 629 not slow.
- (1) the mutations, `~/.cache/dcorr-tla/enum/controls/mutations/`: m1 data failing its CRC given up (`read.c`); m2 no flush after the
  bitmap of written chunks (`sync.c`); m3 the flush from above acknowledged though the flush below failed (`sync.c`); m4 the rebuilt data not
  checked by its CRC (`rebuild.c`); m5 a refused data write of a write back forgotten (`writeback.c`); m6 the trailing CRC taken for a fresh
  chunk (`read.c`, D51). Changed from the plan: m6 instead of the flush between the copies in `metadata_trail.c`, closer to what the faults
  reach. The set, `/tmp/mutation-tests.txt`, 69 parts: losses after a fault of `WA`, `WA F`, `DA F`, `WA S`, `WB F`, and the single faults of
  parts 9, 10, 13 to 17, 22, 40 (the sequences up to 2 operations among them); about 30 minutes of the farm each. Compared by `/tmp/mutcmp.py`
  with the last passing logs of the same parts.
- 01:43. `20261221-012001`: the 14 pairs passed on the engine fixed (the pair of both flushes dropping in 873 s); of the tests of the engine one
  failed, my test of the losses: its two jobs ended with the same `done` line, which the checker takes for the second copy of a report, so the
  second job was lost, also in the control before, which so proved nothing. Fixed (a part each); the control again, through `mutate` with
  `~/.cache/dcorr-tla/enum/controls/engine/losses-by-name.patch`.
- The checker printed only the first 50 missing, so the check of 01:20 showed me 50 of 575: the whole list (`/tmp/check-all.py`) has 62 left
  after the pairs again: the same gap of a block not read in pairs of `WB F DA F` (shard 1) and `WC DA F` (shard 7), and in `WS F` 48 single faults
  only diverged in the night run and 6 not tried. Their cause, a fifth error of the engine: the first faults went to a shard by their place in the
  list of requests of the run without a fault, and in `WS F` some runs read D0 to D5 again in the background and some not (6 of 214 points
  differ between workers), which shifts the places: a fault fell in another shard in each worker, and some in none. Now by the name of the
  fault (`part_of`), test `test_the_shards_of_the_first_fault_are_the_same_in_every_worker`, its control
  `~/.cache/dcorr-tla/enum/controls/engine/shards-by-index.patch`. A gap of the tool; `WS F` single faults again, all 24 shards, and the pairs
  of `WB F DA F` 1 and `WC DA F` 7. The other enumerations: the checker finds them whole, so no fault fell between the shards there.
- 02:10. The reference, `20261221-014333`, 64 passed (with the engine tests, the test of the losses fixed passing), 8337 s of tests. Compared:
  the single faults of `WA F`, `WA WB F`, `DA F` and the losses of `WA` and `WA F` read the same, but for one thing: reads after a restart of the
  host only ordinary. Not a gap: with nothing cached and nothing open a restart of the host is tried as the loss of power (rule of `lose`), and
  with no shortcuts nothing is open, so the reference read the same as a loss of power, judged alike (`ram_lost` and `power_lost` differ only
  for a read after a second loss, which the recovery has not). The checker compares the reads after a loss whatever went. My mistake: `WA F WA F`
  has four operations, so no ordinary enumeration of its single faults; now `WA F WA` (3).
- 02:45. `20261221-021010`, 85 tests: `WS F` 9 and 18 out of time, the rest passed. With the shards by name the flushes that drop fell in other
  shards, so every `LONG_*` was set again where they fall now (computed from the counts of the runs; the losses of `DA WC` and `WC DA`, near
  the time of a test in every shard, two pieces each); the undividable pair of `WA WC F` took 873 s once the bound compared the requests until
  the first block decided otherwise, so the 3 hours went, and the command keeps `--timeout 2700`. Again: `WS F` 9 and 18 in 3 pieces; the pairs
  whose first fault fell in other shards, `WB F DA F` 33 and `WC DA F` 34, to close the gap of the block not read there.
- The reference of the pairs of `WA F`: one read only ordinary, after the loss that ends a run, of D9 and both parities dropped and blocks of
  the metadata kept at the second refused flush. Not a gap: the ordinary enumeration keeps a block open over the loss of the whole cache and lets
  it land when read (`lose_cache` makes it flushed), as at any loss of power; the reference decided it at the drop, so it went with the cache.
  The comparison now counts as missing only what the reference read and the ordinary did not (the shortcuts lose nothing); the other way is
  shown (`MORE`). A state the ordinary one reaches so is within the threat model (any version of a block may land at a loss of power).
- 03:05. `20261221-024315`: `WS F` 9 and 18 in pieces and the reference of `WA F WA` passed; `WS F` whole. The list of the control on the driver
  before `e0ad959` (`/tmp/control.txt`) was made for the shards by place: now the single faults of parts 15, 16, 148, 149, 157, 158, every loss
  after a fault of `WA F WA F` (24) and every pair of `WA S WA F` (42), 72 tests, so that no shard matters. The comparison of a mutant
  (`/tmp/mutcmp.py`) names a wrong read by scenario, faults, moment of the loss, phase, chunk and what was read, against every log of today's
  driver of the same scenarios. The record of the reference of `WA F WA F` single faults stays out of the final check (my mistake above).
- 03:25. `20261221-025957`: the pairs `WB F DA F` 33 and `WC DA F` 34 passed. **The checker over all the runs says whole** (the 11 runs from
  `20261220-014503` to `20261221-025957`, the reference of `WA F WA F` left out): 1025 enumerations, 444,925 runs, 582,434 losses of power,
  13,404 runs done again, 1668 of faults that exclude each other, 9151 drifted; the reference read nothing the ordinary one did not (one
  read the other way, the pair of two dropping flushes of `WA F`, above). The kinds of wrong reads are the same 591 as before the gaps were
  closed, so the gaps of the tool hid no kind of wrong read of the driver: the sorting of 2026-12-20 stands.
- Controls of the engine, `20261221-032128-mutate`: the old pairing of the losses fails only
  `test_the_losses_of_a_run_count_whatever_the_order_its_blocks_were_read` ("no losses tried"), the old shards only
  `test_the_shards_of_the_first_fault_are_the_same_in_every_worker` (faults of the writes not tried). 2 of 2 caught.
- 03:40. The control of the reference (states joined by the drive alone) was not caught: the reads after a loss were compared as one set
  a scenario, where a read missing at one place is found at another. Compared now by the faults of the run and the epoch of the loss (not
  the moment: the order of the requests of an epoch differs between workers), through the names of the states (unique to a worker), the
  reads alone (the judgment races with the acknowledgement of a flush from above, `ACK_SECONDS`, seen at `flush#1 lies`). So compared, the
  good ordinary enumeration lacks a read of the reference: **a sixth error of the engine, a gap of its model of the drive**: a block kept at a
  refused flush and not read since is still in the cache, and a loss of power may tear it; the engine made it durable at the loss (`lose_power`
  marked the open blocks flushed), so never tore it. Reads `new0/old` after `flush#1 drops` in `WA` and `WA F`. Fixed in `lose_power`, test
  `test_a_block_kept_at_a_refused_flush_may_be_torn_by_a_loss_of_power`, its control `controls/engine/kept-not-torn.patch`. Only the losses
  after a dropping flush can meet it (a loss enumeration has one fault), 8% of the losses of the night run: redone by
  `test_again_a_loss_after_a_dropping_flush` (126 tests, `only` of the engine: the first faults of one outcome). The new control of the
  reference: `controls/reference/no-tear-at-the-first-read.patch` (the ordinary one offers no tear at the first read). Whether it hid a wrong
  read of the driver: the redo says; FINDINGS if it did.
- 04:00. The control on the driver before `e0ad959`, `20261221-034148-mutate`, compared by kind of request and fault (the old driver sends
  fewer flushes, so the numbers of the requests differ; compared by number, renumbered behaviour looked new): **66 caught** (single faults
  of `WA S`, `WA L`, `WA S F`, `WA L F`, `F WA L` and with `RA`: a flush that drops, the old data read without an error, also with no loss),
  **45 caught** (losses after a refused flush in `WA F WA F`: a read error after the loss, which today's driver does not give); **70 not
  yet**: no kind new in the pairs of `WA S WA F` among the parts done, and part 33 was out of time with 2 runs left. Shard 33 of `WA S WA F`
  now in 2 pieces, run again on the old driver with the mutations. Two parts out of time on the old driver: it sends other requests.
- 07:35. The redo, `20261221-044124`: 140 of 140 passed, but 2.8 hours, not the half hour I guessed (the decisions after a drop each have
  their losses, and every test starts its benches). **Whole over the 12 runs** (the reference of `WA F WA F` left out): 1025 enumerations,
  464,650 runs, 711,672 losses of power; the reference reads nothing the ordinary one lacks; the kinds of wrong reads the same 591, so the
  sixth error hid no wrong read of the driver either: none of the six goes into FINDINGS (errors of the tool that hid nothing). Late
  against the plan by about 3 hours: the mutations of the driver are left for the morning, so no commit by the morning.
- 08:05. Second round of controls, `20261221-073203-mutate`: `kept-not-torn` fails only its test; `no-tear-at-the-first-read` fails three
  tests of the engine; and the checker, on each of them with the reference: 2 reads missing (the gap of the night) and 111. The first
  control of the reference (states joined by the drive alone) stays not caught: written down as a limit in TESTS. The driver before
  `e0ad959` and the six mutations run from 08:05 (`/tmp/farm-mutations.txt`), about 3.5 hours.
- 12:51. `20261221-075909-mutate`, 4.9 hours (not 3.5), 497 tests; compared with every log of today's driver of the same scenarios
  (`/tmp/mutcmp.py`, by kind of request and fault, phase, chunk and what was read):
  - m1 (CRC failing data given up): caught, 219 wrong reads of 79 kinds today's driver has not, as garbage read in `WA S WA F`;
  - m2 (no flush after the bitmap of written chunks): caught, 192 of 21 kinds (errors and old data after a loss in `DA F`, `WB F`);
  - m3 (the flush from above acknowledged though the flush below failed): caught, 69 of 18 kinds;
  - m4 (a rebuild not checked by its CRC): caught, 15 of 2 kinds (`WA S WA F`, a lost write and a refused one);
  - m5 (a refused write back forgotten): caught, 8 of 3 kinds (old data after a loss in `WA`, `WA F`);
  - **m6 (the trailing CRC taken for a fresh chunk, `read.c`): not caught.** D51 covers a read in the window between the flush from above
    acknowledged and the trailing copies (out of the bounds: an operation from above while the tail of a sync runs), and after a refused
    flush (74), which the set reaches: there the mutant still reads an error, a CRC mismatch in both copies, not understood yet. Not in
    FINDINGS until understood: out of the bounds, or a gap.
  - the driver before `e0ad959`: 66 again (`WA S`, `WA L`); 70 not reproduced: its silent read with no loss shows in neither driver in the
    pairs of `WA S WA F`, so its sequence is not among them (the pairs are of the nine chosen only).
  The farm stopped. Left: m6 understood; the run not slow from fresh boots; the commit.
- 14:40, by day with the user. m6 understood, not a gap: my choice of parts for it was wrong, by the errors of 74 at the end, which come
  after the sync wrote the trailing copies with the new CRC, so both copies refuse the data before whatever `read.c` does. The read in
  the window of D51 within the bounds is a read right after a flush that drops: `WA F RA`, `WA S RA`, `WA L RA` (single faults, parts
  131, 149, 158). Run there (`20261221-140906-mutate`), the mutant reads `old` at the read where today's driver reads an error or `new0`,
  but the contract (`model/Contract.tla`, the choice of 2026-12-16) allows the value before a write the drive lost until a flush from
  above is acknowledged: D51 is stricter than the contract. The window where the mutant breaks the contract (a read after the flush
  from above is acknowledged, before the trailing copies) is out of the bounds. Control: `test_lost_writes.py` and `test_fresh.py`
  on the mutant (`20261221-143014-mutate`): caught by both cases of `test_lost_data_of_a_rewrite_is_rebuilt_at_once` (on the
  ordinary pools; it is `normal_pools`). Into TESTS; not into FINDINGS (no error).
- The run not slow before the commit dropped, by the rule of CLAUDE.md (the user's question): `src/` has not changed since `e0ad959`;
  `conftest.py` changes only the limit of the tests marked slow; the 14 tests of `test_enumeration.py` passed on the last code in
  `20261221-044124`, every part of `enumerate_faults.py` in the runs the check calls whole. Left: the docs checked, the commit.
- 14:55. `tools/check-docs.py --no-mermaid`: the 3 known problems of `docs/ru` only. Committed in `fault-enumeration`, no push.

| | Expected | Real |
| --- | --- | --- |
| The whole volume on the farm | 13 hours, by its first parts | 14 hours, and not whole: the parts again; whole after 12 runs, 134 hours of the VMs in all, about 15 hours for one run of the cut of 2026-12-21 |
| Runs of the driver | Not counted before | 288,128, and 345,957 losses of power, in the first night; whole: 464,650 and 711,672 |
| Errors of the engine and the checker | None planned for | 6 of the engine (two false alarms, four gaps of the tool, the last of its model of the drive), 1 of the checker, all hiding nothing of the driver |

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
- 2026-12-21: merged into `dev-correction` by the user's word (a fast forward to `aadb00a`); the branch deleted.
