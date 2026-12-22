# B1. The first baseline

To come, the start of stage 2.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- After the merge, the start of stage 2: B1 the benchmarks and a first baseline (the user, 2026-12-10). Present
  the plan first. benchmarks.py written anew: fio, results as JSON with the commit, the kernel, the format and the drive.
  Proposed: sequential and random reads and writes, first write and rewrite, 4 KiB and 1 MiB, queue depth 1 and 32, fsync
  after each write, a mixed load; the lower device alone, dm-integrity, btrfs DUP, the driver at 30 + 2 and 4 + 2, D = 0 and D = m, groups of
  1 GiB and 32 MiB; speed, latency p50 and p99, CPU, and the requests and bytes below for each byte above, which the VM
  measures rightly even where its speed does not. In the VM as always, on a non-debug kernel, the test disk on a real HDD
  and on the NVMe of the host. No thresholds: the budget of the cost stays for stage 3. The bytes below are known from K10e already.

Added on 2026-12-20: the user moves B1 before K11, so it no longer waits for the merge. Right after the protocol and the format are
finished ([K10i](K10i-sync-and-format.md)) and the faults in the recovery and under load; the tuning of the format comes after its numbers.

Added on 2026-12-22: [the levels of reliability](K10j-reliability-levels.md) (D60) come before it, so the baseline measures
`strict`, `balanced` and `optimize`.
