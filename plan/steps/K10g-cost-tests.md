# K10g. Cost tests

Done: `6944c1e`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K10g STARTED 2026-12-13, the user's answers: (1) cost tests in a file of their own, tests/test_cost.py, to run
  apart; (2) the expectations in a file, compared by the mean deviation, not a fixed tolerance; a mode `clear` of
  write-cost.py whose runs, of clean versions only (a committed tree), go into the statistics of the deviation;
  (3) the stripe cache taken out of the order, its question after more measurements; (4) all of K10g now, before T5.
  User 2026-12-13 more: move the 3 cost-only tests of test_parity into test_cost (yes); mode named clean, the file in
  git; a cut for a version that improves (done as: a row out of its series is not recorded, `accept --reason` starts
  a new series); D=m in a row only pinned by a test, its fix into TODO_OPTIMIZATION (yes).
  K10g STATE (not committed): harness.py Places/Cost/BioTrace (block_bio_queue on the lower dm device, own tracefs
  instance), write-cost.py uses harness.Places/request_flags, window of m+1 members, load in rows, write-cost.json
  (paper of D45 at D=0, K10g at D=m: 1 + ceil(k/(D+1))*m/k), clean/accept, comparison in run/report (checked offline
  on the K10f results: the 4+2 anomaly flagged, accept starts a series). tests/test_cost.py 9 tests (3 moved), vm.sh
  test both pools pass (smallest: 1 passed 8 skipped). Mutations /tmp/k10g-mutants (sync-extra-flush, log-always,
  gather-unbounded, parity-each-street, defer-one-less, whole-parity-read) on the farm, log /tmp/k10g-mutate.log.
  Docs: TESTS (618 / 577 / 58 skipped, section test_cost), README 618, D47 (point 3 by mean deviation, In the code,
  In force), glossary Clean run, DEPLOY (clean/accept/window), TODO (Testing item removed, stripe cache waits),
  TODO_OPTIMIZATION (D=m item). Mutations: 20261213-173902-mutate + 20261213-175825-mutate (parity-each-street remade with
  cache_peek_jobs, the first hung; whole-parity-read caught nothing, replaced by deferred-member-read), every test
  caught, table in TESTS. Short write-cost run /tmp/k10g-cost-check OK (no warnings, window, comparison). Farm run
  20261213-180804 test_cost + test_parity: 28+1 skipped, 16+13 skipped, lockdep on. COMMITTED as `6944c1e` on
  2026-12-13. The first clean run (`write-cost.py clean`, log /tmp/k10g-clean.log) started at once, about 3.5 h;

- K10g, the user's choice of 2026-12-13, after K10f, as early as can be, its own commit (not in K10f): D47, written
  with K10f in DECISIONS (Chosen; to be done in K10g), glossary terms Cost test and Benchmark (ARCHITECTURE), items in
  TODO.md Testing. Born of the 4+2 gather bug of K10f, which the model, tests, traces and farm all passed. The user:
  "a benchmark is only a measurement; a benchmark with the answers checked is a cost test". Two parts:
  (1) cost tests of the mechanisms there are, exact, by counters or /sys/block stat of the lower device, each with
  its positive control: read-modify-write of a chunk (1 + m reads, 1 + m writes), deltas of many writes gathered
  in one write of each parity (exists: test_the_deltas_of_many_writes_go_into_one_write_of_each_parity), a write
  in a row of k x u chunks (exists since K10f: test_a_write_in_a_row_gathers_the_deltas_of_whole_stripes), a
  deferred write (one lower write of data), the metadata and the log of a street (FUA writes per street, one log
  bit per first write back to a clean stripe), D = m catch-up reads; first list them against what exists in
  test_parity/test_defer/test_streets/test_log, and present the list before writing; maybe a file of their own
  (test_cost.py?) - ask.
  (3) tools/write-cost.py takes the cost counted on paper per configuration and workload (a file next to it, or
  given by the step) and report prints counted vs paper, marking a difference over a tolerance (20%?); a difference
  is a question for the step, not a failure. The paper of K10e/D45 as the first expectations (30+2 ~1.3, 4+2 ~1.55,
  with the stripe cache ~1.1). Also into write-cost.py (review 3 of 2026-12-13): the shortest window in bytes and in
  time of the trace of the lower device that holds m + 1 distinct members of a stripe, parity included.
  (2) DECIDED 2026-12-13 as D47 point 4: no fixed short count; a step with a count on paper compares it with
  write-cost on the configurations the paper covers before its commit, the whole matrix at [full] steps; what the
  comparison finds becomes a cost test. Placed in TODO.md: (4) the patches of the positive controls of the driver kept in the repo, run together at full
  runs, T6; (5) actions of the model reached by the traces, tlc.py --trace, T6; (6) the counts of the docs checked by
  check-docs.py, item already in TODO.md Documentation, T5.
  docs/ru to catch up at T5: D47, the two glossary terms, the three TODO items.
