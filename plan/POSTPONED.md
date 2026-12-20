# Postponed

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

**Postponed**

- **A read with a sector across two segments of its bio is not tested** (the item of `dma_alignment` in `TODO.md`,
  section Device Mapper integration): postponed by the user on 2026-11-30. The options: an emulated NVMe in the VM
  and a read into a buffer 4 bytes into a page, or `dma_alignment` raised to 511 in `dcorr_io_hints`, a change of
  behaviour. The value 3 of NVMe is from memory, not checked against the sources of v7.2.
- **Test runs on several VMs**, asked by the user on 2026-11-11, postponed and outside any stage. One pytest
  cannot run tests in parallel in one VM (fixed device names, module unload, kmemleak, fault injection, one
  kernel log), so several VMs, each with its kernel, log and `vdb`, the files split between them. Host: Ryzen 5
  7500F, 12 threads, 30 GiB; about 3 VMs of 6 GiB, a full run in 8 to 10 minutes. Open: how many and how big,
  copies of the overlay or `create` per VM, the split (by file, by `--durations`, a queue), one report with the
  exit code and `debug_locks` of each.
