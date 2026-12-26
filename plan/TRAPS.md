# Traps, and how to check things

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

**Traps**

- **The kernel of Fedora is built by GCC, so `make LLVM=1` fails** on flags only GCC knows: the context analysis
  runs Clang with `-fsyntax-only` over the commands of the GCC build (`tools/context-analysis.py`).
- **`context_unsafe()` inside `wait_event` does not silence the analysis**: read a guarded field there through an
  inline function marked `__context_unsafe`, as `cache_peek_*`.
- **`__guarded_by(&mc->lock)` on the fields of an area cannot work**: the analysis does not match `area->mc` to the
  `mc` a caller holds, so entries and areas are left unannotated.
- **A wait takes its lockdep map only once its spinlock is dropped**: a section takes the same spinlock, so the map
  taken under it makes a false cycle.
- **After its first report lockdep is off for the boot**: every control that should make lockdep report starts from
  `deploy/vm.sh reset`, and the next run of the suite refuses until then.
- **A control must go through the broken path**: `test_roundtrip` never reads the lower device, and a read in
  `dcorr_map` loads metadata only for a written chunk whose area is not in RAM (`test_data_is_right_after_its_region_was_dropped`).
- **`dmsetup remove` right after a load may find the device busy**: udev holds it for a moment; use `--retry`.
- **The metadata of a chunk may change only where a crash cannot need the old CRC**: zeroing the leading copy at a
  discard, while the bit is still set on the device, fails a chunk whose data matches the leading copy only
  (`test_a_write_after_a_discard_cut_anywhere_reads_zeros_or_new` would catch it). Once the clear is durable,
  anything goes.
- **`metadata_may_write` reads a filled sector again into RAM**: change entries in RAM only after it.
- **A claim not given back leaves a freed context in the list of the module**: the next constructor reads it,
  KASAN reports a slab-use-after-free in `dcorr_claim`, an oops follows and the test hangs (exit code 3); reset
  the VM after such a mutation. The report is in `serial.log`, not in the dmesg of the run.
- **`dm_table_device_name` gives major:minor** (`252:1`), not `dm-1`; the name of `dmsetup` needs
  `dm_copy_name_and_uuid`, which takes `_hash_lock`: never under a mutex of the driver that a destructor takes.
- **Writing C through a Python heredoc**: `\n` in a plain Python string becomes a real newline in the C source;
  `deploy/vm.sh check` would fail, so check the diff.
- **A trace of block bios stopped right after `fsync` returns may catch the tail of the sync** (the trailing
  metadata, the second copies of the bitmap) without the flush after it: `test_fsync_on_the_device_flushes` failed
  so about once in 15 runs of its file, on the code before the fixes too, until it waited 2 s, as the ext4 test does.
- **`RWF_DSYNC` on a block device is a FUA write and then an fsync** (`generic_write_sync` in
  `blkdev_write_iter`), so it cannot test FUA on its own. ext4 with a sleep longer than the age of the cache after
  its fsync does, in `test_durability.py`.
- **A freed entry comes back with its page unchanged**, at the head of the free list, so a test that rewrites the
  same chunk sees the old data in the page and hides a cache that ignores the mask. Write another chunk between.
- **`dm_accept_partial_bio(bio, 0)` makes DM resubmit the bio over and over**, until something changes; with the
  cache that is the write back by age, which then hides the bug. Check that a chunk is still dirty after a read.
- **`dm_map` must never wait for a lower bio of its own**: it stays on `current->bio_list` until `map` returns.
- **Never wait in a worker of `io_wq`** for a pool, a limit or a chunk: they run the completions, which
  frees those things. Waiting belongs in `dm_map` and in the worker of the cache. Never hold one element of a
  pool while waiting for another from the same pool.
- **The lower read lives in the per-bio data of its clone**, so `bio_endio` frees it: it must stay the last thing in
  `lower_read_complete`. Nothing guards this.
- **`bi_iter` is used up on completion**, so `saved_iter` must be taken first. The sector in the clone is absolute,
  use `dm_target_offset`.
