# Driver tests

673 tests in pytest. They run as root in the development VM and refuse to run anywhere else,
as they overwrite `/dev/vdb`. The VM is described in [DEPLOY.md](DEPLOY.md), why the tests work this way in
[D1](DECISIONS.md#d1-tests-run-in-a-vm-crashes-are-replayed-from-a-log).

Keep this file up to date when adding or removing tests.

## Running

```bash
deploy/vm.sh test                                     # all 673 tests
deploy/vm.sh test -m "not slow"                       # the fast ones: 631 tests, 1 of them skipped
deploy/vm.sh test -s -m "not slow"                    # the same on the smallest pools, 69 of them skipped
deploy/vm.sh test -k corruption                       # by name
deploy/vm.sh test test_fio.py::test_single_job -v     # one test
deploy/vm.sh test test_parity.py --trace-dir /tmp/traces   # with the trace of the protocol of each test (D40)
```

`deploy/vm.sh test` copies the working tree to the VM, rebuilds and reloads the driver, then runs
pytest through `deploy/vm/guest.sh`. Logs go to `~/vms/corrdm/logs/`: the test output and the kernel log of the run.
`deploy/farm.py run` runs them on a farm of VMs instead, a test at a time on each, on both pools at once, see
[DEPLOY.md](DEPLOY.md#the-farm).

With `--trace-dir DIR`, the fixture `protocol_trace` of `tests/conftest.py` turns on the tracepoints of the driver
(`src/trace.h`) for each test, in an instance of tracefs of its own with the global clock, and writes the events of
the protocol of parity, of the log, of the blocks of the bitmaps and of the copies of the metadata, the devices of the
test removed, to `DIR/TEST.ndjson`, for `tools/tlc.py --trace` (D40); a test whose trace lost events fails. A test
that copies the lower device as a crash would leave it marks the place with `trace_mark("Crash")`, one that writes
copies of the blocks of a bitmap itself with `trace_mark("Altered")`, and one that puts the whole lower device back to
a state of its past with `trace_mark("Replaced")`, as the replays of `test_crash.py` do. `format_device` marks a
device it formats so too, and `BlockDevice` marks each write of a test to a device that is not the driver's with
`Damaged`.

| Exit code | Meaning |
| --------- | ------- |
| 0 | All tests passed or failed as expected |
| 1 | A test failed |
| 3 | A hang: the VM stays stuck for inspection, recover with `deploy/vm.sh reset` |
| 124 | Nothing finished in `CORRDM_TEST_TIMEOUT` (60 minutes; a full run takes over 30, and over 60 on the smallest pools, so run it there with `CORRDM_TEST_TIMEOUT=7200`), which should not happen |

## How a test runs

**Device.** The `stack` fixture gives each test a new device, `make_stack(lower_mib)` one of a chosen
size. The stack is `dcorr-test` (the driver) on `dcorr-test-lower` (`dm-linear` over the start of
`/dev/vdb`). The lower device is zeroed first, 32 MiB by default, then formatted with `tools/dcorrsetup` with
groups of 16 MiB, the smallest size, so that even a small device has two groups, and the table gets the
capacity `harness.py` computes, which the driver checks against the superblock. Tests that need a device that
holds a given amount use `lower_mib_for_capacity`, as the headers, the metadata and the parity take a quarter of
a group of 16 MiB. Every stack
formats through its top layer, so `test_crash.py` formats through `dm-log-writes` and every replay has the
superblock with its salt. Two files build stacks of their own, with a
third layer between the two: `test_crash.py` puts `dm-log-writes` there (`dcorr-test-log`, its log of 512 MiB on
`dcorr-test-logdev` at 256 MiB of `/dev/vdb`), `test_lower_errors.py` puts `dm-dust` or `dm-flakey` there
(`dcorr-test-faulty`), and `test_lost_writes.py` a table of `linear` with `dm-flakey` dropping writes over
chosen sectors, under the same name.

**Emulated drive.** The fixtures `make_drive` and `emulated` put a drive of our own below, `tests/drive.py`, for what
`dm-dust`, `dm-flakey` and `dm-log-writes` cannot do: it has a volatile cache, refuses, loses or drops exactly the request
the test chooses, and outlives the host. It is an NBD device, `/dev/nbd0`, served by a thread of the test process, with its medium
and its cache in the RAM of that process. A write without FUA goes into the cache, a flush makes the whole cache durable, a write
with FUA is durable when it completes. A test uses it so:

| What | How |
| ---- | --- |
| Look at what the driver sent | `drive.requests`: the reads, writes and flushes in the order the drive took them, writes with their data; `drive.forget()` starts the list anew |
| Make a request fail | `drive.faults`, a function asked of each request, gives a `Fault`: by default the request completes with `EIO` and does nothing; `lands=True`, the write is done all the same; `error=False`, it is lost, acknowledged; `drops`, of a flush refused, names the sectors the cache loses, which the next flush then succeeds without |
| Look at what is durable | `drive.state().read(sector, count, durable=True)`; without `durable` what a read gives, the cache over the medium |
| Go back to any moment | `drive.state_after(index)`, the state after that request, built again from the requests; `drive.recording()` keeps them over a `forget()` |
| Take the power away | `stack.lose_power(keeps, state)`: of the cache only the sectors `keeps` names are left, none by default, of now or of a state of the past; the driver goes without another word to the drive, and is created again |
| Restart the host alone | `stack.restart_host(state=...)`: the same, the cache left as it is |

So a loop over the requests with `lose_power(state=recording.state_after(index))` is a crash at every point, also one after a fault,
about 1.5 s each. The bios reach it in the order the driver sends them, not merged (`nomerges`), but the scheduler of the queue may
turn those in flight at once around. It is served over TCP, and the scheduler is left as it is: over a UNIX socket, or with the
scheduler changed, lockdep reports a cycle among the locks of the kernel alone and turns itself off for the rest of the boot. A write of a test with
`RWF_DSYNC` is one with FUA and then a flush, as the kernel sends it. A trace of the protocol starts afresh after a loss of power or a restart
(`Replaced`). Under the driver and alone, it is checked by `test_drive.py`.

**I/O.** `BlockDevice` in `harness.py` reads and writes whole sectors with `O_DIRECT`. The page cache
would hide reads from the driver, and a buffered write to the lower device writes a whole 4 KiB block
back, damaging its neighbours. Tests damage data through `stack.lower` and use it through `stack.upper`.
A write through the driver is sure to be on the lower device only after `flush()`, so a test that looks at the
lower device, or damages it, flushes first. A failed write may be reported by the write or by the flush.

**Layout.** `harness.py` has its own copy of the on-disk layout, `layout(lower_sectors, group_sectors)`, apart
from `src/dcorr-format.h`, which the driver and `dcorrsetup` share: groups of one size, each a header of 1 MiB
and 32 columns of L whole regions, the last group possibly short; regions of R slots, L the smallest number for
which R is at most 1024, each region with the copy of the metadata of the region before in the group, its own
metadata, both whole metadata blocks, and its slots; the first 30 columns of data; an entry of 8 CRCs of 8 bytes
per chunk, 8 entries to a sector of 512 bytes and 64 to a metadata block of 4 KiB, the unit the driver reads and
writes them in. With the groups of 16 MiB of most tests a column is one region of 116 slots, `REGION_CHUNKS`, whose
second metadata block is padded, and regions 30 and 31 of each group hold parity. The positions depend on the size
of the lower device and of a group, so `physical_sector`, `metadata_sector` (the sector of an entry),
`metadata_blocks` (both copies of its block) and `data_region_sector`, the logical start of a region of data
counted among them, take them, the size of a group 16 MiB unless given. A change of layout has to be made there as
well.
`test_layout_of_the_chunks_at_the_borders` spells the positions out apart from both, and
`test_dcorrsetup_gives_the_layout_of_the_tests` compares `dcorrsetup dump` with `harness.py`. `crc64_be` there is
the CRC of the kernel, so that the tests can build a superblock and a block of the bitmap by hand, and `data_crc`
the CRC of a data sector, over the salt, the logical sector and the data, which
`test_the_crcs_on_the_device_are_those_of_the_model` compares with what the driver writes.

**Metadata in RAM.** The driver keeps the metadata of the regions it used in RAM until a suspend, so a test that
changes metadata on the lower device calls `drop_metadata()` from `conftest.py` afterwards, which suspends and
resumes the device. udev reads the first 2.5 MiB and some of the last MiB of a device when it is created and
after each resume, which reads the metadata of the regions there again; the tests that count reads of metadata, or
need it out of RAM, use the regions of data past the first 4 MiB, from `QUIET_REGION`, with `quiet_region_sector`,
and a device with 4 MiB of regions after them, `lower_mib_for_quiet_regions`. A chunk never written reads as zeros without its metadata, so they write the
chunks they read first.

**Bitmap.** A chunk never written since the format reads as zeros, whatever the lower device holds, and its
bit reaches the lower device only with a flush. `test_bitmap.py` fills its lower devices with random data
before formatting them, as a device that is only formatted would be, and builds blocks of the bitmap with
`BitmapBlock` of `harness.py`.

**Pools.** The sizes of the pools of the driver come from its read only parameters, `POOLS` in `harness.py`, not
from copies of its constants. `deploy/vm.sh test -s` builds the driver with the smallest pools of `src/pools.h`, so
that every wait for a pool is reached; a test that needs the ordinary sizes, a cache of 64 MiB, streets of 128
chunks, a write back twice before a flush, carries the marker `normal_pools` and is skipped there, with the reason
in a comment above the marker. A write back of data pins the metadata areas of the parity regions of its stripe as
well, more than the two of the smallest pools, so the driver flushes by itself there after every write back, and
the tests that count flushes, reads of the lower device or the order of writes before a flush of their own are among
them. With the parity pool holding one stripe there too, the write back goes at about 600 KiB/s, three flushes a
chunk: the tests that write much, the filesystem, fio, lifecycle and memory ones, write 16 times less there, see `pool_mib`
in `harness.py`. The run on the smallest pools goes with every step that changes waits or pools, and
with every full run.

**Interleave unit.** The tests format with the interleave unit `INTERLEAVE` of `harness.py` (D45): 128, the default
of `dcorrsetup`, on the ordinary pools, where most tests take groups of 16 MiB, whose regions of 116 slots make each
region one unit, so the logical chunks fill region after region; 1 on the smallest pools, where each chunk of a run
goes to another column, so to another region and metadata area, and the 8 entries of the cache are members of one
stripe. A test that addresses regions, streets or metadata blocks by logical sectors carries the marker
`region_order`, and the fixture `default_interleave` of `conftest.py` makes it format with a unit of a whole
region, `REGION_ORDER`; the tests of the layout name their own units.

**Kernel log.** Each test reads the kernel log it caused. An unknown `BUG`, `WARNING`, `Oops`, KASAN,
UBSAN, lockdep or hung task report fails the test. `KNOWN_KERNEL_REPORTS` in `conftest.py` lists the
reports of bugs already in `TODO.md`: they are counted at the end of the run and do not fail it.
Remove an entry when its bug is fixed. The pattern is `KERNEL_REPORT` in `harness.py`. `deploy/vm.sh test` checks
the kernel log of the reinit with it too, which no test reads, and fails the run on a report there. Lockdep turns
itself off at its first report, so the session refuses to start when `debug_locks` is already 0, and fails the run
when it went to 0, wherever the report was.

**Hangs.** A hang ends the whole run, as stuck I/O never finishes and no later test could pass. There
are two ways to detect one, and both print the test name and dump blocked tasks and busy workqueues to
the kernel log (sysrq `w` and `t`):

- a command is still alive 20 seconds after `SIGKILL`, once its timeout has passed;
- the test overruns its limit: 180 seconds, or 600 for `slow` tests. A separate thread watches this,
  so it also works with the test itself stuck in a read.

During the run `kernel.hung_task_timeout_secs` is lowered to 30.

**Markers.** `slow` takes more than a few seconds. `known_hang` hangs the guest and runs only on request.
A `-m` given to pytest replaces the default one, so `-m known_hang` runs those. `untraced`, with its reason, does what
the trace does not show, so `deploy/farm.py trace` leaves it out (D40): 2 tests that change the log on the lower device
behind the driver.

**Known bugs.** A test for a known bug is a strict `xfail`, with the title of its `TODO.md` item as the
reason: when the bug is fixed the test fails until the mark is removed. A bug that hangs the guest
cannot be `xfail`, as it would end the run, so it gets `known_hang`. Of the eleven cases of eight tests made strict
`xfail` on 2026-11-17 with their items, none is left, and none is `known_hang`.

## What is tested

### `test_data.py`: data reads back unchanged and lands where the layout says (81 tests)

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_capacity_excludes_metadata_and_parity` | 1 | The device size on 32 MiB: two groups of 32 regions of 116 chunks, 30 of them of data |
| `test_layout_of_the_chunks_at_the_borders` | 1 | `region_order`: positions written out by hand: the superblocks at 0 and 32768; the first chunks of regions 0 and 1, the last chunk of data of group 0 in region 29 and the first of group 1 at their places, 32 sectors into their regions; the first slot of parity, in region 30, the parity of stripe 0, which holds the first chunks of regions 0 and 1; the entry of each in its leading metadata sector, the rest of the sector zero, and the trailing copy equal to it in the next region; the first slots of regions 62 and 63 the parity of stripe 0 of group 1, and the trailing copy of region 63, at the start of group 1, equal to its leading one, with that one entry |
| `test_layout_of_interleaved_chunks` | 1 | Positions written out by hand with an interleave unit of 3 slots (D45), in groups of 16 MiB: chunks 0 and 1 in slots 0 and 1 of region 0, 3 in slot 0 of region 1, 89 in slot 2 of region 29, 90 in slot 3 of region 0, 3419 in slot 113 of region 29, then the shorter last units of 2 slots: 3420 and 3421 in slots 114 and 115 of region 0, 3422 in slot 114 of region 1, 3479 in slot 115 of region 29; the first slot of parity, in region 30, the parity of stripe 0, which holds chunks 0 and 3 |
| `test_fresh_device_reads_zeros` | 1 | A formatted device reads as zeros, without CRC errors |
| `test_roundtrip` | 50 | Write and read back, 10 sizes from 1 to 2048 sectors at 5 start positions |
| `test_data_lands_at_the_layout_position` | 3 | Every sector of 4 chunks is at its expected place on the lower device, at the start of a region, across the boundary of two and across the boundary of two groups |
| `test_the_last_chunk_of_the_device` | 1 | The last chunk of the device, before the parity of the last group, lands where it should and reads back |
| `test_metadata_is_written_outside_the_data` | 1 | Only the entry of the chunk changes in its sector of the metadata block, in both copies; the next sector does not |
| `test_partial_write_to_an_empty_chunk` | 8 | A one-sector write, for each sector of a chunk; the rest stays zero |
| `test_partial_write_keeps_the_crcs_of_its_neighbours` | 8 | After a one-sector write, each sector still reads on its own |
| `test_write_across_a_chunk_boundary` | 1 | The write lands correctly, the data around it is intact |
| `test_last_sector_of_the_device` | 1 | The last sector can be written and read |
| `test_read_past_the_end_is_short` | 1 | A read over the end is short, a read beyond it is empty |
| `test_write_past_the_end_fails` | 1 | A write beyond the end gives an error |
| `test_data_survives_recreating_the_device` | 1 | Data and CRCs persist after `dmsetup remove` and `create` |
| `test_random_writes_match_a_reference_copy` | 1 | 1500 random overlapping reads and writes against a copy in memory, fixed seed |

### `test_cache.py`: the write back cache (13 tests)

What reaches the lower device and when, and what reads see before it does. The chunk under test is in a region
udev does not read, and is written and flushed first where the lower device has to hold it.

The last four tests put `dm-delay` under the driver for some sectors of the lower device: reads of them are
answered a second late, writes at once, and the rest of the lower device is `dm-linear`. `dm-delay` holds a bio
back before it sends it, so a delayed read sees what was written meanwhile. The chunk is written, then the
metadata in RAM dropped. With the data of the chunk delayed, a read of it from the lower device has its CRCs at
once and its data a second later. With its metadata sector delayed, the first write back or read of the region
waits a second for its metadata area. So the races between reads and write backs, and with the read of the
metadata, happen every time.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_write_reaches_the_lower_device_on_a_flush` | 1 | A write is not on the lower device and counts as dirty, and is there after a flush |
| `test_dirty_data_is_written_back_by_age` | 1 | Without a flush, the data reaches the lower device within 10 seconds, and the parity entries that took its delta follow: `dirty` back to 0 |
| `test_a_dsync_write_reaches_the_lower_device` | 1 | A write with `RWF_DSYNC` is on the lower device when it returns, and nothing is dirty. On a block device `RWF_DSYNC` gives a FUA write and then an fsync, so this cannot tell whether the FUA write itself waited; `test_fsync_on_ext4_leaves_nothing_in_the_cache` does |
| `test_a_suspend_writes_back` | 1 | `dmsetup suspend` writes back what is dirty; after `resume` it reads back |
| `test_a_partial_chunk_writes_only_its_sectors` | 1 | Sectors 1 and 5 of a chunk written: the lower device changes only there, and each sector reads with its CRC |
| `test_a_read_of_a_partly_dirty_chunk` | 1 | One dirty sector comes from the cache, the other seven from the lower device |
| `test_a_dirty_sector_reads_while_a_clean_one_is_damaged` | 1 | The dirty sector and the sectors before it read at once; the damaged clean one is rebuilt once the dirty one is written back, as only then the parity on the device holds the chunk: `rebuilt` grows by 1 and nothing is dirty after |
| `test_writes_larger_than_the_cache_go_through` | 1 | `slow`: half as much again as the cache holds, without a flush in between, all read back: 96 MiB through 64 MiB in writes of 1 MiB, on the smallest pools 48 KiB through 32 KiB in writes of 8 KiB. Whether writes wait for free entries depends on the speed of the lower device here |
| `test_writes_larger_than_the_cache_wait_for_free_entries` | 1 | `slow`: the same over `dm-delay` holding every lower write back 100 ms, as a job is two writes and the jobs of one metadata block go one at a time: no write has waited a quarter of the cache in, writes have waited for free entries at the end, and all reads back |
| `test_a_write_back_waits_for_a_read_in_flight` | 1 | Data delayed: a read of the chunk waits for its data while the chunk is written and flushed: the read gets the old data without an error, then the new data reads |
| `test_the_write_backs_of_a_chunk_wait_for_its_metadata` | 1 | Metadata delayed: sectors 1 and 5 written back by two lower writes, which wait for the metadata area: after the flush the whole chunk reads |
| `test_the_write_backs_of_chunks_sharing_a_metadata_block_wait_for_its_metadata` | 1 | Metadata delayed: a sector of the chunk and the whole next chunk, whose entries share the metadata block: after the flush both read |
| `test_a_read_of_a_clean_sector_waits_for_the_write_back` | 1 | Metadata delayed: a read of sector 5 while sector 1 is written back waits for it, counted in `read_waits`, and reads the old data |

### `test_corruption.py`: damage is detected, and only where it is (56 tests)

Three chunks are written, whose entries share one metadata sector, and the damage is done to the middle one.
A read accepts a CRC from either copy of the metadata, so damage to metadata is done to both, but where a test
says one copy. Damaged data is rebuilt from the other members of its stripe and its parity and written in place
(D42); a test that wants its read to fail damages the parities of the stripe at the same offset too. The data and its
CRC put in place together, as a chunk copied or taken from another device, still fail: the value rebuilt fails the
CRC put there.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_data_corruption_is_rebuilt_and_written_in_place` | 8 | A flipped data bit: the chunk reads right, `crc_mismatches` and `rebuilt` grow by 1, the lower device holds the sector right again, and the next read finds no mismatch |
| `test_data_corruption_beyond_the_parity_fails_only_that_sector` | 8 | A flipped data bit with the parities of its stripe damaged at its offset: `EIO` for that sector and any read with it; every other sector of the 3 chunks reads correctly |
| `test_any_bit_of_a_sector_is_covered` | 4 | First and last bytes of a sector, lowest and highest bits: each counted and rebuilt |
| `test_crc_corruption_fails_only_that_sector` | 8 | A flipped bit in a stored CRC fails only the sector it belongs to |
| `test_crc_corruption_in_one_copy_is_covered_by_the_other` | 4 | A flipped bit in the CRC of the first or the last sector, in the leading or the trailing copy: all three chunks read |
| `test_zeroed_metadata_is_detected` | 1 | The scenario of the old `tests.py`, with the entry of the chunk zeroed; the next chunk stays readable |
| `test_a_zeroed_metadata_sector_fails_every_chunk_it_covers` | 1 | `region_order`: the whole sector zeroed: all three chunks fail |
| `test_a_zeroed_metadata_sector_in_one_copy_fails_nothing` | 2 | The whole sector zeroed in the leading or the trailing copy: all three chunks read |
| `test_the_entry_of_a_neighbour_does_not_cover_this_chunk` | 1 | A flipped bit in the entry of the next chunk fails that chunk only |
| `test_a_sector_whose_copies_differ_is_read_before_it_is_written` | 2 | The CRC of a sector damaged in the leading or the trailing copy, as a crash between the copies leaves them: the chunk is settled once with no mismatch, before the write of that sector, or with the trailing copy damaged already when udev reads it after the resume, and after the flush both copies are equal and the sector reads |
| `test_only_the_sectors_written_are_read_first` | 1 | Copies that differ in another sector: a write of one sector reads nothing first, and the other sector still reads after the metadata is read again, so its trailing copy was not overwritten |
| `test_a_sector_matching_neither_copy_is_counted_before_it_is_written` | 1 | Copies that differ and damaged data, the parities damaged too so that the read of udev does not rebuild it: the read before the write counts a mismatch, and the write goes on |
| `test_restoring_the_data_clears_the_error` | 1 | With the parities damaged too: no error state is kept in the driver |
| `test_rewriting_a_corrupted_sector_clears_the_error` | 1 | A write of that sector gives it a new, correct CRC |
| `test_write_to_a_neighbour_does_not_hide_corruption` | 1 | A partial write keeps the old CRC of the damaged sector, and its write back reads only its own: the next read counts the damaged sector and rebuilds it |
| `test_corruption_is_detected_after_recreating_the_device` | 1 | With the parities damaged too, so that the read of udev does not rebuild it: detection does not depend on driver state |
| `test_the_crcs_on_the_device_are_those_of_the_model` | 1 | Both copies of the entries of the three chunks hold `data_crc` of `harness.py`: over the salt from the superblock, the logical sector as `le64`, the data |
| `test_zeroed_chunk_is_detected` | 1 | The chunk and its entry zeroed in both copies, its bit set: a read error, not zeros |
| `test_chunk_copied_elsewhere_is_detected` | 1 | The chunk with its entry copied over the next chunk: the copy fails there |
| `test_sectors_swapped_inside_a_chunk_with_their_crcs_are_detected` | 1 | Sectors 0 and 1 swapped with their CRCs in both copies: both fail, sector 2 reads |
| `test_a_zeroed_region_with_its_chunks_written_is_rebuilt` | 1 | `region_order`: region 1 zeroed whole, its leading copy with it, its trailing copy in region 2 left: its three written chunks fail their CRCs and are rebuilt from the other columns, matching the trailing copy: `rebuilt` grows by 24, whoever reads first, udev or the test |
| `test_a_region_shifted_whole_with_its_metadata_is_rebuilt` | 1 | `region_order`: region 0 copied whole over region 1, where the same chunk was written with other data, as a table off by a region: the chunk fails its CRCs and is rebuilt, matching the trailing copy left in region 2 |
| `test_a_chunk_from_another_device_is_detected` | 1 | The same data written in the same place on the device formatted again, then the metadata sectors of the old format put back: the chunk fails. Before that, the new device reads, as a control |
| `test_every_damaged_sector_of_a_read_is_counted_and_logged` | 1 | Three sectors of the chunk damaged, the chunk read whole: `crc_mismatches` and `rebuilt` grow by 3, and the log names the device as `dmsetup` does, the logical sector of the read and of its first damaged sector, each with its sector on the lower device |
| `test_a_flood_of_mismatches_is_counted_whole_and_logged_rate_limited` | 1 | `region_order`: 80 chunks with a damaged sector each, read one after another, each rebuilt: `crc_mismatches` and `rebuilt` grow by 80, the log has at most 20 lines of the mismatches and 20 of the rebuilds |
| `test_a_flood_on_one_device_does_not_hide_the_errors_of_another` | 2 | `region_order`: two devices: a mismatch on the second is logged with its name, also after a flood of mismatches on the first in the same 5 s |

All but the model test passed before the seed: zeros with zero metadata and a CRC that does not depend on the
place or the device. Each of the 7 failed on the driver of step 2, on its check of detection.

### `test_durability.py`: flushes and FUA writes reach the lower device (9 tests)

Reads the bios queued on `/dev/vdb` from the `block_bio_queue` trace event. A write is durable once it is FUA
or a flush is queued after it, so after an `fsync` no write it caused may be neither.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_the_test_disk_has_a_write_cache` | 1 | Control: `vdb` is `write back`, or the next tests would prove nothing |
| `test_device_reports_a_write_cache_and_fua` | 1 | The device is `write back` with `fua` 1, or the layers above send neither |
| `test_fsync_on_the_lower_device_flushes` | 1 | Control: this way of counting does see flushes |
| `test_fsync_on_the_device_flushes` | 1 | An `fsync` on the device gives a flush on `vdb` after its writes; the trace goes on 2 s after it, so that it holds the tail of the sync, the trailing metadata and the second copies of the bitmap, with their flush: stopped at once, it caught them without it about once in 15 runs of the file |
| `test_a_flush_with_nothing_new_flushes_the_lower_device_once` | 1 | After a write and two flushes, one more flush from above makes one flush on `vdb` and no write, though the trace goes on 1 s after it: the sync flushes after the trailing copies and the second copies of the bitmap only when it wrote some, so `flush_settled` leaves the lower device alone once it returns. Before 2026-11-30 the sync flushed there always, and a test that counted the writes of the lower device after `flush_settled` could count that flush, about once in a full run of `test_a_discard_writes_no_data_below` |
| `test_the_first_settle_of_a_table_flushes_first` | 1 | The trailing copy of a chunk udev does not read is damaged, so that its copies differ, the table created again and the chunk written: the settle writes the trailing copy with FUA, and a flush of the lower device comes before it, since the resume (D50), as the data read may be only in the cache of the drive. The bios are those of the lower device (`BioTrace`) |
| `test_fsync_on_ext4_leaves_nothing_in_the_cache` | 3 | A new file and an `fsync` on ext4 without lazy initialisation: the journal commit is seen, as a FUA write on the lower device alone and as a flush through the driver, whose cache turns FUA into a write back and a flush; and no write is left unflushed. On the lower device alone it is the control; on the device with 4 KiB blocks the commit block is a whole chunk, with 1 KiB blocks it is a piece of one, so its metadata is read first |

### `test_crash.py`: the device after a crash (19 tests)

`dm-log-writes` logs every write that reaches the disk below the driver, with its flushes and FUA, in
the order the data reaches the disk itself. `logwrites.py` reads the log and replays a prefix of it to the
zeroed lower device, or one filled with the same random data, then the driver is put on it again: that is the device after a crash at that point.
The format is that of `replay-log` from xfstests, which is not needed. The log is in the order writes
complete, so a disk that persists two writes in another order between flushes cannot be replayed: the order of
the driver's own writes is checked in the log itself. A second crash is replayed on top of the first: the log
is started again from the state of a replay, and the entries of both run in a row.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_flushed_writes_survive_a_crash` | 1 | Whole chunks, partial writes and a write across a chunk, each step flushed and marked, then a write left unflushed: at each mark the device holds exactly what was written before it |
| `test_the_leading_copy_is_durable_before_the_data` | 2 | A whole chunk and one sector: between two flushes, the leading metadata sector of the chunk is a FUA write and comes before its data in the log |
| `test_a_write_cut_between_data_and_metadata_reads_old_or_new` | 2 | A whole chunk and one sector: a crash at every entry between the two flushes leaves the chunk with its old or its new data |
| `test_chunks_of_a_region_cut_between_flushes_read_old_or_new_each` | 1 | Three chunks of region 0, two of them in one metadata sector, one written anew in one sector only: a crash at every entry between the two flushes leaves each sector old or new, some points leave one chunk new and another old, and after the last flush both copies of the metadata are equal |
| `test_a_chunk_written_back_twice_between_flushes_reads_one_of_its_versions` | 1 | A chunk written back by age twice without a flush from above: one barrier, and a crash at every entry leaves one of its three versions |
| `test_a_second_crash_after_one_between_the_copies` | 3 | A crash after the leading copy (old data left) or after the data (new data left), then a write of the chunk, logged anew from the state the first crash and its read left: one settle with no mismatch, by the write back, or by the read after the crash when the new data matches only the leading copy, and no barrier. The stripe was cut between its data and its parity, so the first resume after the crash recomputes it, which settles each parity slot whose copies the crash left different; with that chunk in a region udev does not read and no read, that resume is the one of the second log, and the write back settles the chunk again. A second crash at every entry leaves what the first crash left or the newest data |
| `test_ext4_survives_a_crash_after_each_fsync` | 2 | `slow`: 8 files on ext4 with 1 KiB and 4 KiB blocks, each with an `fsync` and a mark. At every mark: ext4 mounts, `e2fsck -fn` finds nothing, and each file marked so far is intact |
| `test_first_writes_cut_anywhere_read_zeros_or_new` | 1 | On a lower device of random data, a whole chunk and one sector of another written for the first time and flushed: a crash at every entry leaves each of them zeros or the new data with zeros around it, never an error, and both states are seen |
| `test_a_discard_cut_anywhere_reads_old_or_zeros` | 1 | Four chunks written and flushed, the two in the middle discarded and flushed: a crash at every entry leaves each of those old or zeros, both seen, zeros after the flush, the neighbours unchanged |
| `test_a_write_after_a_discard_cut_anywhere_reads_zeros_or_new` | 1 | The trap of a discard: a first crash after the data leaves copies of the metadata that differ, checked on the lower device, as a read would settle them, for a chunk in a region udev does not read; then the chunk is discarded and one sector written back by age: one barrier, no read to settle but for the parity slots of its stripe whose copies the first crash left different, and a second crash at every entry leaves what the first left, zeros, or the sector with zeros around it. Without the sync before that write back, the first entry already leaves a chunk that does not read |
| `test_a_stripe_clear_in_the_log_has_its_parity_at_any_point` | 1 | Writes to five stripes of both groups in several columns, a rewrite of part of a chunk, a write back by age and flushes; the log is replayed in memory entry by entry, and at every point each of those stripes whose bit is clear in the newer valid copy of the log on the device has the parity of its data there, the chunks whose bit is clear counting as zeros (D37, LogCovers); some points have a stripe dirty in the log with its parity behind |
| `test_a_stripe_with_a_member_discarded_is_dirty_until_its_parity_follows` | 1 | Two members of a stripe written and flushed, one discarded and one sector of it written back by age, which syncs first: at every point the stripe is dirty in the log or has the parity of its data; there are points with the member clear and the parity of its old data, and after a crash at the last of them the first resume recomputes the stripe, the other member intact (D43) |
| `test_the_first_resume_after_a_crash_recomputes_the_dirty_stripes` | 1 | The same workload, a crash at the first, a middle and the last point with the parity of a stripe behind: the first resume recomputes them with no flush (`resync_pending` reaches 0, `stripe_ops` grows), and after a flush every stripe has its parity with its CRC and no bit is left in the log |
| `test_ext4_survives_a_crash_at_any_flush` | 1 | `slow`: the same at every flush after `mkfs`, and at every fourth FUA write: each write back writes its leading metadata sector with FUA, about 100 points besides 60 flushes, too many to check all. On the smallest pools the driver flushes by itself at almost every street, as a write back of a stripe takes more metadata areas than there are: about 1800 flushes in a log of 20000 entries; of more than 100 points only 30 spread evenly over the log are checked then. Before the cache it failed at once, as ext4 writes its superblock, a piece of a chunk, with FUA |

### `test_streets.py`: streets (14 tests)

A street is written back as one FUA write of its leading metadata blocks and one write of its data. The tests
read the log of `dm-log-writes`, as `test_crash.py` does, the stack on `dm-dust` of `test_lower_errors.py`, and the
bios queued on the test disk with the requests it completed, from the `block_bio_queue` and `block_rq_complete`
trace events. On the code before streets every test of their shape fails: 16 chunks were 16 writes of 8 sectors,
a failed sector failed one chunk.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_sequential_write_is_one_street` | 2 | 16 chunks in a row, written for the first time or again: one FUA write of their leading metadata block, 8 sectors, logged before one write of their 128 sectors of data, and `streets` grows by one |
| `test_a_clean_sector_breaks_a_street` | 1 | Over 4 chunks already written, sectors 0 to 19 and 21 to 31: two writes of data, of 20 and 11 sectors, and two writes of their shared metadata block |
| `test_the_border_of_a_region_breaks_a_street` | 1 | 4 chunks across the border of regions 0 and 1: two writes of 2 chunks |
| `test_the_limit_breaks_a_street` | 2 | With groups of 64 MiB, whose regions of 488 chunks are longer than the limit: two chunks more than the limit, a write of the limit and one of 2 chunks; the limit is 128 chunks over the disk of the VM, and 16 chunks once `max_sectors_kb` of the device below is lowered to 64 |
| `test_the_limit_cuts_a_street_at_the_border_of_a_metadata_block` | 2 | With groups of 64 MiB, 256 chunks from chunk 10 of region 0 and of region 1, which starts at slot 488, not a multiple of 64; a limit of 128: streets of 118, 128 and 10 chunks, whose FUA writes of metadata share no block; without the cut, two streets of 128 sharing a block |
| `test_a_crash_inside_a_street_leaves_each_sector_old_or_new` | 1 | 16 chunks, then 123 sectors of them anew: a crash at every entry between the two flushes, and with the data write cut after 1, half and all but one of its sectors, leaves every sector readable, old or new |
| `test_a_lower_error_inside_a_street_fails_all_its_chunks` | 1 | A data sector in the middle of a street of 16 chunks fails one write on `dm-dust`: the flush fails with all 16 chunks failed, and the next flush writes them back |
| `test_a_street_takes_a_barrier_for_any_of_its_chunks` | 1 | Chunk 5 written back by age, then chunks 0 to 7 written and flushed: one barrier, though the first chunk of the street needs none |
| `test_the_data_of_a_street_is_sent_once_its_leading_metadata_is_durable` | 1 | On the test disk, the data of a street is queued only after the FUA write of its leading metadata block has completed, its flush included; the log of `dm-log-writes` cannot show it, as it logs FUA writes at once and others at the next flush |
| `test_streets_sharing_a_metadata_block_go_one_at_a_time` | 2 | `region_order`: on the test disk, chunks 0 and 16 of region 0 and of region 1, which starts at slot 116, two streets with their entries in different sectors of one metadata block: the second FUA write of the block is queued only after the data of the first street has completed |

### `test_parity.py`: the parity of the stripes (20 tests)

A write back of data goes by read-modify-write, and a stripe marked for its resync by a stripe operation (D37, D38).
Once a flush has made everything durable, the tests read from the lower device the data members of each stripe
written to, a chunk counting as zeros where the newer valid copy of its block of the bitmap has its bit clear,
compute the parity in Python from the definition of D38, not from the driver, and compare it with the parity slots
and their leading CRCs, seeded by their lower sector (D33). A parity slot whose bit is clear must have zeros for its
parity. The counters tell which way each stripe went.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_write_back_puts_the_parity_of_its_stripe_on_the_lower_device` | 1 | One chunk: its stripe holds its parity, `rmw_chunks` grows and `stale_stripes` stays 0 |
| `test_the_parity_follows_every_member_of_a_stripe` | 1 | Members in every third data column of one stripe, partly, each written back by age, then one sector of one rewritten: the rest of that chunk comes from the lower device |
| `test_long_writes_cross_columns` | 1 | 300 chunks over three columns of one region each, then 40 random sectors among them, written back together |
| `test_a_street_longer_than_a_batch_goes_in_batches` | 1 | With groups of 64 MiB, a street of 300 chunks in one region: 300 stripes, in batches of 128, or of what the parity pool holds with the smallest pools |
| `test_the_parity_of_other_columns_and_redundancy` | 4 | c + m of 3 + 1, a plain XOR, 5 + 2, 10 + 3 and 64 + 4: a run in group 0, a member of stripe 0 in each other data column and a run in the last group |
| `test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written` | 1 | A sector of m + 1 members changed on the lower device at one offset, so that no try of the rebuild solves them (D44), another member discarded, which marks the stripe, then a third written: the stripe operation finds the bad members, the data is written back and reads back, and the stripe does not match its parity; the member written lets the resync of the flush try once more, so `stale_stripes` grows by 2, `crc_mismatches` grows and `resync_pending` is 1. Then a flush with nothing written tries nothing; another member written goes without parity and gives one more try; the bad members rewritten whole let the flush recompute the stripe (D37, point 7) |
| `test_a_discard_has_a_stuck_stripe_tried_again` | 1 | A stripe stuck for m + 1 members damaged at one offset, after the discard of another: a flush tries nothing; the damaged members discarded, the next flush recomputes the stripe with zeros for them, and its parity is that of the member left (D43, point 3) |
| `test_a_stripe_operation_takes_no_neighbour_that_goes_by_read_modify_write` | 1 | `region_order`: a member of one stripe discarded, which marks it, and a member of the next one changed on the lower device, then column 0 of both written in one write: the marked stripe goes by a stripe operation alone and the other by read-modify-write, which does not read the bad member, so `stripe_ops` and `rmw_chunks` grow by 1, `stale_stripes` and `crc_mismatches` by 0, and `resync_pending` is 0. On the smallest pools a batch has one stripe anyway |
| `test_a_failed_write_of_parity_has_its_stripe_recomputed_at_a_flush` | 1 | `normal_pools`: dm-flakey fails the writes to a parity slot, and with them the flushes of the lower device: a rewrite of one sector, its flush fails, `write_errors` grows and `resync_pending` is 1; once the writes go through, the next flush recomputes the stripe, and it matches (D37, point 6) |
| `test_a_failed_write_of_data_drops_its_delta` | 1 | dm-flakey fails the writes to a data member: a rewrite of one sector fails to write back, `failed` is 1; once the writes go through, the next flush writes it back, `failed` and `resync_pending` are 0, the sector reads back and the stripe matches, the delta counted once (D37, points 3 and 6) |
| `test_old_parity_that_fails_its_crc_has_its_stripe_recomputed` | 1 | A sector of a parity slot changed on the lower device, then a sector of data rewritten: the old parity fails its CRC, `stale_stripes` and `stripe_ops` grow by 1, `crc_mismatches` grows, `resync_pending` is 0 and the stripe matches (D37, point 6) |
| `test_a_discard_alone_has_its_stripe_recomputed_at_the_next_flush` | 1 | A member of a whole stripe discarded, then a flush with nothing written: `stripe_ops` grows by 1, `resync_pending` is 0, and the stripe matches with that member as zeros |
| `test_a_stripe_discarded_whole_has_its_parity_cleared_not_written` | 1 | Every data member of a whole stripe discarded, then a flush: the bits of both parity slots are clear, their old content is still on the lower device, unwritten, and `stripe_ops` does not grow |
| `test_a_rewrite_over_old_data_that_fails_its_crc_recomputes_the_stripe` | 1 | A sector changed on the lower device, then rewritten from above: its old data fails its CRC, the stripe is marked and recomputed, `stripe_ops` grows by 1, `stale_stripes` by 0, and the parity matches, the sector taken from the cache (D37, point 6) |
| `test_a_discard_has_its_stripe_recomputed_at_the_next_write_back` | 1 | A member discarded, then another written: one stripe operation, and the parity matches with the discarded member as zeros; the next write goes by read-modify-write again |
| `test_a_stripe_operation_does_not_write_the_parity_of_a_stripe_marked_at_a_column_before` | 1 | The driver on dm-dust, a stripe S of group 1 and the first member of the next one written and flushed; S marked as the writes of every sector of its last parity fail, and kept so through a suspend; then the leading copy of the metadata block of its first parity fails to read, and the parity of the next stripe in that block is damaged, so the block may not be written from RAM: the resync of the flush gives up the street of the first parity in the worker, which marks S again, and the last parity keeps the parity of the old data though its writes go through again; `resync_pending` stays 1 (D40). A failed write on the device may end after the next street is sent, which the model takes too, so the test makes the failure come from the worker |
| `test_a_pool_of_one_stripe_serves_the_write_backs_of_many` | 1 | With the smallest pools only, skipped otherwise, whose pool holds the parity entries of one stripe: 6 chunks in 6 stripes, `parity_waits` grows, and all 6 stripes match |

### `test_log.py`: the log of dirty stripes (11 tests)

The bitmap of dirty stripes is the log of D32, kept by the order of D37, points 1, 8 and 9, and of D43, point 2. The tests read it from
the lower device, its newer valid copy by generation as the driver does, with the bitmap of written chunks, the
members and the parity, and compute the parity in Python as `test_parity.py` does. The crash tests of the log are
in `test_crash.py`.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_write_back_waits_for_the_bit_of_its_stripe_on_the_device` | 1 | Traced on the test disk: the leading copy of the block of the log of a clean stripe is a FUA write that completes before the data of the stripe is queued, and the trailing copy follows it |
| `test_a_stripe_written_back_stays_dirty_in_the_log_until_a_flush` | 1 | `normal_pools`: chunks of four stripes of both groups written back by age leave exactly those stripes dirty in the log on the device; a flush clears them all, `log_writes` grows, and the parity matches |
| `test_the_first_resume_recomputes_the_stripes_dirty_in_the_log` | 1 | Two stripes written and flushed, the table removed, the parity of both overwritten on the lower device and the bit of one set in the log: the new table logs 1 stripe dirty and recomputes it with no flush, with its CRC; the other stripe, clear in the log, keeps its wrong parity; a flush leaves no bit |
| `test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again` | 1 | m + 1 members damaged on the lower device at one offset and another discarded: the stripe is stuck, keeps its bit through a flush while a stripe written beside it is clear; a new table marks it, tries it at once and finds it stale again; once the damaged members are rewritten, a flush recomputes it and clears its bit |
| `test_a_block_of_the_log_with_a_copy_invalid` | 3 | A bit flipped in the leading, the trailing or both copies of block 0 of the log, then a new table: with one copy, a warning names the valid one, `log_errors` is 1, nothing is marked; with none, an error, all 116 stripes of group 0 dirty and recomputed at once; then a flush writes both copies valid and clear, and the parity matches |
| `test_a_failed_write_of_the_log_keeps_the_write_back_in_ram` | 1 | `dm-dust` fails one write of the leading copy of the log: the flush fails with `EIO`, `log_errors` is 1, nothing of the data reached the lower device and it reads back from the cache; the next flush writes it back, with its parity and no bit left |
| `test_a_discard_logs_the_stripes_of_the_members_written_alone` | 2 | `region_order`: a discard and a write zeroes: over chunks never written `log_writes` does not grow; over a range with three chunks written exactly their stripes are dirty in the log on the device, by one write of both copies; a flush leaves no bit, and the parity matches (D43) |
| `test_a_discard_whose_write_of_the_log_fails_clears_nothing_more` | 1 | `region_order`: `dm-dust` fails one write of the log of group 0 under a discard of a chunk there, partly dirty in the cache, and of one in group 1: `EIO`, `log_errors` grows by 1, both chunks keep their data, that in the cache too, and the parity matches after a flush; the same discard then clears both. `dm-dust` and `dm-log-writes` have no write zeroes |

### `test_defer.py`: deferred parity (18 tests)

With D above 0, set by `dmsetup message`, a write back of a data member leaves the parity of its stripe to a later
catch-up, the parity of its new data kept in RAM (D39). Most tests hold a catch-up back: `dm-delay` makes the reads
of one member of a stripe A answer 5 s late, so the catch-up of A waits, and the worker with it; meanwhile the tests
read the lower device, before the catch-up of a stripe B. They compute the parity in Python as `test_parity.py`
does, of the old data or of the new, and wait for `deferred_stripes` to come back to 0. Two tests keep the worker
busy instead: a thread writes a chunk of group 0 every 50 ms, so that a catch-up that must come first is told from
one of a worker with nothing else to do. The tests of errors damage a chunk on the lower device, or fail its writes
through dm-flakey on 10 + 2 columns, as `test_parity.py` does; each error puts its group under guard.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_deferred_write_back_leaves_the_parity_to_the_catch_up` | 1 | A member each of A and B written whole with D = 1, then a flush: after it both data are on the lower device, both parities still encode the old data, the bits of both stripes are set in the log, `deferred_chunks` grows by 2, `rmw_chunks` and `catch_ups` by 0; once caught up, `catch_ups` grows by 2, the parity matches the new data and a flush leaves no bit |
| `test_the_catch_up_takes_the_deferred_members_from_the_parity_of_new_data` | 1 | The deferred member of B overwritten on the lower device before its catch-up: the parity of B encodes the data written, and `crc_mismatches` and `stale_stripes` do not grow |
| `test_a_member_deferred_already_is_read_before_it_changes_the_parity_of_new_data` | 3 | The deferred member of B written again before its catch-up, whole or in one sector: deferred again, `defer_reads` grows by 1; or with D lowered to 0: B is caught up first and the member goes by read-modify-write, which the test waits for, as it comes after the catch-ups are counted. The parity matches the last data |
| `test_a_chunk_written_in_part_is_read_before_it_is_deferred` | 1 | Three sectors of a member of a whole stripe, with D = 2: `deferred_chunks`, `defer_reads` and `catch_ups` grow by 1, and the parity matches |
| `test_d_bounds_the_deferred_members_of_a_stripe` | 2 | Two members of a stripe written back together: with D = 2 both deferred and one catch-up; with D = 1 one deferred and the other written back by the stripe operation that catches the stripe up; `rmw_chunks` does not grow |
| `test_with_the_pool_full_a_write_back_goes_by_read_modify_write` | 1 | `normal_pools`: groups of 64 MiB, D = 1 and a pool of 1 MiB, 128 stripes at m = 2; 200 chunks of one column written back together: 128 deferred, 72 by read-modify-write, counted by `new_parity_full`, then 128 catch-ups, and every stripe matches |
| `test_a_crash_with_deferred_stripes_has_them_recomputed_at_the_first_resume` | 1 | The lower device copied while A and B wait for their catch-up, with their new data, their old parity and their bits set, then the device removed: the driver on the copy logs 2 stripes dirty and recomputes them at once, with no flush, and both match their new data |
| `test_an_error_puts_its_group_under_guard_until_the_table_is_replaced` | 1 | A CRC mismatch read in group 1 with D = 1, the chunk rebuilt: `guarded_groups` goes to 1, and of a member each of a stripe of group 1 and of group 0 written back, the first goes by read-modify-write, the second is deferred; so again after a suspend and a resume; after a reload of the table with D = 1, `guarded_groups` is 0 and both are deferred; every parity matches |
| `test_the_deferred_stripes_of_a_group_gone_under_guard_are_caught_up_first` | 1 | `normal_pools`: a thread writes a chunk of group 0 every 50 ms, so the worker always has a dirty entry younger than its age of write back; a member of a stripe of group 1 deferred by age, then a CRC mismatch read in group 1, the chunk rebuilt: the stripe is caught up at once, `catch_ups` grows by 1, while the stripes deferred in group 0 wait |
| `test_a_lower_d_has_the_stripes_over_it_caught_up_first` | 1 | `normal_pools`: the same thread; two members of a stripe deferred by age with D = 2, then D lowered to 1: the stripe is caught up at once, `catch_ups` grows by 1, while the stripes of one deferred member wait |
| `test_a_failed_deferred_write_has_its_stripe_recomputed` | 1 | 10 + 2 columns on dm-flakey: a deferred write back of a member of group 1 fails, and the flush with it: the entry fails and its stripe is marked, recomputed by the resync of the flush without its parity of new data, or still marked on the smallest pools, whose crowded sync fails first; `guarded_groups` is 2, as the failed flush counts on every group; once the writes go through, a flush writes the member back and the stripe matches |
| `test_a_deferred_member_that_fails_its_crc_when_read_again_has_its_stripe_recomputed` | 1 | The deferred member of B damaged on the lower device, then written again whole: its read fails its CRC, `crc_mismatches` grows by 8 and `guarded_groups` by 1, B is recomputed with the member written and matches |
| `test_members_that_fail_their_crc_at_the_catch_up_beyond_m_minus_d_leave_the_stripe_stuck` | 1 | The members of B in columns 2 and 3, not deferred, damaged before the catch-up of B: with the deferred member they are three unknowns for m = 2, so the first is not rebuilt (one alone is, see `test_rebuild.py`); `crc_mismatches` grows by 16, the second found by the read of the stripe to rebuild the first, `rebuilt` by 0, `stale_stripes` by 1, `deferred_stripes` comes back to 0, B stays marked and its bit set through a flush; once both are written again, the next flush recomputes B, the second written back without parity as its kind was taken while B was stuck, though the first may unstick B before it is sent |
| `test_a_discard_of_a_deferred_member_has_its_stripe_recomputed` | 1 | The deferred member of B discarded before its catch-up: B is recomputed with the member as zeros, not from the parity of new data: `catch_ups` grows by 1, for A alone |
| `test_a_deferred_member_written_again_once_its_group_is_under_guard_is_taken_out_first` | 1 | While the catch-ups wait, a damaged chunk of group 1 written in part, then the deferred member of B written again: the first fails its CRC and puts group 1 under guard, so the second goes by the stripe operation that catches B up, which takes its old value out of the parity of new data; B matches |

### `test_cost.py`: what a mechanism costs below (9 tests)

A cost test is a benchmark with its answer checked (D47): it takes the bios the driver sends to the lower device from
the tracepoint `block_bio_queue` (`BioTrace` of `harness.py`), puts each in its place of the layout (`Places`, which
`tools/write-cost.py` counts a whole disk by too), and compares the bytes and bios read and written by kind, the
flushes and the FUA writes with what the design says. Exact where the protocol fixes them, bounds where the order of
the write back does. What a sync costs is in the docstring of the file: 1 flush with nothing to write, 2 with
trailing copies, 3 with new bits of the bitmap of written chunks; the tests end with `flush_settled`, whose second
flush costs 1 more. Most are `normal_pools`, as the two metadata areas of the smallest pools crowd and the worker
syncs by itself. Run them apart with `deploy/vm.sh test test_cost.py`.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_first_write_of_a_chunk_costs_its_street_its_parity_and_a_sync` | 1 | `normal_pools`, 30 + 2: one chunk written for the first time and flushed: read, the leading and trailing metadata areas of 1 + m regions; written, 1 chunk of data and m of parity, unread as the bitmap has them as zeros, 1 + m leading metadata blocks with FUA and 1 + m trailing, the bitmap of written chunks once in each copy, the log twice in each, its bit set and cleared; 4 flushes, 6 FUA writes |
| `test_a_rewrite_reads_its_old_data_and_the_old_parity_only` | 1 | `normal_pools`, moved from `test_parity.py`: every data member of a stripe of 8 + 2 written, then one sector of one: its chunk and the two parity slots read, 3 bios, where a stripe operation reads 8; one sector of data written, 2 parities, 3 + 3 metadata blocks, the log 2 + 2, no bitmap; 3 flushes, 6 FUA; `rmw_chunks` grows by 1, `rmw_parity` by 2, `stripe_ops` by 0 |
| `test_the_deltas_of_many_writes_go_into_one_write_of_each_parity` | 1 | `normal_pools`, moved from `test_parity.py`: a sector rewritten in each of the 8 data members of a stripe, then one flush: 8 chunks of data and 2 of parity read, the 2 parities written once each; `rmw_chunks` grows by 8 and `rmw_parity` by 2 |
| `test_a_write_in_a_row_gathers_the_deltas_of_whole_stripes` | 1 | `normal_pools`, moved from `test_parity.py`: 4 + 2 in groups of 64 MiB, regions of 868 slots, 6 interleave units of 128 slots of each data column written in a row, 768 whole stripes, more than the parity pool holds, then a flush: 3072 chunks of data written, and parity and `rmw_parity` at most 5/4 of 2 × 768, as the worker gathers a run of a column inside its unit only and the units go in their order of age (D45); 1536 when written, 6144 with the gather over the region |
| `test_the_log_is_written_once_for_a_stripe_until_a_sync_clears_it` | 1 | `normal_pools`: three chunks written back by age, no flush: the first of a stripe writes its log, both copies with FUA, a second member of it none, a member of a clean stripe both again (D37, point 1) |
| `test_what_a_sync_costs` | 2 | `normal_pools`: a chunk written back by age, then `flush_settled`: written, the trailing copies of 1 + m metadata blocks, the log cleared, its second copy with FUA, and with a chunk written for the first time the bitmap in both copies; 4 flushes with new bits, 3 without; then a flush with nothing to do is 1 flush and nothing else |
| `test_a_deferred_member_costs_its_data_then_a_catch_up_of_the_other_members` | 1 | 4 + 2, D = 2: a member of a stripe written whole goes below alone, unread; its catch-up reads the k − 1 other members, not the deferred one, and writes the m parities, unread; `deferred_chunks` and `catch_ups` grow by 1, `rmw_chunks` and `defer_reads` by 0 (D39, point 1) |
| `test_a_write_in_a_row_with_d_equal_to_m_catches_up_once_for_every_d_plus_1_members` | 1 | `normal_pools`, 4 + 2 in groups of 64 MiB, D = m: 768 whole stripes in a row, then a flush: 3 of the 4 members of each deferred, ⌈k / (D + 1)⌉ = 2 catch-ups of each stripe, 2 × 2 × 768 chunks of parity written, twice a whole stripe, and the 3 members before the last read by the second (D39, [TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md#parity)) |

### `test_rebuild.py`: the rebuild at a read and in a stripe operation (44 tests)

A data member that fails its CRC is rebuilt from the other members of its stripe and its parity, given to the read and
written in place (D42). The stripes are in group 1, which udev does not read, written whole and flushed; the tests
damage members on the lower device and read them; those of a stripe with a deferred member take the stripes of
`test_defer.py` whose catch-up is held; those of a stripe marked for its resync fail the writes of its parity in
dm-flakey or in dm-dust. The reads of `dm-dust` that fail are in `test_lower_errors.py`, the damage of
`test_corruption.py` rebuilt there too. A resync or a catch-up rebuilds a member it reads that fails the same way,
and writes it in place before it computes the parity. In a stripe marked for its resync the members a discard cleared
are tried as zeros, among the unknowns and each by its entry, with its data below, unchecked with a tombstone or
among the unknowns, then with the tombstones among the unknowns too (D44); a
member written back since the last sync is taken by the leading copy of its CRC (D42, point 4). `deploy/farm.py trace` checks the trace of each
against the model (D40).

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_up_to_m_data_members_lost_at_one_offset_are_rebuilt` | 4 | 3, 5, 10 and 64 columns with m of 1, 2, 3 and 4: m data members damaged at one sector each read right, each rebuilt with the others among the unknowns, `rebuilt` grows by m, and the lower device holds each again |
| `test_erasures_are_counted_per_sector` | 1 | Two members damaged at sector 1 and two others at sector 5, m = 2: all four read right (D42, point 2) |
| `test_more_erasures_at_one_offset_than_parities_fail_only_that_sector` | 1 | Three members damaged at sector 2, m = 2: the read of one fails, `rebuild_failed` grows by 1, its other sectors read |
| `test_a_lost_parity_is_an_erasure_too` | 2 | A data member and the first or the second parity damaged at one sector: the other parity rebuilds the member; `crc_mismatches` grows by 2 |
| `test_a_chunk_with_new_data_in_the_cache_is_rebuilt_after_its_write_back` | 1 | A damaged sector of a chunk with another sector dirty in the cache: the read waits for its write back, then rebuilds it; the dirty sector reads |
| `test_a_stripe_to_recompute_is_rebuilt_only_where_both_copies_of_the_crc_accept` | 2 | `normal_pools`, 10 + 2 columns on dm-flakey: a member written back while the writes of the parities fail, so its stripe is marked, then damaged. With new data the parity encodes the old data, which the trailing copy of the CRC still accepts until the flush and the leading one does not: the read fails, `rebuild_failed` grows by 1. With the data it held both copies accept the value: it reads right and is written in place, `rebuilt` grows by 1, its trace `Outside` there, as the model gives each write a value of its own; the stripe stays marked either way (D42, point 4) |
| `test_a_resync_rebuilds_a_member_only_where_both_copies_of_the_crc_accept` | 2 | `normal_pools`, the stripe marked and its member damaged as above, then a flush, whose resync reads the member. With the data it held both copies accept the value: it is rebuilt and written in place, `rebuilt` grows by 1, `stale_stripes` by 0, `resync_pending` is 0 and the stripe matches, its trace `Outside`, as above. With new data the value solved is the old data, which only the trailing copy accepts: `rebuilt` grows by 0, `stale_stripes` by 1, and the stripe stays marked (D42, point 4) |
| `test_a_stale_parity_that_passes_its_crc_is_passed_over` | 2 | `normal_pools`, 10 + 2 columns on dm-flakey: a member written with new data while the writes of the first parity fail, so the stripe is marked, its second parity new and its first still old, which the trailing copy of its CRC accepts; another member damaged at sector 3. The first parity gives a value its CRC rejects, the second the right one: by a read before the resync, or by the resync of the flush, `rebuilt` grows by 1, `rebuild_failed` and `stale_stripes` by 0, the member is in place, nothing is marked and the parity is that of the data |
| `test_a_stripe_to_recompute_does_not_rebuild_a_chunk_with_a_copy_of_its_crc_lost` | 2 | The driver on dm-dust, a stripe of group 1 written whole and flushed; a member written again with the data it held while the writes of the last parity fail, so the stripe is marked, and stays so through the suspend that has the driver read the metadata again, the reads of the trailing copy of the member failing if lost; then the member damaged at sector 3. With both copies it reads right and is written in place; with one the read fails, `rebuild_failed` grows by 1, as the copy left cannot show that the other agrees (D42, point 4) |
| `test_a_member_written_back_since_the_sync_is_rebuilt_by_its_leading_copy` | 2 | `normal_pools`, the driver on dm-dust, four members of a stripe written and flushed; the member in column 0 written with new data while the writes of the last parity fail, so the stripe is marked and the first parity encodes the new data, which only the leading copy of the CRC accepts; then the member damaged at sector 3 before any sync. The leading copy decides, as the member was written back since the last sync: it reads right, `rebuilt` grows by 1, `rebuild_failed` by 0, and it is written in place. So too with the trailing copy lost, its block failing to write at the flush before (`trail_errors` grows): the copy left is the leading one. On the smallest pools the syncs of crowded areas come before the rebuild (D42, point 4) |
| `test_a_member_not_deferred_has_the_deferred_ones_among_its_unknowns` | 2 | The stripe B of `test_defer.py` with its member in column 0 deferred, its catch-up held behind that of A, and the member in column 1 damaged at sector 3, alone or with the member in column 2: the read waits for no catch-up; alone it reads right, `rebuilt` grows by 1 and the lower device holds it again; with the other, three unknowns for m = 2, the read fails and `rebuild_failed` grows by 1 (D42, point 3) |
| `test_a_deferred_member_is_rebuilt_from_the_parity_of_new_data` | 1 | The same stripe with the deferred member and the members in columns 1 and 2 damaged at sector 3: the deferred one reads right, from the parity of new data, and is written in place, beyond the strict protection m − D |
| `test_a_member_is_rebuilt_once_a_deferred_one_of_its_stripe_is_discarded` | 2 | The same stripe, its member in column 1 damaged and its deferred member discarded while the catch-up waits: the damaged one is rebuilt with the discarded one among the unknowns, by a read before the resync and by the resync itself, and written in place; nothing is stuck, and the parity is that of the data with zeros for the discarded member (D43, D44) |
| `test_a_catch_up_rebuilds_a_member_not_deferred_and_writes_it_in_place` | 1 | The same stripe with the member in column 1 damaged at sector 3, then no read: the catch-up of B reads it, solves it with the deferred member among the unknowns, within m − D, and writes it in place before it computes the parity; `catch_ups` grows by 2, `rebuilt` by 1, `stale_stripes` by 0, the lower device holds the member again, and after a flush nothing is marked and the parity of B is that of its new data (D42, point 4) |
| `test_a_member_is_rebuilt_with_the_discarded_ones_its_parity_still_encodes` | 8 | 4 + 2 columns, a stripe written whole and flushed, members discarded and the member in column 0 damaged at sector 3, so that the first try, with them as zeros, fails: one discarded, damaged below too, which only the second try, with it among the unknowns, rebuilds; two, three unknowns then, which only the third try, with their data below, rebuilds; two, the first written again since the flush, which only the leading copy of its CRC accepts; two, the first damaged below too, which the third try has among the unknowns, the other with its data below. By a read before the resync, then a flush, or by the resync of the flush: `rebuilt` grows by 1, `rebuild_failed`, `stale_stripes` and `read_errors` by 0, the member is in place, nothing is marked and the parity is that of the data with zeros for the discarded members. On the smallest pools the syncs of crowded areas put the tombstone in their CRCs before the rebuild, so the third try takes their data below unchecked; the case of two, the first damaged below too, is `normal_pools`, as the tombstone hides that damage and the fourth try has three unknowns for two parities (D44, its limits) |
| `test_a_discarded_member_is_read_quietly` | 3 | The driver on dm-dust, 30 + 2 columns, four members of a stripe written, the one in column 0 damaged at sector 3 and the one in column 1 discarded: the second try has the 26 never written among the unknowns, so only the third, their CRCs zeros as zeros, may rebuild. With the data below of the discarded one intact it is known; damaged there or failing to read in dm-dust, it is an unknown, which the two parities suffice for with the member read. On the smallest pools a sync of crowded areas puts the tombstone in its entry first: it is known unchecked then, and damaged below an unknown of the fourth try. The read is rebuilt and written in place either way, `rebuilt` grows by 1, `rebuild_failed` and `read_errors` by 0 and `crc_mismatches` by 1, that of the member read alone (D44, point 6) |
| `test_a_sync_before_the_resync_leaves_a_tombstone_the_rebuild_takes` | 6 | The driver on dm-dust, 30 + 2 columns, four members of a stripe written and flushed, those in columns 1 and 2 discarded, or the one in column 1 alone; then a barrier, a chunk of group 0 written back twice, or a sync of crowded areas, a chunk written in each data region of group 0 at once, or the barrier and a crash, the driver removed while the writes of dm-flakey fail and created again: both copies of the entries of the discarded members hold the tombstone on the lower device. The member in column 0 damaged at sector 3, and the one discarded alone damaged below too: the read, or after the crash the resync of the first resume, rebuilds it, with two discarded by the third try, which takes their data below unchecked, three unknowns for two parities otherwise, with one by the fourth, which has it among the unknowns; `rebuilt` grows by 1, `rebuild_failed` by 0, the member is in place; after a flush nothing is marked or stale and the entries hold zeros in both copies (D44, points 3 and 4) |
| `test_the_tombstones_go_once_the_stripe_has_no_data_left` | 1 | 4 + 2 columns, a stripe written whole and flushed, three members discarded and a barrier: their entries hold the tombstone in both copies; the last member discarded too and a flush, whose resync of the stripe with no data left reads nothing: the entries of all four hold zeros in both copies |
| `test_a_deferred_member_has_a_deferred_one_discarded_among_its_unknowns` | 1 | The stripes of `test_defer.py` with D = 2: the members of B in columns 0 and 1 deferred, the one in column 1 discarded while the catch-up of A holds the worker, and the one in column 0 damaged, its read queued before the worker takes the discard: it is rebuilt from the parity of new data with the discarded one among the unknowns, not as zeros, and written in place; after a flush nothing is stale or marked and the parity of B is that of its data with zeros for the discarded one (D44, point 5) |

### `test_bitmap.py`: the bitmap of written chunks (32 tests)

Groups of 16 MiB, one block of the bitmap each, on 48 MiB of random data, three groups.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_device_of_random_data_reads_zeros_once_formatted` | 1 | The whole device reads as zeros, with no metadata area read and every chunk counted in `unwritten_reads`; before the bitmap it failed its CRC |
| `test_a_first_write_reads_back_with_zeros_around_it` | 1 | One sector, a whole chunk, a write across chunks, the ends of groups 0 and 1, written for the first time: each chunk reads the data with zeros around it, before and after the target is created again, and nothing was read to settle its copies |
| `test_a_bit_reaches_the_device_only_with_a_flush` | 1 | Written back by age, both copies of the block keep generation 1 and the bit clear; after a flush both are valid, of generation 2, with their group, index and role, and only that bit; a flush with no new bit writes nothing |
| `test_a_reload_keeps_the_bits_the_old_table_sets` | 2 | A chunk written, still in the cache or written back by age, then `dmsetup reload` and `resume`: the chunk reads under the new table, and a sector written there keeps the rest of the chunk after the target is created again. It failed with the bitmap read in the constructor |
| `test_one_damaged_copy_is_covered_and_repaired` | 4 | The leading or the trailing copy damaged: the chunk reads, `single_blocks` 1 and a warning; a flush rewrites the copy with the generation and the bits of the other; with a read only table it stays damaged |
| `test_the_copy_with_the_larger_generation_is_taken` | 2 | One copy put back to an older valid version: the chunk of the newer reads |
| `test_an_older_copy_is_rewritten_before_the_newer_is_lost` | 4 | One copy put back to an older valid version, then a flush, then the newer copy damaged: after a first write to another chunk of the block the chunk of the newer reads, and so it does after a flush alone, as the creation marked the block to be written in both copies |
| `test_a_block_of_another_place_or_device_is_not_taken` | 5 | The leading copy with another group, index or role, or a CRC from another salt, all with generation 100 and no bits: not taken, the chunk reads from the trailing copy. The same copy with nothing wrong is taken, and the chunk then reads as zeros: the positive control |
| `test_a_block_invalid_in_both_copies_makes_its_range_read_only` | 1 | Both copies damaged: a warning, `read_only_blocks` 1; a written chunk reads, one never written fails its CRC, a write there fails and is counted; group 1 is written and read; the damaged copies are never written |
| `test_a_zeroed_chunk_in_a_read_only_block_never_reads_its_old_data` | 2 | A chunk discarded, or zeroed by write zeroes, and flushed reads zeros; with its block then invalid in both copies it fails its CRC, as its entries are zeroed, while the chunk after it, written with it, reads its data. A strict `xfail` until 2026-11-30 |
| `test_a_discard_touching_a_read_only_block_fails_whole` | 1 | A discard across the end of group 0, whose block is invalid in both copies, into group 1: it fails, is counted in `refused_writes`, and the chunks of group 1 keep their data |
| `test_a_discard_across_interleave_units_is_refused_by_any_of_them_read_only` | 1 | Groups of 256 MiB and an interleave unit of 1 slot: the last data column of stripe 0 is in a block of the bitmap after that of column 0 of stripe 1, which comes next in the logical order; with the first block invalid in both copies a discard of the two chunks is refused and counted in `refused_writes`, the second keeps its data, and a discard of the two chunks after them, both in block 0, goes through (D45) |
| `test_the_superblock_of_every_other_group_is_checked` | 4 | The superblock of group 2 zeroed, of another device or of another generation: the device is created, `bad_superblocks` 1 and the reason in the log; unchanged, 0 |
| `test_a_flush_fails_when_the_first_copy_of_a_block_fails_to_write` | 1 | Over `dm-dust` failing one write of the leading copy: the flush fails, the error is counted, no copy has the bit; the next flush writes both, and the chunk reads after the target is created again |
| `test_a_second_copy_that_fails_to_write_is_counted` | 1 | Over `dm-dust` failing one write of the trailing copy: the flush succeeds, the error is counted, the leading copy has the bit, the chunk reads after the target is created again |
| `test_a_copy_that_failed_to_write_is_written_first_with_the_next_change` | 1 | `normal_pools`, over `dm-dust` failing two writes of the trailing copy: the first leaves the leading copy alone with the bit; the next change goes to the trailing copy first, refused again, so the flush fails and the leading copy is as it was; the next flush writes both, and both chunks read after the target is created again |

### `test_discard.py`: discard and write zeroes through the bitmap (25 tests)

Five chunks written and flushed; the discards start in the chunk before the middle one, or at it, and the
write zeroes go from sector 3 of the chunk before it to sector 5 of the chunk after it.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_the_device_offers_discard_in_chunks_and_write_zeroes` | 1 | In sysfs: `discard_granularity` 4096, `discard_max_bytes` and `write_zeroes_max_bytes` at least 1 GiB, as the lower device has write zeroes |
| `test_a_discard_reads_zeros_in_whole_chunks_and_keeps_the_ends` | 1 | From sector 3 of one chunk to sector 5 of the third after it: the two whole chunks read as zeros, without a lower read, the ends keep their data, `discarded_chunks` 2. The block layer sends the unaligned head as a discard of its own |
| `test_a_discard_inside_one_chunk_changes_nothing` | 1 | Sectors 1 to 6 of a chunk: counted, no chunk discarded, the data unchanged |
| `test_a_discard_writes_no_data_below` | 1 | Only both copies of one block of the log of dirty stripes reach the lower device at the discard (D43); after a flush its slot still holds the old data, and the chunk reads zeros |
| `test_a_flushed_discard_zeroes_both_copies_of_the_metadata_of_its_chunk` | 1 | Both copies of the metadata sector of the chunk are unchanged after the discard; after a flush the entry of the chunk is zeros in both, and the entries of its neighbours are as before |
| `test_a_discard_of_chunks_never_written_reads_no_metadata` | 1 | In a region udev does not read, after recreating the device: a discard of 16 chunks never written and a flush read no metadata area; a discard of the written chunk of the region and a flush read its area and those of the parity slots of its stripe, whose bits the resync clears, and the chunk reads zeros |
| `test_data_in_the_cache_is_dropped_by_a_discard` | 1 | A chunk still dirty in the cache is dropped: no dirty entry left, zeros, and after a flush its slot below is still zeros |
| `test_a_discard_survives_recreating_the_device` | 2 | After a flush, or only the sync of the suspend, the target created again reads the chunk as zeros and the next one as written |
| `test_a_write_after_a_discard_is_written_whole_after_a_barrier` | 1 | One sector written after a discard: one barrier, no read to settle, and after the target is created again the sector with zeros around it |
| `test_a_second_write_after_a_flushed_discard_needs_no_barrier` | 1 | Once a flush has put the cleared bit on the device, a write back of the chunk takes no barrier |
| `test_blkdiscard_of_the_whole_device_is_one_discard` | 1 | `blkdiscard` of the device: one discard reaches the target, every chunk is discarded, the chunks read as zeros |
| `test_fstrim_on_ext4_keeps_the_files` | 1 | `mkfs.ext4` discards the device; two files of 4 MiB, one deleted, `fstrim` discards at least its chunks, `e2fsck -fn` is clean and the other file intact after a remount |
| `test_write_zeroes_reads_zeros_and_keeps_the_neighbours` | 1 | `BLKZEROOUT`: the range reads as zeros, the rest as written; the two whole chunks without a lower read; the counters of discards unchanged |
| `test_write_zeroes_survives_recreating_the_device` | 2 | After a flush, or only the sync of the suspend, the target created again reads the same |
| `test_write_zeroes_over_data_in_the_cache` | 1 | Five dirty chunks: the whole chunks drop their data, the ends are zeroed in the cache; the same after a flush and the target created again |
| `test_blkdiscard_z_zeroes_through_write_zeroes` | 1 | `blkdiscard -z` of the range: zeros, and the whole chunks read without a lower read, which ordinary writes of zeros would not give |
| `test_write_zeroes_inside_one_chunk_zeroes_only_its_sectors` | 1 | Sectors 2 to 4 of a chunk: only they read as zeros, before and after the target is created again |
| `test_a_read_during_a_discard_never_returns_data_older_than_the_last_write` | 2 | `normal_pools`: 30 regions written and flushed, then each written again and cleared, by a discard or a write zeroes, with the newer data still in the cache and 4 threads reading the region: every chunk read is the newer data or zeros, never the older data below |
| `test_a_discard_across_interleave_units_clears_its_chunks_alone` | 4 | An interleave unit of 3 slots: a discard or a write zeroes of logical chunks 2 to 9, which lie in four units of columns 0 to 3, written back or in the cache: they read as zeros, before and after a new table, `discarded_chunks` grows by 8 for a discard; chunks 0, 1, 10 and 11, and chunks 90 and 93 in slots 3 of columns 0 and 1, keep their data (D45) |

### `test_lost_writes.py`: writes acknowledged and lost (9 tests)

Three chunks written and flushed. The faulty layer is loaded after a write from above and before its write
back by age, dropping writes to the data slot of the chunk, a copy of its metadata sector or a copy of the
block of the bitmap, then `linear` again; each test checks on the lower device that the write was dropped.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_lost_data_of_a_rewrite_is_rebuilt_at_once` | 2 | A whole chunk and one sector: the chunk is fresh until the sync, so the old data fails the leading copy at the first read, before the flush (D51), and the new data is rebuilt from the parity, which its write back updated, and written in place: `crc_mismatches` and `rebuilt` grow by the sectors lost, and nothing more is rebuilt after the flush; it reads after the target is created again; the other sectors keep the old data. Before D51 the old data read until the flush |
| `test_lost_data_of_a_first_write_is_rebuilt_at_once` | 1 | A chunk never written: its zeros fail the CRC, the new data is rebuilt at once, and reads after a flush and a recreation |
| `test_a_lost_leading_copy_is_covered_by_the_trailing_one` | 1 | The leading metadata sector dropped: the new data reads before and after the flush and a recreation, the copies differ on the device; the next write back reads the chunk to settle it, with no mismatch, and the copies are equal again |
| `test_data_lost_with_both_copies_of_its_metadata_passes_as_old` | 1 | The blind spot, pinned, in group 1, which udev does not read: the data and both metadata sectors dropped through the flush: the old data reads without an error after the target is created again. A read before that would find the old data failing the CRC the driver holds in RAM, rebuild the new data and write it in place, where the old CRCs on the device fail it afterwards. Its control is the rewrite test, which differs only in the trailing copy |
| `test_a_lost_copy_of_a_block_of_the_bitmap_is_covered_by_the_other` | 2 | A first write whose leading or trailing copy of the block is dropped: that copy keeps its old generation, and the chunk reads after the target is created again |
| `test_old_data_put_back_is_found_once_the_new_was_read` | 2 | A rewrite flushed, the target created again, the new data read and flushed, then the old data put back in its slot: it fails its CRC with both copies written, and with the trailing copy lost, as the read settled the chunk, and the new data is rebuilt: `rebuilt` grows by 8 |

### `test_lower_errors.py`: the lower device fails (39 tests)

`dm-dust` with 512-byte blocks fails reads of chosen sectors of the lower device, and writes to them a
chosen number of times; a write to such a sector clears it. Some tests load `dm-flakey` in its place. A data
sector that fails to read is rebuilt from its stripe and written in place, which clears it (D42); a test that wants
its read to fail fails the parities of the stripe at its offset too.
The 116 chunks of region 0 are written first, whose entries fill two metadata blocks, the second padded, and the
second chunk gets the failures. A
sector of a metadata block that fails fails the whole block, as the driver reads and writes whole blocks, so the
tests of a failed block read whole chunks: each read of a chunk of a block failed in both copies reads the area
again, which one sector at a time would take minutes.
The tests of the counters look at how much a counter grows, as earlier I/O of the test may count too.
The device has two groups of 16 MiB, so that the trailing copy of region 0 is in region 1: `dm-dust` takes an empty
flush, whose sector is 0, for a write to block 0. A failed metadata block is failed in both copies, but where
a test says one copy; a write is followed by two flushes, so that the trailing copy is written before the test
goes on.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_failed_data_sector_is_rebuilt_and_written_in_place` | 2 | First and last data sector, read alone: the data reads right, `read_errors` and `rebuilt` grow by 1; the write in place cleared it, so a read of all the chunks fails no read |
| `test_a_failed_write_in_place_leaves_the_sector_to_rebuild_again` | 1 | The sector fails a write too: the read gets the data, `write_errors` grows by 1; the next read rebuilds it again, and its write clears it, so the third rebuilds nothing |
| `test_failed_data_sector_and_its_parity_fail_only_its_reads` | 2 | First and last data sector, with the parities of the stripe at its offset: read one at a time, only that sector fails; a read over all the chunks fails; the first chunk reads correctly |
| `test_failed_metadata_sector_fails_only_the_chunks_of_its_block` | 1 | `region_order`: metadata dropped from RAM first: the 64 chunks of that metadata block fail, the other 64 read, as the failed read of the area is retried one block at a time |
| `test_metadata_block_failed_in_one_copy_fails_nothing_and_warns` | 2 | Metadata dropped from RAM first. The leading or the trailing block fails: everything reads, with a warning that the chunk is read with one copy; a write of the chunk warns too and rewrites both copies, equal on the lower device, and after the metadata is read again no warning is left |
| `test_a_failed_leading_block_is_rebuilt_from_the_trailing_copy` | 2 | `region_order`: on 34 regions of data, so that the area of region 0 is read into one that held another region, with the first chunks of region 1 written too: the last sector of the first or of the last, padded, leading block fails, a write of one chunk there makes the block equal to the trailing one, and every chunk reads back |
| `test_a_block_rebuilt_from_one_copy_keeps_its_neighbours_readable` | 4 | `region_order`: a chunk rewritten, then the copy that holds the CRC of its data fails to read, a neighbour is written and the block healed: with the copies equal the chunk reads; with them left as a crash after the data leaves them, the write back of the neighbour fails until the block heals, then both read; as a crash before the data leaves them, the parity of the stripe old too, as it is written after the data, the trailing block is left and both read; with the failed copy healed before the neighbour is written, it is read again and both read |
| `test_failed_trailing_write_is_counted_and_warned` | 1 | A sector of the trailing block fails to write once: the write and its flush succeed, `trail_errors` is 1, a read warns about one copy; the next write of the chunk restores the copy |
| `test_device_works_again_once_the_sector_reads` | 1 | `region_order`: metadata dropped from RAM first. A failed data sector and a failed sector of a metadata block, then cleared: everything reads back, no error state stays in the driver, an area that failed to read is not kept |
| `test_write_fails_when_its_metadata_block_does_not_read` | 3 | `region_order`: metadata dropped from RAM first. A whole chunk, one sector, and a whole neighbouring chunk with its entry in the same block: the write or its flush fails with `EIO`, as the block holds the entries it has to keep; the other chunks read. What the chunk holds after it is open |
| `test_failed_write_is_reported` | 4 | The data sector, or the sector of the metadata block, of a whole chunk or of one sector fails to write once: the write or its flush fails with `EIO` and `write_errors` grows, the next one succeeds, the other chunks read. The metadata is in RAM, so the write back does not read the block, which `dm-dust` would fail too |
| `test_a_write_back_that_failed_leaves_the_trailing_copy` | 1 | Every sector of the data of a chunk refuses its writes, the leading copy takes the new CRCs: after two failed flushes the trailing copy on the lower device is as it was. The driver removed with the new data in RAM alone, as a crash would leave the lower device, the chunk reads its old data |
| `test_writes_fail_while_reads_go_on` | 1 | `dm-flakey` with `error_writes`: whole, partial and crossing writes fail on their flush and stay in the cache, so they read back, and every flush fails; once `dm-linear` is back a flush writes them back and the device takes writes again |
| `test_a_cache_full_of_failed_chunks_refuses_writes` | 1 | `dm-flakey` with `error_writes` under a device larger than the cache: writes of 1 MiB are taken in until every entry has failed, at most 64 MiB, then refused with `EIO`; what was taken in reads back, and reaches the lower device once `dm-linear` is back |
| `test_a_failed_read_is_counted_and_logged_with_the_device` | 1 | A failed data sector read alone and rebuilt, failed again before each read: `read_errors` grows by 1, and the log names the device as `dmsetup` does, the logical sector and the sector on the lower device |
| `test_a_failed_metadata_read_is_counted_in_blocks` | 1 | With groups of 64 MiB, whose regions hold 8 metadata blocks: three metadata blocks of the leading copy fail, metadata dropped from RAM: everything reads, and `metadata_read_errors` grows by a multiple of 3, as each read of the area counts each block; udev reads it a number of times not known |
| `test_a_failed_flush_is_counted` | 1 | `dm-flakey` with `error_writes` and nothing to write back: the flush from above fails, `flush_errors` grows by 1 and `write_errors` not; with `dm-linear` back the flush succeeds |
| `test_a_chunk_written_back_again_after_a_failed_flush_takes_a_barrier` | 2 | A chunk written back by age twice: one barrier with no flush between, and one with a failed flush between, as it made nothing durable |
| `test_a_chunk_whose_barrier_fails_is_not_written_back` | 1 | `dm-flakey` with `error_writes` before the second write back: its barrier fails, so the entry fails with no write back sent, `write_errors` unchanged; with `dm-linear` back a flush writes it, and it reads back |
| `test_a_reload_after_a_failed_suspend_takes_the_bitmap_of_the_old_table` | 4 | `dm-flakey` with `error_writes` during a `dmsetup reload` and `resume`, so the suspend of the old table fails to write its bitmap: the new table says it took the bitmap of the old one. `[written]`: a chunk first written and written back before reads its data, and after a flush and recreating the device too. `[discarded]`: a written chunk discarded before reads zeros, its first write back under the new table takes one barrier, or a crowded flush on the smallest pools, and the data reads back after recreating. `[at the resume too]`: the flushes of the resume are refused as well, so the new table is shut (D50): it reads by the bitmap it took, and still has it at the next resume, which opens it; `[at the suspend]`: the device is well by the resume |
| `test_a_removal_after_a_failed_suspend_says_the_bits_are_lost` | 1 | The same with `dmsetup remove`: the destructor says one block of the bitmap is lost, and the chunk reads zeros under the next table |
| `test_the_first_error_raises_one_device_mapper_event` | 1 | A failed read, rebuilt: `dmsetup wait` sees one event; three more failed reads, each rebuilt, raise none |
| `test_write_zeroes_is_not_offered_over_a_lower_device_without_it` | 1 | `dm-dust` has no write zeroes, nor then has the driver; `BLKZEROOUT` zeroes with ordinary writes, so after a flush the chunks read from the lower device |

### `test_metadata.py`: metadata in RAM (8 tests)

What keeping the metadata of a region in RAM saves on the lower device, counted in `/sys/block/<lower>/stat`,
and when the driver reads it again, counted in `metadata_loads` of `dmsetup status`. 32 areas are kept, each
with both copies; and when the trailing copy is written. The whole file is `region_order`.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_write_back_reads_nothing_when_the_metadata_is_in_ram` | 1 | After a first write of the region, a one-sector write and a write of the neighbouring chunk, with their flushes, read no metadata from the lower device, only the chunk of the one-sector write for its old data, and the two parity slots of its stripe for their old parity; every sector reads with its CRC |
| `test_a_read_takes_one_lower_read_when_the_metadata_is_in_ram` | 1 | A read of a chunk written before reads the lower device once, for its data |
| `test_a_region_is_read_once` | 1 | In regions udev does not read: reads of 7 chunks of a region, written before, read its metadata once, a read in the next region once more |
| `test_a_suspend_drops_the_metadata` | 1 | A second read of a region reads no metadata, a read after a suspend and resume does |
| `test_the_least_recently_used_region_is_dropped` | 1 | 32 regions udev does not read fill the areas, the first is used again, then a new region takes the place of the second, not the first |
| `test_data_is_right_after_its_region_was_dropped` | 1 | A chunk and then one sector of it written in each of 34 regions, so areas are dropped and read again in between: after the metadata is dropped, every sector reads with its CRC |
| `test_the_trailing_copy_is_written_after_a_flush` | 1 | A chunk written back by age has its leading copy on the lower device and not yet the trailing one; after a flush the two are equal, and the driver flushed nothing by itself |
| `test_the_driver_flushes_by_itself_when_half_the_areas_are_pinned` | 1 | Chunks written back by age in 13 regions, each in a stripe of its own, leave the trailing copies unwritten; in 36 regions, more than there are areas, the driver flushes and writes them by itself (`crowded_flushes`) instead of waiting for an area for ever; every chunk reads back after the metadata is read again |

The fio tests, on more than 500 MiB, drop and read areas again all the time.

### `test_drive.py`: the emulated drive (10 tests)

What a test on the emulated drive takes for granted; all but the last use it alone, without the driver.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_write_is_durable_once_flushed` | 1 | A write reads back and is not on the medium; after a flush it is, and a write after that is gone with the power |
| `test_a_fua_write_is_durable_alone` | 1 | A write with FUA is on the medium, the write before it still only in the cache |
| `test_a_loss_of_power_keeps_the_sectors_named` | 1 | A write torn in the middle: its first half new, the rest old |
| `test_the_write_chosen_fails` | 3 | The second of three writes refused, refused but written, or lost: `EIO` or not, its data there or not, the other two whole |
| `test_a_flush_refused` | 2 | `EIO` and nothing durable; the next flush makes all of it durable, or all but the write the refused one dropped |
| `test_the_state_after_any_request` | 1 | The state built from the requests is the one the drive had, after each of four writes, one with FUA, and a flush |
| `test_the_drive_outlives_the_host` | 1 | Under the driver: a chunk only in the cache is gone after a loss of power, the one flushed is not; after a restart of the host the next table reads what was written |

### `test_enumeration.py`: the enumeration of faults is what it says (14 tests)

The [enumeration of faults](#the-enumeration-of-faults) itself takes the farm for hours and is not among the tests; these check its engine,
`tests/enumeration.py`, and its checker, `tools/check-enumeration.py`. All but the last need no driver.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_loss_of_power_decided_at_the_first_read_gives_every_state` | 1 | A reader whose reads depend on what it finds sees the same after a loss of power with each block decided at its first read as with every version of every block tried, one block torn among them |
| `test_a_flush_that_drops_decided_at_the_first_read_gives_every_state` | 1 | So after a refused flush that drops any blocks of the cache |
| `test_a_block_kept_at_a_refused_flush_may_be_torn_by_a_loss_of_power` | 1 | So with a refused flush and then a loss of power: a block kept and not read since is still in the cache, and is lost, lands or is torn, one block torn at a time |
| `test_a_write_over_an_open_block_closes_it` | 1 | A block written over before anything read it leaves nothing to choose |
| `test_the_history_allows_what_the_contract_does` | 1 | The promises for a sector after a write, a flush, a refused one, a loss of power and a restart of the host, as in `model/Contract.tla` |
| `test_faults_that_exclude_each_other_count_only_with_the_run_of_the_one` | 1 | Records written by hand, of two reads, the second sent only where the first succeeds: whole; not whole with a pair left out, or whose requests are not those of the one fault |
| `test_of_many_blocks_a_flush_dropped_the_choices_near_alike_are_tried` | 1 | With no drive: of 16 blocks a flush dropped or kept, the engine gives the 1394 choices where up to three are unlike all the others, each once, and the checker finds them whole, and not whole with one left out |
| `test_a_drifted_run_of_many_blocks_counts_with_blocks_not_read` | 1 | With a bench of no drive: of 16 blocks a flush dropped, where every data block is kept the parities are not read, and a read in the background moves to another epoch, as in the write of a whole stripe: that run counts as drifted, not diverged, and the checker finds the enumeration whole |
| `test_of_many_blocks_of_two_flushes_the_requests_between_follow_the_first` | 1 | With a bench of no drive: two flushes drop 6 blocks each, and what was kept of the first changes the requests before the second: no run diverges, and the checker finds the enumeration of pairs whole |
| `test_a_run_that_did_not_read_a_block_it_decided_goes_on_with_those_it_read` | 1 | With a bench of no drive: of 12 blocks a flush dropped, where the first is kept the driver reads another block instead of the last: the cases of that block are tried, and the checker finds the enumeration whole, and not whole without them |
| `test_the_shards_of_the_first_fault_are_the_same_in_every_worker` | 1 | With a bench of no drive: two workers, each a shard of the single faults, one of which saw a read in the background the other did not: together they try every fault, as a fault goes to a shard by its name and not by its place in the list |
| `test_the_losses_of_a_run_count_whatever_the_order_its_blocks_were_read` | 1 | Records written by hand: a worker that read two blocks in the other order names a run by one of them, another names it by both and tries its losses: whole; not whole where the two runs differ in a block |
| `test_a_short_enumeration_is_whole_and_a_cut_one_is_not` | 2 | On the driver, in two parts: every single fault of a read, and, `slow`, every loss of power of a write. The checker finds each whole, and not whole with one branch taken out of its log |

### `test_resume.py`: the flush of a resume and the table shut (9 tests)

On the [emulated drive](#how-a-test-runs), what a table does at its resume before it reads anything (D50). Three states of a chunk are told
apart by their data, old, new and next; a test that looks for what a loss of power leaves takes the power away after each
request of the write back under test that made anything durable, with nothing of the cache kept, and reads the chunk each time: any of
the states the contract allows, never an error.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_resume_flushes_before_it_reads` | 2 | A new table sends a flush before it reads the block of the bitmap, the same one resumed before it reads anything |
| `test_a_discard_in_the_cache_at_a_restart` | 1 | The clear of a bit only in the cache of the drive as the host restarts, the trailing copy of the CRC still older: the chunk reads zeros, is written again, and reads after any loss of power |
| `test_the_same_table_after_a_suspend_that_failed` | 1 | The flush of a suspend refused, the same table resumed, the chunk read, which settles it, and flushed: it reads after any loss of power |
| `test_a_flush_refused_drops_what_the_table_read` | 1 | The first flush after a restart of the host is refused and drops the trailing copy of a CRC, the next one succeeds; the chunk is written again and reads after any loss of power |
| `test_a_table_whose_flushes_are_refused_is_shut` | 1 | Exactly three flushes; the chunk reads; a write, a discard and a flush fail, the drive gets no write, also though the read found copies that differ; with the drive well a suspend and a resume open the table, and a write is durable |
| `test_a_table_that_was_shut_reads_the_bitmap_again` | 1 | A table shut reads zeros by the clear of a bit in the cache of the drive; a flush of its next resume is refused and drops it: the chunk reads its data then, is written, and reads after any loss of power |
| `test_a_table_shut_rebuilds_without_a_write` | 1 | A damaged sector under a table shut: read rebuilt, the drive gets no write; opened, the table writes it in place |
| `test_a_table_shut_keeps_the_data_it_could_not_write` | 1 | Every write and flush refused from the suspend on: the data is in RAM alone and reads, over two resumes; with the drive well it is durable after a flush |

### `test_fresh.py`: a fresh chunk by its leading copy only (4 tests)

On the [emulated drive](#how-a-test-runs), a chunk A, never read by udev, and another data member of its stripe, both written and
flushed; then the drive loses the write back of A, or a refused flush drops the parity, and the data before must not pass by the
trailing copy of the CRC, which still holds it until the sync (D51). Each fails on the driver before D51.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_lost_write_beside_a_discard_of_another_member` | 2 | The write back of A lost, then the other member discarded, which marks the stripe, its parity entry written back by age or still in the cache: after a flush A reads its new data, rebuilt. Before D51 the resync took the old data of A into the parity, and A failed its reads (finding 55) |
| `test_a_lost_deferred_write_beside_a_discard_of_another_member` | 1 | The same with D = 1, A written back deferred (`deferred_chunks` 1): A is rebuilt from the parity of new data, or from the parity of its catch-up |
| `test_a_parity_dropped_does_not_rebuild_the_old_data` | 1 | `normal_pools`. The flush of the sync after the write back of A refused, dropping both parities of the stripe; A reads new, then is damaged below: its read fails, where before D51 the rebuild gave the old data, which the trailing copy accepted (finding 60) |

### `test_pin_marks.py`: the pin marks until the last flush (9 tests)

On the [emulated drive](#how-a-test-runs), the pin marks of an area kept over a suspend whose sync failed, handed to the next table,
and kept by a sync whose last flush is refused (D52). A chunk is written old and flushed, then new; a read gives new or an error,
never old by the trailing copy of its CRC. Each fails on the driver before D52.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_suspend_whose_sync_dropped_the_data_keeps_the_marks` | 2 | The flush of the sync of a suspend refused, dropping the data written back; the same table resumed, or a new one loaded, and flushed: the chunk does not read old (finding 66) |
| `test_a_last_flush_refused_keeps_the_marks` | 1 | `normal_pools`. A flush refused dropping the data, then the last flush of the next sync refused dropping the trailing copy; a suspend and a resume: the chunk does not read old (finding 70) |
| `test_a_write_back_after_a_refused_last_flush_takes_a_barrier` | 1 | `normal_pools`. The last flush of a sync refused; the next write back of the chunk takes a barrier (`barriers` grows), and the chunk reads after any loss of power in it (finding 45) |
| `test_the_entries_of_a_discard_before_a_failed_suspend_are_zeroed` | 2 | A chunk discarded, the flush of the suspend refused, the same table or a new one flushed: both copies of its entry are zero below, and it reads zeros |
| `test_the_entries_zeroed_before_a_refused_last_flush_are_zeroed_again` | 1 | A chunk discarded; the last flush of the sync that zeroes its entries refused, dropping the writes of both copies: after the next sync both copies of its entry are zero below |
| `test_a_removal_after_a_failed_suspend_says_the_marks_it_loses` | 1 | `normal_pools`. The flush of the suspend refused, then a removal: the kernel log says the pin marks of how many chunks are lost |
| `test_a_table_read_only_holds_the_marks_handed_to_it` | 1 | The flush of the sync of a suspend refused, dropping the data, then a table read only: the chunk does not read old, and the drive gets no write |

### `test_read_only.py`: a table read only writes nothing (3 tests)

On the [emulated drive](#how-a-test-runs), a table loaded with `dmsetup create --readonly` after the host went, the drive as a crash
or damage left it (D53). Each fails on the driver before D53.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_table_read_only_settles_nothing` | 1 | The copies of the CRC of a chunk different, the data new: it reads new, twice, the drive gets no write, and a flush from above reaches the drive (finding 62) |
| `test_a_table_read_only_rebuilds_without_a_write` | 1 | A damaged sector: each of two reads rebuilds it (`rebuilt` 1, then 2), the drive gets no write and keeps the damage (finding 62) |
| `test_a_table_read_only_rebuilds_by_the_rule_of_a_stripe_marked` | 1 | `normal_pools`. A crash amid a write back, the data and the parity old below, the leading copy of the CRC new, the data damaged: the table marks the stripe by the log (`resync_pending`), and the read fails, where before the old data came back by the trailing copy (finding 38) |

### `test_flush_errors.py`: a flush fails when a write back failed meanwhile (1 test)

On the [emulated drive](#how-a-test-runs), what a flush from above answers when a write back it waits for fails.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_a_flush_fails_when_a_write_back_failed_and_was_written_over` | 1 | The leading metadata of the write back of X refused and that of Y held by the drive, while X is written again from above: the flush fails; after the next flush and a loss of power X reads its last data (finding 54) |

### `test_lifecycle.py`: the device and the module come and go (4 tests)

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_suspend_and_resume_under_load` | 1 | `slow`: `dmsetup suspend` and `resume` over and over while fio writes and verifies 4 areas with 1 MiB requests, far more than the cache holds. Whether writes wait in `dcorr_map` for a free entry depends on the speed of the write back and is checked in `test_cache.py` instead |
| `test_table_reload_under_load` | 1 | `slow`: the same with `dmsetup reload` and `resume`, which builds a new target and destroys the old one |
| `test_module_unloads_only_without_devices` | 1 | `rmmod` fails while a device exists, succeeds without one; loaded again, the device works |
| `test_nothing_leaks` | 1 | `slow`: a device that did I/O, then removed: the rescuer threads of its three workqueues are gone (and were there while it existed), and `kmemleak` reports nothing allocated by the driver |

`kmemleak` does not catch everything here. A context left behind by `dcorr_dtr` was not reported in a minute of
scans, and showed up only after more devices had come and gone. The likely reason: per-bio data is not cleared
when a bio is allocated again, so bios in the reserves of the bio pools still hold the old `read->dc`, and
`kmemleak` takes that for a reference. It also reports a leak only a few scans after it, so a leak from an
earlier test of the same boot may show up in this one. The workqueues are checked directly for that reason.
The pages of the cache and of the metadata in RAM come from `alloc_page`, which `kmemleak` does not track, and
are not checked. The
tables of the device are small enough for `kmalloc`, so `/proc/vmallocinfo` does not show them; it showed the
lock table, which is gone.

### `test_target.py`: arguments, table and limits of the target (30 tests)

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_bad_arguments_are_rejected` | 3 | No arguments, too many, a missing device |
| `test_device_takes_the_usable_length` | 1 | A table with the correct length gives a device of that size |
| `test_a_length_other_than_the_capacity_is_rejected` | 2 | A chunk longer or shorter than the capacity in the superblock is refused |
| `test_table_shows_the_lower_device` | 1 | `dmsetup table` gives the lower device as major:minor, as every target. It was a strict `xfail` until stage 5 |
| `test_the_table_loads_again_as_dmsetup_gives_it` | 1 | The line of `dmsetup table`, saved, creates the device again on the same data |
| `test_the_optional_arguments_are_taken_and_shown` | 5 | `defer_parity` and `new_parity_mb` (D39) are taken, and `dmsetup table` shows those that differ from their defaults: one of them, both in either order, both at their defaults, one given twice, none with a count of 0 |
| `test_bad_optional_arguments_are_rejected` | 10 | A name without its value, a count over the arguments, D over m, D not a number or negative, a pool over 1024 MiB, an unknown name, an odd count, a count over 4, an argument past the count |
| `test_the_message_sets_d_up_to_the_parity_columns` | 1 | `dmsetup message` sets D up to m and `dmsetup table` shows it; D over m, not a number, without a value and an unknown message are refused and change nothing; the line saved loads again with the D set; D set back to 0 leaves the table as without arguments |
| `test_target_may_start_after_sector_0` | 1 | With a table that puts the target after sector 0, its first sector lands on sector 0 of the lower device |
| `test_a_second_device_on_the_same_lower_device_is_refused` | 1 | A second device over the lower device of the first is refused, the log names the UUID of the superblock in use; once the first is removed, it is taken. It was a strict `xfail` until 2026-11-30 |
| `test_a_copy_of_a_lower_device_in_use_is_refused` | 1 | A copy of the lower device made with `dd`, the same UUID: a device over it is refused while the original is in use; the copy formatted again, with a UUID of its own, is taken |
| `test_two_targets_of_one_table_on_one_lower_device_are_refused` | 1 | A table of two targets over one lower device is refused: the exception of a reload is for two tables of one device |
| `test_the_limits_are_those_of_a_chunk_over_the_lower_device` | 1 | In sysfs: logical block 512 over a lower device of 512, physical block and minimal I/O 4096, optimal I/O the k interleave units of one index, k × min(u, R) × 4096 (D45), `max_hw_sectors_kb` of the lower device, no polling, no stable pages |
| `test_a_lower_device_with_logical_blocks_over_4k_is_refused` | 1 | An image formatted and loaded over a loop device with sectors of 512 bytes, as a control, is refused over one with sectors of 8192, by `dcorrsetup format` and by the driver, and the log says why |

### `test_superblock.py`: the superblock and `dcorrsetup` (137 tests)

The superblock is also built by hand, with the layout and `crc64_be` of `harness.py`, so that the driver is
seen to take one made apart from `dcorrsetup` and to refuse each field that is wrong. The reasons are read from
the kernel log. The device is two groups of 16 MiB unless said otherwise.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_the_superblock_built_by_the_tests_is_taken` | 1 | The control of the tests below: `crc64_be` of the tests gives the check value of CRC-64/ECMA-182 and the CRC `dcorrsetup` wrote, and superblocks rewritten with it are taken |
| `test_a_device_without_a_superblock_is_refused` | 1 | A zeroed device: no magic in group 0, no copy of group 1 for any size |
| `test_a_wrong_field_in_both_copies_is_refused` | 22 | Version, flags, the size of a chunk, of a region and of a block of the bitmap, the columns and the parity columns in their ranges but not those of the format, 2 and 65 columns, 0 and 32 parity columns, the header, a size of a group not in the list, the size of the device, the capacity, the groups, the regions of a group and of the last one, the blocks of the bitmap and of the dirty stripes, an interleave unit of 0 and of 1025: each with its reason for group 0 |
| `test_a_wrong_field_in_group_1_is_seen` | 24 | The same fields, the number of another group, and a size of a group other than that of its place, in group 1 only: the device comes up from group 0 and names the reason for group 1 |
| `test_a_group_size_with_too_few_groups_is_refused` | 1 | Group 0 says 32 MiB on a device of 32 MiB, one group |
| `test_copies_with_the_numbers_swapped_are_refused` | 1 | Groups 0 and 1 with each other's number, as after misdirected writes |
| `test_a_damaged_crc_is_refused` | 1 | A bit flipped in the reserved bytes of both, which only the CRC covers |
| `test_one_damaged_copy_is_covered_by_the_other` | 2 | Group 0 or group 1 zeroed: the device comes up from the other with a warning, and the data written before in both groups reads |
| `test_group_1_is_found_for_each_size_when_group_0_is_damaged` | 4 | Groups of 16, 32, 64 MiB and 1 GiB, group 0 zeroed: the probe finds group 1 at its size, from the largest: past the larger sizes on the headers of other groups, before the smaller ones inside group 0; the data reads |
| `test_a_format_with_larger_groups_wipes_group_1_of_the_smaller_sizes` | 1 | Formatted with 16 MiB, then with 32 MiB: the old copy of group 1 is zeroed, and with both copies of the new format damaged the device is refused with no valid superblock; the positive control: with the old copy put back, the probe takes it |
| `test_a_superblock_stored_as_data_does_not_win_the_probe` | 1 | Groups of 32 MiB, the image of a superblock of group 1 for groups of 16 MiB written through the driver at its place, group 0 damaged: `dcorrsetup dump` and the driver both take group 1 at 32 MiB, and the data reads. It was a strict `xfail` until 2026-11-30 |
| `test_both_damaged_copies_are_refused` | 1 | Both copies zeroed |
| `test_the_copy_with_the_larger_generation_is_taken` | 2 | Generation 2 in group 0 or in group 1 |
| `test_copies_that_differ_in_the_same_generation_warn` | 2 | Another salt or UUID in group 1: a warning, group 0 taken |
| `test_copies_that_agree_do_not_warn` | 1 | The control of the test above |
| `test_a_device_of_another_size_is_refused` | 1 | The device below grown by 1 MiB |
| `test_the_smallest_device` | 2 | Two groups of 16 MiB, as a short one would need a region in each column, the room of a whole group, are taken by both; a chunk less, `dcorrsetup` refuses it as too small and the driver finds no superblock |
| `test_dcorrsetup_gives_the_layout_of_the_tests` | 8 | `dump` and `table` against `harness.py`, R, the columns and the interleave unit among the fields, on the smallest device, 32 MiB, 32 MiB and 300 sectors, 42 MiB with an end too short for a group and 100 MiB with groups of 16 MiB, 100 MiB with 32 MiB, 641 MiB with groups of 256 MiB and a short group of one region to a column, and 2 GiB with 1 GiB, and the driver takes the device |
| `test_the_header_of_every_group_holds_its_superblock_and_bitmaps` | 3 | With groups of 16 MiB and 1 GiB, and of 1 GiB with 3 columns, whose dirty stripes take 3 blocks: in every header a superblock with its number and the layout, the leading bitmap of the group and the trailing one of the group before with their group, index and role, empty, with a CRC that starts from the salt, and the same of the bitmap of dirty stripes with its own roles |
| `test_dcorrsetup_refuses_a_size_of_a_group_not_in_the_list` | 7 | `3M`, `8M`, `24M`, `8G`, `0M`, `16`, `16K` |
| `test_dcorrsetup_formats_with_groups_of_1_gib_by_default` | 1 | 2 GiB without `--group-size`: two groups of 32 columns of 8 regions of 991 chunks, and an interleave unit of 128 slots |
| `test_dcorrsetup_derives_the_parity_columns_from_the_redundancy` | 9 | `--columns` and `--redundancy`, or their defaults, give c and m: 32 and 2 by default, 10 and 1, 64 and 4, 25% of 32, 0.25 of 10 rounded up to 3, 0.1 of 20, 0.5 of 3, 1% of 3 raised to 1, 50% of 4; `dump` and `table` agree with `harness.py`, and the driver takes the device |
| `test_dcorrsetup_refuses_columns_out_of_range` | 7 | `2`, `65`, `0`, `-3`, `3.5`, `x` and an empty string |
| `test_dcorrsetup_refuses_an_interleave_unit_out_of_range` | 6 | `--interleave` of `0`, `1025`, `-1`, `1.5`, `x` and an empty string |
| `test_dcorrsetup_keeps_the_interleave_unit_given` | 2 | `--interleave 1` and `1024` reach the superblock, and the driver takes the device |
| `test_dcorrsetup_refuses_a_redundancy_out_of_range` | 8 | `0`, `1`, `0%`, `100%`, `-0.1`, `x`, `10%%`, `0.1x` |
| `test_dcorrsetup_refuses_a_redundancy_that_leaves_no_data` | 2 | 0.9 of 3 and 90% of 4 round to every column and are refused; one parity column less is taken |
| `test_every_region_lies_where_the_layout_says` | 6 | On three groups of 256 MiB, the last short, with 32 columns, with 3, and with 10 of which 3 of parity, and with 32 columns and interleave units of 1, 3 and 1024 slots: a chunk at each border of the interleave units of every region, its first and last slot, the last of its first unit and the first of its second, the last of its whole units and the first of the shorter one, lands where `harness.py` puts it (D45) |
| `test_data_never_lands_in_the_parity_columns_nor_outside_the_regions` | 4 | With 32 columns and 2 of parity, 3 and 2, 10 and 3, 64 and 6, the whole device written: every slot of the parity columns holds the parity of the data of its stripe, the unused end of every group stays zero, and every header keeps its superblock |
| `test_a_large_device` | 2 | A sparse file of 40 GiB on a loop device, groups of 1 and 4 GiB: `dump` agrees with `harness.py`, and the first and the last chunk of groups 0, 1 and the last land where it says |
| `test_format_keeps_a_valid_superblock_without_force` | 1 | `format` again fails and keeps the UUID; with `--force` the UUID changes |
| `test_format_keeps_a_superblock_found_only_in_group_1` | 1 | With group 0 zeroed, `format` without `--force` still finds group 1 and refuses |
| `test_format_refuses_a_device_in_use` | 1 | With the driver on top, `format --force` fails: the device is opened with `O_EXCL` |
| `test_dump_of_a_device_without_a_superblock_fails` | 1 | `dump` of a zeroed device fails and names both reasons |

### `test_filesystem.py`: files survive on a filesystem (2 tests, `slow`)

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_file_survives_a_remount` | 2 | ext4 and xfs: a 128 MiB random file, 8 MiB on the smallest pools, keeps its SHA-256 after dropping caches and after a remount |

### `test_fio.py`: load (29 tests, `slow`)

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_single_job` | 7 | fio verify, `bs` from 512 bytes to 1 MiB, `iodepth=16` |
| `test_parallel_jobs_on_separate_areas` | 7 | fio verify, the same sizes, 8 jobs at `iodepth=32`, each in its own area |
| `test_jobs_competing_within_the_worker_limit` | 6 | 20 seconds of `write` and `randwrite` on a shared area, `bs`/`numjobs` of `4k/8`, `16k/8`, `4k/32`; then the whole area must read without a CRC error |
| `test_reads_and_writes_competing` | 3 | The same with `randrw`, `bs` of `512`, `4k`, `32k`, 8 jobs: no read gets a CRC error. With the cache a read rarely meets the write back of its chunk here, see `test_cache.py` |
| `test_jobs_competing_beyond_the_worker_limit` | 6 | The same as the first with `32k/8`, `16k/32`, `1m/8`: more items than the workqueue runs at a time, which hangs if a worker ever sleeps on a chunk |

### `test_memory.py`: I/O when memory is short (6 tests)

Failures come from the kernel's fault injection (`failslab`), limited to one thread and to allocations whose
stack passes through given code. How the driver uses memory is in [Memory](ARCHITECTURE.md#memory). The two tests of the
pool of metadata pages were removed with the pool: the I/O path takes no page any more.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_io_takes_nothing_from_slab_in_the_driver` | 2 | `read`, `write` and flush of 64 chunks while every slab allocation through the driver fails, for a write in any task, as the write back runs in the worker of the cache: no error and correct data |
| `test_a_constructor_that_fails_after_the_claim_gives_it_back` | 1 | The first allocation of `cache_create`, the last step of the constructor, fails: the table is refused, and a table over the same lower device is taken next, so the claim of the superblock was given back |
| `test_write_goes_on_with_only_the_bio_reserve` | 1 | `slow`: all new bios of the thread fail, and a write of 1 MiB must finish in 15 seconds |
| `test_ordinary_load_does_not_wait` | 1 | `fio` `randrw` with `bs=128k`, `iodepth=16`, at most 512 reads and jobs: `dmsetup status` shows no wait for a place among the reads and jobs in flight |
| `test_reads_and_jobs_in_flight_stay_under_the_limit` | 1 | `slow`, `region_order`: over `dm-delay` holding every lower read back 100 ms, in groups of 64 MiB, so that the 17 regions read fit in the metadata areas, with the chunks written before the delay is set and the metadata of the regions read first, `fio` asks for 32 reads of 1 MiB at a time, 8192 reads of 4 KiB: the reads in flight, by `/sys/block/<device>/inflight` of the driver, come above half the limit of 4096 and not above it (with 64 for reads completing), and reads waited in `dcorr_map`. 4096 at most in a run. The statistics of `dm-delay` count a bio only once it is sent on after the delay, so they cannot be used |

The memory a load takes through the driver against the lower device was measured here until 2026-11-14, and
dropped: on the debug kernel the difference, 100 to 535 MiB, is freed DM clones, one per 4 KiB, that KASAN and
kmemleak hold back, not memory of the driver. It is left to the baseline, on a kernel without them.

### `test_stress.py`: the lower device fails at random under load (2 tests)

`fail_make_request` fails a share of the bios the lower device gets while `fio` runs for 60 s: two jobs of random
reads and writes of 4 KiB, 16 KiB and 128 KiB at `iodepth=16` with an `fsync` every 16 writes, and one of random
discards of 64 KiB. What the driver returns is not checked, as anything may fail. Run on the smallest pools as well.

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_random_lower_errors_under_load` | 2 | 1% and 20% of the lower bios fail: the load ends in time, the kernel reports nothing, the device is removed |

### `test_4k.py`: a lower device with logical blocks of 4 KiB (6 tests)

The stack is the driver on `dm-dust` with blocks of 4 KiB on a loop device with sectors of 4096 over a file. The
driver reads and writes only whole blocks of 4 KiB below, and the device on top takes the logical block of the
lower device, so every request here is whole chunks. The 116 chunks of region 0 are written first, two metadata
blocks of entries, the second padded, and the second chunk gets the failures. On the code before (D34) every test fails at its setup, as
`dcorrsetup` refused such a device, and the driver did too. The rest of the suite runs over 512 bytes; a run of all of it over 4 KiB is in
[TODO.md](TODO.md).

| Test | Cases | Checks |
| ---- | ----- | ------ |
| `test_the_device_on_top_takes_logical_blocks_of_4k` | 1 | In sysfs: the logical block of the loop device and of the device on top is 4096, the physical block too |
| `test_data_reads_back_with_its_metadata_read_again` | 1 | Written over two metadata blocks and flushed: the data reads back once the metadata is read again, both copies of each block equal and not empty |
| `test_a_metadata_block_failed_in_one_copy_is_read_from_the_other` | 2 | The leading or the trailing block fails: every chunk reads, with a warning; a write there leaves both copies equal, and after the metadata is read again no warning is left |
| `test_a_metadata_block_failed_in_both_copies_fails_its_chunks` | 1 | `region_order`: exactly its 64 chunks fail; healed, all 128 read back |
| `test_ext4_keeps_a_file_across_a_new_table` | 1 | `mkfs.ext4 -b 4096` on top, 16 MiB written and synced, the device created again: `fsck -n` is clean and the file has the same SHA-256 |

## The enumeration of faults

`tests/enumerate_faults.py` gives a short scenario every fault of an alphabet at every request the driver sends below, one
fault and two, and the loss of power at every moment after it, on the emulated drive. The reads are checked against what the
layer above was promised, the history of `model/Contract.tla`, sector by sector. Its name keeps it out of the tests; it is run by hand:

```bash
deploy/farm.py run -p ordinary --timeout 2700 enumerate_faults.py      # hours on the farm
tools/check-enumeration.py ~/vms/corrdm-farm/runs/latest      # whether it is whole, and what read wrong
```

A test there fails when its part is not whole, not when a read is wrong: the open findings give wrong reads, and the tool
lists them by the faults that gave them.

**What it found, on the driver of `e0ad959`.** Whole on 2026-12-21, over twelve runs of the farm, the parts out of time run again alone:
1025 enumerations, 464,650 runs and 711,672 losses of power, about 134 hours of the VMs with what was run again. 591 kinds of wrong reads
(by request, fault and what was read), each of an open finding or a limit: with one fault and no loss the only silent ones are of
[75](FINDINGS.md), and the only errors where none may be of 74; with a loss after it those of 36, 46, 60, 75, the flush that lies and the known
limits; of two faults without a flush that drops, silent only where the data was lost with its metadata or both copies of a bitmap were;
with one, by 60. Its controls: the driver before `e0ad959` gives 66 and 45 again, which today's does not; 70 needs a sequence the pairs
do not have. Of six mutations of the driver, run on 69 parts (the losses after a fault of `WA`, `WA F`, `DA F`, `WA S`, `WB F` and nine
parts of single faults), five give wrong reads or errors today's driver does not: data failing its CRC given up, no flush after the bitmap
of written chunks, a flush from above acknowledged though the one below failed, a rebuild not checked by its CRC, a refused write back
forgotten. The sixth, the trailing CRC taken for a fresh chunk ([D51](DECISIONS.md#d51-a-fresh-chunk-is-accepted-by-its-leading-copy-only)),
is not caught, and cannot be within the bounds: the enumeration reaches it, in `WA F RA`, `WA S RA` and `WA L RA` with a flush that
drops, where the mutant reads the data before at the read and today's driver an error or the new data rebuilt, but the contract allows
the value before a write the drive lost until a flush from above is acknowledged, and D51 is stricter than it. Where the mutant breaks
the contract, a read after the flush from above is acknowledged and before the trailing copies are written, needs an operation from
above while the tail of a sync runs, out of the bounds. `test_lost_data_of_a_rewrite_is_rebuilt_at_once`, which asks for the new data
there, catches it (2026-12-21).

**Why it is whole.** At each request the drive chooses: do it, or one of the faults. That is a choice point, and a run of the scenario a path of
choices. A scenario sends finitely many requests, each with finitely many outcomes, so the tree of choices is finite; where the same
choices give the same requests, going through it depth first with at most two faults visits every path. The second fault is
looked for in the run that had the first, as the driver sends other requests after it. That the same choices give the same requests is not
taken for granted: a request is named by its place and the number of its occurrence, as the order of arrival between two
flushes changes from run to run, and a run whose requests before its last choice are not those of the run it comes from is done
again, up to four times, then written down as diverged, which fails its part. Two differences are no gap, and are counted apart:

- **One fault keeps the other from happening**, as a read that fails keeps the driver from sending the next one. Then there is no such pair:
  the run must have the requests, with their data, and the reads of the run of the fault that happened alone, which is among the runs too.
- **A single fault happened at its request, with the requests before it in other epochs**, as a read in the background falls before
  a flush or after it. Only the write of a whole stripe does so. A pair is never taken so. Such a run may also leave blocks of its choice
  unread, as both parities where every data chunk was kept: it is then the run without them.

Two places are cut on purpose. A refused flush may have dropped any of the blocks of the cache, so the choices double with each block
read later. Up to ten blocks open in one run every choice is tried. Two flushes of the write of a whole stripe drop 16 each, the first 16 of its 30 data chunks and
the other 14 with both parities, which would be 65,536 runs each; and in `WA WC F` both flushes refused and dropping leave 11 blocks, 2048 runs. Of those
the enumeration tries all dropped but for up to three, and all kept but for up to three, 1394 of 16 blocks and 464 of 11: three is one more than a
stripe may lose, so the choices reach both what the driver must give back and what it must refuse to. Where the blocks are of two flushes, a choice
compares the requests of its run with those of the run it comes from only until the first block it decides otherwise, as what was kept at the first
flush changes what the driver sends before the second.

A run that does not read a block it decided, as the run with every data chunk kept reads no parity, is the run without that block, and is gone on with
like any other. Workers may read the blocks of one epoch in another order and so name the same run otherwise: the losses of power after a run are
given to a part, and found by the checker, by the case each block read took, whatever the name; and the first faults are given to a shard by
their own name, not by their place among the requests, which a read some runs send in the background shifts.

Each run writes down its choice points, and the checker, which shares no code with the engine, looks for each outcome of each
of them among the runs, and for each enumeration of the table below. Given several runs of the farm of the same driver, it takes
them as one, so a part out of time is run again alone.

| Request | Outcomes besides what it asks for |
| --- | --- |
| A read | Fails once; fails until its sectors are written again; gives damaged data, which stays |
| A write | Refused and not landed; refused and landed; refused with its first half landed; acknowledged and lost |
| A flush | Refused, the cache kept; refused, with any blocks of the cache dropped; before a loss of power also acknowledged with nothing made durable |
| The power goes | Before any request: of each block of the cache any version written since the last flush, or none, is on the medium, and at most one block is torn in the middle, also one kept at a refused flush; also in the middle of a write with FUA |
| The host goes | Before any request: the drive keeps its cache |

Two shortcuts, checked in `test_enumeration.py`: which version the drive kept of a block is chosen at its first read after
the loss, as a block nobody reads makes no difference; and a state of the drive with the same promises is tried once, as the next table
knows nothing else. With the driver they are checked by a reference with no shortcuts, `test_without_shortcuts_*` there: every block
decided at the drop or the loss, read or not, no state of a loss tried once for all, no bound on many blocks, the reads of the next table
never taken from a run before. Its enumerations are the single faults of `WA F`, `WA WB F`, `DA F` and `WA F WA`, the losses after a fault
of `WA` and `WA F`, and the pairs of `WA F`; the checker finds each whole as any other, and looks for what it read in the ordinary one:
for each set of faults the reads of the runs and what was judged wrong, and of a scenario the reads after each loss. A read of the
reference the ordinary one lacks is missing. The other way is no gap, and is only shown: a block the drive kept at a refused flush and
nobody read before the loss that ends a run may still land in the ordinary enumeration, as at any loss of power, while in the reference
it went with the cache. A restart of the host with nothing cached and nothing open is tried as the loss of power, the same reads judged
alike, so the reads after a loss are compared whatever went; and by the faults of the run and the epoch of the loss, not its moment, as
the requests between two flushes come in another order in each worker; and the reads alone, as how they are judged follows from them and the
promises, which name the state with the drive, while whether the history knows of a flush from above acknowledged just before a loss races
with the next request below (`ACK_SECONDS`). Its control: the ordinary enumeration offering no tear at the first read of a block lacks reads
of the reference; joining the states of a loss by the drive alone, not their promises, is not caught, as only reads are compared. The reference found one gap so, on its first
run: a block the drive kept at a refused flush was not torn by a later loss of power, as nobody had read it; now it is
(`test_a_block_kept_at_a_refused_flush_may_be_torn_by_a_loss_of_power`), and what comes of the flushes that drop was done again, the losses
after them alone (`test_again_a_loss_after_a_dropping_flush`).

| What is enumerated | Scenarios |
| --- | --- |
| One fault | Every sequence of one to three operations, 819, out of nine: a write of chunk A, B or C, a discard of A, a flush, a read of A, a suspend and resume, a reload, a restart of the host; a write of a whole stripe; with deferred parity the sequences of one and two |
| One fault, then a loss of power or of the host at every moment after it | The sequences of one and two operations, 90, and nine chosen |
| Two faults | The nine chosen, and one with deferred parity |

A and B are two members of one stripe, C the neighbour of A in its region: of the next stripe, in the same block of metadata, of the bitmaps and of the
log, and of one street with A when both are dirty. A has data at the start, B and C were never written. Each run ends with a flush, a read of
every chunk, a loss of power that takes the whole cache, and the reads of the next table.

### What the enumeration does not cover

What is whole is whole within these bounds only. Where nothing else covers a place, it is dark: an error there is found by nobody today.

| Not covered | Why | What else covers it |
| --- | --- | --- |
| Another order of the requests between two flushes than the one the driver sent, and requests in flight together | The drive answers one request at a time; the orders seen are checked to change nothing | The models, every order within their bounds; the stress tests, at random |
| An operation from above while the part of a sync after the flush is acknowledged still runs, or two operations at once | Each operation waits until the driver is quiet, so that runs repeat | The models; the tests of load, with no faults. With a fault: dark. A restart of the host there is covered, as a loss at every moment |
| Sequences of four operations and more | Nine times the runs for each operation more | The nine chosen ones, up to five operations; the models |
| Two faults in the other sequences; two faults and then a loss of power | Days of the farm | The models of the sync and of the change of the table, within their bounds; else dark |
| A refused flush of the write of a whole stripe that dropped from 4 to 12 of 16 blocks; the two refused flushes of `WA WC F` that dropped from 4 to 7 of 11 | 2 × 64,142 of 2 × 65,536 choices, and 1584 of 2048, hours of the whole farm; the choices up to three blocks from all dropped or all kept are tried | Dark. Likely no different, as the driver judges each block by its own CRC and counts the members gone (reasoned, not run) |
| Three faults and more | Not looked for by [D49](DECISIONS.md#d49-how-many-faults-at-once-the-driver-stands) | Nothing: a limit |
| A fault while a table is created for the first time, or while the table after a loss of power reads | The choice points start after the first table and end with the loss | Faults at the creation after a restart and after a reload are covered; the recovery with a second fault is dark |
| Another tear than at the middle of a request or a block, two blocks torn at once, and a part of a request failing or damaged | Up to 2·10⁷ states at one moment | The model of the bitmaps has torn blocks; for data and CRCs dark |
| A version of a block older than the last landing without a loss of power, as when a drive drops only a later write at a refused flush | The drive keeps or drops the last version | Dark |
| Faults outside the table: reads that give the data of another place, writes that land elsewhere, a fault that comes back after a write | Not in the threat model, or its other parts | `test_corruption.py` for data of another place; else dark |
| Stripes of two groups, the short last group, other c, m and interleave units | Their areas and blocks have nothing in common but the sync | The tests of the layout, with no faults |
| Deferred parity with a loss of power or with more than two operations | Hours | The model of parity; `test_defer.py` |
| The smallest pools, areas dropped and read again, a full cache | The scenarios touch four areas | `test_stress.py`, at random |
| A table read only | It writes nothing | `test_read_only.py` |
| Writes of a part of a chunk, and FUA writes | Not among the operations | `test_data.py`, `test_durability.py`, with no faults; with a fault dark |
| What is wrong but never read: a copy left stale, a bit of the log left set or cleared, a counter | Only the reads from above and their errors are judged | The models, which see the whole state; the trace of the protocol |

### What the enumeration takes on trust

Whole within the bounds above means whole only as far as these hold. Each is checked in part, or not at all.

| Taken on trust | What checks it | What does not |
| --- | --- | --- |
| The alphabet: a drive fails in these ways and no others, its cache holds blocks of 4 KiB with a version each, and a refused flush or a loss of power keeps or drops whole blocks | Nothing against a real drive; it is written from what drives are known to do | A drive that fails otherwise, as the rows above on tears and old versions |
| The history: what a sector may read after writes, flushes, refused ones, losses of power and restarts of the host is what `model/Contract.tla` allows | `test_the_history_allows_what_the_contract_does`, cases written by hand after the model | Nothing translates the model into the history, or checks one against the other mechanically; and the contract is the judge, so where the driver promises more than it, as D51 before a flush from above is acknowledged, a driver keeping only the contract passes (the sixth mutation, caught by `test_lost_writes.py`) |
| The names of the requests: a place (data, parity, an area of the metadata, of the bitmaps or of the log) and the number of its occurrence, taken from the layout of the harness | The runs do the same requests where they come from the same choices, or are written down as diverged; the faults of every request named are looked for | A wrong layout names two places alike, or one by another's name: their faults are then tried once |
| The shortcuts: a block decided at its first read, a state after a loss of power with the same promises tried once | `test_enumeration.py` takes both against every case one by one, with no driver; the enumeration with no shortcuts takes them against it with the driver, on small scenarios: an enumeration offering no tear at the first read lacks 111 of its reads, and one not tearing a block kept at a refused flush 2 | Larger scenarios; and the promises of a state: the reference compares what was read, not how it was judged, so states joined by the drive alone, not by their promises, passed it (a control not caught) |
| The checker as a second witness | It shares no code with the engine, and finds what each control cuts out | It was written by the same hand along the same design: one error was shared by both (a run that did not read a block it decided, which neither went on with), found by reading, not by a run. The controls on the driver and the enumeration with no shortcuts stand for that |
| The driver is the one of the other tests, on the ordinary pools, one operation at a time | The tests of the smallest pools and of load, with no faults | The smallest pools and load, with faults: dark, as above |

## What is not tested yet

Nothing of what stage 1 of `TODO.md` asked for. That a write to an entry under write back waits is not tested
on its own: the fio tests that compete for chunks go through it, but nothing checks the counter.

Of parity: a failed read, of a member, of old data or of old parity, as the failed CRCs that the tests cover take the
same path; the resync of a suspend; the batches of a resync cut by the pool; and the parity after the load of `test_fio.py` and `test_stress.py`, which the tests there do not
check.

Of the tombstone (D44): a crash between the writes of the metadata of a sync that puts or replaces tombstones, as no
crash test cuts there.

A lower read lives in the per-bio data of its bio, so `bio_endio` frees it, and it must be the last thing
`lower_read_complete` does. KASAN does not report a read of it right after `bio_endio`, for a reason not found
yet, so nothing here guards this. `kmemleak` and `/sys/kernel/slab/<cache>/shrink` show that they are freed.

Three things of the bitmap are not tested: the flush between the first copies of its blocks and the second
ones, the order of the bitmap write after the flush of the data, and which copy `trail_first` writes first. A
crash test would need a cut between two writes that the log replays in the order they completed, and dm-log-writes
logs nothing of a write until it completes, so a reorder inside one flush never shows in a replay.

Three things of discard are not tested. The cache rounds the start of a discard up to a chunk, but
`__blkdev_issue_discard` always ends the first bio of a range at the boundary of the granularity, so an unaligned
head reaches the target as a bio with no whole chunk, completed in `dcorr_map`, and the rounding is never needed
from userspace: discarding the head chunk too passed every test. The worker waits for the reads in flight of the
chunks whose entries it marks to be zeroed, as such a read may still copy them: a read and a discard of one chunk
at once would need to stop the read between its place in the tree of reads and the copy of its entries, which
nothing here can do. And the zeroing when it fails: a leading sector that does not write, one that failed to read
and may not be written, a sync of crowded areas that fails during a discard; each counts as the paths of a write
back do, by reading.

Two things of write zeroes are not tested. A FUA write zeroes, as nothing in userspace sends one: `BLKZEROOUT`
has no FUA; it goes the way of a FUA write, through the flushes of the worker. And a crash in the middle of one,
as `dm-log-writes` has no write zeroes, so a write zeroes over it comes as ordinary writes; its whole chunks go
the way of a discard and its ends the way of a write, both cut by the crash tests.

The worker takes the lock of the cache once after it waits for no job or no write back in flight, so that a
sync never writes a block of the bitmap while the completion of the last job is still setting a bit in it. This
is fixed by reading and is not tested: the window is a few instructions in one hold of the lock, and no run
reaches it on purpose.

If the kernel log overruns during a run, the summary reports it as `Kernel log overran N times`; a report in
that window would go unseen.

## Do the tests catch bugs?

The emulated drive itself, broken in three ways on 2026-12-17, each run with all 10 tests of `test_drive.py`:

| Change to `drive.py` | Failed | Where |
| ------ | ------ | ----- |
| A write with FUA stays in the cache | 1 | `test_a_fua_write_is_durable_alone` |
| A flush refused drops nothing | 1 | `test_a_flush_refused[drops one write]` |
| A write refused or lost lands | 2 | `test_the_write_chosen_fails`, `refused` and `lost` |

The driver:

Checked by breaking the driver on purpose, in the copy inside the VM, and running the fast tests with
`deploy/vm.sh test --no-sync`, or since 2026-12-05 on the farm with `deploy/farm.py mutate`, a patch for each break,
see [DEPLOY.md](DEPLOY.md). The tables are a record of runs at their time: a test
named in italics has been removed or replaced since.

| Change | Failed | Where |
| ------ | ------ | ----- |
| No `check_crc` call in `complete_work` (both last present in `a0cef12`) | 24 | `test_corruption.py`, as expected |
| No merging of old CRCs in `update_crc_local` (last present in `ccf1952`) | 10 | Partial writes, boundaries and random writes in `test_data.py` |
| `bio_crc_calc` (last present in `867f221`) starts at index 0, not `first_sector` | 50 | `test_data.py` |

Before the cache, the chunk lock was checked the same way on the slow tests of `test_fio.py` that compete for
chunks: readers and writers that ignore each other failed `test_reads_and_writes_competing`, two writers in
one chunk failed `test_jobs_competing_within_the_worker_limit`, and a released lock that did not start the next
part (`struct trn_p_rq`, last present in `a0cef12`) hung `test_jobs_competing_beyond_the_worker_limit`. The lock is gone; what replaced it, the tree of reads
in flight in the cache, is checked on the tests of `test_cache.py` on `dm-delay`:

| Change | Result | Where |
| ------ | ------ | ----- |
| The write back does not wait for the reads in flight on its chunk | Failed, `Input/output error` | `test_a_write_back_waits_for_a_read_in_flight`. `test_reads_and_writes_competing` passed, all 3 cases: with the cache a read rarely meets a write back there |
| The lower writes of one entry go at once | Failed, `Input/output error`, 2 | *test_the_write_backs_of_a_chunk_go_one_at_a_time*, since replaced by `test_the_write_backs_of_a_chunk_wait_for_its_metadata`, and `test_a_partial_chunk_writes_only_its_sectors` without any delay |
| A read of a clean sector does not wait for the write back of its chunk | Failed | `test_a_read_of_a_clean_sector_waits_for_the_write_back` |
| The end of a read does not wake the worker | Exit code 3, a hang | `test_a_write_back_waits_for_a_read_in_flight` |
| The end of a lower write of an entry does not start the next one | Exit code 3, a hang | *test_the_write_backs_of_a_chunk_go_one_at_a_time*, since replaced by `test_the_write_backs_of_a_chunk_wait_for_its_metadata` |

DM splitting requests at chunk boundaries:

| Change | Result | Where |
| ------ | ------ | ----- |
| No `dm_set_target_max_io_len` | Failed, a kernel report | `test_data.py`, sixth test |
| Reading the part (`struct trn_p_rq`) after `bio_endio` in `complete_work` (both last present in `a0cef12`) | **Not caught**, and KASAN reports nothing | `test_single_job[4k]` |

Memory on the I/O path, checked when the metadata pages came from a pool; the tests of the pool are gone with
it:

| Change | Result | Where |
| ------ | ------ | ----- |
| The driver before the page pool and the lock table (`4a73a2f`) | Failed, `Input/output error` | All 13 tests above `test_write_goes_on_with_only_the_bio_reserve` |
| A page reserve of 1 instead of 128 | Passed, as it should: parts (`struct trn_p_rq`, last present in `a0cef12`) go on one at a time | *test_write_goes_on_with_only_the_page_reserve*, *test_failed_page_allocation_does_not_fail_the_io*, removed with the pool |

Flushes and FUA, with `test_durability.py`:

| Change | Failed | Where |
| ------ | ------ | ----- |
| The driver before flushes were enabled (`f130fb4`) | 3 | Every test of the device, the controls passed |
| Before the cache: the metadata write of a whole chunk without FUA | 1 | `test_fsync_on_ext4_leaves_nothing_in_the_cache[device, 4k blocks]` |
| Before the cache: the metadata write of a partial write without FUA | 1 | `test_fsync_on_ext4_leaves_nothing_in_the_cache[device, 1k blocks]` |
| An empty flush completed in `dcorr_map` without reaching the lower device | 3 | `test_fsync_on_the_device_flushes` and the two ext4 cases of the device |
| No flush after the trailing metadata and the second copies of the bitmap | 3, in 5 runs of 5 | `test_fsync_on_the_device_flushes` and the two ext4 cases of the device |
| No flush after the trailing metadata and the second copies of the bitmap, once it is made only when there were some (2026-11-30) | 3 | `test_fsync_on_the_device_flushes` and the two ext4 cases of the device |
| The flush after the trailing metadata and the second copies always made, as before 2026-11-30 (`6ae497b`) | 1 | `test_a_flush_with_nothing_new_flushes_the_lower_device_once`: 2 flushes on `vdb` |

Crash consistency, with `test_crash.py`:

| Change | Failed | Where |
| ------ | ------ | ----- |
| An empty flush completed in `dcorr_map` without reaching the lower device | 2 | `test_flushed_writes_survive_a_crash`, `test_ext4_survives_a_crash_after_each_fsync[1k blocks]` |
| Before the cache: the metadata write of a partial write without FUA | 1 | `test_ext4_survives_a_crash_after_each_fsync[1k blocks]` |
| Before the cache: the metadata write of a whole chunk without FUA | 1 | `test_ext4_survives_a_crash_after_each_fsync[4k blocks]`; the case with 1 KiB blocks does not catch it |

Lower device errors, with `test_lower_errors.py`:

| Change | Failed | Where |
| ------ | ------ | ----- |
| `complete_work` hands the bio back with `BLK_STS_OK` instead of the status of the part (`struct trn_p_rq`, both last present in `a0cef12`) | 10 | All of them |
| A reload never takes the bitmap of the old table, as in the code before 2026-11-30 (`3434e9f`) | 2 | Both cases of `test_a_reload_after_a_failed_suspend_takes_the_bitmap_of_the_old_table`, on the data with the check of the message left out: the written chunk reads zeros, the discarded one its old data |
| The bitmap is taken without its blocks to write | 1 | `[written]` of the same test: the chunk reads zeros after recreating the device |
| A clear is not counted as not synced once the bitmap is taken | 1 | `[discarded]` of the same test: its first write back takes no barrier |

Lifecycle, with `test_lifecycle.py`:

| Change | Result | Where |
| ------ | ------ | ----- |
| `dcorr_exit` does not unregister the target | Failed, `insmod` gives an error; the kernel then oopses in `get_target_type`, as the target list points into the unloaded module, and needs `deploy/vm.sh reset` | `test_module_unloads_only_without_devices` |
| `dcorr_dtr` does not free the lock table, before it was removed | Failed, one vmalloc area more | `test_nothing_leaks` |
| `cache_free` does not destroy the workqueue of the write back | Failed, one rescuer thread more | `test_nothing_leaks` |
| `dcorr_dtr` does not destroy the workqueue | Failed, one rescuer thread more | `test_nothing_leaks` |
| `dcorr_dtr` does not free the context | **Not caught**, see above | `test_nothing_leaks` |

Metadata in RAM:

| Change | Result | Where |
| ------ | ------ | ----- |
| The driver before it (`1c44ae2`), with `test_metadata.py` | Failed, 6 | The two tests that count lower reads: 2 more for the two write backs, 2 lower reads for a read instead of 1; the other 4 for want of the counter |
| An area let go goes to the head of the LRU, not the tail | Failed | `test_the_least_recently_used_region_is_dropped` |
| No drop on suspend | Failed, 18 | `test_a_suspend_drops_the_metadata`, every test of damaged metadata in `test_corruption.py` (one of them an `XPASS(strict)`) and every test of a failed metadata read in `test_lower_errors.py` |
| An area with failed sectors is kept | Failed, 4 | `test_device_works_again_once_the_sector_reads`, the 3 cases of `test_write_fails_when_its_metadata_block_does_not_read` |
| A failed read of an area marks all its sectors failed, without reading them one at a time | Failed | `test_failed_metadata_sector_fails_only_the_chunks_of_its_block` |
| Whoever starts the read of an area does not wait for it | Failed, 3 | The 3 tests of `test_cache.py` with the metadata delayed |

Both copies of the metadata, the trailing one written after a flush:

| Change | Result | Where |
| ------ | ------ | ----- |
| A read checks the leading entry twice, ignoring the trailing one | Failed, 3 | The leading cases of `test_crc_corruption_in_one_copy_is_covered_by_the_other` and `test_a_zeroed_metadata_sector_in_one_copy_fails_nothing` |
| A leading sector that failed to read is not filled from the trailing copy | Failed | `test_a_failed_leading_block_is_rebuilt_from_the_trailing_copy`; `test_metadata_block_failed_in_one_copy_fails_nothing_and_warns` passed, as the area came back into pages that held the same region |
| The trailing copy is never written | Failed, 6 | *test_layout_of_the_first_chunks_of_two_regions*, since replaced by `test_layout_of_the_chunks_at_the_borders`, `test_metadata_is_written_outside_the_data`, `test_the_trailing_copy_is_written_after_a_flush`, `test_the_driver_flushes_by_itself_when_half_the_areas_are_pinned`; in a run of its own, both cases of `test_a_write_cut_between_data_and_metadata_reads_old_or_new` |
| A failed trailing write counts as written | Failed | `test_failed_trailing_write_is_counted_and_warned` |
| The worker never flushes by itself when the areas are busy | Hang, exit code 3 | `test_the_driver_flushes_by_itself_when_half_the_areas_are_pinned`: the write back waits for an area for ever |

The two copies as the two CRCs:

| Change | Result | Where |
| ------ | ------ | ----- |
| The leading copy without FUA | Failed, 2 | Both cases of `test_the_leading_copy_is_durable_before_the_data`; the replays pass, as the log is in the order of completion |
| The leading copy without FUA, once the job writes by itself (2026-11-30, 6a) | Failed, 2 | Both cases of `test_the_leading_copy_is_durable_before_the_data` |
| The job does not put its CRCs into the leading copy in RAM (2026-11-30, 6a) | Failed, 16 | `test_data.py`: 14 reads fail on a CRC mismatch, 2 tests find the leading entry still zeros |
| No barrier, with the check of the counter taken out of the test | Failed | `test_a_chunk_written_back_twice_between_flushes_reads_one_of_its_versions`: the chunk does not read after a crash at entry 7 |
| No read before a write back, with the check of the counters taken out of the crash test | Failed, 4 | `test_a_second_crash_after_one_between_the_copies[data]`, the 3 tests of a read before a write in `test_corruption.py`; the `[leading copy]` case passes, as it should: the trailing copy matches there. Before the settle after a read; since, the `[data, not read]` case has the place of `[data]` |
| No read before a write back, since the settle after a read (2026-11-21) | Failed, 2, on the counter | `test_a_second_crash_after_one_between_the_copies[leading copy]` and `[data, not read]`; `[data]` passes, as the read after the crash settles it |
| The trailing copy written by the settle without FUA | Failed | `test_a_second_crash_after_one_between_the_copies[data, not read]`, the chunk fails after a crash at entry 1; `[data]` passes, as its settle runs on a replay outside the log and is flushed when the replay is removed |
| No settle after a read that matched only the leading copy (the code before 2026-11-21, `df18907`) | Failed: the old data put back passes, strict `xfail` in every run before | *test_old_data_put_back_fails_once_the_new_was_read*, since replaced by `test_old_data_put_back_is_found_once_the_new_was_read` |
| The trailing copy takes the whole entry of a chunk, not only the sectors written | Failed | `test_only_the_sectors_written_are_read_first` |
| A trailing sector takes the CRCs of only the first chunk written back in it | Failed | `test_chunks_of_a_region_cut_between_flushes_read_old_or_new_each`; the tests of one chunk pass |

Streets, on 2026-11-30, on `test_streets.py` and `test_crash.py`:

| Change | Result | Where |
| ------ | ------ | ----- |
| The code before streets (`210ea34`), without the checks of the counter `streets` | Failed, 8 of 9 | Every test of their shape; `test_a_crash_inside_a_street_leaves_each_sector_old_or_new` passes every crash and fails only as there is no single write of data to cut; `test_a_street_takes_a_barrier_for_any_of_its_chunks` passes, as each chunk took its own barrier |
| The limit ignores `max_sectors` of the lower device | Failed | `test_the_limit_breaks_a_street[max_sectors of the lower device]` |
| The metadata of a street without FUA | Failed, 4 | Both cases of `test_a_sequential_write_is_one_street` and of `test_the_leading_copy_is_durable_before_the_data` |
| The barrier checks only the first chunk of a street | Failed | `test_a_street_takes_a_barrier_for_any_of_its_chunks` |
| The data sent first, the metadata once it has completed | Failed | `test_the_data_of_a_street_is_sent_once_its_leading_metadata_is_durable`; every test of `test_streets.py` and `test_crash.py` passed before it was added, the replays included |

Waits, with the two tests that replaced the unstable test of memory:

| Change | Result | Where |
| ------ | ------ | ----- |
| The limit on parts in flight (`MAX_PARTS_IN_FLIGHT`, last present in `a0cef12`) is 16384 instead of 4096 | Failed | `test_reads_and_jobs_in_flight_stay_under_the_limit` |
| A wait for a free entry is not counted | Failed | `test_writes_larger_than_the_cache_wait_for_free_entries` |
| No write back under pressure, only by age and for a flush | Passed, as it should | `test_writes_larger_than_the_cache_wait_for_free_entries`: writes still wait and all arrive; the test checks the waits, not why the cache drains |

The superblock, with `test_superblock.py` and `test_data.py`:

| Change | Result | Where |
| ------ | ------ | ----- |
| The driver does not check the CRC of the header | Failed | `test_a_damaged_crc_is_refused` |
| The copy with the smaller generation is taken | Failed, 2 | Both cases of `test_the_copy_with_the_larger_generation_is_taken` |
| The driver does not check the number of the group | Failed, 2 | `test_a_wrong_field_in_group_1_is_seen[group]`, `test_copies_with_the_numbers_swapped_are_refused` |
| The probe of group 1 starts at 1 GiB instead of 16 MiB | Failed, 5 | `test_group_1_is_found_for_each_size_when_group_0_is_damaged` for 16, 32 and 64 MiB, `test_one_damaged_copy_is_covered_by_the_other[0]`, `test_a_format_with_larger_groups_wipes_group_1_of_the_smaller_sizes` |
| The slot of a chunk ignores the groups, `sector / 8`, so data runs into the parity columns | Failed, 7 | `test_layout_of_the_chunks_at_the_borders`, `test_data_lands_at_the_layout_position[across groups]`, `test_the_last_chunk_of_the_device`, `test_every_region_lies_where_the_layout_says`, `test_data_never_lands_in_the_parity_columns_nor_outside_the_regions`, both cases of `test_a_large_device` |
| The trailing copy of the last region of a group goes into the next group | Failed | `test_layout_of_the_chunks_at_the_borders` only; the other tests see both copies equal wherever they are |
| One region less per group, for the driver and `dcorrsetup` both | Failed, 129 | Nearly every test of `test_superblock.py`, `test_data.py`, `test_target.py`: `harness.py` gives another capacity |
| No short last group, for both | Failed, 8 | The smallest device, the layouts on 25.25 and 42 MiB, the probe on 2.5 groups, the headers on 42 MiB, the regions, the parity columns |
| `dcorrsetup` leaves the salt out of the CRC of a block of the bitmap | Failed, 2 | Both cases of `test_the_header_of_every_group_holds_its_superblock_and_bitmaps` |
| `dcorrsetup` does not wipe the starts of group 1 of smaller sizes | Failed | `test_a_format_with_larger_groups_wipes_group_1_of_the_smaller_sizes` |

The groups, on 1b, ran with `test_superblock.py`, `test_data.py` and `test_target.py` only. The mutations of
step 1 about copy 1 in the middle no longer apply, as there is no middle copy.

The bitmap of written chunks, with `test_bitmap.py` and
`test_crash.py::test_first_writes_cut_anywhere_read_zeros_or_new`; all 19 caught:

| Change | Result | Where |
| ------ | ------ | ----- |
| A chunk never written is read from the lower device | Failed, 3 | `test_a_device_of_random_data_reads_zeros_once_formatted`, `test_a_block_of_another_place_or_device_is_not_taken[nothing]`, the crash test |
| A first write is not filled with zeros around it | Failed, 2 | `test_a_first_write_reads_back_with_zeros_around_it`, the crash test |
| A chunk never written is settled before its write back | Failed | `test_a_first_write_reads_back_with_zeros_around_it`: the settle reads the random data and counts mismatches |
| The bit is never set | Failed, 16 | Every test that writes, the crash test among them |
| The generation of the copies is ignored, the leading taken | Failed | `test_the_copy_with_the_larger_generation_is_taken[leading]`; the trailing case passes, as the leading copy is the newer there |
| The CRC of a block is not checked | Failed, 6 | The four cases of `test_one_damaged_copy_is_covered_and_repaired`, `[salt]` of `test_a_block_of_another_place_or_device_is_not_taken`, `test_a_block_invalid_in_both_copies_makes_its_range_read_only` |
| The group of a block is not checked | Failed | `test_a_block_of_another_place_or_device_is_not_taken[group]` |
| The index of a block is not checked | Failed | `test_a_block_of_another_place_or_device_is_not_taken[index]` |
| The role of a block is not checked | Failed | `test_a_block_of_another_place_or_device_is_not_taken[role]` |
| A block with one valid copy is not repaired | Failed, 2 | The writable cases of `test_one_damaged_copy_is_covered_and_repaired` |
| A block with one valid copy is repaired with a read only table too | Failed, 2 | The read only cases of `test_one_damaged_copy_is_covered_and_repaired` |
| Writes to the range of a block invalid in both copies are not refused | Failed | `test_a_block_invalid_in_both_copies_makes_its_range_read_only` |
| That range reads as zeros, not from the lower device | Failed | `test_a_block_invalid_in_both_copies_makes_its_range_read_only` |
| A failed write of the first copy does not fail the flush | Failed | `test_a_flush_fails_when_the_first_copy_of_a_block_fails_to_write` |
| The second copy is never written | Failed, 11 | The tests that look at both copies on the lower device |
| The superblocks of groups 2 and on are not checked | Failed, 3 | `test_the_superblock_of_every_other_group_is_checked`, all but `[nothing]` |
| A superblock of another device is taken | Failed | `test_the_superblock_of_every_other_group_is_checked[another device]` |
| The generation of those superblocks is not compared | Failed | `test_the_superblock_of_every_other_group_is_checked[another generation]` |
| The bitmap read in the constructor, not on the first resume | Failed, 3 | Both cases of `test_a_reload_keeps_the_bits_the_old_table_sets`, `test_table_reload_under_load`; the first full run found it there |

Repeat this after large changes to the tests. `deploy/vm.sh sync` restores the copy in the VM.

Discard, with the tests whose names hold `discard`; the 14 failed on the driver of step 3, as it refused
discards. 7 of 8 caught:

| Change | Result | Where |
| ------ | ------ | ----- |
| No sync before the first write back of a chunk with its bit clear while a clear is not durable | Failed, 2 | `test_a_write_after_a_discard_is_written_whole_after_a_barrier` and the crash test, on the counters: the chunk is settled instead, which is the fallback and safe. With that settle taken out too and the check of the counters dropped, the crash test fails on the read: the chunk gives `EIO` after a crash at the first entry |
| The entries of the range are not dropped | Failed | `test_data_in_the_cache_is_dropped_by_a_discard` |
| The sync never records the clears it made durable | Failed, 2 | `test_a_second_write_after_a_flushed_discard_needs_no_barrier`, the crash test |
| A discard into a read only range is not refused | Failed | `test_a_discard_touching_a_read_only_block_fails_whole` |
| The partial chunk at the head of a discard is discarded too | Passed | Not reachable from userspace, see "What is not tested yet" |
| A discard marks no chunk for its entries to be zeroed, as in the code before 2026-11-30 (`3e00a89`) | Failed, 3 | Both cases of `test_a_zeroed_chunk_in_a_read_only_block_never_reads_its_old_data`, `test_a_flushed_discard_zeroes_both_copies_of_the_metadata_of_its_chunk` |
| Every chunk of a discard is marked, its bit set or not | Failed | `test_a_discard_of_chunks_never_written_reads_no_metadata`: the area of chunks never written is read |
| The sync writes the trailing copies, and so the zeros, before the first copies of the bitmap | Failed, 2 | Both crash tests of discard: the chunk gives `EIO` after a crash where the zeros are durable and the clear is not |

Lost writes, with `test_lost_writes.py`; all 3 caught:

| Change | Result | Where |
| ------ | ------ | ----- |
| The trailing copy of the metadata is never written | Failed, 3 | Both cases of the rewrite, which then reads old after the flush too, and the lost leading copy |
| The seed is zero | Failed | *test_lost_data_of_a_first_write_fails_at_once*, since replaced by `test_lost_data_of_a_first_write_is_rebuilt_at_once`: zeros below with zero metadata pass |
| The second copy of a block of the bitmap is never written | Failed | `[leading]` of the bitmap test: the bit is lost; `[trailing]` passes, as the trailing copy is the second one |

The seed of the CRC of data, with `test_corruption.py`; all 3 caught:

| Change | Result | Where |
| ------ | ------ | ----- |
| The seed is the CRC of the salt only, without the logical sector | Failed, 4 | The model test, `test_chunk_copied_elsewhere_is_detected`, the sectors swapped, the region shifted |
| The seed is the logical sector only, without the salt | Failed, 2 | The model test, `test_a_chunk_from_another_device_is_detected` |
| The settle before a write back computes the CRC with a zero seed | Failed, 2 | Both cases of `test_a_sector_whose_copies_differ_is_read_before_it_is_written`: the settle counts mismatches |

The cache, with `test_cache.py` and the tests changed for it:

| Change | Result | Where |
| ------ | ------ | ----- |
| The driver before the cache (`b07497f`), with these tests | Failed, 3 | `test_a_write_reaches_the_lower_device_on_a_flush`, `test_writes_fail_while_reads_go_on`, `test_a_cache_full_of_failed_chunks_refuses_writes`; the others of `test_cache.py` pass on a driver that writes through |
| `BlockDevice.flush` does nothing | Failed, 38 | The tests that look at or damage the lower device after a write, in `test_data.py`, `test_corruption.py`, `test_lower_errors.py`, `test_target.py` |
| No write back by age (100 s instead of 1 s) | Failed | `test_dirty_data_is_written_back_by_age` |
| A FUA write completes at once, as a plain write | Failed, 2 | The two device cases of `test_fsync_on_ext4_leaves_nothing_in_the_cache`; `test_a_dsync_write_reaches_the_lower_device` cannot tell, as `RWF_DSYNC` on a block device also does an fsync |
| No write back on suspend | Failed, 2 | `test_a_suspend_writes_back`, `test_data_survives_recreating_the_device` |
| The whole chunk counts as dirty | Failed, 2 | `test_a_partial_chunk_writes_only_its_sectors`, `test_a_read_of_a_partly_dirty_chunk`; only since the fixture writes another chunk after the original, as a freed entry comes back with its page unchanged |
| A read copies the whole bio from the cache | Failed, 2 | `test_a_read_of_a_partly_dirty_chunk`, `test_a_dirty_sector_reads_while_a_clean_one_is_damaged` |
| A flush does not try failed chunks again | Failed, 2 | `test_writes_fail_while_reads_go_on`, `test_a_cache_full_of_failed_chunks_refuses_writes` |

Metadata in an area per region, with the tests changed for it:

| Change | Result | Where |
| ------ | ------ | ----- |
| The write backs go one at a time per chunk, not per metadata sector | Failed, `Input/output error` | *test_the_write_backs_of_chunks_sharing_a_metadata_sector_go_one_at_a_time*; *test_the_write_backs_of_a_chunk_go_one_at_a_time* passed, as it should. Both since replaced by the tests over `dm-delay` that `wait_for_its_metadata` |
| `update_crc_local` (last present in `ccf1952`) keeps only the entry of its own chunk, the neighbours lose theirs | Failed, 39 | `test_corruption.py`, `test_cache.py`, `test_lower_errors.py` |
| The data ignores the regions, at `256 + s`, the metadata does not | Failed, 3 | *test_layout_of_the_first_chunks_of_two_regions*, `test_data_lands_at_the_layout_position[across regions]`, *test_the_last_chunk_of_a_short_region*, both since replaced with the groups |
| The write back does not wait for the reads in flight on its chunk, with the data delayed now | Failed, `Input/output error` | `test_a_write_back_waits_for_a_read_in_flight` |

Errors as a signal, stage 5, with the tests of the counters, the event and the log:

| Change | Result | Where |
| ------ | ------ | ----- |
| A read with damaged sectors counts one mismatch, not one per sector | Failed | `test_every_damaged_sector_of_a_read_is_counted_and_logged`; the flood test passes, one damaged sector a read |
| The mismatch is logged without a rate limit | Failed | `test_a_flood_of_mismatches_is_counted_whole_and_logged_rate_limited` |
| One static rate limit of each place for all devices (the code before 2026-11-30, `d888318`) | Failed: the mismatch of the second device is not logged, strict `xfail` in every run before | `test_a_flood_on_one_device_does_not_hide_the_errors_of_another` |
| No event is raised | Failed | `test_the_first_error_raises_one_device_mapper_event` |
| An event at every error | Failed | `test_the_first_error_raises_one_device_mapper_event` |
| The log names the device by major:minor | Failed, 2 | `test_a_failed_read_is_counted_and_logged_with_the_device`, `test_every_damaged_sector_of_a_read_is_counted_and_logged` |
| A failed flush is not counted | Failed | `test_a_failed_flush_is_counted` |
| A metadata sector filled from the other copy written from RAM unchecked (the code before 2026-11-21, `4a75b10`) | Failed, 3: the flush of the neighbour succeeds over the only CRC of the chunk, or the chunk fails for good; the copies equal pass | `test_a_block_rebuilt_from_one_copy_keeps_its_neighbours_readable` |
| An older valid copy of a block of the bitmap is not marked to be written (the code before 2026-11-21, `3a08f98`) | Failed: the chunk of the newer reads as zeros, strict `xfail` in every run before | `test_an_older_copy_is_rewritten_before_the_newer_is_lost` |
| A failed flush unpins the areas and forgets their chunks, and a failed barrier still writes back (the code before 2026-11-21, `007c904`) | Failed: no barrier after the failed flush, and the write back sent, `write_errors` 1 | `test_a_chunk_written_back_again_after_a_failed_flush_takes_a_barrier`, `test_a_chunk_whose_barrier_fails_is_not_written_back` |
| A failed read of a copy of an area counts 1, not its sectors | Failed | `test_a_failed_metadata_read_is_counted_in_blocks` |
| A failed write back is not counted | Failed, 4 | `test_failed_write_is_reported` |
| A failed read is not counted | Failed | `test_a_failed_read_is_counted_and_logged_with_the_device` |

Limits and write zeroes, stage 5:

| Change | Result | Where |
| ------ | ------ | ----- |
| The driver before them (`e932f3c`), with these tests | Failed, 4 | `test_the_device_offers_discard_in_chunks_and_write_zeroes`, `test_write_zeroes_reads_zeros_and_keeps_the_neighbours`, `test_the_limits_are_those_of_a_chunk_over_the_lower_device`, `test_a_lower_device_with_logical_blocks_over_4k_is_refused`; the rest pass on ordinary writes of zeros, as they should |
| The partial chunk at the start is not zeroed | Failed, 6 | Every test of write zeroes over written data |
| The partial chunk at the end is not zeroed | Failed, 5 | The same but the one inside one chunk, which has no end of its own |
| The whole chunks are not cleared | Failed, 5 | The same |
| A partial chunk zeroes its whole entry | Failed | `test_write_zeroes_over_data_in_the_cache`: elsewhere the other sectors of the entry are not in its mask |

A read cut to 0 sectors by `dm_accept_partial_bio` makes device mapper send it again and again, until the
write back by age frees the entry and the read goes to the lower device, with the right data. The read tests
check that the chunk is still dirty after the read, so such a bug fails them.

The fixes of the review on 2026-11-30, the probe from the largest size and one device per format, with
`test_target.py`, `test_superblock.py`, `test_lifecycle.py`, `test_bitmap.py` and the new test of `test_memory.py`:

| Change | Result | Where |
| ------ | ------ | ----- |
| The driver and `dcorrsetup` before them (`30af8f8`), with these tests | Failed, 4 | The three tests of a second device in `test_target.py`, `test_a_superblock_stored_as_data_does_not_win_the_probe` at the `dump` of `dcorrsetup`; the test of the claim after a failed constructor passes, as there is no claim to give back |
| The probe of the driver from the smallest size | Failed | `test_a_superblock_stored_as_data_does_not_win_the_probe`: the image taken, and the table refused for its length |
| The probe of `dcorrsetup` from the smallest size | Failed | `test_a_superblock_stored_as_data_does_not_win_the_probe`, at `dump` |
| The claim lets a second target of the same table through | Failed | `test_two_targets_of_one_table_on_one_lower_device_are_refused` |
| The claim refuses a reload of the same device | Failed, 3 | `test_table_reload_under_load`, both cases of `test_a_reload_keeps_the_bits_the_old_table_sets`; `test_module_unloads_only_without_devices` then errs on the device left behind |
| The claim compares the lower block devices, not the UUIDs | Failed | `test_a_copy_of_a_lower_device_in_use_is_refused` |
| No claim given back on a failure of the constructor | Exit code 3: KASAN slab-use-after-free in `dcorr_claim`, an oops, a hang | `test_a_constructor_that_fails_after_the_claim_gives_it_back` |
| No claim given back in the destructor | Exit code 3, the same | `test_a_second_device_on_the_same_lower_device_is_refused` |

The context analysis of Clang, with `deploy/vm.sh check` on 2026-12-01; all 3 caught, each failing the check:

| Change | Result | Where |
| ------ | ------ | ----- |
| `cache_counters` reads the counters without the lock | 3 warnings | `src/cache.c`: reading `nr_dirty`, `nr_writing`, `nr_failed` requires the lock |
| `metadata_put` calls `metadata_put_locked` without the lock | 2 warnings | `src/metadata.c`: the call requires `mc->lock` |
| `dcorr_claim` walks the list of the module without its mutex | 4 warnings | `src/dm-dcorr.c`: reading and passing `dcorr_claims` requires `dcorr_claims_lock`, and the unlock finds it not held |

The lockdep pseudo-locks of `src/waits.h`, each from a fresh boot on 2026-12-01; all 3 reported:

| Change | Result | Where |
| ------ | ------ | ----- |
| `lower_read_complete`, a work of `io_wq`, waits for a place in flight | Failed, `possible recursive locking` on `dcorr_completion`, `debug_locks` 0 | *test_data_corruption_fails_only_that_sector*, since replaced by `test_data_corruption_beyond_the_parity_fails_only_that_sector`; `test_roundtrip` passed, as its reads never reach the lower device |
| The worker of the cache waits for a cache with nothing dirty, so for itself | `possible recursive locking` on `dcorr_worker`, `debug_locks` 0, but the run passed | The report came while `deploy/vm.sh test` created the device, before any test, and that part of the kernel log is cleared unread |
| `metadata_load_held` loads the area itself instead of on the workqueue, so `dcorr_map` waits for its own lower bio | Failed, the warning of `dcorr_submit_bio_wait` in `udev-worker` | `test_data_is_right_after_its_region_was_dropped`; *test_data_corruption_fails_only_that_sector* passed, as the worker had loaded the area |

The second row led to the checks of the run outside the tests. With them:

| Change | Result | Where |
| ------ | ------ | ----- |
| The worker of the cache waits for itself, as above | Failed before the tests: `the kernel reported while the device was created` | The check of the reinit log in `deploy/vm.sh test` |
| The driver as it should be, in the boot lockdep was turned off by the run above | Refused, exit code 2: `lockdep is off after a report earlier in this boot` | The session fixture `environment` |
| A wait in `lower_read_complete`, as above, with `KERNEL_REPORT` matching nothing | The test passed, the run failed: `lockdep turned itself off during the run` | `pytest_sessionfinish` of `conftest.py` |

The smallest pools and the stress test, on 2026-12-01. The first run on the smallest pools found that one metadata
area is too few, see [Memory](ARCHITECTURE.md#memory); the smallest pools have two since, and a `static_assert` keeps
`METADATA_AREAS` above `METADATA_CROWDED`:

| Change | Result | Where |
| ------ | ------ | ----- |
| One metadata area on the smallest pools | Exit code 3, a hang: `fio` in `metadata_get` from `dcorr_map`, every worker of the driver idle | `test_ordinary_load_does_not_wait`, the first test after a write back to another region |
| A failed job keeps its place among the reads and jobs in flight | Exit code 3, a hang | `test_random_lower_errors_under_load`: `[1]` on the smallest pools, `[20]` on the ordinary ones |

Metadata in blocks of 4 KiB (D34), on 2026-12-01:

| Change | Result | Where |
| ------ | ------ | ----- |
| The code before, `8afecc2`, with these tests | Failed, 6: `dcorrsetup format` refuses the loop device of 4 KiB | Every test of `test_4k.py`, at its setup |
| A street cut by its limit is not cut back at the border of a metadata block | Failed: streets of 1024 and 1024 sectors | `test_the_limit_cuts_a_street_at_the_border_of_a_metadata_block` |
| The jobs go one at a time per sector of 512 bytes, not per metadata block | Passed, 43, in `test_streets.py`, `test_crash.py`, `test_cache.py`, `test_4k.py`, `test_stress.py`; then failed, 3 of 3 | `test_streets_sharing_a_metadata_block_go_one_at_a_time`, written for it; it passed 5 of 5 on the code as it is |

Columns of whole regions (D31), on 2026-12-01; the variants of region 1 were written for them, and region 0, which
starts at slot 0, passes each time:

| Change | Result | Where |
| ------ | ------ | ----- |
| The metadata blocks of the jobs numbered from the start of the group, slot / 64, not from that of the region | Failed, 3 of 3 | `test_streets_sharing_a_metadata_block_go_one_at_a_time[region 1]` |
| A street cut by its limit at a border counted from the logical chunk, not from the start of its region | Failed | `test_the_limit_cuts_a_street_at_the_border_of_a_metadata_block[region 1]` |
| The entries of the padding of the last metadata block taken for the first slots of the next region | Failed: the write of the block is refused, as the chunks of region 1 do not match the padding | `test_a_failed_leading_block_is_rebuilt_from_the_trailing_copy[last block, padded]` |

c and m per device (D31), on 2026-12-01; the variants of other columns were written for them:

| Change | Result | Where |
| ------ | ------ | ----- |
| The driver lays out every device with 32 columns, whatever the superblock says | Failed, 12: the device is refused as of a layout other than the one computed | `test_dcorrsetup_derives_the_parity_columns_from_the_redundancy` but for 32 columns, `test_every_region_lies_where_the_layout_says` and `test_data_never_lands_in_the_parity_columns_nor_outside_the_regions` but for 32 columns |
| No parity column taken as in range | Failed, 2 | `test_a_wrong_field_in_both_copies_is_refused[parity_columns=0-...]`, `test_a_wrong_field_in_group_1_is_seen[parity_columns=0-...]` |
| The dirty stripes one block whatever the layout | Failed | `test_the_header_of_every_group_holds_its_superblock_and_bitmaps[1024 MiB, 3 columns]` |
| `dcorrsetup` truncates r × c instead of rounding it | Failed, 4 | `test_dcorrsetup_derives_the_parity_columns_from_the_redundancy` for 0.25 of 10 and 0.5 of 3, `test_dcorrsetup_refuses_a_redundancy_that_leaves_no_data` |

Parity, with `test_parity.py` (2026-12-03):

| Change | Failed | Where |
| ------ | ------ | ----- |
| The coefficient of parity i is the point of its data member, not y / (i ⊕ y) | 8 of 9 | All but c + m = 3 + 1, whose one parity is a plain XOR |
| The other data columns of a stripe not added to its parity | 5 of 9 | The tests with members in more than one column |
| The seed of the CRC of a parity slot one sector off | 9 of 9 | Every test |
| The pressure on the worker counted over all the entries, not over those writes may take beside the reserve, as the code was first written | Failed: 40 writes took 20.6 s, written back by age. The run on the smallest pools found it as a hang of `test_data_never_lands_in_the_parity_columns_nor_outside_the_regions[64 columns, 6 of parity]`, which takes too long there since | *test_writes_beside_a_large_reserve_find_the_worker_under_pressure*, written for it, removed with the reserve by the parity pool |
| A batch of stripes cut short not cut back at the border of a metadata block, as the code was first written | Failed, 2: streets of 1024 and 1024 sectors | Both cases of `test_the_limit_cuts_a_street_at_the_border_of_a_metadata_block` |

Read-modify-write and the parity pool, with `test_parity.py` (2026-12-03):

| Change | Failed | Where |
| ------ | ------ | ----- |
| The delta multiplied by the coefficient of the next column | 12 of 13 | All but `test_the_parity_of_other_columns_and_redundancy[3-1]`, whose one parity has the coefficient 1 for every column |
| The old data not checked by its CRC | 1 of 13 | `test_a_rewrite_over_old_data_that_fails_its_crc_recomputes_the_stripe` |
| A discard marks no stripe | 2 of 13 | `test_a_discard_has_its_stripe_recomputed_at_the_next_write_back`, `test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written`, then named *test_a_member_that_fails_its_crc_leaves_the_parity_of_its_stripe_stale* |
| Every batch by a stripe operation, none by read-modify-write | 5 of 13 | The tests that count the reads or the ways of the stripes |
| The worker waits for the parity pool without writing the dirty parity entries back | Exit code 3, a hang | `test_a_pool_of_one_stripe_serves_the_write_backs_of_many`, on the smallest pools |
| New parity entries without a whole mask, as the code was first written | Failed, 13 of 13: the parity slots hold zeros, as `cache_gather` zeroes the sectors out of the mask of a chunk never written | Every test |
| A batch cut back at the border of a metadata block only when the pool cuts it, not when the batch limit does, as the code was first written | Failed, 2: streets of 1024 and 1024 sectors | Both cases of `test_the_limit_cuts_a_street_at_the_border_of_a_metadata_block` |
| `dirty` in the status without the parity entries, as the code was first written | Failed: `wait_for_write_back` returned before the parity was written back by age, and its two writes went through a lower device that fails writes | `test_a_chunk_whose_barrier_fails_is_not_written_back` |

The resync at a flush and stuck stripes, with `test_parity.py` (2026-12-03):

| Change | Failed | Where |
| ------ | ------ | ----- |
| No resync at a flush | 5 of 18 | The tests of a failed write of parity, of old parity, of a discard alone, of a stripe discarded whole, and of a stuck stripe |
| A failed write back of parity marks nothing | 2 of 18 | `test_a_failed_write_of_parity_has_its_stripe_recomputed_at_a_flush`, `test_old_parity_that_fails_its_crc_has_its_stripe_recomputed` |
| A failed write back of data marks nothing, so its delta is added | 1 of 18: parity 0 does not match its data | `test_a_failed_write_of_data_drops_its_delta` |
| A stale stripe never stuck | 1 of 18 | `test_a_member_that_fails_its_crc_leaves_its_stripe_stuck_until_a_member_is_written` |
| A stripe with no data member written recomputed by a stripe operation | 1 of 18 | `test_a_stripe_discarded_whole_has_its_parity_cleared_not_written` |
| The old parity not checked by its CRC | 1 of 18 | `test_old_parity_that_fails_its_crc_has_its_stripe_recomputed` |
| A sector of parity damaged by reversing it, as the tests of data do, as the test was first written | Failed on the driver as it is: nothing grew, as that sector of parity reads the same reversed and nothing was damaged; it is inverted since | `test_old_parity_that_fails_its_crc_has_its_stripe_recomputed` |

The log of dirty stripes, with `test_log.py` and the two crash tests of the log, on the farm (2026-12-05), each
change on the ordinary pools, and where it passed there, on the smallest too:

| Change | Failed | Where |
| ------ | ------ | ----- |
| No bit set before a write back | 6 of 10 | `test_a_stripe_clear_in_the_log_has_its_parity_at_any_point`, `test_the_first_resume_after_a_crash_recomputes_the_dirty_stripes`, `test_a_failed_write_of_the_log_keeps_the_write_back_in_ram`, `test_a_stripe_written_back_stays_dirty_in_the_log_until_a_flush`, `test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again`, `test_a_write_back_waits_for_the_bit_of_its_stripe_on_the_device` |
| The sync clears the bits of stripes marked for their resync or stuck | 1 of 10 | `test_a_stuck_stripe_keeps_its_bit_and_a_new_table_tries_it_again` |
| The sync clears the bits of stripes with entries in the cache | None on the ordinary pools, where no sync comes between the data of a stripe and its parity; 2 on the smallest, whose crowded flushes do | `test_a_stripe_clear_in_the_log_has_its_parity_at_any_point`, `test_the_first_resume_after_a_crash_recomputes_the_dirty_stripes` |
| No stripe marked at the first resume | 4 of 10 | Both tests of the first resume, `test_a_block_of_the_log_with_a_copy_invalid[both]`, the stuck stripe |
| Marked at the first resume, but recomputed only at a flush | 4 of 10 | The same |
| The leading copy of the log written without FUA | 1 of 10 | `test_a_write_back_waits_for_the_bit_of_its_stripe_on_the_device` |
| No bit ever cleared | 8 of 10 | All but the order of the writes and a failed write of the log |
| A block invalid in both copies made read only instead of written again | None at first: the bits cleared after the resync write it anyway; 1 once the message was checked whole | `test_a_block_of_the_log_with_a_copy_invalid[both]` |
| A failed write of the log ignored | 1 of 10 | `test_a_failed_write_of_the_log_keeps_the_write_back_in_ram` |

The arguments of the table and the message of deferred parity, with `test_target.py`, on the farm, on the ordinary
pools (2026-12-05):

| Change | Failed | Where |
| ------ | ------ | ----- |
| The constructor does not check D against m | 1 of 30 | `test_bad_optional_arguments_are_rejected[D over m]` |
| The message takes D but does not set it | 1 of 30 | `test_the_message_sets_d_up_to_the_parity_columns` |
| The message does not check D against m | 1 of 30 | `test_the_message_sets_d_up_to_the_parity_columns` |
| `dmsetup table` shows no optional argument | 4 of 30 | Three cases of `test_the_optional_arguments_are_taken_and_shown`, those with an argument shown, and the test of the message |
| An unknown optional argument skipped instead of refused | 1 of 30 | `test_bad_optional_arguments_are_rejected[unknown]` |

Deferred parity, with `test_defer.py`, on the farm, on the ordinary pools (2026-12-05, run `20261205-153142-mutate`):

| Change | Failed | Where |
| ------ | ------ | ----- |
| The catch-up does without the parity of new data and reads the deferred members | 13 of 18 | Every test of a catch-up of deferred members but those of a failure, the guard and the crash, on `catch_ups` or the parity |
| The sync clears the bits of stripes with deferred members | 3 of 18 | `test_a_deferred_write_back_leaves_the_parity_to_the_catch_up`, the crash test, which finds no bit, and the stuck stripe, whose bit is cleared |
| D ignored: any number of members deferred | 2 of 18 | `test_d_bounds_the_deferred_members_of_a_stripe[1]` and `[D lowered]` |
| A member deferred already is not read before it is written again | 3 of 18 | `[whole]` and `[one sector]` of the test of a member deferred already, and the one that fails its CRC: the parity is wrong |
| A chunk written in part is not read before it is deferred | 2 of 18 | `test_a_chunk_written_in_part_is_read_before_it_is_deferred` and the chunk of group 1 written in part under guard |
| The stripe operation that writes back a deferred member does not take its value out first | 1 of 18 | `test_a_deferred_member_written_again_once_its_group_is_under_guard_is_taken_out_first` |
| The pool takes m times more entries than its size holds | 1 of 18 | `test_with_the_pool_full_a_write_back_goes_by_read_modify_write` |
| A flush catches up every stripe before it completes | 10 of 18 | The tests that hold the catch-up back and look before it, but that of the failed write |
| No catch-up when the worker has nothing else to do | 9 of 18 | Those that wait for an idle catch-up: the stripes stay deferred |
| An error does not put its group under guard | 4 of 18 | The test of the guard, the busy test of the guard, and the two that count `guarded_groups` after a CRC mismatch |
| A group under guard still defers | 1 of 18 | `test_an_error_puts_its_group_under_guard_until_the_table_is_replaced` |
| A resume clears the guard | 1 of 18 | `test_an_error_puts_its_group_under_guard_until_the_table_is_replaced` |
| A failed flush puts no group under guard | 1 of 18 | `test_a_failed_deferred_write_has_its_stripe_recomputed`: `guarded_groups` 1 |
| A new guard does not make the worker catch up first | 1 of 18 | `test_the_deferred_stripes_of_a_group_gone_under_guard_are_caught_up_first` |
| The catch-up first skips the stripes of a group under guard | 1 of 18 | `test_the_deferred_stripes_of_a_group_gone_under_guard_are_caught_up_first` |
| A lower D does not make the worker catch up first | 2 of 18 | `test_a_lower_d_has_the_stripes_over_it_caught_up_first` and `[D lowered]` |
| The catch-up first skips the stripes over D | 2 of 18 | `test_a_lower_d_has_the_stripes_over_it_caught_up_first` and `[D lowered]` |
| The worker never catches up first | 3 of 18 | Both busy tests and `[D lowered]` |
| A failed write back of data does not mark its stripe unless by read-modify-write | 2 of 18 | `test_a_failed_deferred_write_has_its_stripe_recomputed`, and `[D lowered]`, whose member then goes by read-modify-write |
| A member deferred already that fails its CRC when read again is taken as valid | 1 of 18 | `test_a_deferred_member_that_fails_its_crc_when_read_again_has_its_stripe_recomputed` |
| A stripe operation takes the parity of new data of a marked stripe | 3 of 18 | The failed deferred write, the member that fails its CRC when read again and the discard |
| A catch-up that meets a bad member leaves its stripe stuck but not marked | 1 of 18 | `test_members_that_fail_their_crc_at_the_catch_up_beyond_m_minus_d_leave_the_stripe_stuck`, then with one member damaged and named for it |

Batches and the trace of the protocol, on 2026-12-06 (runs `20261206-115136-mutate`, and one test in the development
VM with `--trace-dir`):

| Change | Result | Where |
| ------ | ------ | ----- |
| A stripe operation takes the neighbours that would go by read-modify-write, the code before | Failed on the ordinary pools, 1 of 2; not caught on the smallest, whose batch has one stripe | `test_a_stripe_operation_takes_no_neighbour_that_goes_by_read_modify_write` |
| A street sent before the bits of its stripes are durable in the log | The test passed; its trace failed, the model refusing the `StartRMW` before the `LogSet` | `tools/tlc.py --trace` on the trace of `test_a_write_back_puts_the_parity_of_its_stripe_on_the_lower_device` |
| The same, through `deploy/farm.py trace --patch` (run `20261206-160941-trace`) | 2 failed, `test_a_failed_write_of_the_log_keeps_the_write_back_in_ram` on both pools; the 64 others passed and their traces were refused, 61 at a `StartRMW` and 3 at a `StartDefer` | `test_parity.py`, `test_defer.py`, `test_log.py` |

The rebuild at a read, on 2026-12-08 (run `20261208-174415-mutate`): `test_rebuild.py`, `test_corruption.py` and
`test_lower_errors.py`, 102 tests, on both pools, a patch of `src/rebuild.c` for each break:

| Change | Failed | Where |
| ------ | ------ | ----- |
| A value rebuilt is taken without the check of its CRC | 15 of 102 | The tests whose data and CRC disagree for good, the CRC damaged or put there with other data: `test_crc_corruption_fails_only_that_sector`, the zeroed metadata, the chunk copied, swapped or from another device |
| The sectors rebuilt are not written in place | 19 of 102 | `test_data_corruption_is_rebuilt_and_written_in_place`, the zeroed and the shifted region, `test_a_failed_data_sector_is_rebuilt_and_written_in_place` and the others that read again |
| A lost parity taken as read | 1 of 102 | `test_a_lost_parity_is_an_erasure_too[0]`; with the second parity lost the first is taken anyway |
| The data members known added with a coefficient of 1 | 5 of 102 | The tests with two unknowns or more, or with the first parity lost: `test_up_to_m_data_members_lost_at_one_offset_are_rebuilt` for m of 2 to 4, the erasures per sector, the lost parity |
| A stripe marked for its resync rebuilt | 1 of 102 on the ordinary pools; not caught on the smallest, where the test is skipped | `test_a_stripe_to_recompute_is_rebuilt_only_where_both_copies_of_the_crc_accept[new]`, then named for the refusal: the old data rebuilt from the old parity passes the trailing copy |

The trace of the rebuild, on 2026-12-08: `deploy/farm.py trace` on `test_parity.py`, `test_defer.py`, `test_log.py`
and `test_rebuild.py` (run `20261208-190114-trace`) took every trace, 46 passed and 1 skipped on the ordinary pools,
39 and 8 on the smallest. With the patch of the stripe marked for its resync rebuilt, its test fails, and the trace of
a test that fails is not checked; with that test made to pass in the same patch (run `20261208-192112-trace`), its
trace is refused at its `Rebuild`, which takes a value the trailing copy of the CRC accepts in a stripe to recompute,
and the 18 others are taken. The traces of `model/traces` of the rebuild are in
[DEPLOY.md](DEPLOY.md#checking-the-model).

The rebuild in a stripe with deferred members, on 2026-12-08 (run `20261208-200427-mutate`): the 3 tests of a
deferred stripe in `test_rebuild.py`, on both pools, a patch for each break, each caught on both:

| Change | Failed | Where |
| ------ | ------ | ----- |
| A deferred member solved from the parity on the device | 1 of 3 | `test_a_deferred_member_is_rebuilt_from_the_parity_of_new_data`: three unknowns for two parities |
| The deferred members read and taken as known | 1 of 3 | `test_a_member_not_deferred_has_the_deferred_ones_among_its_unknowns[1]`: the value solved fails its CRC |
| An idle catch-up before a read to rebuild | 2 of 3 | The catch-up of B meets the member damaged, leaves B marked, and the read is refused; or B rebuilt without its deferred member, three unknowns |
| A stripe with deferred members refused, as before | 2 of 3 | All but the case of two unknowns too many, which fails either way |

Its trace (run `20261208-201144-trace`, the four files): every trace taken, 49 passed and 1 skipped on the ordinary
pools, 42 and 8 on the smallest. With the last patch and the test of the deferred member made to pass (run
`20261208-202536-trace`), the traces of that test and of the case of two unknowns too many, which passes, are refused
at their `Rebuild` refused before it reads, and the other fails.

The rebuild in a stripe marked for its resync, on 2026-12-08 (run `20261208-215418-mutate`): `test_rebuild.py`, 16
tests, on both pools, a patch of `src/rebuild.c` for each break, each caught:

| Change | Failed | Where |
| ------ | ------ | ----- |
| A value taken in a marked stripe if either copy of its CRC accepts it | 1 of 16 on the ordinary pools; not caught on the smallest, where the test is skipped | `test_a_stripe_to_recompute_is_rebuilt_only_where_both_copies_of_the_crc_accept[new]`: the old data rebuilt from the old parity passes the trailing copy |
| A chunk with a copy of its CRC lost rebuilt in a marked stripe | 1 of 16 | `test_a_stripe_to_recompute_does_not_rebuild_a_chunk_with_a_copy_of_its_crc_lost[lost]`: the copy left is taken for both |
| A marked stripe refused, as before | 2 of 16 on the ordinary pools, 1 on the smallest | The cases that rebuild: `[same]` and `[read]` |

Its trace (run `20261208-220610-trace`, the four files): every trace taken, 52 passed and 1 skipped on the ordinary
pools, 44 and 9 on the smallest; the rebuild with both copies on dm-dust is checked by the model, the same data written
again and the copy lost are `Outside`. With the last patch and its tests made to pass (run `20261208-220033-trace`),
the traces of the six cases of a marked stripe that run are refused at their `Rebuild` refused before it reads.

The rebuild in a stripe operation, on 2026-12-09 (runs `20261208-235412-mutate`, and `20261209-011137-mutate` for the
third, made again after the write in place went run by run): `test_rebuild.py`, `test_defer.py` and `test_parity.py`,
58 tests, on both pools, a patch of `src/parity.c`, and of `src/rebuild.c` for the third, for each break, each caught.
The first version wrote the sectors rebuilt in place as one span, over a gap of the range of a chunk written in part,
which `test_lower_errors.py::test_failed_write_is_reported[data of one sector]` found: the write in place took the one
failure of the bad sector meant for the write back.

| Change | Failed | Where |
| ------ | ------ | ----- |
| A member that fails in a stripe operation leaves its stripe stale, as before | 3 of 58 on the ordinary pools, 2 on the smallest | `test_a_catch_up_rebuilds_a_member_not_deferred_and_writes_it_in_place` and `test_a_resync_rebuilds_a_member_only_where_both_copies_of_the_crc_accept[same]` find no rebuild; `test_members_that_fail_their_crc_at_the_catch_up_beyond_m_minus_d_leave_the_stripe_stuck` counts 8 mismatches, not 16, as no read of the stripe finds the second member |
| A stripe operation takes a value in a marked stripe if either copy of its CRC accepts it | 1 of 58 on the ordinary pools; not caught on the smallest, where the test is skipped | `test_a_resync_rebuilds_a_member_only_where_both_copies_of_the_crc_accept[new]`: the old data rebuilt from the old parity passes the trailing copy |
| The sectors a stripe operation rebuilt not written in place | 2 of 58 on the ordinary pools, 1 on the smallest | `test_a_catch_up_rebuilds_a_member_not_deferred_and_writes_it_in_place`, and `[same]` of the resync on the ordinary pools: the member on the lower device is still damaged |
| The parity of a stripe marked before the streets of a column written all the same | 1 of 58 | `test_a_stripe_operation_does_not_write_the_parity_of_a_stripe_marked_at_a_column_before`: the last parity holds the parity of the new data |

Its trace (run `20261209-000824-trace`, the four files): 56 passed and 1 skipped on the ordinary pools, 45 passed, 1
refused and 11 skipped on the smallest. The one refused, two members of a stuck stripe written again, met a
divergence older than the rebuild: the write back without parity of the second, its kind taken while the stripe was
stuck, is sent after that of the first has ended and unstuck it, and the model started a write back without parity
only in a stuck stripe. Since 2026-12-09 the model starts it in a marked stripe (D40), and the test writes both
before one flush again: all four files traced (run `20261209-124215-trace`), 56 passed and 1 skipped on the ordinary
pools, 46 passed and 11 skipped on the smallest, where the trace of that test has the second `StartPlain` after the
`DataDone` of the first. The rebuild by a catch-up is checked by the model, that of the resync with the same data is
`Outside`. With the first patch and the catch-up test made to pass (run `20261209-002947-trace`), its trace is refused
at the `OpReadDone` that takes nothing on both pools; with the last and its test made to pass (run
`20261209-003457-trace`), at the `StartParity` of the last parity on both.

The log before a discard (D43), on 2026-12-10 (run `20261210-092113-mutate`): `test_log.py`, `test_discard.py` and
`test_crash.py` without the slow tests, 46 tests, on both pools, a patch of `src/cache.c` for each break, each caught
by the same tests on both. On the driver before the fix the new tests failed too, the crash test at a point where the
stripe is clear in the log and its parity behind.

| Change | Failed | Where |
| ------ | ------ | ----- |
| No bit set in the log before a discard clears | 5 of 46 | `test_a_stripe_with_a_member_discarded_is_dirty_until_its_parity_follows`, both cases of `test_a_discard_logs_the_stripes_of_the_members_written_alone`, `test_a_discard_whose_write_of_the_log_fails_clears_nothing_more`, `test_a_discard_writes_no_data_below` |
| A failed write of the log ignored by the discard | 1 of 46 | `test_a_discard_whose_write_of_the_log_fails_clears_nothing_more` |
| The discard goes on with the next region after a failed write of the log | 1 of 46 | The same |
| The entries dropped from the cache before the log is written | 1 of 46 | The same |
| Every stripe of the range set in the log, not those of the chunks written alone | 2 of 46 | Both cases of `test_a_discard_logs_the_stripes_of_the_members_written_alone` |
| The log written for a range with no chunk written | 2 of 46 | The same |

Not covered: a region whose stripes lie in two blocks of the log, which the small groups of the tests do not have, and
a failed write of the log under a write zeroes, as `dm-dust` has none.

The trace of a discard (D43), on 2026-12-10: `test_parity.py`, `test_defer.py`, `test_log.py` and `test_rebuild.py`, 71
tests, on both pools, a patch for each break (run `20261210-110020-mutate`), each caught by the same tests on both:

| Change | Failed | Where |
| ------ | ------ | ----- |
| A discard does not mark its stripes for the resync | 12 of 71 | The tests with a discard: 5 of `test_parity.py`, 4 of `test_log.py`, 1 of `test_defer.py`, and both cases of `test_a_member_is_rebuilt_once_a_deferred_one_of_its_stripe_is_discarded` |
| The parity of new data ignored by a rebuild in a marked stripe, as the model gives it up | 2 of 71 | Both cases of `test_a_member_is_rebuilt_once_a_deferred_one_of_its_stripe_is_discarded` |

The traces of the four files (run `20261210-105552-trace`): 68 passed and 1 skipped on the ordinary pools; 57 passed, 1
refused and 11 skipped on the smallest. The one refused, the discard whose write of the log fails, met a divergence
older than the discard: the set of the next write back had written the block again, and the model still asked the sync
to. Since then a write of the log that succeeds ends that in the model (D37, point 1), which takes the 126 traces of the
run, checked again. Of the mutants, with no bit set in the log (run `20261210-110851-trace`) 6 tests pass on each of the
pools with their traces refused at `Discard`; with no mark, and the end of
`test_a_discard_has_its_stripe_recomputed_at_the_next_write_back` left out so that it passes (run
`20261210-111353-trace`), its trace is refused at `StartRMW` on both; with the rebuild above not `Outside` (run
`20261210-111837-trace`), its traces are refused at `Rebuild` and at `OpReadDone` on both.

The read during a discard, on 2026-12-10: on the driver before the fix, which cleared the bits under a hold of the lock
after the one that dropped the entries, both cases of
`test_a_read_during_a_discard_never_returns_data_older_than_the_last_write` failed in each of 13 runs, the last 5 of them
with 60 regions, the older data read in 5 to 12 of them. Then `test_discard.py`, `test_parity.py`, `test_log.py` and
`test_bitmap.py`, 83 tests, on both pools, a patch of `src/cache.c` for each break (run `20261210-133143-mutate`):

| Change | Failed | Where |
| ------ | ------ | ----- |
| The lock released between the drop of the entries and the clear of the bits | 2 of 83 on the ordinary pools; not caught on the smallest, where the test is skipped | Both cases of `test_a_read_during_a_discard_never_returns_data_older_than_the_last_write` |
| A discard does not mark its stripes for the resync | 10 of 83 | 5 of `test_parity.py`, 4 of `test_log.py`, `test_a_discard_of_chunks_never_written_reads_no_metadata` |
| The entries of the chunks cleared not marked for the sync to zero | 3 of 83 | Both cases of `test_a_zeroed_chunk_in_a_read_only_block_never_reads_its_old_data`, `test_a_flushed_discard_zeroes_both_copies_of_the_metadata_of_its_chunk` |
| A clear not counted in the generation of clears | 1 of 83 on the ordinary pools; not caught on the smallest, where the test is skipped | `test_a_write_after_a_discard_is_written_whole_after_a_barrier` |
| A stuck stripe left stuck by a discard | None of 83; 1 of 33 with the test written for it, `test_parity.py` and `test_log.py` (run `20261210-135117-mutate`) | `test_a_discard_has_a_stuck_stripe_tried_again` |

The rebuild with a discarded member (D44), on 2026-12-11: on the driver before the tries, 8 of the 10 new cases failed;
`test_a_discarded_member_is_read_quietly[damaged]` and `[unreadable]` fail the read there too, and are for the mutant
that counts errors. Then `test_rebuild.py`, 31 tests, on both pools, a patch of `src/rebuild.c` for each break (run
`20261211-114127-mutate`). The third try needs the CRCs of the discarded members, which the syncs of crowded areas zero
on the smallest pools before the rebuild, so its mutants are not caught there, where its tests are skipped:

| Change | Failed | Where |
| ------ | ------ | ----- |
| No second try | 2 of 31 | `test_a_member_is_rebuilt_with_the_discarded_ones_its_parity_still_encodes[read-one]` and `[resync-one]` |
| No third try | 5 of 31 on the ordinary pools; not caught on the smallest | The four cases of two discarded members, `test_a_discarded_member_is_read_quietly[intact]` |
| The third try takes a sector only if both copies of its CRC accept it | 2 of 31 on the ordinary pools; not caught on the smallest | The two cases of a member written again before its discard, `[read-rewritten]` and `[resync-rewritten]` |
| The errors of a discarded member below counted | 2 of 31 on the ordinary pools; not caught on the smallest, where its CRCs are zeros and it is not read | `test_a_discarded_member_is_read_quietly[damaged]` and `[unreadable]` |
| A deferred member cleared by a discard taken as zeros by the parity of new data | 1 of 31 | `test_a_deferred_member_has_a_deferred_one_discarded_among_its_unknowns` |

The traces of the four files (run `20261211-113613-trace`): 79 passed and 1 skipped on the ordinary pools, those of the
three tests that the model refused before the tries among them; 62 passed, 16 skipped and 2 refused on the smallest:
`test_a_discarded_member_is_read_quietly[damaged]` and `[unreadable]`, at the `Rebuild` that fails, as the syncs of
crowded areas zeroed the CRCs of the discarded member, where the model has a tombstone and takes its data below.

The choice of the parities, on 2026-12-11: on the driver before, which took the first parities not erased, both cases
of `test_a_stale_parity_that_passes_its_crc_is_passed_over` failed. Then `test_rebuild.py`, 33 tests, on both pools,
the patch that takes the first choice alone (run `20261211-125140-mutate`): 2 of 33 failed on the ordinary pools, both
cases of that test; not caught on the smallest, where it is skipped. The traces of the four files (run
`20261211-124655-trace`): 81 passed and 1 skipped on the ordinary pools; 62 passed, 18 skipped and the same 2 refused
on the smallest as above.

The leading copy and the tries by the entries, on 2026-12-11: on the driver before, the 6 new or changed cases failed,
both of `test_a_member_written_back_since_the_sync_is_rebuilt_by_its_leading_copy`, the two cases of two discarded
members, the first damaged below, and `test_a_discarded_member_is_read_quietly[damaged]` and `[unreadable]`. Then
`test_rebuild.py`, 37 tests, on both pools, a patch of `src/rebuild.c` for each break (run `20261211-150347-mutate`);
the tests that catch the first and the third are skipped on the smallest pools:

| Change | Failed | Where |
| ------ | ------ | ----- |
| The leading copy never decides alone | 2 of 37 on the ordinary pools; not caught on the smallest | Both cases of `test_a_member_written_back_since_the_sync_is_rebuilt_by_its_leading_copy` |
| A copy lost counted as held | 1 of 37 | `test_a_stripe_to_recompute_does_not_rebuild_a_chunk_with_a_copy_of_its_crc_lost[lost]` |
| A cleared member whose CRC accepts nothing taken as zeros | 4 of 37 on the ordinary pools; not caught on the smallest | The two cases of two discarded members, the first damaged below, `test_a_discarded_member_is_read_quietly[damaged]` and `[unreadable]` |

The traces of the four files (run `20261211-145835-trace`): 85 passed and 1 skipped on the ordinary pools, 62 passed
and 24 skipped on the smallest, none refused: the `Rebuild` of the member written back since the sync, taken by the
leading copy, is checked, and the discarded member damaged below is named among the members found erased. The
`Outside` of a rebuild in a marked stripe where a data member written back since the sync has copies of its CRC that
agree has no positive control: with it removed, the traces of the two tests that write a member again with the data it
held are taken all the same (run `20261211-150951-trace`), as the writes of the parity failed and the model may have
them landed. It matters only where the parity is stale for sure, a member written without parity in a stuck stripe,
which no test writes with the same data.

The tombstone, on 2026-12-11: on the driver before, the 7 new cases failed on the ordinary pools, the entries holding
zeros where the tombstone was asked for, and on the smallest pools so did the 7 cases no longer skipped there, the two
of two discarded members, of one written again and the three of `test_a_discarded_member_is_read_quietly`. Then
`test_rebuild.py`, 44 tests, on both pools, a patch for each break (runs `20261211-223950-mutate` and, for the last,
`20261211-230909-mutate` once its test had two discarded members, as with one it was caught on the smallest pools
alone):

| Change | Failed | Where |
| ------ | ------ | ----- |
| Zeros in place of the tombstone | 7 of 44 on the ordinary pools, 14 on the smallest | The 7 new cases; on the smallest the 7 no longer skipped too |
| The tombstones never replaced | 7 of 44 | The 7 new cases, at the zeros after the flush |
| Zeros while the stripe is marked | 7 of 44 on the ordinary pools, 14 on the smallest | As the first |
| No fourth try | 3 of 44 on the ordinary pools, 4 on the smallest | The cases of one discarded member damaged below; on the smallest `test_a_discarded_member_is_read_quietly[damaged]` too |
| The stripes of the log not remembered at the first resume | 2 of 44 | Both cases after a crash, at the zeros after the flush |
| A tombstone checked by the CRC | 3 of 44 on the ordinary pools, 7 on the smallest | The cases of two discarded members; on the smallest the two of two discarded and of one written again of `test_a_member_is_rebuilt_with_the_discarded_ones_its_parity_still_encodes` too |

The traces of the four files (run `20261211-223420-trace`): 92 passed and 1 skipped on the ordinary pools, 76 passed
and 17 skipped on the smallest, none refused; those of `test_rebuild.py` again once its test changed (run
`20261211-231555-trace`): 44 passed, and 34 and 10 skipped. The rebuilds with a tombstone, by a read or by the resync
after a crash, are checked by the model, none `Outside`.

The logical chunks interleaved by stripes (D45), on 2026-12-12: the new tests and those changed, on both pools, a
patch for each break (run `20261212-212647-mutate`); every break caught on both:

| Change | Failed | Where |
| ------ | ------ | ----- |
| The logical chunks in the order of the columns, as before | 8 of 14 | Every case of `test_every_region_lies_where_the_layout_says`, also with u = 1024, as a column of a group of 256 MiB is two regions; `test_layout_of_interleaved_chunks`; `test_a_discard_across_interleave_units_is_refused_by_any_of_them_read_only`, at its blocks. Not `test_layout_of_the_chunks_at_the_borders`, whose groups of 16 MiB give both orders alike |
| A discard cut at the end of a region, not of a unit | 5 of 14 | The four cases of `test_a_discard_across_interleave_units_clears_its_chunks_alone`; `test_a_discard_across_interleave_units_is_refused_by_any_of_them_read_only` |
| A read only range checked from its first slot to its last | 1 of 14 | `test_a_discard_across_interleave_units_is_refused_by_any_of_them_read_only` |
| No optimal I/O | 1 of 14 | `test_the_limits_are_those_of_a_chunk_over_the_lower_device` |

Then, on 2026-12-13, after the counts of `tools/write-cost.py` found a write in a row at 4 + 2 with D = 0 no cheaper
than before ([TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md#parity)), by `deploy/vm.sh test --no-sync` on the ordinary
pools with the copy in the VM broken by hand:

| Change | Failed | Where |
| ------ | ------ | ----- |
| The chunks of data gathered over their region, not their interleave unit, as the code was first written | Failed, 1: `rmw_parity` grew by 6144 for 768 stripes, both parities for each chunk | `test_a_write_in_a_row_gathers_the_deltas_of_whole_stripes` |

The cost tests (D47), on 2026-12-13: `test_cost.py` on both pools, a patch for each break (runs
`20261213-173902-mutate` and `20261213-175825-mutate`); each test fails on a cost it checks. On the smallest pools only
`test_a_deferred_member_costs_its_data_then_a_catch_up_of_the_other_members` runs, the others being `normal_pools`:

| Change | Failed | Where |
| ------ | ------ | ----- |
| A sync flushes the lower device twice at its start | 4 of 9 | `test_a_first_write_of_a_chunk_costs_its_street_its_parity_and_a_sync`, `test_a_rewrite_reads_its_old_data_and_the_old_parity_only`, both cases of `test_what_a_sync_costs`: one flush more each |
| The log written at every write back, its bits set or not | 3 of 9 | `test_a_first_write_of_a_chunk_costs_its_street_its_parity_and_a_sync`, `test_a_rewrite_reads_its_old_data_and_the_old_parity_only`, `test_the_log_is_written_once_for_a_stripe_until_a_sync_clears_it`: 3 writes of each copy of the log for 1 |
| The chunks of data gathered over their region, not their interleave unit | 2 of 9 | `test_a_write_in_a_row_gathers_the_deltas_of_whole_stripes`, `test_a_write_in_a_row_with_d_equal_to_m_catches_up_once_for_every_d_plus_1_members` |
| The parity entries written back after each street, not once the pass is done | 2 of 9 | `test_the_deltas_of_many_writes_go_into_one_write_of_each_parity`, `rmw_parity` 16 for 2; `test_a_write_in_a_row_gathers_the_deltas_of_whole_stripes`, 6144 for at most 1920. A first patch that waited for the data written back inside the pass hung, as the entries picked and not sent yet count as written back |
| A stripe holds one deferred member less than D | 1 of 9 | `test_a_write_in_a_row_with_d_equal_to_m_catches_up_once_for_every_d_plus_1_members`: 1536 members deferred for 2304 |
| A stripe operation reads the deferred members too | 2 of 9, and 1 on the smallest | `test_a_deferred_member_costs_its_data_then_a_catch_up_of_the_other_members`, 4 reads for 3; `test_a_write_in_a_row_with_d_equal_to_m_catches_up_once_for_every_d_plus_1_members`. A first patch that read the old parity under a whole parity written back changed nothing: the catch-up writes its parity by the stripe operation, not by a parity entry |

The traces of the blocks of the bitmaps (D48), on 2026-12-16: `deploy/farm.py trace` on its six files took every trace on
both pools, 287 of 316 runs with 29 skipped (run `20261216-224020-trace`; the check of one was killed as the host ran out
of memory, and took its trace once it kept less). Then `trace --patch` on `test_bitmap.py`, `test_log.py` and
`test_lower_errors.py`, 152 runs, 10 of them skipped, with a patch for each break:

| Change | Tests failed | Traces refused | Where |
| ------ | ------ | ------ | ----- |
| No flush at the start of a sync, so the bits go before their data is durable | 3 | 137 | At the first `BlockWrite`; 2 runs passed |
| No flush between the two copies | 0 | 140 | None of these tests catch it, only the traces; 2 runs passed |
| A block written with the generation it had | 9 | 131 | `test_an_older_copy_is_rewritten_before_the_newer_is_lost` and `test_the_copy_with_the_larger_generation_is_taken` among the tests that fail; 2 runs passed |
| An older copy found at the resume not written again | 4 | 10 | `test_an_older_copy_is_rewritten_before_the_newer_is_lost`, at a flush alone, fails; the traces of the cases that write a new bit, and of 3 other cases, are refused at `BlockTake`; the others have no older copy |
| A trailing copy refused not written first with the next change | 0 | 0 | Not caught: no test came there. `test_a_copy_that_failed_to_write_is_written_first_with_the_next_change`, added for it, is the only one of 619 tests that fails, on the ordinary pools (run `20261216-234915-mutate`); its trace, in the development VM, is refused at the `BlockWrite` of the leading copy |

The traces of the copies of the metadata (D48), on 2026-12-17: `deploy/farm.py trace` on its ten files took 492 traces on
both pools, 40 runs skipped, and refused 2, both of `test_a_chunk_from_another_device_is_detected` (run
`20261217-013709-trace`): the test formats the device again, which the check did not know. `format_device` marks it since,
and the traces of `test_corruption.py`, 112, were all taken (run `20261217-024828-trace`). Then `trace --patch` on the tests
of `test_crash.py`, `test_lower_errors.py` and `test_discard.py` that are not slow, 154 runs, 12 of them skipped, with a
patch for each break; the farm checks no trace of a test that failed:

| Change | Tests failed | Traces refused | Where |
| ------ | ------ | ------ | ----- |
| The trailing copies of a sync written before the bitmap | 4 | 134 | At the CRC put into the trailing copy; `test_a_chunk_written_back_twice_between_flushes_reads_one_of_its_versions`, both cases of `test_a_discard_cut_anywhere_reads_old_or_zeros` and `test_a_write_after_a_discard_cut_anywhere_reads_zeros_or_new` among the tests that fail; 4 runs passed |
| No sync before a chunk written back since the last one is written back again | 9 | 1 | At the CRC put into the leading copy; 132 runs passed |
| No settle before a write back | 5 | 1 | At the CRC put into the leading copy; `test_a_second_crash_after_one_between_the_copies` in 4 runs and `test_a_write_after_a_discard_cut_anywhere_reads_zeros_or_new` fail |
| A metadata block filled from the other copy written without reading its own again | 5 | 0 | `test_a_block_rebuilt_from_one_copy_keeps_its_neighbours_readable` fails. The traces of its cases, run in the development VM, are taken: the test itself writes the lower device to leave the copies as a crash does, and the check takes a trace up again only where a table reads the block in both copies. `bad-copies-unread-written` of `model/traces` is refused |
| The CRCs of a write back that failed put into the trailing copy | 0 | 11 | At the CRC put into the trailing copy, all in `test_lower_errors.py`. None of the 619 tests caught it (run `20261217-025349-mutate`); `test_a_write_back_that_failed_leaves_the_trailing_copy`, added for it, fails on both pools (run `20261217-040011-mutate`) |
| No flush before the first settle of a table | 0 | 25 | At the data read to settle the chunk, and at the CRC put into the leading copy; 22 in `test_crash.py`, 3 in `test_lower_errors.py`. None of the 619 tests caught it, in the same run; `test_the_first_settle_of_a_table_flushes_first`, added for it, fails on both pools |

The flush of a resume and the table shut (D50), on 2026-12-18 with `deploy/farm.py mutate`: the 9 tests of `test_resume.py`,
`test_the_first_settle_of_a_table_flushes_first` and the 4 cases of the bitmap taken over a reload, on both pools, all eleven caught (run
`20261218-002827-mutate`). Failed are the tests on the ordinary pools, then on the smallest:

| Change | Failed | Where |
| ------ | ------ | ----- |
| No flush at a resume | 12, 9 | All but the two cases refused at the suspend alone |
| The flush after the bitmaps are read | 2, 2 | `test_a_resume_flushes_before_it_reads`, new, and `test_a_table_that_was_shut_reads_the_bitmap_again` |
| The flush at the first resume of a table alone | 3, 2 | `test_a_resume_flushes_before_it_reads`, same, and `test_a_table_shut_keeps_the_data_it_could_not_write`; `test_the_same_table_after_a_suspend_that_failed` on the ordinary pools |
| One flush, not three | 4, 4 | The tests that count on a second or a third |
| A table never shut | 6, 5 | Every test of a table shut |
| A table shut settles | 1, 1 | `test_a_table_whose_flushes_are_refused_is_shut` |
| A table shut writes in place what it rebuilt | 1, 1 | `test_a_table_shut_rebuilds_without_a_write` |
| A table shut acknowledges a flush from above | 1, 1 | `test_a_table_whose_flushes_are_refused_is_shut` |
| The worker and the suspend of a table shut go on as usual | 2, 5 | `test_a_table_whose_flushes_are_refused_is_shut`, the discard over a reload; on the smallest pools two hangs |
| The bitmaps a table shut read are not read again | 1, 1 | `test_a_table_that_was_shut_reads_the_bitmap_again` |
| The bitmap a table shut took over is forgotten | 2, 1 | The cases of `test_a_reload_after_a_failed_suspend_takes_the_bitmap_of_the_old_table` refused at the resume too |

Then `deploy/farm.py trace` on the files of the traces, the driver with D50 (run `20261218-005032-trace`): 496 taken, 41 skipped, 3
refused, the cases of `test_a_reload_after_a_failed_suspend_takes_the_bitmap_of_the_old_table` refused at the resume too: a table
shut reads its log again at its next resume and says `Resume` again, which the projection on the copies took for a new table after a
crash. It goes on with the same table since; all the traces of that run checked again on the host with it.

A fresh chunk by its leading copy only (D51), on 2026-12-18 with `deploy/farm.py mutate`: the 4 tests of `test_fresh.py` and the 9
of `test_lost_writes.py`, on both pools (runs `20261218-222157-mutate`, `20261218-223833-mutate`). Failed are the tests on the
ordinary pools, then on the smallest, where the driver syncs by itself before the reads that would show the rule, and the test of
the parity dropped is skipped:

| Change | Failed | Where |
| ------ | ------ | ----- |
| A read from above takes a fresh sector by its trailing copy too | 2, 0 | Both cases of `test_lost_data_of_a_rewrite_is_rebuilt_at_once` |
| A member of a stripe operation, the same | 3, 0 | The three cases of a lost write beside a discard |
| The members a rebuild reads, the same | 5, 0 | The rewrite test and the three cases beside a discard: the member read is not erased, so its old data comes out |
| The value a rebuild takes in a stripe not marked, the same | 0, 0 | Not caught: the parity a refused flush dropped is fresh too, and fails as a member first |
| The parity a rebuild reads, the same | 0, 0 | Not caught: the value taken is refused then |
| The parity and the value taken, both | 1, 0 | `test_a_parity_dropped_does_not_rebuild_the_old_data` |
| A discard marks its stripes with their parity entries unwritten | 1, 1 | `test_a_lost_write_beside_a_discard_of_another_member[in the cache]` |

Then `deploy/farm.py trace` on the files of the traces, the driver with D51 (run `20261218-224318-trace`): 499 taken, 41 skipped,
none refused; a discard writes back the parity entries of its stripes between its `DiscardReq` and its `Discard`, which the model
takes as it takes any write back of parity there.

The pin marks until the last flush (D52), a table read only (D53) and the pass that remembers a failure (finding 54), on
2026-12-19 with `deploy/farm.py mutate`: the tests of `test_pin_marks.py`, `test_read_only.py`, `test_flush_errors.py` and
`test_resume.py`, on both pools (runs `20261219-153426-mutate`, and `20261219-155904-mutate` once the test of the entries zeroed
again was added). Failed are the tests on the ordinary pools, then on the smallest, where the driver syncs by itself before
most of what these tests refuse, so that the mutants of the marks and of the log are caught on the ordinary pools only:

| Change | Failed | Where |
| ------ | ------ | ----- |
| A suspend whose sync failed forgets the pin marks | 6, 0 | The cases of a suspend that dropped the data, of the entries of a discard, the removal and the table read only |
| A reload does not hand them over | 3, 0 | The reload cases and the table read only |
| An area read does not take them | 5, 0 | As forgotten, but the removal, which still counts them |
| The areas with marks not read at the resume | 2, 0 | Both cases of the entries of a discard before a failed suspend: no sync writes them |
| The marks taken off before the last flush | 3, 1 | The two refused last flushes, the barrier after one, the entries zeroed again |
| The marks taken off at a refused last flush | 2, 0 | The two refused last flushes and the barrier after one |
| The sync forgets the entries it zeroed | 1, 1 | `test_the_entries_zeroed_before_a_refused_last_flush_are_zeroed_again`, added for it: nothing caught it before |
| No barrier for a chunk whose entries wait to be zeroed | 0, 0 | Not caught: the sync that zeroes the entries counts the chunk written back since the last flush, which takes the barrier anyway, unless the leading block may not be written, as in the models (D52) |
| A table read only settles | 1, 0 | `test_a_table_read_only_settles_nothing` |
| It writes in place what it rebuilt | 2, 1 | `test_a_table_read_only_rebuilds_without_a_write`, and the table read only with marks on the ordinary pools |
| It marks no stripe of the log | 1, 0 | `test_a_table_read_only_rebuilds_by_the_rule_of_a_stripe_marked` |
| A flush from above in it goes to the worker | 1, 1 | A hang in `test_a_table_read_only_settles_nothing`: the worker of a table that writes nothing serves no flush |
| The pass forgets a write back that failed | 1, 1 | `test_a_flush_fails_when_a_write_back_failed_and_was_written_over` |
| The pass never forgets one | 2, 2 | The same, and `test_a_table_shut_keeps_the_data_it_could_not_write`, whose flushes fail for good |

Then `deploy/farm.py trace` on the files of the traces, the driver with D52, D53 and the fix of 54 (run `20261219-160231-trace`): 498
taken, 41 skipped, 1 refused: on the smallest pools, the bitmap taken over by a reload whose resume is refused too, at the second
load of a metadata area by the table shut. The table holds the pin marks it took in a record alone, pins nothing, and reads the area
again; the model of the copies kept the area pinned (finding 73). It does not since, and all the traces of that run are checked
again on the host with it. The new files are not among those the farm traces, as `test_resume.py` and `test_fresh.py` are not: traced on
the copies alone (run `20261219-170705-trace`), 18 pass and 4 are refused, the cases where a refused flush drops the data. The test
marks the drive changed there (`Damaged`), as the projection has no drop of a write, and the projection starts a new piece at the
next load of the block, from a table with no pin marks, which then refuses the trailing copy the marks ask for.
