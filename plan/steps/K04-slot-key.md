# K4. The cache keyed by the physical slot

Done: `ceaa02c`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K4 [full] the cache keyed by the physical slot; no parity yet, behaviour unchanged.

**Last run**

K4, not committed: `deploy/vm.sh check` clean; the ordinary build, all tests, slow included, from a fresh boot:
463 passed, `debug_locks` 1. Mutations of the conversion, each caught: the logical sector of a slot without its group
(5 failed, 1 error), the bit of the written bitmap without the group (2), a discard dropping one entry less (2), a
read taking the entries of the neighbouring slot (14). The `-s` build of the full run from a fresh boot: 443 passed, 20 skipped (the same 20 as in the runs before), 1:02:40, `debug_locks` 1, no devices left. Committed as `ceaa02c`.
Before: K3b, committed as `4698c89`: `deploy/vm.sh check` clean; `test_superblock.py` 122 passed. Mutations, each caught by the new
variants: the driver laying out with 32 columns (12), m = 0 in range (2), one block of dirty stripes (1), r × c
truncated (4). The full run of K3 on both builds, slow included, from fresh boots: 459 passed and 4 failed; 440 passed,
20 skipped and 3 failed with `-s`; `debug_locks` 1 on both. The failures were in the tests: `test_bitmap.py` kept its
own copy of the offset of the superblock CRC (152), now `SUPERBLOCK_CRC_OFFSET` and `superblock_crc` in
`harness.py`; `test_reads_and_jobs_in_flight_stay_under_the_limit` reached 233 in flight, as in groups of 16 MiB the
32 metadata areas cover 14.5 MiB and its 32 MiB of reads waited for their metadata, now on groups of 64 MiB (17
regions). Both pass on both builds; the three changed files rerun in full, slow included, from fresh boots: 158 passed; 157 passed and 1 skipped
with `-s`; `debug_locks` 1 on both. Before:
K3a committed as `3c683e1` (not slow, 380 and 360 + 20 skipped, `debug_locks` 1).

**K4 done: `ceaa02c`. K5 done: `49ff948`.** Last run 2026-12-03 on the final model, 12 cores: M1 4.19M states 15 s, M2 85.1M 317 s, S2 53.6M 230 s, Faults 32.9M 101 s, Live 8.38M 475 s, Sim 200,004 behaviours to depth 300 722 s, all passed; 11 of 11 mutations caught (failure-without-resync now expects NoGarbage: GetPar keeps the entries a stripe holds, so the stale delta shows first). Holes TLC found, all in D37: the failed clear (logStale), the set/clear churn (Clearable needs no dirty data), partial parity entries (found only by Sim; Lacking/CanGetPar/GetPar). Traps of TLC: `-simulate num=N` is per worker (tools/tlc.py shares it out), a simulation prints no "No error has been found" (passed = exit code 0), its progress lines are `Progress:` not `Progress(`; the count of states is the last `distinct states found`; /tmp is tmpfs, runs go to ~/.cache/dcorr-tla/runs; do not `pkill -f tlc2.TLC`, it kills the shell whose command line holds it. The user's choices for K5 of 2026-12-03: TLC on the host (`tools/tlc.py` fetches a pinned `tla2tools.jar` with its sha256 into a cache outside the tree); the model in `model/` with a `.cfg` per configuration; the order of the protocol written as a decision D37 "The protocol of parity and of the log", which K6 to K8 implement; one step, one commit. The plan as presented: one spec with small constants (k = 2, m = 1 and 2, two stripes, a few entries, one job), data as abstract values and parity a function of them, the stripe cache's paths chosen nondeterministically, a lower device with a volatile cache, a crash anywhere and the resync; invariants, liveness under fairness, deadlock by TLC; mutations of the model as the positive control; new terms Parity entry and Stripe cache. Added by the user on 2026-12-03 after the question of TLAPS (not now: weeks of proofs, brittle while the protocol changes, and it does not touch the gap between model and code): a configuration with more crashes and failures checked exhaustively, and a simulation mode of TLC over larger parameters (`Sim*.cfg`, `-simulate`), both in K5; trace validation in K6. Held back for later: an inductive invariant checked by TLC once the protocol settles after K8; TLAPS only for LogCovers, if ever. K3 done: K3a `3c683e1`, K3b `4698c89`. The user's choices for K4 of 2026-12-01: a new term
Slot number (the number of a slot on the device: group times the slots of a group plus its index in the group,
parity included), the key of the cache, of the tree of reads and of the settle queue; the APIs of the layout, the
metadata and the bitmap of written chunks all take slot numbers, a logical sector turned into a slot number once at
the entry (`dcorr_map`, the read path, discard), back to a logical sector only for the CRC of data and the messages;
messages about a chunk of data print both the logical sector and the sector of the lower device, so that a user
finds the place without the driver. Behaviour unchanged; no new tests, mutations of the conversion as the positive
control; [full] run at the end.