- **In kernel v7.2 `include/linux/raid/pq.h` exports only `raid6_gen_syndrome`, `raid6_xor_syndrome`,
  `raid6_can_xor_syndrome`, `raid6_recov_2data`, `raid6_recov_datap`**: no tables of GF(2^8); XOR is `xor_gen` in
  `include/linux/raid/xor.h`.
- **PDFs fetched by the web tool come back as raw bytes.** Download the file to a new directory in `/tmp` and read it with
  `pdftotext -layout file.pdf -`; pages with formulas and figures with the Read tool and its `pages`, which needs `pdftoppm`; a scan
  with no text with `pdftoppm` and `tesseract`. All three are on the host since 2026-12-23 (`poppler-utils`, `tesseract`); elsewhere
  `mutool draw -F txt` reads the text.
- **`dm_resume` and `dm_postsuspend` are taken**: `device-mapper.h` declares `dm_resume`, so the hooks are
  `dm_target_resume` and `dm_target_postsuspend`.
- **Since kernel 6.x DM decides on flushes from `flush_supported` alone**: `dm_table_supports_flush` takes
  `num_flush_bios && flush_supported`, and gives the device `WRITE_CACHE | FUA`. A `REQ_PREFLUSH` bio with data
  reaches the target as an empty flush, then the data without the flag.
- **A flush from above completes before the trailing copies are written**, so a test that looks at or damages
  the lower device after a flush flushes twice (`BlockDevice.flush_settled`).
- **`dm-log-writes` logs a write only when a flush covers it**, or at once if FUA, and in the order writes
  complete. A crash point at a flush or FUA entry is real, but other writes may be in flight there, so only a
  mark right after an `fsync` gives a state with nothing in flight; the order of the leading copy and the data is
  checked by flags and position in the log, not by replays.
- **The salt is random**, so the crash tests format through `dm-log-writes`, and every replay starts from it.
- **`dm-dust`**: it fails reads of a bad block also when it was added with a count of writes to fail, so a failed
  metadata write of a partial write cannot be made with it; it takes an empty flush, of sector 0, for a write to
  block 0; tests read the lower device through the linear device under it. `dm-flakey` with `error_writes` fails
  all writes, flushes included, and lets reads through.
- **`dm-delay`** counts a bio in its statistics only once sent on after the delay; a delay of 0 passes a bio on at
  once, so reads can be slow and writes not.
- **Races between reads and write backs need `dm-delay`** under the driver, as in `test_cache.py`: the fio tests
  that compete for chunks no longer catch them.
- **Python buffers file writes**: `file.flush()` before `os.fsync`, or the fsync has nothing to write.
- **An exception in a load thread must fail the test**, or the test cycles over an idle device.
- **udev reads the start and the end of a device** when it is created and after each resume, which loads the
  areas of the first and the last region: tests that count loads, or need metadata out of RAM, use region 1.
- **An area read back into the pages it had** hides a missing fill from the other copy: cycle all areas through
  other regions first.
- **The rate limits are 10 messages in 5 s per place in the code** (of each device since `dev-fixes-2`): a test that waits for a
  message retries (`warned`), one that checks a message is missing sleeps past the interval first.
- **A result that holds alone may not hold in the whole file**: run the file too before calling a failure a
  fluke.
- **`kmemleak` misses a leaked context** and reports leaks scans late; check what can be seen directly
  (`/proc/vmallocinfo`, the rescuer threads). A leak left by a deliberate breakage shows in later tests of the
  same boot: reset after such breakages. A module unloaded with its target still registered oopses the next
  `dmsetup create`: reset the VM.
- **The tables of the cache are in `kmalloc`**, not vmalloc: `kvcalloc` of about 1.5 MiB succeeds there, so
  `/proc/vmallocinfo` shows nothing of a device; `test_nothing_leaks` counts the rescuers instead.
- **Not found: why KASAN missed a read of the lower read right after `bio_endio`**, though the access is
  instrumented. Ruled out: the per-cpu bio cache (only with `BLK_FEAT_POLL`). Still to look at: the first clone
  is embedded in `struct dm_io`, and freed bios may go to the reserve of the mempool of the bioset.
