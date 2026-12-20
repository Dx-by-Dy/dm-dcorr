# K10e. What a write costs

Done: `44e6eb5`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K10e what a write costs in bytes below, the user's choice of 2026-12-10, after K10d3 and before T5; present the plan
  first. Why here: another path of the write back would change the model checked whole before K12, and what K12
  refactors, and the scrub is better written over the final path (D35). Only bytes and requests of the lower device,
  counted in the VM of today on the debug kernel; speed is for B1. First writes and rewrites in a row, then small random
  ones, at 30 + 2 and 4 + 2, D = 0 and D = m, groups of 1 GiB and of 32 MiB. Counted on paper for a write in a row at 30 + 2:
  about 5 and 6 times the data with 1 GiB; with 32 MiB the deltas of a whole group fit the parity pool (about 256 stripes, 512
  entries of 1024), so about 1.2 at a first write and a little over 2 at a rewrite, without the stripe cache, which
  would save the read of the old data. Also, from the log of the writes below: how far apart a data member and the parities of
  its stripe are written, in ms and in bytes written between them, by age and at a flush, for the item of SSDs in
  TODO_OPTIMIZATION.md. Then the user decides: the default size of a group, the stripe cache (D35) or not;
  if it is built, it comes before K11, its model first.
  STARTED 2026-12-12, the user's choices: the script reusable and extensible, committed (tools/write-cost.py:
  setup/run/report/stop, configurations K+M/GROUP/D, workloads one/seq/rand/seq-fsync, --seq-mib 2048,
  --random-mib 256, --fsync-mib 16); a VM of its own on this host, ~/vms/corrdm-cost, port 2226, 4 CPUs, 4G, test
  disk 8G on the SSD of the host (not /dev/shm: 16G there, 8G taken by the farm and the development VM, RAM tight
  with the farm running); first measurements, nothing to decide before them. Traps: trace-cmd prints "Hit Ctrl^C"
  only to a terminal, awaited by tracefs instead; a run cut short leaves dcorr-cost, which reinit does not remove;
  harness.py needs the module loaded at import (checks of the classifier on the host with a copy, POOLS = None);
  virtio-blk has no FUA, so FUA shows as flushes. one, 30+2/1G/0: 4 KiB costs 68 KiB in 21 writes and 10 flushes
  (data, 2 parities, 3+3 metadata blocks, 2+2 bitmap of written chunks, 2+2 log), reads 392 KiB (3 metadata areas
  in two copies, 2 reads of 4 KiB of data, to look at); the trace equals /sys/block/vdb/stat. First matrix DONE (2026-12-12, e9d0e92 + the script before the udev fix, 3.45 h, 178 GiB written and 710 GiB read
  on the SSD; ~/.cache/dcorr-cost/2026-12-12-first/). x = written below / user: seq 3.1 everywhere except 30+2/32M
  (1.58 first, 1.56 rewrite, 1.22 seq-fsync, 1.73 at D=m); rand 4K first 11-15, rewrite 10-12. Seq: every chunk is a
  RMW with m parity writes (parity = m x data), as a region is one column: a write in a row fills no stripe; only
  30+2/32M coalesces some in the parity pool (region 240 chunks). Rand: metadata 5.4x data (1371 MiB per 256), log
  1.4-3.4x, bitmap 1.5-3.6x at a first write, ~4 flushes per write. D=m: writes the same, reads explode (catch-up
  new_parity_full reads the whole stripe; 30+2/1G/m rand-rewrite 1.67M metadata_loads, 210 GiB read, 26 min).
  Distances member -> last parity: D=0 seq median 20-140 ms / 4-5 MiB, rand 1.5-2 s / 10-12 MiB; D=m rand 4-12 s /
  20-30 MiB; nearly always a flush between. Open: 30+2/32M/m seq ~5000 members with no parity after them; 30+2/32M/0
  seq-fsync cheaper than seq-first; udev hypothesis unchecked. Reported to the user, waiting for the decisions.
  Short runs (/tmp/k10e/short-*): with udev stopped the 8 KiB of data reads are gone (udev it was; the matrix needs no
  rerun); the members with no parity after them have a parity of their stripe written 1-4 ms BEFORE them (a catch-up
  issues parity first), not lost; seq-fsync cheaper reproduces: barriers (532 syncs per 2 GiB) write the pool out early.
  DECIDED 2026-12-12 (the user): D45, the logical order of chunks interleaved by stripes in interleave units of u
  chunks, the physical layout of D31 untouched; u my choice (tuned at the optimization with the other parameters);
  the plan: K10e commits the tool, the numbers and D45 as docs only; K10f D45 in the driver, the farm, the matrix again;
  then the user decides the stripe cache and the default size of a group. All devices reformatted: the field is
  mandatory, no 0 = old order. The user asked: (a) regions as multiples of u, or a region = u, for locality of data and
  metadata; (b) the bitmaps gathered on the device so that a local write touches one place of flags. Answered:
  (a) units INSIDE regions, counted from the region start, u = 128 (a multiple of 64: a unit never crosses a region
  nor a metadata block, a unit written whole is one street), the last unit of a region R mod u, u >= R = whole region
  (band order); a region = u rejected (band 116 MiB, or R = 128 with metadata copies 0.5 MiB apart); (b) the bitmaps
  are in RAM, only their writes cost; no place near a stripe exists (a stripe spans the group); log items (lazy clear,
  bit per band, implicit log from leading copies, external device) into TODO_OPTIMIZATION, choices of stage 2.
  The user asked whether the baseline should come earlier, the place left to me: D46, the choices of the format move
  from stage 4 into stage 2 with the requirements that change the format, after B1; stage 4 changes no format unless
  the baseline asks. K10e COMMITTED as 44e6eb5 (tool, DEPLOY section, numbers in TODO_OPTIMIZATION, D45, D46, glossary
  term Interleave unit, ECC note, TODO stages). NEXT: K10f, D45 in the driver.
