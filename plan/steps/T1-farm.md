# T1. Faster tests: the farm

Done: `7e6db2a`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- T1 faster tests, the user's choice of 2026-12-03, after K6 and before K7 (an hour of code took 10+ hours of tests):
  1) --durations=30 in every run, saved with the log; 2) --ff and --maxfail when rerunning after a fix; 3) two VMs at
  once, ordinary and smallest pools in parallel: the second on the other machine ([local]
  [local]), or both
  there; deploy/vm.sh already takes CORRDM_VM_DIR, CORRDM_SSH_PORT and CORRDM_TEST_DISK_DIR; 4) later, if the
  durations show it: CACHE_AGE_MS as a read only module parameter, short in the tests (about 40 waits of 5 s);
  5) to agree with the user: tiers of runs (touched files and not-slow on ordinary per step, smallest when waits,
  pools or write paths change, full runs at large steps). Not touched: the debug kernel, pytest-xdist.
  T1 state (2026-12-04, the user's decisions): no tier "during a step"; before the commit of a step not-slow on both
  pools; at [full] steps everything on both; after a fix the failed tests first. Built deploy/farm.py: a farm of VMs
  (hosts in farm.hosts at the top of the repo, ignored by git: local 3 VMs and [local] 3 VMs, 4 CPUs 6G each), overlays of the flattened
  image, a test at a time to the next free VM, both pools, rebuild when a VM's pools run out, reset after a hang,
  logs and durations.json; vm.sh run (pytest with no reinit), CORRDM_GUEST_USER, SSH ControlMaster (1 s to 0.45 s
  per ssh). CACHE_AGE_MS dropped: the tests already age 1 s. fio shortening: decide after the durations. Docs en/ru
  DEPLOY "The farm", TESTS. Not committed yet.
  First full farm run (one test per session): 481+1 and 446+36, 35 min (was ~1:50 in a row), lockdep on everywhere;
  about 4 s of overhead per test. The user's choices then: crash points 30 (561 s of 600 on a farm VM), batches of
  short tests of a file up to 30 s in one session (--farm-report in conftest: JSON per phase, a start mark in the
  kernel log, dmesg -C at the start), one commit for all of T1. Hang probe checked (a temporary test that sleeps:
  hang recorded with its kernel log, the test after it queued again and passed). Found: the main VM lacked
  log_buf_len=16M (provisioned before it; added by grubby, a reset by kill -9 lost the first try), so a sysrq dump
  pushed the start of the log out; a KASAN slab-use-after-free in drm_atomic_helper_wait_for_vblanks at boot on 1 of 6
  VMs turned lockdep off: vm.sh now starts QEMU with -vga none; a session refused (exit 2) is queued again after a reset.
  Batched full run: 26:19 (was 35:20), all passed, lockdep on. The long cache test (353 s): bisected on farm VMs, K2 38 s,
  K3a 319 s (regions of 116 slots in the 16 MiB groups of the tests, 2 metadata blocks, jobs of a block one at a time),
  parity +10%. The user's choice: WRITE_DELAY_MS 100, and an item in TODO_OPTIMIZATION (write back and flushes).
  Full farm run before the commit: 23:32, 481+1 and 446+36, lockdep on; the cache test 46 s and 33 s. TESTS.md said
  463 tests since K6a: now 482. Committed as 7e6db2a on 2026-12-05 at the user's word. Next: K7.