- **Check a zero against a positive control.** `dmesg` is cleared and overwritten, so read `serial.log`; `xfail`
  hides any exception, so read the real reasons with `--runxfail`.
- **A metadata block failed in both copies reloads its area at every access** (`area->failed`): a test that reads
  such chunks one sector at a time takes minutes and looks like a hang; read whole chunks (`unreadable_chunks`).
- **The serialization of jobs per metadata block is caught only by tracing the lower device**
  (`test_streets_sharing_a_metadata_block_go_one_at_a_time`): jobs per 512-byte sector passed 43 tests of streets,
  crash, cache, 4k and stress.
- **Sizes taken from the pools in MiB are 0 on the smallest pools** (a cache of 32 KiB): count in bytes or entries.
- **fio leaves its reads in flight when its time is up**, and they keep the device open after fio exits; on the
  smallest pools behind `dm-delay` that is about 20 s, longer than `dmsetup remove --retry`, and the device left
  behind fails every later test of the run with EBUSY. `wait_until_closed` before removing.
- **A full run on the smallest pools takes over an hour**: `CORRDM_TEST_TIMEOUT=7200`.
- **udev reads the first 2.5 MiB of a device** and some of its last MiB at a create and a resume: with regions of 116
  chunks (464 KiB of data) that is regions 0 to 5, so "region 1, which udev does not read" is gone; use
  `QUIET_REGION` / `quiet_region_sector` / `lower_mib_for_quiet_regions` in `harness.py`.
- **Up to groups of 128 MiB a column is one region**, so a short last group needs the room of a whole group: short
  groups exist only from 256 MiB (`SHORT_GROUP_MIB` in `test_superblock.py`).
- **Regions 30 and 31 of each group of 16 MiB hold parity**: count regions of data (`data_regions`,
  `data_region_sector`), or a search for n regions of data from region 0 never ends (it hung the run once).
- **The bitmap of dirty stripes takes `dirty_blocks` blocks**, L × R bits: 4 at c = 10 and 4 GiB, 11 at c = 3; the
  format only zeroes them, the log of K7 writes them.
- **A tail of 13 MiB holds a short group with 3 columns at 16 MiB** (L = 2, regions of 2.5 MiB): a test that needs an
  unused end with any c takes 7 MiB.
- **R = 116 is shorter than the limit of a street**: tests of long streets use groups of 64 MiB (R = 488)
  (`long_logged`, `FaultyStack(..., group_sectors)`).
- **`tools/tlc.py --memory` is a budget of tlx 0.3.0, not a limit** (2026-12-23): with `--memory 8g` it held 27 GB when the kernel killed it,
  on `CopiesNew.cfg` with 43 million states on the queue; `CopiesRestart.cfg`, with more states and a shorter queue, ended well. A verdict
  "error" with no counterexample may be that: look for `Out of memory` in `journalctl -k`. Run a large configuration alone, inside
  `systemd-run --user --scope -p MemoryMax=22G -p MemorySwapMax=0`, so that it dies by itself and takes nothing else with it. TLC keeps
  its states on the disk: `--checker tlc --memory 12g` checked 384 million of them in 98 min. Since the queue of 2026-12-23 the tool holds it itself:
  it measures the memory of each run, tells the checker three quarters of what the run has, and stops it alone over the whole.

- **An invariant left out of a configuration hides what it would find** (116, 2026-12-23): the copies of D61 never checked `Kept` where a refused flush drops
  both copies, as a limit of D56 breaks it at a reload. Where a limit breaks an invariant, ask it of what the limit does not touch (`KeptOld`), not of nothing.
- **A run that grows without end may be the rule, not the machine** (117, 2026-12-23): a mutation of the bitmaps passed 130 million states where the model
  has half a million, and was stopped by the limit of memory. The rule it met had a loop with no bound, which the faults of a model, a few at most, had hidden: no
  invariant asks that a sync ends. Look at which rule goes round before giving the run more room.
