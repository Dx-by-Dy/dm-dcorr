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

Added on 2026-12-25 (the user): compare the numbers with RAID too, and set those of the driver against the price of the protocol alone, which says how far an optimisation can go.

- RAID: md RAID 6, and RAID 5 for one parity, over partitions of the one drive, with dm-integrity under each image and without, as [RESEARCH](../../docs/en/RESEARCH.md#comparison-of-the-ways-on-one-drive) lists them; and with its journal or its write-intent bitmap told apart, as without a journal it has the write hole the driver closes. The same loads as the others: small rewrites at random under one flush, 1, 32 and 512 of them, and long writes in a row. Beside each number what it protects from, as RAID over several drives is another thing.
- Two floors for the driver, both measured with no driver ([RESEARCH](../../docs/en/RESEARCH.md#the-price-of-a-rewrite-in-one-batch-measured-2026-12-24)): the data alone with a flush, and the protocol, D68 at both levels. What the driver takes above the second is its own, and what lies between the two is the format and the order.
- The programs: `price8.c` (the level `strict`), `price7.c` (below it), `price9.c` (the data alone) and their scripts for the HDD, in `~/.cache/dcorr-tla/price-r4`: not to be removed with the rest there. On the HDD the data alone is not measured by itself yet (`hdd9.sh`, seven minutes, with sudo).
