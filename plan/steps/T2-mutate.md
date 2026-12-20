# T2. Mutations of the driver on the farm

Done: `2ea060c`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- T2 `deploy/farm.py mutate`, the user's choice of 2026-12-05, after the commit of K7b and before K8, a small commit
  of its own: the positive controls on the farm. Takes patch files and a list of tests; applies each patch to the
  snapshot of the tree, not to the working tree; boots the VMs once and only rebuilds between mutations; prints a
  table mutation -> failed tests (and hangs), saved in the run; such runs neither write durations.json nor move
  runs/latest. Docs en/ru DEPLOY (The farm), CLAUDE.md "Checking" may name it. Why: the mutations of K7b went by an
  outside script (/tmp/k7b-mut/run.py) that edited src/ for each farm run, so src/ could not be touched meanwhile;
  each mutation booted all VMs again (1.5-3 min of overhead for 1-2 min of tests); the failed durations went into
  durations.json; runs/latest pointed at a mutation, so `run --failed` would have rerun its failures.
  Committed as 2ea060c (2026-12-05), CLAUDE.md "Checking" names it: `mutate [-p POOLS] [-m EXPR] PATCHES|DIRS... [-t TESTS...]`, a mutant per patch
  in mutants/ of the farm (patch -p1 on the snapshot, rsynced to every host); queues by key (pools, mutant), Run and
  Mutate share the code; a VM boots once with the snapshot, then syncs a mutant and only rebuilds; a mutant that does
  not build or load, after a reset too, is `unbuilt`; a VM takes a key only if it has more sessions than VMs building
  for it, else waits (the first version built a mutant on 4 VMs for 2 sessions). Runs in runs/DATE-mutate, no
  durations, latest untouched (checked by sha1 and readlink). Check: 4 patches on test_log.py, both pools: no-set and
  no-eager caught, clear-busy NOT CAUGHT (as expected on test_log.py), broken-build unbuilt, exit 1, 355 s.