- **A limit of memory for each run, not for all of them together**: one that grows then takes no other with it (the same run took two lanes along).
- **A mutation says nothing on a configuration that breaks the same invariant without it** (118, 2026-12-23): `SyncCacheLostTwice.cfg` was made for a mutation, which was
  "caught" at once, and the fault of its own was seen only when the configuration was run alone. A new configuration first passes, then its mutation is run; and what is
  said to be checked is what has ended, not what is in the queue.
- **A new name in a module may be taken in one that extends it** (2026-12-23): `Fresh` of the slice was a constant of `SliceImage.tla`, whose four
  configurations did not parse any more, and nobody saw it, as they were in no queue. Run every configuration of the directory after a change, not those that
  come to mind.
- **A run cut short looks like a clean one** (2026-12-23): a lane of mutations was killed by its limit of memory, ended with the exit code 0 and "0 missed", and
  nine of its mutations had no result. Count what has a result, not what failed: `tools/tlc.py --status`. And a quick look first, `--limit 60`, the new
  configurations before all: 118 shows in 17 s.
- **A monitor whose far half outlives it goes blind** (2026-12-26): one monitor watched the runs on both hosts, over ssh, for 30 minutes at a time. At each end the half on the second machine stayed alive, as nothing was written to its closed link; there were six of them after three hours. Each noted what it read as told, and the one that was read passed over it. The journals of the queues, read through then, show no break that
  went untold, but one would have. So: what was told is kept by the end that is read, and only once printed; the far half ends with its link, by the end of its input; a monitor says once that it hears both hosts, as its silence says nothing else; and it is tried with a made-up failure that goes the whole way.
- **The words of a mutation are found once in the module**: a guard repeated in a second step makes them two. Give the guard a name, and mind the indent of the
  text put in: a disjunct that becomes a conjunct breaks the module elsewhere, and is "caught" for nothing.
- **Whole runs of a model that is wrong say nothing** (145 to 153, 2026-12-24): every configuration had passed, most of them whole, and nine errors were still there, three of them of the protocol. Four questions found them, two more came of the next two (154, 155), to be asked of every change of a model, before the long runs:
  1. *Which faults has each situation a configuration for?* Count it from the files: the level `strict` had none with a refused request, a restart or a second crash, the change of the table none with a lost write, a lie or damage, and the first one with a restart and a shared block broke in five seconds (148, 149, 151).
  2. *Which flush does the model make that the driver does not?* One too many makes durable what a first one that lied had left in the cache (146, 147, 153).
  3. *What does a step know that the driver does not?* A driver's step may look at the RAM and at what a read gives, never at `dev` or `vol` by themselves (146, 153).
  4. *What does RAM hold for settled that the device does not?* Asked as an invariant, over two chunks of one block (150, 152).
  5. *What does a step take out of force, and what gives the data then?* Asked of what is durable at every publication (`PublishedGiven`), it shows 154 at 692 states with no crash, where the question after a crash needs 8,819 (2026-12-24).
  6. *Does it ever come to an end?* No invariant sees a rule that waits for ever (`model/SyncLive.tla`). Its control has to leave the states finite: one that wrote the parity again and again, a generation more each time, never repeated a state, so the search had no end and the control was never caught (55,569,967 states, depth 1,030, 2026-12-25).
     A step that never goes is caught, one that goes for ever is not. And a control that has only ever been "not caught in its time" is none: list those with no verdict before the commit.
- **Take each condition of a model out, one at a time** (2026-12-24, `sweep.py` of the step): a rule that nothing misses has no control, or is not needed; the runs that pass do not tell which. Of 966 changes of the sync the small configurations missed some 600. Most only make the model do less, wait longer or try once more; for each of the
  others write down which question should break, on which faults together, and look whether any configuration has them: 154 was found so, by a change that needs a lost write, one parity, a flush and a crash, which none had. Measure the sweep first with the mutations known: they are its positive control.
- **A line of a model that nothing misses may be what a control stands on** (2026-12-25): the sweep takes one condition out with every rule in, and a control takes a rule out with every condition in. A line by which RAM forgot a CRC once a publication had taken it out of force went as needless, and it was, with the rule of 138; without the rule it alone
  showed the loss in the same table, and the control passed its configuration whole, 2,468,593 states. So once lines have gone from a model all its controls run whole, not for a minute; and what the line said is better asked as an invariant (`model/SyncKnown.tla`: RAM trusts only what is durable) than left to be seen by chance.
