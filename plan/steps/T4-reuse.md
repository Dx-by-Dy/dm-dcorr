# T4. The farm reused, the trace check faster

Done: `712fb5c`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- T4 (the user's choice of 2026-12-09, after the commit of K9c3, before the full run of K9): a flag of
  `deploy/farm.py` (run, mutate, trace) to take the VMs a run with `--keep` left running without booting them again:
  sync the tree and rebuild the driver (`sync` + `reinit`) instead of `reset`, saving the ~4 minutes of start; lockdep
  at the end then is no check from a fresh boot, so the runs before a commit and the full runs keep booting afresh.
  Rule in CLAUDE.md since 2026-12-09: short checks through `deploy/vm.sh test`, a series of farm runs with `--keep`,
  `deploy/farm.py stop` at the end.
  T4 state (2026-12-09, the user's choice: T4 whole in one commit, with the speed-up of the trace check): farm.py
  --reuse (run, mutate, trace): Vm.boot skips reset when lockdep_on() (ssh works and debug_locks 1), notes "reused",
  summary marks "reused: not booted by this run"; tlc.py: run_tlc(interp=) -> tlx -interp for projections (1.59 s ->
  0.72 s each), check_trace runs the distinct projections in a ThreadPoolExecutor of JOBS (--jobs, default cores),
  prints in stripe order; farm passes --jobs=cores//TRACE_CHECKS (3). Verdicts equal: 102 traces of
  20261209-124215-trace passed, 5 refused at the same lines (120827 577, 002947 561/304, 003457 274/344); the
  300-projection trace 715 s -> 45 s, the 107 in 101 s; own traces 9 s -> 6 s. Farm: trace --keep 20261209-130907
  346 s (was 922 s), start 2:49; trace --reuse --keep 20261209-131507 255 s, start 1:21, no reset, all marked reused;
  stop, then run --reuse of one test 20261209-132011: reset on all six, as without the flag. Not tested: a running VM
  with lockdep off under --reuse (reset by the same branch). CLAUDE.md farm rule updated with --reuse.