- **An arithmetic of four values gives the right value by chance** (155, 2026-12-24): two members rewritten from the same value to the same value change alike, the changes cancel in the XOR, and the parity from before both is right after both. Each writer in a small model gets values of its own; look at which sets of changes cancel, in Q too.
- **Ask of what a protocol gives up whether it had to** (159, 2026-12-25): every question was of the data and of the parity, none of a stripe that goes without parity, so a stripe given up for nothing passed for days in whole runs. The question is one line, and the first look with it found three ways to it. The first fix closed the way it was found by and left the two others: look for all the ways a question breaks before mending one.
- **What tlx reads the reference parser may refuse** (2026-12-24): `\cup UNION {...} \cup` with no brackets passed every run of a day, and TLC could not have loaded the module. After a change of a module: `java -cp ~/.cache/dcorr-tla/tla2tools-1.8.0.jar tla2sany.SANY MODULE.tla`, in `model/`; the modules of the traces need a trace beside them.

**How to check things**

- To repeat a test, do not call `deploy/vm.sh test` in a loop: each call is a full reinit (`make clean`, a build,
  1 GiB of zeros on `vdb`, format), about 2 minutes. Run `deploy/vm.sh reinit` once, then pytest in the VM:
  `deploy/vm.sh ssh 'cd ~/corrdm/tests && for i in $(seq 10); do sudo python3 -m pytest -q -p no:cacheprovider
  FILE 2>&1 | tail -1; done'`; the whole `test_durability.py` takes 15 s a run.
- An old commit in the VM: `deploy/vm.sh` syncs the tree it lies in (`REPO_DIR` is taken from its own path),
  so `git worktree add --detach <scratchpad>/wt <commit>` and `<scratchpad>/wt/deploy/vm.sh test <args>` run
  that commit; then `git worktree remove --force` it and `deploy/vm.sh reinit` from this tree.
- Deliberate breakage: `deploy/vm.sh sync; deploy/vm.sh ssh "cd ~/corrdm/src && sed -i '...' file.c"`, check
  with `grep -c` that the edit applied (a `sed` that matches nothing gives a passing run that proves nothing),
  then `deploy/vm.sh test --no-sync <pytest arguments>`, and `deploy/vm.sh sync` afterwards to restore it. A hang
  gives exit code 3 and needs `deploy/vm.sh reset`. The results go into the table of mutations in `TESTS.md`.
- Before a run that should show lockdep was on, start from a fresh boot (`deploy/vm.sh reset`): `sudo grep
  debug_locks /proc/lockdep_stats` must give 1 at the end.
- The sources of DM are not in `kernel-devel`. Read them from
  `https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/plain/drivers/md/<file>?h=v7.2`, as GitHub
  raw gave 429 errors: `dm.c`, `dm-table.c`, `dm-ioctl.c`, `dm-log-writes.c` (the log format, read by
  `tests/logwrites.py`), `dm-dust.c`, `dm-flakey.c`; `dm-verity-target.c` is the model for submitting a clone,
  `dm-writecache.c`, `dm-integrity.c` and `dm-bufio.c` for the cache.
- The crash tests and the error tests build their own stacks: `dcorr-test` on `dcorr-test-log` (log on
  `dcorr-test-logdev` at 256 MiB of `vdb`) or on `dcorr-test-faulty`; a second device is `dcorr-test-other` on
  `dcorr-test-other-lower` at 128 MiB. A run cut short leaves them behind; the session fixture and `deploy/vm.sh
  reinit` remove them.
- **The 32 metadata areas are a count, not bytes**: in the groups of 16 MiB of the tests a region is 116 slots and
  the areas cover 14.5 MiB, so a test that reads more and expects no metadata waits needs larger groups. A test
  that builds a superblock takes `SUPERBLOCK_CRC_OFFSET` and `superblock_crc` from `harness.py`, never its own copy.
