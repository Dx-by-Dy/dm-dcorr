# Development VM

Never load the driver or run its tests on the host: they overwrite `/dev/vdb`, and a driver bug can take
the kernel down. Everything runs in a QEMU VM managed by `deploy/vm.sh`. It runs the latest Fedora with its
debug kernel (KASAN, lockdep, UBSAN, kmemleak) and is reachable over SSH on localhost.

```bash
deploy/vm.sh create       # once: download the image, create and provision the VM
deploy/vm.sh start        # start the VM and wait for SSH
deploy/vm.sh reinit       # sync the working tree, rebuild the driver and dcorrsetup, reload, recreate the device
deploy/vm.sh test [ARGS]  # reinit, run the tests, ARGS go to pytest: -m "not slow", -k corruption
deploy/vm.sh test -s      # the same on the smallest pools (src/pools.h); reinit -s builds them too
deploy/vm.sh run [ARGS]   # pytest ARGS on the driver as loaded, with no sync nor reinit
deploy/vm.sh check        # compiler warnings at W=1, sparse, context analysis of Clang, checkpatch; dcorrsetup with -Werror
deploy/vm.sh ssh [CMD]    # shell in the VM or run CMD there
deploy/vm.sh status       # the VM, the test disk and the driver
deploy/vm.sh reset        # power off and start again, for a stuck kernel
deploy/vm.sh stop
```

The driver is developed, built and checked only in the VM. On the host `make check` stops with an error, as it
would leave objects in the tree and check without the sparse of the VM; plain `make` is left for users.

The host needs KVM (`/dev/kvm` writable by its user), QEMU (`qemu-system-x86_64`, `qemu-img`), `xorriso`, `curl`,
`rsync`, `ssh-keygen` and Python 3; `create` checks them first.

`deploy/vm.sh help` lists all commands and the settings, which are environment variables.

## Where things are

- The VM lives outside the repository, in `~/vms/corrdm` (`CORRDM_VM_DIR`). Test logs are in `logs/` there,
  the kernel console in `serial.log`, the console of the boot before in `serial.prev.log`.
- The working tree is copied to `~/corrdm` in the VM, including uncommitted changes. Edit on the host, not in
  the VM: the next sync overwrites the copy.
- The tests are described in [TESTS.md](TESTS.md).

## The test disk

The guest sees it as `/dev/vdb`. A full test run writes over a hundred gigabytes to it, mostly `fio` going
over the same small areas, so by default it is a 2 GiB file in RAM, `/dev/shm/corrdm/vdb.img`. The tests
use only its first 512 MiB. It holds nothing worth keeping: `deploy/vm.sh start` creates it again when it is
gone, as after a reboot of the host.

To test on a real disk, point `CORRDM_TEST_DISK_DIR` at a directory on it, for every command of the session:

```bash
export CORRDM_TEST_DISK_DIR=~/vms/corrdm
deploy/vm.sh stop && deploy/vm.sh start
```

QEMU opens it with `cache=none`, so the guest sees a disk with a write-back cache either way, and a flush
reaches the file. It uses Linux AIO on a real disk and its own threads on tmpfs, where Linux AIO blocks.

## The code

`deploy/vm.sh` reads the settings and runs a command from `deploy/vm/`:

| File | What it does |
| ---- | ------------ |
| `config.sh` | Settings and their defaults, `log` and `die` |
| `connection.sh` | Whether the VM runs, SSH, `guest_run` |
| `image.sh` | `create`, `provision`, `destroy` |
| `power.sh` | `start`, `stop`, `reset`, `status`, the test disk |
| `driver.sh` | `sync`, `reinit`, `test`, `check` |
| `guest.sh` | Runs as root inside the VM: rebuilds and reloads the driver and `dcorrsetup`, formats `/dev/vdb` and creates `dcorr` on it, checks the kernel log for reports, runs pytest |

`guest_run` sends `guest.sh` over SSH to `bash` in the VM, so the guest needs only the synced tree.
`guest.sh` refuses to run outside a VM.

## sparse

`deploy/vm.sh check` runs `sparse` through the kernel build (`C=1`). The kernel takes it only if it
understands `__typeof_unqual__`, which sparse 0.6.4 from Fedora does not, so without a newer one `make check`
prints a warning and goes on without it. Build it from upstream inside the VM, once; `/usr/local/bin` comes
first in the `secure_path` of `sudo`, so `make check` finds it:

```bash
deploy/vm.sh ssh 'sudo dnf -y -q install git && git clone --depth 1 https://git.kernel.org/pub/scm/devel/sparse/sparse.git ~/sparse && make -C ~/sparse -j6 sparse && sudo install -m 755 ~/sparse/sparse /usr/local/bin/sparse'
deploy/vm.sh ssh 'sh /usr/src/kernels/$(uname -r)/scripts/checker-valid.sh sparse -m64 -mlittle-endian'   # must print 1
```

Checked with commit `84ec065` of 2026-10-22, whose `--version` still says 0.6.4. A deliberate endianness bug
(`md->crc[i] = current_crc` without `cpu_to_le64`) gives `incorrect type in assignment`.

## Context analysis

`deploy/vm.sh check` also runs the context analysis of Clang (D36), `tools/context-analysis.py`, after the build by
GCC. The kernel of Fedora is built by GCC and without `CONFIG_WARN_CONTEXT_ANALYSIS`, and kbuild cannot build the
module with Clang over it, as it passes flags only GCC knows. So the tool takes the command of each object from its
`.cmd` file, keeps the include paths, the defines and the options of the target, and runs Clang on the source with
`-fsyntax-only` and the flags of `scripts/Makefile.context-analysis`, the suppressions of the kernel for its headers
among them. Clang builds nothing, so nothing it would produce is loaded. Any warning fails the check.

`provision` installs `clang`; on a VM provisioned before, install it once:

```bash
deploy/vm.sh ssh 'sudo dnf -y -q install clang'
```

Checked with Clang 23.1.6 of Fedora 45 and kernel 7.2.15. The annotations are in
[ARCHITECTURE.md](ARCHITECTURE.md#synchronization), the deliberate breakages it catches in
[TESTS.md](TESTS.md#do-the-tests-catch-bugs).

## The smallest pools

`deploy/vm.sh test -s` and `reinit -s` build the driver with `DCORR_SMALL_POOLS` (`make small` in the VM): 8 entries
of the cache, 1 job, 1 chunk to settle, 2 metadata areas, 2 reads and jobs in flight (D36). Every wait for a pool is
then reached in ordinary tests, so a deadlock that needs an empty pool shows as a hang (exit code 3). The driver
gives the sizes as read only parameters in `/sys/module/dm_dcorr/parameters/`, and the tests that need the ordinary
ones are skipped, see [TESTS.md](TESTS.md#how-a-test-runs). Run it with every step that changes waits or pools, and
with every full run.

## Tests and hangs

- A test also fails on `BUG`, `WARNING`, KASAN, UBSAN, lockdep and hung task reports in the kernel log, and so
  does the run on one while `deploy/vm.sh test` creates the device, or when lockdep turned itself off during it.
- A hang ends the run at once with exit code 3 and leaves the VM stuck for inspection. Blocked tasks and
  busy workqueues are in the kernel log saved to `logs/`. Then run `deploy/vm.sh reset`.
- Before a run that should show lockdep was on all along, start from a fresh boot with
  `deploy/vm.sh reset`: after the run `sudo grep debug_locks /proc/lockdep_stats` must give 1. Lockdep
  turns itself off after its first report.
- The VM has no graphics card (`-vga none`): a race in the DRM driver of the default one once gave a KASAN report at
  boot, which turns lockdep off. The console is the serial port, `serial.log`.
- Do not take benchmark numbers on the debug kernel: its checks dominate the timings.

## The farm

`deploy/farm.py` runs the tests on a farm: copies of the development VM on this host and on others over SSH, each
run by `deploy/vm.sh` with its own directory, port and test disk. It gives one test at a time to the next free VM, so a
run on both pools takes about the time of all its tests over the number of VMs. The farm lives in `~/vms/corrdm-farm`
on every host (`CORRDM_FARM_DIR` on this one).

```bash
deploy/farm.py setup                    # copy the image of the development VM to every host, again after a provision
deploy/farm.py run                      # every test on both pools
deploy/farm.py run -m "not slow"        # the fast ones on both pools
deploy/farm.py run -p smallest test_parity.py
deploy/farm.py run --failed             # again what did not pass in the last run
deploy/farm.py run -p ordinary --timeout 2700 enumerate_faults.py  # every fault of short scenarios, about 15 hours, see TESTS.md
deploy/farm.py mutate DIR -t test_log.py  # test_log.py on a mutant of the tree for each patch in DIR
deploy/farm.py trace                    # the tests of ten files, each trace checked against the models (D40)
deploy/farm.py run --keep test_log.py   # leave the VMs running at the end, for the next run
deploy/farm.py run --reuse --keep test_log.py  # take them as they are, without booting them again
deploy/farm.py stop                     # shut every VM of the farm down
```

- The hosts are listed in `farm.hosts` at the top of the repository (`CORRDM_FARM_HOSTS`), which git ignores as it
  holds the addresses and keys of this machine, a line each: `local` or a destination of
  SSH, the number of VMs, their CPUs and memory, then options of SSH:

  ```text
  local 3 4 6G
  user@host 3 4 6G -i ~/.ssh/key
  ```

  A VM takes its memory and its test disk of 2 GiB, in `/dev/shm`, from the RAM of its host, and its CPUs had
  better not outnumber those of the host. Every host needs KVM, QEMU and `rsync`; a remote one is reached by SSH with
  a key and no prompt (the farm runs SSH in batch mode), and nothing else is installed there. `setup` flattens
  `~/vms/corrdm/root.qcow2` (stop that VM first), copies it to every host and makes an overlay of it for each VM. The
  user of the guest stays the user of this host (`CORRDM_GUEST_USER`). Run `setup` again after each change of that
  VM, as `deploy/vm.sh provision` or a tool installed in it: the farm runs what its image holds.
- A run first copies the working tree to `tree/` of the farm on every host, so changes made on the host meanwhile do
  not reach it. Every VM boots afresh, gets the tree and builds the driver for the ordinary or the smallest pools; a
  VM with no test left for its pools rebuilds it for the other ones.
- A test that took 30 seconds or more runs in a pytest session of its own, through `deploy/vm.sh run`; shorter ones of
  a file share a session up to 30 seconds in all, which spares a second or more of each. The longest sessions go
  first, by the times of the tests in `durations.json` of the farm; a test never run goes alone and early. The option
  `--farm-report` of `tests/conftest.py` clears the kernel log at the start of a session, marks the start of each test
  in it and writes the report of each phase of each test, so that every test keeps its own outcome, time, output and
  kernel log. After a hang the tests of the session that never started go back to the queue.
- A hang, a test over 15 minutes (`--timeout` of `run` and `mutate`, in seconds, for those that need more) or a VM no longer reached resets that VM, and so does a failure after which lockdep
  is off; the run goes on. A session that `tests/conftest.py` refuses, as with lockdep off after a report earlier in
  the boot, goes back to the queue after a reset; a VM that refuses twice in a row leaves the run.
- The logs are in `runs/DATE-TIME/` of the farm, the last run in `runs/latest`: `results.jsonl` with a line per test
  (pools, VM, outcome, seconds, log), `logs/POOLS/` with the output of pytest and the kernel log of each test and the
  end of `serial.log` after a hang, `vms/` with what each VM did, and `summary.txt` with the counts, what did not
  pass, the slowest tests and the state of lockdep at the end on each VM.
- At the end the VMs shut down (`--keep` leaves them running). The exit code is 0 when every test passed or was
  skipped.
- A run costs about 3 minutes before its first test, most of it the boot, and half a minute to shut down. For a series
  of runs, `--keep` leaves the VMs running and `--reuse` takes each VM still running with lockdep on as it is, without
  booting it again: it still gets the tree and builds the driver, which takes about 80 seconds; a VM that is not
  running, or whose lockdep is off, boots as without it. Lockdep at the end of such a run is not that of a fresh
  boot, and `summary.txt` says so of each VM reused, so the runs that check lockdep, before a commit and the full ones,
  boot afresh; `deploy/farm.py stop` ends the series. On 2026-12-09, `trace` took 346 s booting and 255 s reusing.
- `mutate` runs the tests on mutants, the positive controls: for each patch a copy of the snapshot of the tree with
  the patch applied by `patch -p1`, the mutant named as the patch without `.patch`; a directory gives its `*.patch`. A
  patch that does not apply stops it before any VM boots. Every VM boots once and builds the snapshot, the tests are
  listed there, then each VM takes the sessions of a mutant on some pools, copies the mutant into the VM and only
  rebuilds the driver. A mutant that does not build or load, after a reset too, has its tests `unbuilt`. A mutant is
  caught on some pools when a test failed, hung or timed out on it there. The logs are in `runs/DATE-TIME-mutate/`,
  of each test in `logs/MUTANT/POOLS/`, the patches in `patches/`; `summary.txt` has a line per mutant and pools,
  caught or `NOT CAUGHT`, with the tests that did not pass. Such a run keeps no durations and leaves `runs/latest` to
  the last run of the tests. The exit code is 0 when every mutant is caught on some pools.
- `trace` runs the tests of `test_parity.py`, `test_defer.py`, `test_log.py`, `test_rebuild.py`, `test_bitmap.py`,
  `test_lower_errors.py`, `test_metadata.py`, `test_crash.py`, `test_discard.py` and `test_corruption.py`, or those given,
  with `--trace-dir` on both pools, all but those marked `untraced`, and checks the trace of each test that passed against
  the models of parity, of the bitmaps and of the copies of the metadata
  ([D40](DECISIONS.md#d40-trace-validation-of-the-driver-against-the-model)); the traces of other files than the first
  four not against that of parity, as a crash of a stripe of 30 + 2 has too many outcomes for it. The tests of
  `test_lost_writes.py` are not among them, as the lower device loses writes there, which no event tells. Once a
  session ends the farm takes its traces to this host, into `traces/POOLS/` of the run, and checks them with
  `tools/tlc.py --trace` of a copy of `model/` and `tools/tlc.py` taken at the start, four at a time, each with a
  quarter of the cores of this host for its projections (`--jobs`), while the tests go on; a test whose trace the
  model refuses is `refused`, the output of the checker at the end of its log. A test that touches thousands of
  stripes would take long to check, a run of the checker per distinct projection, so the other files are traced only
  when given. With `--patch PATCH` it traces the mutant of the patch instead, the positive
  control of the check: its tests pass and its traces are refused. The logs are in `runs/DATE-TIME-trace/`; such a run
  keeps no durations, as the trace slows the tests, and leaves `runs/latest` alone. The exit code is 0 when every test
  passed, its trace taken by the model, or was skipped.

## Breaking the driver on purpose

To check that the tests catch a bug, break the copy in the VM and test it without syncing, or give the farm a patch
for each break, see `mutate` in [The farm](#the-farm):

```bash
deploy/vm.sh sync
deploy/vm.sh ssh                       # edit ~/corrdm/src/ in the VM
deploy/vm.sh test --no-sync -m "not slow"
deploy/vm.sh sync                      # restore the copy
```

The results so far are in the last section of [TESTS.md](TESTS.md#do-the-tests-catch-bugs).

## Counting what a write costs

`tools/write-cost.py` counts the bytes and the requests a write moves on the lower device, by kind: data, parity, each
copy of the metadata, of the bitmap of written chunks and of the bitmap of dirty stripes, the superblock; reads,
flushes and FUA writes too. It runs on a VM of its own, `~/vms/corrdm-cost`, a copy of the development VM with port
2226 and a test disk of 8 GiB on the disk of the host, not in RAM, so that neither the development VM nor the farm is
touched and the farm keeps its memory.

```bash
tools/write-cost.py setup               # copy the image of the development VM (stopped), again after a provision
tools/write-cost.py run                 # every configuration and workload, about three and a half hours
tools/write-cost.py run -c 30+2/1G/m 4+2/32M/0 -w seq --seq-mib 4096 --random-mib 512
tools/write-cost.py report ~/.cache/dcorr-cost/*/results.jsonl
tools/write-cost.py stop                # after a run with --keep
tools/write-cost.py clean               # a run of a committed version, its rows into tools/write-cost.json
tools/write-cost.py accept ~/.cache/dcorr-cost/TIME/results.jsonl --reason "D45: whole stripes in a row"
```

A configuration is `K+M/GROUP/D[/U]`, U the interleave unit of D45, 128 if not given; by default 30 + 2 and 4 + 2,
groups of 1 GiB and of 32 MiB, D = 0 and D = m. For each configuration and workload the device is formatted afresh. The
workloads: `one`, a single chunk, to check the counting by eye; `seq`, a first write in a row of `--seq-mib` (2048 by
default), its rewrite, then random writes of 4 KiB over it, `--random-mib` in all (256); `rand`, such random writes on a
fresh device; `seq-fsync`, a first write in a row with a flush every `--fsync-mib` (16). Each phase is traced,
`block_rq_issue` of the lower device through `trace-cmd`, and ends with a flush, the wait until nothing is dirty,
deferred or marked for its resync, and a second flush and wait, so that what the writes leave to do is counted with
them. The queue of udev is stopped during a phase, as its probe of the device on top, closed after a write, reads it;
the reads below are counted by the command that issued them. The sum of the trace is checked against
`/sys/block/vdb/stat`, and a phase whose trace lost events says so.

From the same trace it gives how far apart a data member and the parities of its stripe are written, in time and in
bytes written below between them, with and without a flush between them ([TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md#kinds-of-drives));
a member with no parity of its stripe after it is counted apart, with how long before it a parity was written, as a
stripe operation may issue the parity first. And the shortest span of the writes of a stripe that holds m + 1 of its
members, data or parity, in time and in bytes written below: what one power loss, or one page or die of an SSD, may
take of a stripe at once, more than its parity covers.
The bytes do not depend on the kernel; the times on the debug kernel of the VM are only relative. The results go to
`~/.cache/dcorr-cost/<time>/results.jsonl`, a line per phase with the counters of `dmsetup status` it moved. The whole
matrix writes about 180 GiB to the disk of the host and reads about 700 GiB; the first one, of 2026-12-12, is in
[TODO_OPTIMIZATION.md](TODO_OPTIMIZATION.md#parity).

What is expected of the counts is in `tools/write-cost.json` ([D47](DECISIONS.md#d47-what-a-mechanism-costs-is-tested-the-benchmark-only-measures)):
x, written below for each byte from above, counted on paper for the configurations and phases a step counted, with
its source, and the runs of clean versions. `run` and `report` print each row against both: x / paper − 1, and the
mean and the mean deviation of the same value over the clean runs of its series, a row marked `!` where it is
further from that mean than twice the mean deviation and than 2% of the mean (`floor`); where the paper says nothing,
x itself is compared. `clean` refuses a tree with changes in `src`, `tools` or `tests` not committed, but
`tools/write-cost.json` itself, runs as `run` does, and adds its rows to their series, those of a key (configuration,
phase and the MiB of the load) only, once for a commit; a row out of its series is not added, and `clean` ends with
an error that names them. If the change is meant, as when a step makes a write cheaper, `accept` adds them with the
reason as the start of a new series (`-p CONFIG/PHASE` for some only), and the runs before no longer count for them.
The file is kept in git, so a clean run and what it accepts go into the next commit.

## Checking the documentation

The documents live in `docs/en/`, and in Russian in `docs/ru/`. Before a commit, run on the host:

```bash
tools/check-docs.py              # everything below, and the mermaid diagrams
tools/check-docs.py --no-mermaid # without the mermaid CLI, which npx fetches on its first run
tools/check-docs.py --tree       # the tree from each requirement to the code, and what hangs on nothing
```

It checks the links and their anchors, that no two headings of a document share an anchor, the tests named, the
pairs of languages, the excerpts of TLA+ (blocks marked `tla`) line for line against `model/`, a line `\* ...` in one skipping lines, the mutations named
against `model/MUTATIONS` with their invariants, the functions named as `src/FILE`: `function` against their file,
and that each requirement of [REQUIREMENTS.md](REQUIREMENTS.md) has the state of its row in the table, and, if done,
a mechanism or a decision and a test. Of the models it checks that each configuration named in the English documents is
in `model/cfg/` (but in `DECISIONS.md` and `FINDINGS.md`, which keep the names of the day), that each one there has its
row in the tables below, a known fault with the invariant it breaks, and that the configuration of each mutation checks
the invariant it is to break; then that the counts of [FINDINGS.md](FINDINGS.md) agree, and that the invariants of
[PROTOCOL.md](PROTOCOL.md) and the decisions named exist. It needs Python 3 and, for the diagrams, Node.js with `npx`. That the documents
say the same as the code and as each other is checked by hand. Of [plan/](../../plan/README.md) it checks only the links and the diagrams, as
the files there keep the names of the day they were written.

## Checking the model

The protocol of parity and of the log has a model in TLA+, `model/Parity.tla`, which a model checker checks before
the code of the protocol is written ([D37](DECISIONS.md#d37-the-protocol-of-parity-and-of-the-log)), deferred parity
with it ([D39](DECISIONS.md#d39-deferred-parity)) and the rebuild at a read
([D42](DECISIONS.md#d42-the-rebuild-at-a-read)). The checker runs on the host: it is a model checker, not the
driver. `tools/tlc.py` runs [tlx](https://github.com/tlaplus-x/tlx), a model checker of TLA+ in Rust, by default, and
TLC, the model checker of TLA+ in Java, with `--checker tlc`. It fetches each once, at a pinned version checked by
its SHA-256 (tlx as the archive of its release for Linux x86_64), into `~/.cache/dcorr-tla`, and runs each check in
a temporary directory there, as its states take gigabytes and `/tmp` may be in RAM. tlx needs a C compiler, `cc`,
for the native code it makes of the model; TLC needs Java 11 or later.

tlx runs with `-tlc`, which gives the counts of states and the verdicts of TLC. It replaced TLC on 2026-12-08 once,
on the model of that day, it had given: the distinct states of TLC to the state for every configuration checked
whole by both, four to five times faster; the violations TLC gives for the 22 mutations; the verdicts of TLC, with
the line of the first event refused, for the 22 traces of `model/traces` and the 130 traces of the driver of two
runs of `deploy/farm.py trace`, one of them with a mutant; and in simulation as many mutations caught as TLC. That was
tlx 0.2.1; 0.3.0 took its place on 2026-12-16, once it had given, on the model of 2026-12-11, the same distinct states
as 0.2.1 on the five configurations checked whole, and the results expected for the 40 mutations and the 55 traces of
`model/traces`. It simulates the configurations with properties too, which TLC did until then: in simulation 0.2.1
judged wrongly a behaviour that ends stuttering ([tlx#190](https://github.com/tlaplus-x/tlx/issues/190)). TLC stays the
reference: every configuration is checked by TLC once more at the end of the correction stage (see
[TODO](TODO.md#models-of-the-protocols)).

On 2026-12-26 TLC gave the distinct states of tlx again, to the state, on nine small configurations of the models with D68, two each of the slice, the sync, the copies and the bitmaps and one of the change of the table; the rows of the tables with *by TLC* rest on it alone.
The checks that something comes to an end, `*Rests*.cfg` and `*Ends*.cfg`, rest on tlx alone, and on the mutations that expect `temporal`: with that many conditions of fairness TLC had not ended `SyncRestsDamage.cfg` in 15 minutes, 40,597 states, where tlx takes 4 seconds.

```bash
tools/tlc.py                              # every configuration in model/cfg
tools/tlc.py M1.cfg                       # one of them
tools/tlc.py sync                         # those of one model, a directory of model/cfg
tools/tlc.py --simulate M2d.cfg           # simulated, as Sim.cfg, for a quicker look at a large one
tools/tlc.py --checker tlc M1.cfg         # by TLC
tools/tlc.py --memory 24g Lived.cfg       # with the memory of the run set by hand, planned otherwise
tools/tlc.py --mutations                  # the checker must fail on each mutation of model/MUTATIONS
tools/tlc.py --mutations two-log-writes   # one of them
tools/tlc.py --all --limit 60 sync        # its configurations and their mutations, a minute for each: a quick look
tools/tlc.py --all --left                 # all of it whole, but what came out as it should on the files as they are
tools/tlc.py --all --left --spare 4,10g   # the same with 4 cores and 10 GB of the host left free; 1,3g by default
tools/tlc.py --status                     # what has a result on them and what has none; nothing is run
tools/tlc.py --traces                     # the traces of model/traces: ok-* pass, bad-* fail where they say
tools/tlc.py --trace run.ndjson           # a trace of the driver is a behaviour of the model, each stripe apart
```

The models are the modules of `model/`, and their configurations are in `model/cfg`, a directory for each model, named here
by their file alone, as no two have one name: `parity` for `model/Parity.tla`, `contract` for `model/ParityContract.tla`,
`slice` for `model/ChunkSlice.tla` and `model/SliceImage.tla` built on it (84, see below), `copies`, `bitmaps`, `sync` and `table`. A known fault, `Known*.cfg`, is beside the others of
its model.

`Sim.cfg` is simulated rather than checked whole: the checker follows random behaviours from the start and checks each,
200,000 of up to 300 steps by default (`--behaviours`, `--depth`). A simulation finds no proof, only no error in what it
followed; it reaches sizes the whole check cannot, and it found a hole the others did not (D37).

The configurations without `d` keep D = 0, the protocol of D37; those with `d` defer parity. The results of 2026-12-10
by tlx on 12 cores, on the model of D44; on 2026-12-11 the model of the leading copy of D42 and of the tries by the
entries of D44 was checked whole on `M1.cfg`, `M1d.cfg`, `R2d.cfg`, `R3.cfg` and `Live.cfg`, and the others simulated, 200,000
behaviours each, all passed: by the user's choice, they are checked whole again after the fixes of the correction stage that change
the model. On 2026-12-17 the device of the model got the write of its cache at any time and a refused flush that drops a write, and a
sync settles only the chunks written back since the last one (D48): `M1.cfg`, `M1d.cfg` and `R3.cfg` were checked whole on it, with 1.4
to 1.6 times the states of before, and the others passed 200,000 behaviours each. On 2026-12-23 the rebuild got the search over the
discarded members ([D67](DECISIONS.md#d67-a-rebuild-tries-each-discarded-member-both-ways)): `M1.cfg`, `M1d.cfg`, `R2d.cfg`, `R3.cfg`,
`Live.cfg` and the new `R3t.cfg` and `R3u.cfg` were checked whole on it, and their rows give that, by tlx 0.3.0 on 8 cores beside other
programs; the others passed 200,000 behaviours each on it. The rows of `M2.cfg`, `S2.cfg`, `S2d.cfg`, `Faults.cfg` and `Faultsd.cfg` still give the model of 2026-12-10,
checked whole by tlx 0.2.1. Every configuration is checked whole but `Sim.cfg`,
`M2d.cfg` and `Lived.cfg`: since the model of D40 lets more steps interleave, `M2d.cfg` takes hours whole, so it is
simulated (`--simulate`). Checked whole by TLC on 2026-12-06, `M2d.cfg` was stopped after 10 h at
depth 38, with 4,817,948,853 distinct states, 644,813,912 still on the queue and 240 GB of states on the disk; it is
checked whole at the end of the correction stage (see [TODO](TODO.md#models-of-the-protocols)). `Live.cfg` and
`Lived.cfg`, simulated until then as TLC would have taken hours, take minutes whole with tlx. The check of liveness
needs far more memory than that of an invariant, whose states tlx keeps on the disk: on the model of D43 `Lived.cfg`
took 26 GB of a RAM of 32 GB with `--memory 24g`, and on that of D44 it ran out of it after 64,604,322 distinct
states, and by tlx 0.3.0 with `--memory 21g` after 66,456,826, so it is simulated until a host with more memory checks
it whole. The checker writes no checkpoints (`-checkpoint 0`): nothing recovers from one, and one of a billion states
took 100 GB and stopped the search for 6 minutes. A worker of TLC that dies of an exception would leave TLC waiting
for it for ever: `tools/tlc.py` stops TLC then and reports an error.

| Configuration | What | Distinct states | tlx |
| ------------- | ---- | --------------- | --- |
| `M1.cfg` | one stripe of 2 + 1, two lower requests in flight | 99,929,679 | 222 s |
| `M2.cfg` | one stripe of 2 + 2 | 3,141,129,098 | 144 min |
| `S2.cfg` | two stripes of 2 + 1, a pool of one parity entry, fewer entries of data than data slots | 1,208,275,660 | 53 min |
| `Faults.cfg` | `M1.cfg` with two crashes and two failures | 1,224,067,584 | 23 min |
| `Live.cfg` | the liveness of `M1.cfg` | 199,835,891 | 17 min |
| `M1d.cfg` | `M1.cfg` with D up to 1, changed once at run time | 421,382,208 | 14 min |
| `M2d.cfg` | `M2.cfg` with D up to 2 = m, simulated | 200,000 behaviours | 312 s |
| `S2d.cfg` | `S2.cfg` with D up to 1, a pool of the parity of new data for one stripe | 2,730,650,793 | 165 min |
| `Faultsd.cfg` | `Faults.cfg` with D up to 1 | 2,492,918,460 | 87 min |
| `Lived.cfg` | the liveness of `M1d.cfg`, simulated | 200,000 behaviours | 394 s |
| `R2d.cfg` | one stripe of 2 + 2 with D up to 1, two members damaged, a crash and three writes | 492,159,882 | 20 min |
| `R3.cfg` | one stripe of 3 + 2, two members damaged, no crash: the tries by the entries of D44 | 47,805,906 | 170 s |
| `R3t.cfg` | one stripe of 3 + 1, all written, two discards, a member damaged, a crash: the search over the discarded members (35, D67) | 3,169,563 | 27 s |
| `R3u.cfg` | the same with two parities and two members damaged, one of them below a tombstone (D44, D67) | 85,831,620 | 319 s |
| `Sim.cfg` | three stripes of 3 + 2, three lower requests in flight, D up to 2 changed at run time, simulated | 200,001 behaviours | 12 min |

The contract monitor ([D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them))
has configurations of its own, which check `NoSilent` alone on `model/ParityContract.tla`: the steps of
`model/Parity.tla` with the reads, the flushes and the FUA writes from above, and the history of one sector. A
configuration names its module in a line of its own, `\* Module: ParityContract`; without one it checks
`model/Parity.tla`. Checked whole on 2026-12-23, with the search of D67, by tlx 0.3.0 on 8 cores beside other programs, D up to 1 in each:

| Configuration | What | Distinct states | tlx |
| ------------- | ---- | --------------- | --- |
| `ContractM1d.cfg` | one stripe of 2 + 1, three writes, a crash, a slot damaged | 149,004,913 | 195 s |
| `ContractCrashd.cfg` | one stripe of 2 + 1, two writes, two crashes, a slot damaged | 17,661,310 | 48 s |
| `ContractFaultsd.cfg` | one stripe of 2 + 1, two writes, a crash, a failure, a slot damaged | 62,600,748 | 101 s |
| `ContractR2d.cfg` | one stripe of 2 + 2, two writes, a crash, two slots damaged | 172,037,971 | 243 s |
| `ContractS2d.cfg` | two stripes of 2 + 1, two writes, a crash | 27,307,046 | 199 s |
| `ContractW2d.cfg` | two stripes of 3 + 2, one write, a crash | 1,288,614 | 10 s |

On the four configurations of the review the monitor came from, it gave the states of the review to the state.

The slice of one chunk, `model/ChunkSlice.tla`, was run whole on 2026-12-25 and 26 with D54 to [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush): three copies a group of the bitmap
of written chunks (`Copies = 3`), the copies of the entries torn by sectors, a write the device lost kept in its cache for
reads, a lying flush and a misdirected write. The times here and in the tables of the copies, the bitmaps, the sync and the
change of the table are of that day, of this host and of a slower one (i7-8700K), with others at once and 1 to 12 workers each, so they say what
takes long and not how long it takes alone. `SliceStaleEntries.cfg` and `SliceLostUnreadLog.cfg` did not fit the 30 GB of this
host on 2026-12-22, so they are simulated until a larger one: a line `\* Simulated: why` in each has `tools/tlc.py` simulate them in a check, for which it says passed as well,
and check them whole in a mutation, whose violation comes early. TLC gave the same states on the model of 2026-12-19,
and on this one for `SliceOtherRefused.cfg` and `SliceLostLog.cfg`.
Since 2026-12-22 a
configuration checks `AckedAvailable` too where it can hold: not where a write of the data may be lost, as what is left of 91
breaks it (`KnownAckedLostData.cfg`), but `AckedUnlessBlind` in the two of the stranded chunk and in `SliceLieOpenThree.cfg`,
which leaves out that case alone.
With [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), every pair before any data under one flush where the stripe is at rest, each configuration writes back so, so all have other counts than before it. `SliceBatch*.cfg` have two parities (`Pars`), `SliceSplit*.cfg` the level `strict` (`Split`) with one parity, but for `SliceSplitTwo*.cfg`: a flush after
each copy of the pair, one over the data, and the publication in two halves. `SliceGiven*.cfg` are of `model/SliceGiven.tla`, which asks for the data there before the run too (135), and at `strict` that no data is without a CRC after a flush that lies. The rule of 170 is not in it yet.


| Configuration | What | Distinct states | tlx |
| ------------- | ---- | --------------- | --- |
| `SliceNew.cfg` | a chunk never written, three writes or discards, two crashes | 52,945,488 | 15 min |
| `SliceOld.cfg` | the same, the chunk written before | 111,897,650 | 15 min |
| `SliceFaults.cfg` | two writes, two crashes, damage and a failed flush of the lower device, which may drop a write of the metadata | 231,007,867 | 22 min |
| `SliceTables.cfg` | two writes, two crashes, under tables read only too, which write nothing (D53) | 8,424,393 | 426 s |
| `SliceRestart.cfg` | three writes or discards, a restart of the host and a crash | 74,311,421 | 19 min |
| `SliceOpening.cfg` | the same, two flushes of a resume refused, each of which may drop any write: the table may be shut (D50) | 185,298,301 | 19 min |
| `SliceWindow.cfg` | a write of data lost, no crash: no read in the ack window takes the old data (D51) | 2,527 | 3 s |
| `SliceDroppedOld.cfg` | a flush refused and a write of data dropped with it: the same after the next flush from above (D51) | 346,589 | 26 s |
| `SliceDroppedRebuild.cfg` | a flush refused and the parity dropped with it, then the data damaged: the old data not rebuilt (D51) | 975,387 | 32 s |
| `SliceLastFlush.cfg` | the last flush of a sync refused, a write back cut by a crash: the chunk stays written since the last flush, and its write back waits for a sync (D52) | 8,307,532 | 436 s |
| `SliceReadOnly.cfg` | a crash, a table read only, then damage and a restart of the host: the old data not rebuilt, as it marks the stripe by the log (D53) | 31,167 | 4 s |
| `SliceLostTrail.cfg` | a write of the trailing copy lost, a deferred write cut by a crash, a table read only: no data older than an acknowledged flush (D53) | 235,778 | 17 s |
| `SliceLostData.cfg` | a write of data lost, a crash after the ack: the old data does not read as good (36, D54) | 1,506,700 | 36 s |
| `SliceLostLead.cfg` | a write of the leading copy lost, the parity deferred, a crash after the ack: the old data not rebuilt (36, D54) | 2,977,188 | 36 s |
| `SliceOneWritten.cfg` | the newer copy of the bitmap of written chunks unread after a crash: no zeros for data a flush acknowledged (37, D54) | 3,524,790 | 64 s |
| `SliceLostWritten.cfg` | a write of a copy of that bitmap lost in the cache of the device, then a crash: the same (37, D57) | 2,444,816 | 150 s |
| `SliceOldWritten.cfg` | the same after two crashes, with no flush from above: not the new data, then zeros (D54) | 9,096,082 | 250 s |
| `SliceNoWritten.cfg` | both copies of that bitmap unread at one resume, read at the next: the table opens only once one reads (D54) | 5,289,848 | 122 s |
| `SliceTornLostLogNew.cfg` | a chunk never written, a copy of the bitmap torn by a crash or the next change of its block, the write of a copy of the log lost (an outside review, 80 to 82) | 5,231,423 | 296 s |
| `SliceTornLostLogOld.cfg` | the same, the chunk written before | 13,808,568 | 366 s |
| `SliceTornLostLeadNew.cfg` | a chunk never written, a copy of the bitmap torn, the write of a leading copy lost (80) | 3,259,279 | 159 s |
| `SliceTornLostLeadOld.cfg` | the same, the chunk written before | 9,885,918 | 191 s |
| `SliceTornLostBitmapNew.cfg` | a chunk never written, a copy of the bitmap torn, the write of a copy of the bitmap lost (81, D57) | 5,461,475 | 327 s |
| `SliceTornLostBitmapOld.cfg` | the same, the chunk written before | 16,182,136 | 431 s |
| `SliceTornLostBitmapThreeNew.cfg` | the same with three writes or discards, a chunk never written | 55,607,998 | 14 min |
| `SliceTornLostBitmapThreeOld.cfg` | the same, the chunk written before | 160,783,098 | 12 min |
| `SliceTornRefusedNew.cfg` | a chunk never written, a copy of the bitmap torn, a flush refused at a sync or at a resume, with what it drops (82) | 9,334,083 | 11 min |
| `SliceTornRefusedOld.cfg` | the same, the chunk written before | 31,109,785 | 19 min |
| `SliceTornUnreadNew.cfg` | a chunk never written, a copy of the bitmap torn, a copy unread at a resume | 10,956,141 | 180 s |
| `SliceTornUnreadOld.cfg` | the same, the chunk written before | 29,159,698 | 247 s, by TLC |
| `SliceLostTwoCrashesNew.cfg` | a chunk never written, one write of data or of a copy lost, two crashes (the case of an outside review of 2026-12-13) | 21,823,255 | 10 min |
| `SliceLostTwoCrashesOld.cfg` | the same, the chunk written before | 43,202,888 | 10 min |
| `SliceLostTwoCrashesNewNoFlush.cfg` | the first of them with no flush from above | 5,077,396 | 253 s |
| `SliceDiscardLost.cfg` | a discard, writes, one write of data lost, two crashes (49) | 207,367,892 | 17 min |
| `SliceDroppedCrash.cfg` | a refused flush that drops the data or the parity, then a crash (60) | 9,591,282 | 508 s |
| `SliceDroppedTwoCrashes.cfg` | a refused flush that drops any write, two crashes | 83,250,801 | 21 min |
| `SliceUnreadLost.cfg` | a write of data lost, a crash, a copy of a bitmap unread | 20,971,267 | 371 s |
| `SliceStaleEntries.cfg` | a first write back cut by a crash, zeros read, then one copy of the bitmap torn and the other unread (77) | simulated: 200,000 behaviours to depth 300 | 85 s |
| `SliceLostLog.cfg` | a write of the first copy of the log lost, a crash before the second, then damage: the old data not rebuilt (D55) | 213,659 | 20 s |
| `SliceOneLog.cfg` | the newer copy of the log unread after a crash, then damage: the same (D55) | 208,959 | 17 s |
| `SliceLostUnreadLog.cfg` | a write of either copy of the log lost and either unread at a resume, two crashes, then damage: the same (87, D55) | simulated: 200,000 behaviours to depth 300 | 65 s |
| `SliceTwoLostNew.cfg` | a chunk never written, two writes of one write back lost, of the data and its copies, a crash: no wrong data, the copy lost stale by the table (76, D59; a known fault until then) | 11,566,990 | 72 s |
| `SliceTwoLostOld.cfg` | the same, the chunk written before | 19,463,779 | 360 s |
| `SliceTornEntriesNew.cfg` | the same as `SliceTwoLostNew.cfg`, with a crash that may tear a write of a copy of the entries by sectors, a later one for a neighbour among them: no wrong data, as the sector of X has its own generation (101, D59) | 20,533,586 | 432 s |
| `SliceTornEntriesOld.cfg` | the same, the chunk written before | 31,478,662 | 12 min |
| `SliceTornCrashesNew.cfg` | `SliceNew.cfg` with crashes that may tear a write of a copy of the entries by sectors: no read fails, as the table gets the least generation of the sectors (D59) | 149,963,520 | 12 min |
| `SliceTornCrashesOld.cfg` | the same, the chunk written before | 299,756,720 | 25 min |
| `SliceTornEntriesOne.cfg` | one write of data or of a copy lost, two crashes that may tear a write of a copy of the entries; of no wrong data only | 114,335,899 | 19 min |
| `SliceMisdirectedOld.cfg` | two writes, a crash, any write lost and landing on any other place, misdirected, a block of the bitmap of written chunks telling its place; of no wrong data only (2026-12-22) | 108,255,919 | 458 s |
| `SliceMisdirectedNew.cfg` | the same, a chunk never written, a block of that bitmap not telling its place among the six | 57,905,670 | 598 s |
| `SliceMisdirectedBitmaps.cfg` | two writes, two crashes, a write of a block of a bitmap lost and landing on another, the data or the parity | 376,845,082 | 31 min |
| `SliceLieLast.cfg` | two writes, a restart of the host and a crash, the last flush of a sync or the one after the writes of a resume lying, one fault of its batch (2026-12-22) | 10,235,473 | 347 s |
| `SliceLieOpen.cfg` | a restart of the host, the flush of the resume lying, a settle, a crash (97, D61; a known fault until then) | 10,630,579 | 390 s |
| `SliceLieOpenThree.cfg` | the same with three writes, the first acknowledged: a write back over a chunk with two CRCs in force settles it first (97, 109, D61) | 156,513,572 | 14 min |
| `SliceAckedLostTrail.cfg` | the trailing copy lost in a write back, the flush after it acknowledged, a rewrite cut by a crash: the leading copy has the CRC in force before too (83, D61; a known fault until then) | 1,792,950 | 28 s |
| `SliceAckedLostLead.cfg` | the leading copy lost, a crash before the sync: the trailing copy has the new CRC before the data goes (92, D61; a known fault until then) | 1,792,950 | 32 s |
| `SliceAckedLostLeadNew.cfg` | zeros acknowledged by a discard, the leading copy of the first write back after it lost, crashes (93, D61; a known fault until then) | 6,562,028 | 266 s |
| `SliceAckedLostOld.cfg` | one lost write of either copy of the entries, two crashes and a restart of the host, the chunk written before: what a flush acknowledged reads (83, 92, D61) | 128,160,060 | 12 min |
| `SliceAckedLostNew.cfg` | the same, a chunk never written (93, D61) | 44,995,961 | 13 min |
| `SliceRestartLost.cfg` | a write of the data or a copy lost and kept in the cache of the device, a restart of the host, a crash: a read waits for the settle (94, D61; a known fault until then) | 30,442,024 | 11 min |
| `SliceMisdirectedLead.cfg` | a write of the bitmap of written chunks lost lands on the leading copy of a first write back after a discard, a crash (93 by a misdirected write, D61; a known fault until then) | 8,513,800 | 423 s |
| `SliceMisdirectedTrail.cfg` | a write of the log lost lands on the trailing copy after the ack, a rewrite cut (83 by a misdirected write, D61; a known fault until then) | 5,710,408 | 310 s |
| `SliceStrandedCrash.cfg` | one write of the data lost, two crashes: with one CRC in force the data or the parity passes it (91 by a discard, 103, 104, D61) | 13,198,181 | 14 min |
| `SliceStrandedRestart.cfg` | one write of the data lost, a restart of the host and a crash: the same (102, 104, D61) | 10,264,777 | 107 s |
| `SliceFuaRefusedOld.cfg` | a flush of an emulated FUA refused, of a write of the chunk or of another, dropping any of the cache; a crash (112) | 8,420,960 | 462 s |
| `SliceFuaRefusedNew.cfg` | the same, a chunk never written (112) | 4,651,672 | 96 s |
| `SliceFuaCancel.cfg` | a copy of the bitmap of written chunks unread, the flush of an emulated FUA of its cancel refused, two crashes | 17,219,474 | 501 s |
| `SliceFuaLie.cfg` | a flush of an emulated FUA lying after a write of the data in place, of the log or of a cancel, two crashes: the next one makes it good | 3,959,067 | 289 s |
| `SliceFuaLiePair.cfg` | the same after the pair, a crash; of no wrong data only (114) | 1,800,530 | 40 s |
| `SliceCacheLostOld.cfg` | the cache lost with nothing told, two writes or discards, a crash: no wrong data, as the publication is read back (115, D63) | 10,016,085 | 280 s |
| `SliceCacheLostNew.cfg` | the same, a chunk never written (115, D63) | 5,524,289 | 345 s |
| `SliceCacheLostTwice.cfg` | the same, the cache lost twice: published again once, then the sync fails (117, D63) | 32,367,714 | 12 min |
| `SliceBatchOld.cfg` | two parities, a chunk written before, its pair under a flush before the data (D68): two writes or discards, a crash | 827,016 | 26 s |
| `SliceBatchNew.cfg` | the same, the chunk never written | 364,838 | 23 s |
| `SliceBatchCrashes.cfg` | as `SliceBatchOld.cfg` with two crashes | 7,945,077 | 218 s |
| `SliceBatchRestart.cfg` | the same with a restart of the host and a crash: either copy of the pair may not have been sent | 4,995,720 | 343 s |
| `SliceBatchDefer.cfg` | as `SliceBatchOld.cfg` with the parities deferred or not at each write back | 1,399,906 | 30 s |
| `SliceBatchReadOnly.cfg` | the same with tables read only and two crashes | 8,463,829 | 254 s |
| `SliceBatchTorn.cfg` | the same with a copy of the entries torn by sectors at the crash | 1,387,109 | 34 s |
| `SliceBatchLostData.cfg` | a write of the data lost, a crash: what a flush acknowledged is given but for what is left of 91 | 2,105,156 | 153 s |
| `SliceBatchLostPair.cfg` | a write of a copy of the entries lost, a crash | 3,844,631 | 189 s |
| `SliceBatchLostParity.cfg` | a write of a parity lost, a crash | 3,613,767 | 298 s |
| `SliceBatchLostBits.cfg` | a write of the publication lost, a crash | 4,055,857 | 426 s |
| `SliceBatchLostRestart.cfg` | a write of the data lost, a restart of the host and a crash | 13,569,397 | 459 s |
| `SliceBatchTwoLost.cfg` | two writes lost, of the data, the parities or the copies, a crash; of no wrong data only (point 2 of D49) | 33,520,071 | 490 s |
| `SliceBatchMisdirected.cfg` | a write lost lands on the data, a parity or a copy of the entries, a crash; of no wrong data only | 32,478,058 | 557 s |
| `SliceBatchRefused.cfg` | a flush of a sync refused, which may drop any of the cache, a crash: the block of entries goes again (D62) | 8,977,572 | 284 s |
| `SliceBatchRefusedTwice.cfg` | two flushes refused; of no wrong data only | 58,199,869 | 28 min |
| `SliceBatchFuaRefused.cfg` | a flush of an emulated FUA refused, of the chunk or of another, a crash | 5,413,980 | 328 s |
| `SliceBatchCacheLost.cfg` | the cache lost with nothing told, writes or discards, a crash; of no wrong data only (121) | 10,421,419 | 304 s |
| `SliceBatchCacheLostTwice.cfg` | the same, the cache lost twice | 72,664,435 | 18 min |
| `SliceBatchLie.cfg` | the first flush of a sync lying, or that of an emulated FUA, a crash; of no wrong data only | 3,067,473 | 215 s |
| `SliceSplitOld.cfg` | the level `strict` (D68) with one parity, a flush after each copy of the pair and one over the data, the publication in two halves: two writes or discards, a crash | 486,913 | 23 s |
| `SliceSplitNew.cfg` | the same, the chunk never written | 243,486 | 23 s |
| `SliceSplitCrashes.cfg` | as `SliceSplitOld.cfg` with two crashes | 4,621,219 | 256 s |
| `SliceSplitRestart.cfg` | the same with a restart of the host and a crash | 3,181,887 | 224 s |
| `SliceSplitTorn.cfg` | the same with a copy of the entries torn by sectors at the crash | 874,116 | 14 s |
| `SliceSplitLostData.cfg` | the same with a write of the data lost | 1,250,554 | 33 s |
| `SliceSplitLostPair.cfg` | the same with a write of a copy of the entries lost | 2,190,219 | 36 s |
| `SliceSplitLostParity.cfg` | the same with a write of the parity lost | 1,546,657 | 37 s |
| `SliceSplitLostBits.cfg` | the same with a write of the publication lost | 2,518,424 | 242 s |
| `SliceSplitRefused.cfg` | the same with a flush refused, which may drop any of the cache | 4,168,031 | 276 s |
| `SliceSplitCacheLost.cfg` | the same with the cache lost and nothing told; of no wrong data only | 3,623,650 | 204 s |
| `SliceSplitLie.cfg` | a flush over the pair lying, or the first of a sync, a crash: nothing is lost (114) | 1,224,810 | 30 s |
| `SliceSplitLieAck.cfg` | one of the two flushes over the publication lying, a crash: nothing is lost (96) | 1,043,185 | 25 s |
| `SliceSplitTwoLie.cfg` | as `SliceSplitLie.cfg` with two parities | 1,921,866 | 135 s |
| `SliceSplitTwoLostPair.cfg` | as `SliceSplitLostPair.cfg` with two parities | 2,853,387 | 43 s |
| `SliceGivenBatchLostData.cfg` | as `SliceBatchLostData.cfg`, asked of the data there before the run too (`model/SliceGiven.tla`, 135) | 2,105,156 | 142 s |
| `SliceGivenBatchLostPair.cfg` | the same of `SliceBatchLostPair.cfg` | 3,844,631 | 173 s |
| `SliceGivenBatchLostParity.cfg` | the same of `SliceBatchLostParity.cfg` | 3,613,767 | 243 s |
| `SliceGivenBatchLostBits.cfg` | the same of `SliceBatchLostBits.cfg` | 4,055,857 | 271 s |
| `SliceGivenBatchLostRestart.cfg` | the same of `SliceBatchLostRestart.cfg` | 13,569,397 | 478 s |
| `SliceGivenBatchRefused.cfg` | the same of `SliceBatchRefused.cfg` | 8,977,572 | 272 s |
| `SliceGivenBatchFuaRefused.cfg` | the same of `SliceBatchFuaRefused.cfg` | 5,413,980 | 318 s |
| `SliceGivenSplitLostData.cfg` | the same of `SliceSplitLostData.cfg` | 1,250,554 | 28 s |
| `SliceGivenSplitLostPair.cfg` | the same of `SliceSplitLostPair.cfg` | 2,190,219 | 36 s |
| `SliceGivenSplitLostParity.cfg` | the same of `SliceSplitLostParity.cfg` | 1,546,657 | 36 s |
| `SliceGivenSplitLostBits.cfg` | the same of `SliceSplitLostBits.cfg` | 2,518,424 | 142 s |
| `SliceGivenSplitRefused.cfg` | the same of `SliceSplitRefused.cfg` | 4,168,031 | 29 s |
| `SliceGivenSplitLie.cfg` | the same of `SliceSplitLie.cfg` | 1,224,810 | 30 s |
| `SliceGivenSplitLieAck.cfg` | the same of `SliceSplitLieAck.cfg` | 1,043,185 | 25 s |
| `SliceGivenSplitTwoLie.cfg` | the same of `SliceSplitTwoLie.cfg` | 1,921,866 | 42 s |
| `SliceGivenSplitTwoLostPair.cfg` | the same of `SliceSplitTwoLostPair.cfg` | 2,853,387 | 41 s |
| `SliceBatchThree.cfg` | two parities, three writes or discards, a crash: a discard, a first write and a rewrite among them | 11,366,625 | 347 s |
| `SliceGivenBatchLostThree.cfg` | the same with a write of the data lost, asked of the data there before the run too | 34,385,340 | 14 min |
| `SliceGivenBatchLostReadOnly.cfg` | as `SliceGivenBatchLostData.cfg` with tables read only among the others and two crashes | 20,438,753 | 438 s |
| `SliceSplitThree.cfg` | as `SliceBatchThree.cfg` at the level `strict` with one parity | 5,671,261 | 311 s |
| `SliceGivenSplitLostThree.cfg` | as `SliceGivenBatchLostThree.cfg` at the level `strict` with one parity | 17,970,868 | 454 s |
| `SliceGivenSplitLostReadOnly.cfg` | as `SliceGivenBatchLostReadOnly.cfg` at the level `strict` with one parity | 12,327,315 | 346 s |
| `SliceBatchLieRefused.cfg` | the flush over the pair lying, or the first of a sync, and a flush refused that may drop any of the cache, one parity, no discard, a crash; of no wrong data only (point 2 of D49) | 23,089,518 | 12 min |
| `SlicePairRefused.cfg` | the pair of a write back refused, or a flush of a sync, one write or discard, a crash: the block goes again with the mark that both CRCs count, and the data there before is given still (152) | 139,519 | 17 s |
| `SliceOtherRefused.cfg` | a write with FUA of another chunk refused, which may drop any of the cache, one write or discard, a crash: what a flush then acknowledges is given (112) | 55,986 | 5 s |
| `SliceNeighborRefused.cfg` | the write back of a neighbour in the block of entries failing, two writes or discards, a crash: what RAM has settled is settled on the device (152) | 4,170,888 | 248 s |
| `SliceNeighborRefusedLost.cfg` | the same with a write of the data lost, one write or discard, a restart of the host and a crash; of no wrong data only (point 2 of D49) | 2,067,582 | 174 s |
| `SliceSplitLieAckNew.cfg` | the same, the chunk never written | 472,464 | 36 s |
| `SliceSplitAnyLie.cfg` | any one flush lying, of a write back, of a sync or of a resume, a crash: nothing is lost | 1,498,479 | 35 s |
| `SliceSplitAnyLieNew.cfg` | the same, the chunk never written | 707,961 | 16 s |
| `SliceGivenSplitAnyLie.cfg` | the same of `SliceSplitAnyLie.cfg`, and no data is without a CRC | 1,498,479 | 33 s |
| `SliceSplitLostCopyCacheLost.cfg` | the level `strict`, a chunk written before: the write of a copy of its entries lost and the cache lost with nothing told, a restart of the host, a crash: each copy is read back after its own flush (169) | 1,408,904 | 21 s |
| `SliceMendCacheLostUnread.cfg` | the level `strict`, a first write, a restart of the host amid its publication, the cache lost with nothing told, a place that does not read, a crash: one of the places the resume wrote is read back, and two go before the first flush (167, 168) | 796,381 | 17 s |
| `SliceSplitLieLostPlace.cfg` | the level `strict`, a first write, the write of one place of its publication lost, one of its two flushes lying, a crash (168) | 20,404 | 9 s |
| `SliceMendCacheLostNew.cfg` | a first write, the write of one place of its publication lost and still read from the cache, the host restarts before the others are sent, the resume writes these, then the cache is lost with nothing told, and a crash (167, D63) | 502,432 | 13 s |
| `SliceMendCacheLostOld.cfg` | the same, the chunk written before, a write or a discard (167) | 2,632,655 | 32 s |
| `SliceRestartMisdirected.cfg` | a chunk written before: a write, a restart of the host, a crash, any write lost and landing on any other place: no wrong data (166) | 7,822,027 | 80 s |
| `SliceGivenBatchMisdirected.cfg` | two parities, two writes, one write lost and landing on the data, a parity or a copy of the entries, no crash: the chunk is given by the parity that is left (163) | 1,176,506 | 32 s |
| `SliceGivenSplitCacheLost.cfg` | the level `strict`, one parity, the cache lost with nothing told, a crash: what was written is read back after the first flush, so the chunk is given (115, 165) | 3,623,650 | 154 s |

The model of the copies of the metadata, `model/Copies.tla`, two chunks in one metadata block, with D61 to D63 and [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), run whole on 2026-12-25 and 26. The bits and the table are one publication in it since D64, as they are in one block of the header
([D64](DECISIONS.md#d64-the-bits-of-the-chunks-and-the-generations-of-their-entries-in-one-block-of-the-header)), which made most of it smaller than it was. `CopiesBatch*.cfg` have a fault each with nothing else, `CopiesSplit*.cfg` the level `strict`. TLC gave the same states on the model of 2026-12-19, and on this one for `CopiesSplitLie.cfg` and `CopiesSplitCacheLostRestart.cfg`. It alone ran `CopiesNew.cfg`, for which tlx ran out of
the 32 GB of RAM of this host: with the two values taken for one another (`Symmetry`, sound as long as `NoTie` holds, checked with it), so
its count is of about half the states, and with `--checker tlc --memory 12g` (16g since the queue, which tells the checker three quarters):


| Configuration | What | Distinct states | tlx |
| ------------- | ---- | --------------- | --- |
| `CopiesTwo.cfg` | both chunks written before, three writes or discards, a restart of the host and a crash | 39,716,248 | 60 min |
| `CopiesNew.cfg` | one of them never written, three writes or discards, a restart of the host and two crashes | 173,434,875, with symmetry | 125 min, by TLC, on the second host |
| `CopiesFails.cfg` | two requests refused, of the write backs and the flushes before the copies, a crash | 19,997,453 | 14 min |
| `CopiesRestart.cfg` | the same with a restart of the host too | 117,098,780 | 104 min |
| `CopiesOpening.cfg` | two writes or discards, a restart of the host, a crash, two flushes of a resume refused, which may drop some of one write | 7,644,406 | 38 min |
| `CopiesRefused.cfg` | any one request refused, a refused flush dropping a write of the block or not, two crashes; of no wrong data only | 16,074,749 | 245 s |
| `CopiesLastFlush.cfg` | two flushes refused, the last of a sync among them, each dropping a write of data or of a copy, a reload, no crash: the pin marks stay until a last flush succeeds (D52); of no wrong data only | 5,433,626 | 440 s |
| `CopiesUnread.cfg` | a copy of the block that stops reading, twice, a crash | 2,758,448 | 362 s |
| `CopiesDamage.cfg` | damage to the data or an entry, any one request refused, a crash; of no wrong data only | 19,935,517 | 40 min |
| `CopiesLost.cfg` | a write lost, two crashes, no discard and no flush from above; of no wrong data only | 5,918,405 | 11 min |
| `CopiesLostDiscard.cfg` | a write lost beside discards, no crash and no flush from above; of no wrong data only | 731,864 | 35 s |
| `CopiesOldEntries.cfg` | a crash before the entries of a chunk discarded are zeroed, its next data lost: the data discarded does not read again (D51) | 304,746 | 28 s |
| `CopiesOneCopy.cfg` | a write of the trailing copy refused, the next write back cut by a crash: a copy of the CRC still accepts the data (46, D54) | 865,509 | 81 s |
| `CopiesLostAck.cfg` | a write of data or of a copy lost, flushes from above, two crashes (36, D54) | 6,497,941 | 16 min |
| `CopiesLostNew.cfg` | a chunk never written, the same (the case of an outside review of 2026-12-13, D54) | 821,669 | 154 s |
| `CopiesMisdirectedData.cfg` | as `CopiesLostAck.cfg`, the write lost landing on the data of the other chunk or on a copy, misdirected (2026-12-22) | 15,293,752 | 130 s |
| `CopiesMisdirectedLead.cfg` | a write of the trailing copy lost lands on the leading one: the same block, or an older one the table or the other copy tells (99, D61; a known fault until then) | 8,952,369 | 545 s |
| `CopiesMisdirectedTrail.cfg` | the same, a write of the leading copy landing on the trailing one | 8,952,369 | 283 s |
| `CopiesRefusedCopy.cfg` | a crash, then a write of one copy of the block refused: no read fails (D61; a known fault until then) | 2,828,534 | 257 s |
| `CopiesRefusedBoth.cfg` | two writes of copies of the block refused, of one pair or of two, a crash (D61; a known fault until then) | 3,689,457 | 18 min |
| `CopiesUnreadLead.cfg` | a crash, the leading copy then unread, a write back cut by a crash (D61; a known fault until then) | 2,577,908 | 373 s |
| `CopiesLostCopy.cfg` | the write of one copy of the block lost, flushes from above, two crashes (83, 92, D61) | 6,102,558 | 159 s |
| `CopiesShutDamage.cfg` | a crash amid a write back, a table shut that reads, a restart of the host, damage to the data: the old data not rebuilt after the new was read (105) | 105,524 | 15 s |
| `CopiesLostFails.cfg` | a write of the data lost and a flush refused: the chunk stays fresh, so the CRC before accepts nothing (D51, D52) | 9,952 | 2 s |
| `CopiesFuaRefusedNew.cfg` | a flush of an emulated FUA refused, of the block or of another, or the last one of a sync, dropping either copy or both, the pair of chunks at rest with FUA too (`ByFua`), one chunk never written; a crash (112, 113, 116) | 9,463,564 | 39 min |
| `CopiesFuaRefusedOld.cfg` | the same, both chunks written before (112, 113, 116) | 5,790,023 | 27 min |
| `CopiesReload.cfg` | any flush of a sync or of a suspend refused, dropping either copy or both, the next table takes over, a crash: a chunk nobody wrote keeps its CRC, beside one discarded and written again (116) | 3,103,071 | 330 s |
| `CopiesZeroRefused.cfg` | the last flush of a sync refused, dropping the block it zeroed entries in, a crash: the neighbours keep their CRC (116) | 2,662,650 | 278 s |
| `CopiesBatchOld.cfg` | both chunks written before, their pair with no FUA under a flush before the data (D68): two writes, a crash | 181,617 | 24 s |
| `CopiesBatchNew.cfg` | one of them never written, two writes or discards, a crash | 321,746 | 39 s |
| `CopiesBatchRestart.cfg` | as `CopiesBatchOld.cfg` with a restart of the host: any write under way may not have been sent | 625,999 | 78 s |
| `CopiesBatchReload.cfg` | two flushes refused, each of which may drop either copy, the next table takes over, a crash: a chunk nobody wrote keeps its CRC | 4,710,265 | 545 s |
| `CopiesBatchLostCopy.cfg` | a write of a copy lost, a crash | 1,891,400 | 149 s |
| `CopiesBatchLostData.cfg` | a write of the data lost, two crashes; of no wrong data only | 1,134,505 | 251 s |
| `CopiesBatchUnread.cfg` | a copy that stops reading, a crash | 373,536 | 38 s |
| `CopiesBatchRefused.cfg` | a flush refused, which may drop the block or a copy of it, a crash: the block goes again (D62) | 2,447,106 | 315 s |
| `CopiesBatchCacheLost.cfg` | the cache lost with nothing told, a crash: a chunk nobody wrote keeps its CRC (121) | 1,303,348 | 133 s |
| `CopiesBatchLie.cfg` | the first flush of a sync lying, a crash: the same, as the pair had a flush of its own | 323,880 | 38 s |
| `CopiesCacheLost.cfg` | the cache lost with nothing told over a first write back or a discard, a crash: the same (121) | 3,195,307 | 335 s |
| `CopiesSplitNew.cfg` | the level `strict` (D68), a flush after each copy of the pair, one chunk never written: two writes or discards, a crash | 238,176 | 29 s |
| `CopiesSplitLostCopy.cfg` | the level `strict`, a write of a copy lost, a crash | 1,625,628 | 176 s |
| `CopiesSplitRefused.cfg` | the level `strict`, a flush refused, a crash | 1,769,722 | 314 s |
| `CopiesSplitCacheLost.cfg` | the level `strict`, the cache lost with nothing told, a crash | 594,472 | 69 s |
| `CopiesSplitLie.cfg` | the level `strict`, any one flush lying, one chunk never written, a crash: a chunk nobody wrote keeps its CRC | 109,671 | 17 s |
| `CopiesSplitBatchLie.cfg` | the level `strict`, any one flush lying, over either copy of the pair or over the data, a crash: no chunk without a CRC of its data | 415,160 | 52 s |
| `CopiesAskBoth.cfg` | one chunk, two writes, a crash, both copies may be refused: asked the same as `CopiesAskTwo.cfg` | 472,851 | 37 s |
| `CopiesAskCache.cfg` | one chunk, two writes, a crash, the cache lost twice with nothing told: what a flush from above has acknowledged is accepted while the device holds it | 472,567 | 34 s |
| `CopiesAskFua.cfg` | one chunk, two writes, two crashes, the flush behind a write with FUA refused: asked the same as `CopiesAskTwo.cfg` | 228,011 | 24 s |
| `CopiesAskLostCopy.cfg` | one chunk, two writes, a crash, a write of a copy lost: asked the same as `CopiesAskTwo.cfg` | 55,877 | 2 s |
| `CopiesAskRestart.cfg` | one chunk, two writes, a crash and a restart of the host: asked the same as `CopiesAskTwo.cfg` | 58,378 | 3 s |
| `CopiesAskStrict.cfg` | the level `strict`, one chunk, three writes, two crashes: asked the same as `CopiesAskTwo.cfg` | 653,289 | 48 s |
| `CopiesAskTwo.cfg` | two chunks written before, two writes or discards, a crash: a publication takes nothing away, and what a flush from above has acknowledged is accepted | 213,647 | 30 s |
| `CopiesBatchFuaRefused.cfg` | both chunks written before: a write with FUA refused, of this block in a stripe that a crash has marked, or of another while a pair waits for its flush, dropping either copy or both; two crashes (112, 113) | 32,012,544 | 72 min |
| `CopiesBatchFuaRefusedNew.cfg` | as `CopiesBatchFuaRefused.cfg`, one chunk never written, and discards; one crash | 9,390,545 | 30 min |
| `CopiesBesideRefused.cfg` | two chunks of one block, the write of the data of one refused: the CRC before of the other goes out of force on the device with the sync that settles it in RAM | 31,978 | 5 s |
| `CopiesBothCrashes.cfg` | one chunk, a write, two crashes; both copies may be refused, at a write back and at a settle | 34,374 | 2 s |
| `CopiesBothData.cfg` | one chunk, two writes, a crash; three writes refused, of the data and of both copies: a sync that cannot write the block again fails the flush from above | 4,351,392 | 339 s |
| `CopiesBothStrict.cfg` | the level `strict`, one chunk, two writes, a crash; both copies may be refused, one after the other | 469,207 | 42 s |
| `CopiesBothZeroTwo.cfg` | two chunks written before, two writes or discards; both copies may be refused, also where entries are zeroed | 339,357 | 41 s |
| `CopiesCacheMarked.cfg` | two chunks, one never written, two writes, a crash, the cache lost with nothing told: also the block of a first write back in a stripe marked, which has no flush of its own, is read back before its generation is published | 379,084 | 64 s |
| `CopiesCacheTwiceNew.cfg` | one chunk never written, two writes, two crashes, the cache lost twice with nothing told | 395,923 | 37 s |
| `CopiesDiscardsTwo.cfg` | two chunks written before, two writes or discards, a crash, no fault: zeroing the entries of one leaves the other its own | 213,647 | 30 s |
| `CopiesFlushStrict.cfg` | the level `strict`, one chunk, two writes, a crash; two flushes refused, also the one between the two copies | 822,568 | 74 s |
| `CopiesFlushZero.cfg` | two chunks written before, a write, a discard, a crash; two flushes refused, each dropping any of the block, and a suspend that fails: the next table knows what is owed | 256,365 | 46 s |
| `CopiesLostBesideRefused.cfg` | two chunks of one block, the write of the data of one lost, that of the other refused, two faults of a dying drive: no old data with no error | 146,322 | 15 s |
| `CopiesLostThree.cfg` | one chunk, three writes, two crashes, a write of the data lost: what no CRC in force accepts is never taken for the CRC before | 464,651 | 36 s |
| `CopiesOlderAlone.cfg` | one chunk: two writes of the trailing copy refused, a crash, and the leading copy stops reading: no wrong data from the older one | 18,675 | 1 s |
| `CopiesOlderDamage.cfg` | one chunk, one write, two crashes; two writes of the copies refused and an entry of a copy damaged: the other copy alone may be the older | 124,261 | 13 s |
| `CopiesOlderTwo.cfg` | one chunk, one write, two crashes; two writes of the copies refused and one copy that stops reading: the older copy alone is taken for no more than it is | 216,536 | 25 s |
| `CopiesOpen.cfg` | one chunk, two writes, a crash and a restart of the host, a discard; the flushes of two resumes refused: a table shut writes nothing, and what it gave holds until the chunk is written again | 530,817 | 82 s |
| `CopiesOpenDataUnread.cfg` | one chunk, two writes, a crash and a restart of the host; the flushes of two resumes refused, which may drop the data a table shut gave, and a copy that does not read | 1,902,545 | 267 s |
| `CopiesOpenFlush.cfg` | one chunk, two writes, a crash, a discard; flushes refused at a sync, a suspend and a resume: a table shut hands on what it took over | 1,704,877 | 131 s |
| `CopiesOpeningOne.cfg` | two writes, one value, a restart of the host and a crash, two flushes of a resume refused, each of which may drop some of one write: the table may be shut (111) | 850,574 | 135 s |
| `CopiesPairLostTwice.cfg` | the cache lost twice with nothing told, one value, a crash: a pair that is not there twice is given up with no data sent, and a chunk nobody wrote keeps its CRC (117, 121) | 1,908,954 | 346 s |
| `CopiesRedoReload.cfg` | two chunks, two writes; the write of the data refused, then a flush: the block written again waits for its flush as any other | 1,390,155 | 115 s |
| `CopiesRestartLost.cfg` | one chunk, two writes, a crash and a restart of the host, a write of the data lost that the cache still gives | 369,472 | 36 s |
| `CopiesRests.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): no fault | 124,456 | 13 s |
| `CopiesRestsBoth.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): both copies refused | 189,524 | 31 s |
| `CopiesRestsCache.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): the cache lost | 71,574 | 10 s |
| `CopiesRestsDamage.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): a damage | 58,206 | 1 s |
| `CopiesRestsFua.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): a flush refused with a write with FUA | 82,355 | 21 s |
| `CopiesRestsLies.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): a flush that lies | 26,943 | 4 s |
| `CopiesRestsLost.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): a write lost | 67,103 | 5 s |
| `CopiesRestsOne.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): no fault, two crashes | 34,305 | 4 s |
| `CopiesRestsRefused.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): a request refused | 157,154 | 32 s |
| `CopiesRestsRestart.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): a restart of the host | 58,378 | 7 s |
| `CopiesRestsStrict.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): the level `strict`, a request refused | 154,065 | 28 s |
| `CopiesRestsStrictNew.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): the level `strict`, no fault | 2,606 | 1 s |
| `CopiesRestsUnread.cfg` | whether the copies come to rest (`model/CopiesLive.tla`): a copy that does not read | 90,248 | 9 s |
| `CopiesShutLost.cfg` | one chunk, one write, its data lost while the cache of the drive still gives it, a restart of the host and the flush of the resume refused: the table shut gives no old data after new (94) | 4,152 | 1 s |
| `CopiesShutLostCrash.cfg` | as `CopiesShutLost.cfg` and a crash: what a table shut gave and a flush from above has acknowledged since is not old again after it (157) | 20,699 | 2 s |
| `CopiesUnreadBoth.cfg` | two chunks written before, one write, a crash, a discard; either copy of the block may stop reading, both at once too | 105,774 | 11 s |
| `CopiesUnreadRefused.cfg` | one chunk: the trailing copy stops reading, a write of it is refused, it reads again, and a crash: no wrong data, and a CRC of the data is left | 177,589 | 14 s |
| `CopiesZeroLost.cfg` | one chunk discarded beside one nobody wrote, the cache lost with nothing told, a crash: the block with the entries zeroed is read back, and the other chunk keeps its CRC (121) | 35,683 | 6 s |
| `CopiesLieFirst.cfg` | the first flush of a sync lying over a first write back of a chunk at rest, a crash: a chunk nobody wrote keeps its CRC, as the pair had a flush of its own; in a stripe marked `KnownCopiesLieFirst.cfg` loses it (121) | 86,244 | 11 s |
| `CopiesLieCrashes.cfg` | the first flush of a sync lying, two crashes, so that a first write back comes in a stripe marked too; of no wrong data only | 640,881 | 75 s |
| `CopiesPairMarked.cfg` | two writes, two crashes, no other fault: in a stripe a crash has marked the pair goes with FUA before the data, as in D61 | 535,136 | 74 s |
| `CopiesBatchLieLead.cfg` | the flush over the pair lying, a crash: no wrong data, and a chunk nobody wrote keeps its CRC, where `KnownCopiesLieLead.cfg` loses that of the chunk written | 764,728 | 80 s |
| `CopiesDroppedPair.cfg` | a chunk discarded and written again, a flush refused that may drop the pair, the next table: no wrong data (106) | 69,724 | 7 s |
| `CopiesSplitLieNew.cfg` | as `CopiesSplitLie.cfg` with discards and two crashes: no chunk without a CRC of its data | 3,792,019 | 11 min |
| `CopiesSplitLieDiscards.cfg` | as `CopiesSplitBatchLie.cfg` with three writes or discards, a crash | 36,413,228 | 77 min |
| `CopiesSplitLieCrashes.cfg` | the same with two writes or discards and two crashes | 6,813,917 | 21 min |
| `CopiesSplitLieRestart.cfg` | the same with a restart of the host and a crash | 8,533,723 | 25 min |
| `CopiesSplitRefusedCopy.cfg` | the level `strict`, a write of either copy or of the data refused, though the device may have taken it, a crash: no chunk without a CRC of its data | 3,952,267 | 12 min |
| `CopiesSplitRestartLostCopy.cfg` | the level `strict`, a write of a copy lost, a restart of the host and a crash | 31,615,184 | 45 min |
| `CopiesSplitRestartMisdirected.cfg` | the same, the write lost landing elsewhere; of no wrong data only | 137,719,853 | 36 min |
| `CopiesBatchThreeWrites.cfg` | as `CopiesBatchOld.cfg` with three writes or discards | 15,414,299 | 49 min |
| `CopiesSplitCacheLostRestart.cfg` | the level `strict`, one chunk, a write or a discard: the cache lost before the flush over the leading copy, the trailing one lost and still read from the cache, a restart of the host, a crash: each copy is read back after its own flush (169) | 103,500 | 6 s |

The model of the bitmaps, `model/Bitmaps.tla`, one block of either bitmap with the bits of two chunks or two stripes, takes
three minutes at most on each (run again on 2026-12-25, with D54, D55, D57 with `Copies = 3` and the rule of 170, D63, and a lost write kept in the cache); TLC gave the same states on the model of
2026-12-17, and on this one for `BitmapsTornWritten.cfg` and `BitmapsCacheLost.cfg`:

| Configuration | What | Distinct states | tlx |
| ------------- | ---- | --------------- | --- |
| `BitmapsWritten.cfg` | the bitmap of written chunks: four writes or discards, two crashes | 480,170 | 45 s |
| `BitmapsWrittenFails.cfg` | three writes or discards, two crashes, any two requests refused, a refused flush dropping nothing | 3,136,798 | 113 s |
| `BitmapsRestart.cfg` | the same with a restart of the host in place of one crash | 7,577,482 | 20 min |
| `BitmapsWrittenOpening.cfg` | three writes or discards, a restart of the host, a crash, two flushes of a resume refused, which may drop copies of the block | 1,038,144 | 84 s |
| `BitmapsLog.cfg` | the log: four writes, two crashes | 115,767 | 4 s |
| `BitmapsLogFails.cfg` | three writes, two crashes, any two requests refused, a refused flush dropping copies of the block or not | 1,668,364 | 32 s |
| `BitmapsLogRestart.cfg` | three writes, a restart of the host and two crashes | 172,589 | 2 s |
| `BitmapsLogOpening.cfg` | three writes, a restart of the host, a crash, two flushes of a resume refused, which may drop copies of the block | 220,569 | 10 s |
| `BitmapsDroppedWritten.cfg` | the last flush of a sync refused and the second copy of the bitmap of written chunks dropped with it, then a crash tears the first (51, D54) | 44,738 | 8 s |
| `BitmapsCacheLost.cfg` | the cache lost with nothing told, twice at most, a crash: the block is published again once, as one place is read back, then the sync fails (115, 117, D63) | 151,358 | 14 s |
| `BitmapsTornWritten.cfg` | the write of a copy of that bitmap lost, then a crash tears the copies of the next publication (D57) | 41,156 | 4 s |
| `BitmapsWrittenUnread.cfg` | the bitmap of written chunks: three writes or discards, two crashes, a copy unread at a resume (37, 77) | 942,893 | 16 s |
| `BitmapsWrittenUnreadFails.cfg` | the same and one request refused (79) | 6,527,629 | 526 s |
| `BitmapsWrittenUnreadThree.cfg` | the same with four writes or discards and three crashes | 7,158,505 | 504 s |
| `BitmapsLogTorn.cfg` | the log: the write of the trailing copy lost, then a crash tears the leading one at the next change of the block (D55) | 58,818 | 3 s |
| `BitmapsLogUnread.cfg` | the log: a crash tears a copy, the other unread at the resume (52, D55) | 62,187 | 3 s |
| `BitmapsLogUnreadTwice.cfg` | the log: three writes, two crashes, a copy unread at two resumes (D55) | 331,296 | 13 s |
| `BitmapsLogUnreadLost.cfg` | the log: three writes, two crashes, a copy unread and a write lost (87, D55) | 1,009,256 | 28 s |
| `BitmapsLogLostRefused.cfg` | the log: three writes, two crashes, a write lost and one request refused (88, D55) | 2,588,657 | 58 s |
| `BitmapsWrittenUnreadLost.cfg` | the bitmap of written chunks: three writes or discards, two crashes, a copy unread and a write lost: the cancel in two writes with FUA (D58; a known fault until then) | 7,288,490 | 191 s |
| `BitmapsWrittenUnreadRestart.cfg` | the same with a restart of the host in place of a crash: a mark T read at the next resume written again (D58) | 16,574,885 | 573 s |
| `BitmapsMisdirected.cfg` | as `BitmapsTornWritten.cfg`, the copy lost landing on another, misdirected, its place not told (2026-12-22) | 174,050 | 5 s |
| `BitmapsLogMisdirected.cfg` | as `BitmapsLogUnreadLost.cfg`, the copy lost landing on the other (2026-12-22) | 1,528,059 | 29 s |
| `BitmapsRestartCacheLost.cfg` | the write of a copy of a publication lost and still read from the cache, a restart of the host, the cache lost while the resume writes the others, a crash: what a resume wrote is read back (167, D63) | 28,699 | 1 s |
| `BitmapsRestartCacheLostAgain.cfg` | the same, the cache lost twice: written again once, then the resume opens again (167) | 59,199 | 5 s |
| `BitmapsStrayPublication.cfg` | one chunk, two writes or discards, two writes of copies lost or astray, a restart of the host, a crash: a block counts only at a place of the group its generation tells (170, D57) | 2,143,824 | 80 s |

The model of the sync, `model/Sync.tla`, a stripe of 2 + 1 through the passes of the worker and its syncs, one member deferred
at most (`Defers = TRUE`, but in `SyncLostRestart.cfg`, as with the only parity deferred a lost write is beyond the protection, and in
`SyncParityDropped.cfg`, to keep it small), with D61 to D66 and [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), run whole on 2026-12-25 and 26 beside other programs, but for `SyncGivenThreeWritesDamage.cfg`. Every parity has its entry now, with one parity too, and its bit among those of the slots, and what is written to a stripe at rest goes with every pair before any data, so all have other counts than before. `SyncBatch*.cfg` have two parities, or three members;
`SyncShared*.cfg` the block of the entries of the parities written for other stripes too (138); `SyncSplit*.cfg` the level `strict`; `SyncGiven*.cfg` are of `model/SyncGiven.tla`, which asks the same of every member, also of one whose rewrite a crash cut (135). Some of them take fewer steps by an `ACTION_CONSTRAINT`, as what they are for lies deep: what breaks there breaks without it too.
Each member writes values of its own, in turn (`Turn`, 155), or either of two (`Values <- OneOrTwo`), the latter mostly with two writes. `SyncRests*.cfg` are of `model/SyncLive.tla` and `TableEnds*.cfg` of `model/TableLive.tla`, which ask that a sync comes to rest and a suspend ends, and the first also that with no fault nothing is noted as failed; `TableBatchRefusedTwice.cfg` is of `model/TableEnding.tla`, where the drive refuses only as a suspend writes back, and `KnownLostBeside*.cfg` of `model/SyncLostBeside.tla`, the short way to what is left of 91. Every configuration where no flush lies asks `PublishedGiven` too, that no publication takes a member away (154).
TLC gave the same states on the model of 2026-12-19, and on this one for `SyncSharedRestCache.cfg` and `SyncOneSharedCrashes.cfg`; the rows with *by TLC* it ran alone, as tlx ran out of memory there:


| Configuration | What | Distinct states | tlx |
| ------------- | ---- | --------------- | --- |
| `SyncOrder.cfg` | both members written before, three writes or discards, the values in turn, a restart of the host and a crash | 179,696,353 | 21 min |
| `SyncNew.cfg` | one of them never written, three writes or discards, two crashes | 53,338,760 | 68 min |
| `SyncFails.cfg` | two writes or discards, a crash, any two refused of the writes of data and the flushes but the last of a sync | 198,159,368 | 136 min |
| `SyncRestart.cfg` | the same with a restart of the host too, the values of the writes in turn: with either of two at each it was past 324 million states | 365,162,063 | 199 min, by TLC |
| `SyncOpening.cfg` | two writes or discards, a restart of the host, a crash, two flushes of a resume refused, each of which may drop a write | 53,615,396 | 20 min |
| `SyncDamage.cfg` | damage to the data of a member, two writes or discards, a crash; of no wrong data only | 12,112,530 | 27 min |
| `SyncSame.cfg` | every write of the value there before, two of them refused: the status a flush completes with | 298,990 | 21 s |
| `SyncRewrites.cfg` | the same, with a write over an entry that failed too, no flush from above | 10,119,174 | 31 min |
| `SyncLost.cfg` | three writes, one write of data or parity lost, no discard and no crash; of the data acknowledged only | 11,353,168 | 552 s |
| `SyncLostMember.cfg` | a write of a member lost, deferred or not, a discard of another before the sync: the new data rebuilt (D51) | 651,761 | 18 s |
| `SyncSameChange.cfg` | a write of a member lost, another damaged, both changed by the same difference: the old data not rebuilt (D51) | 217,758 | 9 s |
| `SyncDropped.cfg` | a flush refused and the parity dropped with it, then a member damaged: the old data not rebuilt (D51) | 4,552,854 | 10 min |
| `SyncLastFlush.cfg` | two writes or discards, a crash, any two refused of the flushes of a sync, the last among them (D52) | 105,173,978 | 20 min |
| `SyncOverFailed.cfg` | a write back refused, and a write from above over its entry before the pass ends: the flush completes with an error (54) | 1,036,224 | 68 s |
| `SyncDroppedData.cfg` | a flush amid a pass refused and the data dropped with it, then a crash: the kept entry written again before the flush from above is acknowledged (53, D56) | 15,284,344 | 20 min |
| `SyncDroppedParity.cfg` | a flush refused and the parity dropped with it: the kept parity written again before the bit of the stripe is cleared (53, D56) | 756,898 | 36 s |
| `SyncParityDropped.cfg` | a write back of the data refused though the drive took it into its cache, then a flush that drops it: no parity is computed from it before a sync (120, D66); two writes, no crash | 1,120,805 | 43 s |
| `SyncDroppedAll.cfg` | a flush refused that drops any of the cache, the data with its parity among it, then a crash (74, D56) | 16,055,330 | 45 min |
| `SyncDroppedTwice.cfg` | the same with two flushes refused (D56) | 86,789,242 | 15 min |
| `SyncFailsDropped.cfg` | any two refused of the writes of the data and the flushes, as by a dying drive, each flush dropping any of the cache; two writes or discards, a crash (D56, D66) | 48,795,802 | 508 s |
| `SyncLetGo.cfg` | the same, the kept entries let go as after the third refusal in a row; of no wrong data only (D56) | 126,984,176 | 46 min |
| `SyncLetGoParity.cfg` | two flushes refused, each dropping the parity, the kept entries let go: the stripe stays in the log until its resync (D56) | 93,184,951 | 23 min |
| `SyncMisdirected.cfg` | two writes or discards, a crash, a write of data or parity lost and landing on another member or the parity, misdirected; of no wrong data and the status only (2026-12-22) | 9,263,928 | 260 s |
| `SyncLieLast.cfg` | three writes or discards, a crash, the last flush of a sync lying, one fault of its batch (2026-12-22) | 25,878,715 | 54 min |
| `SyncLieOpen.cfg` | a restart of the host, the flush of the resume lying, a write back or a settle, a crash (97, D61; a known fault until then) | 166,830,933 | 46 min |
| `SyncLostFails.cfg` | a write of the data lost and a flush refused: the member stays fresh (D51, D52) | 59,616 | 4 s |
| `SyncLostRestart.cfg` | a restart of the host, a write of the data lost, that of the settle among them, a crash: the flush of the resume (D50, 110) | 419,163 | 44 s |
| `SyncFuaRefused.cfg` | a flush of an emulated FUA refused, of the stripe or of another, dropping any of the cache; a crash (112) | 14,916,283 | 38 min |
| `SyncFuaRefusedNew.cfg` | the same with discards and a member never written (112) | 4,748,330 | 287 s |
| `SyncCacheLost.cfg` | the cache lost with nothing told, two writes or discards, a crash: no wrong data, as the publication is read back (115, D63) | 2,881,907 | 254 s |
| `SyncCacheLostTwice.cfg` | the same, the cache lost twice: published again once, then the sync fails (117, D63), and no data of before a discard (118, D64) | 7,888,222 | 12 min |
| `SyncLieTwice.cfg` | the last flush of a sync and the first of the next lie, two writes or discards, a crash: no data of before a discard (118, D64) | 3,438,349 | 338 s |
| `SyncOverGivenUp.cfg` | a sync amid a pass refused, and a write from above over a member the pass gave up: the flush completes with an error (122) | 14,133,738 | 40 min |
| `SyncBatchOrder.cfg` | two parities, two members written before, every pair before any data (D68): two writes, a crash | 4,742,188 | 16 min |
| `SyncBatchNew.cfg` | one of them never written, two writes or discards, a crash | 4,653,877 | 12 min |
| `SyncBatchDefer.cfg` | as `SyncBatchOrder.cfg`, a write back may defer the parities of its member | 7,600,756 | 13 min |
| `SyncBatchThree.cfg` | as `SyncBatchOrder.cfg` with three members | 3,535,232 | 17 min |
| `SyncBatchThreeLost.cfg` | the same with a write of the data lost | 14,777,108 | 16 min |
| `SyncBatchRestart.cfg` | as `SyncBatchOrder.cfg` with a restart of the host | 57,043,646 | 29 min |
| `SyncBatchLostData.cfg` | a write of the data lost, a crash: what a flush acknowledged is given but for what is left of 91 | 19,704,141 | 15 min |
| `SyncBatchLostParity.cfg` | a write of a parity lost, a crash: every member is given | 17,560,377 | 30 min |
| `SyncBatchDamage.cfg` | a member or a parity damaged, a crash; of no wrong data only | 40,355,516 | 23 min |
| `SyncBatchDamageParity.cfg` | a parity damaged, a crash: every member is given | 29,208,381 | 14 min |
| `SyncBatchFails.cfg` | a write of the data or a flush refused, a crash | 96,594,639 | 155 min |
| `SyncBatchDropped.cfg` | a flush refused that drops any of the cache, a crash | 91,635,937 | 76 min |
| `SyncBatchCacheLost.cfg` | the cache lost with nothing told, a crash; of no wrong data only | 32,940,215 | 88 min |
| `SyncBatchCacheLostTwice.cfg` | the same, the cache lost twice | 114,767,123 | 70 min |
| `SyncBatchLie.cfg` | a flush of a sync lying, no discard, a crash; of no wrong data only | 42,877,034 | 64 min |
| `SyncBatchLieParity.cfg` | the first flush of a sync lying over a parity, a crash: the bit of the stripe leaves the log only once a second flush has succeeded (98) | 21,793,331 | 69 min |
| `SyncSplitNew.cfg` | the level `strict` (D68), two parities, one member never written: two writes or discards, a crash | 5,663,677 | 15 min |
| `SyncSplitLostData.cfg` | the level `strict`, a write of the data lost, a crash | 25,525,743 | 436 s |
| `SyncSplitLie.cfg` | the level `strict`, a flush over the pairs lying, or the first of a sync, a crash: nothing is lost | 21,108,415 | 33 min |
| `SyncSplitLieAck.cfg` | the level `strict`, the flush before the ack lying, or the last of a sync, no discard, a crash: nothing is lost | 18,078,154 | 33 min |
| `SyncSplitOneOrder.cfg` | the level `strict` with one parity, two members written before: two writes, a crash | 845,966 | 146 s |
| `SyncSplitOneNew.cfg` | the same, one member never written, two writes or discards | 1,044,685 | 45 s |
| `SyncSplitOneLie.cfg` | as `SyncSplitLie.cfg` with one parity | 2,257,105 | 395 s |
| `SyncSplitOneLostParity.cfg` | the level `strict` with one parity, a write of it lost, a crash: every member is given | 2,303,506 | 401 s |
| `SyncGivenLostData.cfg` | as `SyncBatchLostData.cfg`, asked of every member, also one whose rewrite the crash cut (`model/SyncGiven.tla`) | 19,704,141 | 22 min |
| `SyncGivenThreeLost.cfg` | the same with three members | 14,777,108 | 16 min |
| `SyncGivenSplitLostData.cfg` | the same at the level `strict` | 25,525,743 | 242 s |
| `SyncGivenDropped.cfg` | as `SyncBatchDropped.cfg`, asked of every member, by its kept entry too | 91,635,937 | 32 min |
| `SyncGivenFails.cfg` | as `SyncBatchFails.cfg`, the same | 96,594,639 | 81 min |
| `SyncGivenDamageParity.cfg` | as `SyncBatchDamageParity.cfg`, and the CRC of a parity is never of one computed from it | 29,208,381 | 517 s |
| `SyncShared.cfg` | two parities, the block of their entries written for another stripe at any time (138): one write, a crash, no fault | 1,043,871 | 110 s |
| `SyncOneRefusedCrashes.cfg` | one parity, any one write or flush refused, which may drop any of the cache, two writes and two crashes: every member is given, by a kept entry too | 18,574,123 | 26 min |
| `SyncOneLieCrashes.cfg` | one parity, no discard, any one flush of a sync lying, or the cache lost with nothing told, two crashes; of no wrong data only | 6,889,485 | 203 s |
| `SyncOneLieRestart.cfg` | the same with a restart of the host in place of the second crash | 12,041,437 | 333 s |
| `SyncParityRefused.cfg` | one parity, one member never written, two writes or discards, a parity deferred or not: the write of the parity refused, though the device may have taken it, a crash: every member is given | 2,301,237 | 324 s |
| `SyncSplitOneRefused.cfg` | the level `strict` with one parity, any one write or flush refused, which may drop any of the cache, a crash: every member is given, by a kept entry too | 5,124,230 | 182 s |
| `SyncSplitOneRefusedNew.cfg` | the same, one member never written, two writes or discards | 6,238,722 | 135 s |
| `SyncSplitOneRestart.cfg` | the level `strict` with one parity, a restart of the host and a crash | 2,304,749 | 221 s |
| `SyncSplitOneCrashes.cfg` | the level `strict` with one parity, two crashes | 1,242,102 | 242 s |
| `SyncSplitOneShared.cfg` | the level `strict` with one parity, the block of the entries of the parities written for other stripes too: one write, a crash | 305,215 | 31 s |
| `SyncSplitOneSharedLie.cfg` | the same with any one flush of a sync lying: nothing is lost | 1,410,881 | 135 s |
| `SyncGivenDefer.cfg` | as `SyncBatchDefer.cfg` with discards, asked of every member, and the CRC of a parity is never of one computed from a wrong one | 12,520,362 | 14 min |
| `SyncGivenNewLost.cfg` | a first write beside a member whose write the device lost, a crash: every member is given but for 91 (144); fewer steps, `OthersAfterTheCrash` | 20,322,493 | 29 min |
| `SyncPairsLost.cfg` | the cache lost before the flush over the pairs, which succeeds: the read back tells (121) | 40,615 | 9 s |
| `SyncParityBit.cfg` | nothing written at first, the block of the entries of the parities held back for another stripe or not: two writes, a crash, no fault (142) | 42,846,134 | 17 min |
| `SyncParityBitLost.cfg` | the same with one write, its data lost, and flushes: what is acknowledged is given (143) | 6,826,563 | 11 min |
| `SyncOneParityBitLost.cfg` | the same with one parity | 465,263 | 21 s |
| `SyncParityKept.cfg` | as `SyncBatchOrder.cfg`: the crash leaves every parity a CRC in force that accepts it | 4,742,188 | 15 min |
| `SyncParityKeptRestart.cfg` | one parity, one write, a restart of the host and a crash, no fault: the crash leaves the parity a CRC in force that accepts it (151) | 11,536 | 2 s |
| `SyncGivenLostRestart.cfg` | two parities, two writes, the data of the first lost, a restart of the host, then a crash: every member is given but for 91 (151); fewer steps, `RestartFirst` | 344,090 | 33 s |
| `SyncSharedKept.cfg` | as `SyncShared.cfg`: the crash leaves every parity a CRC in force that accepts it (138) | 1,043,871 | 217 s |
| `SyncSharedLost.cfg` | the block written for another stripe after a crash, two writes, the data of one lost: every member is given but for 91 (138); fewer steps, `OthersAfterTheCrash` | 1,848,989 | 37 s |
| `SyncSharedRestCache.cfg` | nobody writes to the stripe, the block of the entries of its parities is written for others, with FUA or none, the cache lost with nothing told, a crash: every parity keeps a CRC in force that accepts it (121) | 25,349 | 5 s |
| `SyncSharedRestRefused.cfg` | the same with a flush refused that may drop the block, in place of the cache lost (112) | 76,843 | 19 s |
| `SyncOneSharedLie.cfg` | as `SyncSharedLie.cfg` with one parity: with nothing else to publish the sync has no second flush (146) | 253,876 | 22 s |
| `SyncOneLostSince.cfg` | one parity, two writes, the data of one lost, flushes from above, a crash before the sync after it has ended: every member is given but for what is left of 91, though another of the stripe was written after its parity (154) | 233,194 | 7 s |
| `SyncOneLostSinceNew.cfg` | the same with one member never written, writes or discards, no flush from above | 57,869 | 3 s |
| `SyncGivenThreeLostSince.cfg` | two parities and three members, the data of the first lost, two more written after its parities, a crash: every member is given but for what is left of 91 (154); fewer steps | 58,310 | 19 s |
| `SyncSplitOneLostSince.cfg` | as `SyncOneLostSince.cfg` at the level `strict` | 140,945 | 5 s |
| `SyncSplitOneCacheLost.cfg` | the level `strict` with one parity: the cache lost with nothing told, a write, a crash: what a flush acknowledged is given (115, D60) | 27,089 | 4 s |
| `SyncSplitOneCacheLostNew.cfg` | the same with one member never written, a write or a discard | 41,682 | 3 s |
| `SyncSplitCacheLost.cfg` | the same with two parities | 184,103 | 13 s |
| `SyncSplitOneLieOpen.cfg` | the level `strict` with one parity: a restart of the host, the flush of the resume after it lying, a crash: nothing is lost (97) | 93,319 | 8 s |
| `SyncOneLead.cfg` | one parity, two writes, the flush over the pairs lying, a crash; of no wrong data only (114) | 581,485 | 26 s |
| `SyncBatchLead.cfg` | the same with two parities and one write | 127,469 | 8 s |
| `SyncOneDamageGiven.cfg` | one parity, two writes, a member damaged, no crash: every member is given | 41,720 | 5 s |
| `SyncOneDamageGivenNew.cfg` | the same with one member never written, writes or discards | 125,614 | 6 s |
| `SyncGivenMisdirected.cfg` | two parities, a write of the data lost that lands on the other member or on a parity, no crash: every member is given (99) | 15,414 | 3 s |
| `SyncOnePublished.cfg` | one parity, two writes, the data of one lost, no crash: no publication takes a member away that what is durable gave (154) | 3,486 | 1 s |
| `SyncRests.cfg` | one parity, one member never written, two writes or discards, flushes from above, a crash: the sync always comes to rest (`model/SyncLive.tla`) | 345,101 | 14 s |
| `SyncRestsDefers.cfg` | the same with a parity deferred or not | 368,221 | 22 s |
| `SyncRestsRefused.cfg` | one parity, one write, any one request refused, which may drop any of the cache, a crash: the same | 100,555 | 10 s |
| `SyncRestsLies.cfg` | one parity, one write, any one flush lying or the cache lost, a restart of the host and a crash: the same | 221,291 | 23 s |
| `SyncRestsLost.cfg` | one parity, two writes, one of the data or of the parity lost, a crash: the same | 275,225 | 9 s |
| `SyncRestsDamage.cfg` | one parity, one write, a member or the parity damaged, a crash: the same | 40,597 | 4 s |
| `SyncRestsShared.cfg` | one parity, the block of its entry written for other stripes too, one write, a crash: the same | 68,529 | 5 s |
| `SyncRestsStrict.cfg` | the level `strict` with one parity, two writes, a crash: the same | 252,969 | 15 s |
| `SyncRestsTwo.cfg` | two parities, two writes, a crash: the same | 384,791 | 24 s |
| `SyncOneSharedCrashes.cfg` | one parity, the block of its entry written for other stripes too, one write, two crashes: every parity keeps a CRC in force after each (138, 151) | 172,054 | 15 s |
| `SyncOneRefused.cfg` | one parity, one write, any one request refused, which may drop any of the cache, no crash: every member is given, and no stripe is given up for it | 8,902 | 4 s |
| `SyncOneRefusedAgain.cfg` | one parity, one write, its data refused, the next flush from above tries it again, a crash: every member is given | 46,671 | 5 s |
| `SyncOneShutLost.cfg` | one parity, one write, its data lost, a restart of the host and the flush of the resume refused: the table shut gives no old data after new (94) | 10,861 | 2 s |
| `SyncDeferDamageGiven.cfg` | one parity, deferred or not, two writes, a member damaged, no crash: every member is given, a deferred one from the parity of new data | 10,089 | 2 s |
| `SyncOneLieOpen.cfg` | one parity, one member never written, two writes or discards, a restart of the host, the flush of the resume after it lying, a crash: what the cache alone held is not trusted (97) | 1,064,175 | 68 s |
| `SyncOneKeptOperation.cfg` | one parity, deferred or not, two writes, a flush refused that may drop any of the cache, no crash: a stripe given up as RAM alone has a member is tried again once a sync has written it (159) | 14,694 | 2 s |
| `SyncOneGivenUp.cfg` | one parity, deferred or not, two writes or discards, also of the data that is there, a member damaged, no crash: a stripe is given up only while a member cannot be had (159) | 72,766 | 6 s |
| `SyncOneDeferNew.cfg` | one parity, deferred or not, one member never written, two writes or discards, a crash: a resume counts the generations on from the entries on the device | 118,821 | 9 s |
| `SyncOneGivenUpRefused.cfg` | one parity, deferred or not, two writes, a member damaged, a write of data refused that the drive may have taken, no crash: a stripe given up is tried again after a write refused too (159) | 240,453 | 10 s |
| `SyncGivenMisdirectedParity.cfg` | two parities, two writes, one write misdirected, no crash: the data of a member that lands on a parity takes two places, and the other parity gives it, also once another member is written (163) | 37,472 | 4 s |
| `SyncTrustShared.cfg` | one parity, the block of its entry written for other stripes too, one write, two crashes: what RAM takes for good is good by what is durable (138, `model/SyncKnown.tla`) | 172,054 | 22 s |
| `SyncTrustLost.cfg` | the same question of `SyncLostFails.cfg`, a write lost and a flush refused | 59,616 | 24 s |
| `SyncTrustPairs.cfg` | the same of `SyncPairsLost.cfg`, two parities | 40,615 | 27 s |
| `SyncTrustStrict.cfg` | the same of `SyncSplitOneCacheLost.cfg`, the level `strict` and the cache lost | 27,089 | 23 s |
| `SyncThreeWritesLost.cfg` | as `SyncGivenThreeWrites.cfg`, the crash at any time: what it asks but that every member is given, which what is left of 91 breaks then (`KnownLostBeside.cfg`) | 269,676,112 | 55 min, by TLC |
| `SyncOneGivenUpParity.cfg` | one parity, two writes, a refused flush that drops the parity, a member damaged, no crash: a stripe given up is tried again once a sync has written its kept parity again (159) | 1,910,834 | 39 s |
| `SyncSplitOneCacheLostTwo.cfg` | the level `strict` with one parity, two writes, the cache lost with nothing told, a crash: the data and the parities are read back too, so what a flush acknowledged is given (115, 165) | 761,998 | 37 s |
| `SyncOneSharedLieAck.cfg` | as `SyncShared.cfg` with one parity and flushes from above, the flush before the ack lying, or the last of a sync; of no wrong data, and of the log | 942,619 | 73 s |
| `SyncOneSharedRestart.cfg` | the same with a restart of the host and a crash, no other fault: every parity keeps a CRC in force that accepts it | 954,594 | 199 s |
| `SyncSharedLostParity.cfg` | the block held back for another stripe, one parity, whose write the device lost, two writes, a crash: the parity RAM has the CRC of is that of the data (150), and every member is given but for 91 | 3,212,840 | 277 s |
| `SyncSharedLostParityTwo.cfg` | the same with two parities and no crash | 501,109 | 105 s |
| `SyncGivenLostRepair.cfg` | two writes, two crashes, one write of data lost, that of a repair in place among them: every member is given but for 91 | 12,569,113 | 22 min |
| `SyncBatchParityRefused.cfg` | the write of a parity refused, one or both, though the device may have taken it, and a crash: every member is given | 65,474,206 | 10 min |
| `SyncSplitLieFirst.cfg` | the level `strict` with the publication in two halves: either of its flushes lies, or the last of a sync, over a first write or a discard too, and a crash: nothing is lost (96) | 26,238,146 | 36 min |
| `SyncSplitLieLost.cfg` | the same with a write of the data lost, both members written before: no wrong data (134) | 112,474,499 | 13 min |
| `SyncSplitLieTwice.cfg` | the same with two of the first flush, the last before the ack and the cache lying or lost: no wrong data (134) | 135,454,770 | 45 min |
| `SyncSharedFlush.cfg` | the same with flushes from above and either value | 6,457,023 | 22 min |
| `SyncSharedDiscards.cfg` | the same with two writes or discards | 57,232,498 | 20 min |
| `SyncSharedCrashes.cfg` | the same with two writes and two crashes | 209,053,707 | 56 min, by TLC |
| `SyncSharedLie.cfg` | as `SyncShared.cfg` with the first flush of a sync lying: the bit of the stripe waits in the log while the block is held back for another (98) | 8,169,954 | 473 s |
| `SyncSharedRefused.cfg` | as `SyncShared.cfg` with a write or a flush refused, which may drop any of the cache | 15,314,170 | 18 min |
| `SyncBatchThreeWrites.cfg` | two parities, two members written before: three writes or discards, a crash | 73,293,548 | 585 s |
| `SyncGivenThreeWrites.cfg` | the same with a write of the data lost and the crash before the end of the sync after it: every member is given but for 91 | 56,834,987 | 522 s |
| `SyncGivenThreeWritesDamage.cfg` | the same with a parity damaged and two crashes: every member is given (137); **not whole**, for a larger host | past 220,537,658, not broken, 56 million on its queue and growing | 35 min |

The model of the change of the table, `model/Table.tla`, the steps of `model/Sync.tla` with a suspend and what follows it, one
member deferred at most, with D61 to D66 and [D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush), run whole on 2026-12-25 and 26; `TableBatch*.cfg` have two parities. TLC gave the same states on the model of 2026-12-19,
and on this one for `TableLost.cfg`:


| Configuration | What | Distinct states | tlx |
| ------------- | ---- | --------------- | --- |
| `TableClean.cfg` | two suspends, each with a resume, a reload or a removal after it; two writes or discards, a crash | 6,286,349 | 19 min |
| `TableFails.cfg` | a suspend, then a reload or a removal; two writes or discards, a crash, any two refused of the writes of data and the flushes | 337,501,507 | 79 min |
| `TableResumes.cfg` | a suspend, then the same table resumed; two writes or discards, a crash, any two refused of the writes of data and the flushes | 273,738,097 | 61 min |
| `TableRestart.cfg` | a suspend with any of the three after it; two writes or discards, a restart of the host and a crash | 24,046,721 | 40 min |
| `TableOpening.cfg` | two suspends with any of the three after each; a write or discard, a restart of the host, a crash, two flushes of a resume refused, each of which may drop a write | 1,803,273 | 363 s |
| `TableForgotten.cfg` | the sync of a suspend refused and a write dropped with it, then a resume, a reload or a removal; two writes or discards, no crash: the pin marks handed over (D52) | 5,320,740 | 14 min |
| `TableHandedOver.cfg` | a write back or a flush of a suspend refused, the flush dropping any of the cache, then the same table resumed or a reload; two writes or discards, a crash: what failed and what was dropped goes on in RAM (75, D65) | 63,456,934 | 51 min |
| `TableReadOnly.cfg` | the same with a table read only between the old one and the next; a write or discard, two changes of the table, a crash (D53, D65) | 1,175,679 | 99 s |
| `TableShut.cfg` | one of these refused at a suspend, then the flush of the resume of the next table, which is shut, and a table after it; a write or discard, no crash (D50, D65) | 1,042,600 | 180 s |
| `TableThreeRefused.cfg` | up to three of the write backs and the flushes of a suspend refused, as by a dying drive, each flush dropping any of the cache, then a reload; two writes, no member deferred, no crash (D65, D66); with two it found 120 | 20,712,079 | 33 min |
| `TableDropped.cfg` | the same with damage after it, a resume or a reload; a write or discard | 340,348 | 32 s |
| `TableLastFlush.cfg` | two flushes refused, as by a dying drive, each of which may drop a write, then a resume or a reload; two writes or discards, no crash (D52) | 32,737,764 | 48 min |
| `TableFuaRefused.cfg` | a flush of an emulated FUA refused, dropping any of the cache, then a suspend with a resume, a reload or a removal; no crash (112) | 1,106,536 | 169 s |
| `TableBatchRefusedTwice.cfg` | two flushes of a suspend refused, as by a dying drive, each dropping any of the cache, then a resume or a reload, a crash (`model/TableEnding.tla`, D65) | 55,040,722 | 11 min |
| `TableBatchClean.cfg` | two parities, every pair before any data (D68): a suspend, then a resume or a reload, two writes, a crash | 11,005,023 | 40 min |
| `TableBatchHandedOver.cfg` | a write of the data or a flush refused, the flush dropping any of the cache, then a resume or a reload, a crash: what failed goes on in RAM (D65) | 268,249,896 | 62 min, by TLC |
| `TableBatchReadOnly.cfg` | the same with a table read only between, no crash | 5,732,338 | 19 min |
| `TableEnds.cfg` | one parity, which may be deferred, two writes or discards, a crash, one suspend: it always ends (`model/TableLive.tla`) | 1,403,300 | 80 s |
| `TableEndsRefused.cfg` | the same with one write, no crash and any two requests refused, which may drop any of the cache | 524,747 | 35 s |
| `TableEndsShared.cfg` | one parity, the block of its entry written for other stripes too, one write or discard, one request refused, one suspend: it always ends | 2,738,098 | 189 s |
| `TableEndsTwo.cfg` | two parities, the level `strict`, two writes or discards, one suspend: it always ends | 188,246 | 17 s |
| `TableLost.cfg` | a write of the data lost, a member never written, then a resume, a reload or a table read only, two changes, no crash: every member is given | 318,846 | 27 s |
| `TableLostParity.cfg` | a write of the parity lost, then a resume or a reload, a crash: every member is given | 1,317,733 | 223 s |
| `TableDamageParity.cfg` | the parity damaged at any time, also between two tables, a crash: every member is given | 1,605,350 | 137 s |
| `TableLie.cfg` | any one flush lying, over the pairs, of a sync or of a resume, or the cache lost with nothing told, a resume or a reload, a crash; of no wrong data only | 4,118,361 | 299 s |
| `TableParityRefused.cfg` | the write of the parity refused, a parity deferred or not, a member never written, a resume or a reload, a crash | 5,273,035 | 149 s |
| `TableShared.cfg` | the block of the entries of the parities written for other stripes too (138), a resume or a reload, a crash, no other fault | 605,870 | 64 s |
| `TableSharedLostParity.cfg` | the same with a write of the parity lost, two writes, no crash: the parity RAM has the CRC of is that of the data (150) | 388,965 | 36 s |
| `TableSplitHandedOver.cfg` | the level `strict` with one parity, a write or a flush refused, which may drop any of the cache, a resume or a reload, a crash (D65) | 11,763,227 | 10 min |
| `TableSplitLie.cfg` | the same with any one flush of a sync or of a resume lying: nothing is lost | 2,397,267 | 210 s |
| `TableBatchReadOnlyCrash.cfg` | a crash amid a write back, then a table read only and another after it | 17,319,755 | 18 min |

A configuration with a line `\* Known fault: NoSilent` reproduces a fault the driver has today: it passes while the
checker finds that invariant broken, and fails once it does not, when the fault is fixed and the line has to go. Each
passes as an ordinary one with its fault of the device taken out. The faults are in
[Integrity and durability](TODO.md#integrity-and-durability):

| Configuration | The fault | Breaks |
| ------------- | --------- | ------ |
| `KnownAckedLostData.cfg` | the data lost and still given by the cache of the device as a rewrite reads it, a crash after the pair of the rewrite: in a stripe marked the parity is not taken for a CRC that is not the only one in force, and a read of data a flush acknowledged fails (what is left of 91 since D61) | AckedAvailable |
| `KnownSameImageLostDataTrail.cfg`, `KnownSameImageLostDataLead.cfg` | the same, to an image of the device where a read must fail, in `model/SliceImage.tla` | NotMustFail |
| `KnownSameImageCutBeforeData.cfg`, `KnownSameImageCutBeforeSync.cfg` | the same image with no fault, a write back cut by a crash, where the data must be read: no rule of a resume serves both | NotMustRead |
| `KnownLieSilentNew.cfg`, `KnownLieSilentOld.cfg` | the flush before the ack lies, a crash drops the publication of the bitmap of written chunks: zeros for data a flush acknowledged, the old data after a discard acknowledged (96) | NoSilent |
| `KnownLieAckedOld.cfg` | the same at a discard, the entries zeroed after the ack kept: the zeros acknowledged read as an error (96; 83 behind it) | AckedAvailable |
| `KnownLieData.cfg` | the first flush of a sync lies, a crash keeps the bitmap published and drops the data: a read fails, as with a lost write of the data | AckedAvailable |
| `KnownLieParity.cfg` | the first flush of a sync lies over the parity, a crash keeps the clear of the log: a parity behind its data in a stripe clean (98) | LogSound |
| `KnownFuaLiePair.cfg` | the flush of an emulated FUA lies after the pair, a crash keeps the data and drops the pair: no CRC accepts what is below (114) | AckedAvailable |
| `KnownCacheLost.cfg` | the cache lost with nothing told before the first flush of a sync: data the sync acknowledges is nowhere, with no crash (115) | AckedAvailable |
| `KnownReadOnlyUnread.cfg` | a crash leaves the publication in one place of three, a table read only goes by it, then that place does not read: zeros, then the data of before the discard (140), a limit of such a table | NoSilent |
| `KnownTwoLostRestart.cfg` | both copies of a pair lost and still given by the cache, a restart of the host before the publication, a flush from above with the chunk read by nobody in between, a crash: the parity gives the data before, which the pair before accepts (76, a limit, at `strict` too) | NoSilent |
| `KnownLetGo.cfg` | two flushes refused, each dropping any of the cache, the kept entries let go as after the third in a row: data a later flush from above acknowledges is lost, a read of it failing (D56, a limit) | AckedGiven |
| `KnownSyncLieSilent.cfg` | the flush before the ack lies, a crash drops the bit of a member written for the first time: zeros for data a flush acknowledged (96) | NoSilent |
| `KnownSyncSplitLieTwice.cfg` | the level `strict`, one parity: both flushes of one publication lie, a crash drops all of it: the old data after a discard a flush acknowledged, zeros after a first write (96, by two lies in a row, a limit of `strict`) | NoSilent |
| `KnownSyncLieData.cfg` | the first flush of a sync lies, a crash keeps the bit and drops the data: a read fails | Given |
| `KnownSyncDeferLost.cfg` | two parities, the parity of the member written deferred, the write of its data lost, a crash: neither its new data nor the data before is given (D39) | GivenBut91 |
| `KnownSyncCacheLost.cfg` | the cache lost with nothing told before the first flush of a sync, in the stripe: data the sync acknowledges is nowhere (115) | AckedGiven |
| `KnownBatchLie.cfg` | the flush over the pairs of what goes to a stripe at rest lies, a crash keeps the data and the parities and drops the pair: a read of data acknowledged fails (114), on a drive with a FUA of its own too ([D68](DECISIONS.md#d68-every-pair-goes-before-any-data-all-under-one-flush)), a limit below the level `strict` | AckedAvailable |
| `KnownCopiesLieFirst.cfg` | the first flush of a sync lies over the pair of a first write back in a stripe a crash has marked, a crash keeps the table and drops the pair: a chunk of the block that nobody wrote fails its reads (121), a limit below the level `strict` | KeptAtRest |
| `KnownCopiesLieLead.cfg` | the flush over the pair of a write back lies, a crash keeps the data and drops the pair: no CRC accepts the chunk written (114), a limit below the level `strict` | Kept |
| `KnownLostBeside.cfg` | two parities, the write of the data of a chunk lost and published by a sync, then the chunk rewritten with another of its stripe, a crash amid the parities: nothing gives it, what is left of 91 (`model/SyncLostBeside.tla`) | GivenBut91 |
| `KnownLostBesideDiscard.cfg` | the same, the chunk discarded beside a write of its stripe: the parities count it as zeros before the clear of its bit is durable, and the crash undoes the discard | GivenBut91 |

`KnownSync*.cfg` are of the model of the sync, `KnownCopies*.cfg` of that of the copies, the others of the slice and of `model/SliceImage.tla`.
[D61](DECISIONS.md#d61-both-copies-of-the-crc-before-the-data-with-the-crc-before-beside-it), in the models since 2026-12-22, closed thirteen, renamed as ordinary configurations: `SliceAckedLostTrail.cfg`,
`SliceAckedLostLead.cfg`, `SliceAckedLostLeadNew.cfg`, `SliceRestartLost.cfg`, `SliceLieOpen.cfg`, `SliceMisdirectedLead.cfg`,
`SliceMisdirectedTrail.cfg`, `CopiesRefusedCopy.cfg`, `CopiesRefusedBoth.cfg`, `CopiesUnreadLead.cfg`,
`CopiesMisdirectedLead.cfg`, `CopiesMisdirectedTrail.cfg` and `SyncLieOpen.cfg`.
`SliceRestartLost.cfg` and `BitmapsWrittenUnreadLost.cfg`, known faults later, passed until 2026-12-22, while the
device of the models dropped a lost write at once, as no read could see a value change below it or the read back of D54 reached
the medium there; six more broke that day with them and pass again since
[D57](DECISIONS.md#d57-the-bitmap-of-written-chunks-published-a-new-generation-into-three-places-of-the-other-of-two-groups),
renamed back: `SliceLostWritten.cfg`, `SliceTornLostBitmap*.cfg`, `BitmapsTornWritten.cfg`. The two of 76, two lost writes of
one write back, pass since [D59](DECISIONS.md#d59-a-generation-in-each-block-of-entries-its-copy-in-a-table-published-with-the-bitmap-of-written-chunks),
renamed `SliceTwoLostNew.cfg` and `SliceTwoLostOld.cfg`; `BitmapsWrittenUnreadLost.cfg` passes since
[D58](DECISIONS.md#d58-a-cancel-is-two-writes-with-fua-in-turn-the-mark-t-then-end). `KnownSameImage*.cfg` break an invariant that says an image is not reached: the path
to it is the result. The nine known faults of the order of the sync of 2026-12-20 pass since
[D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back),
renamed as ordinary configurations: `SliceLostData.cfg`, `SliceLostLead.cfg`, `SliceOneWritten.cfg`, `SliceLostWritten.cfg`,
`SliceOldWritten.cfg`, `SliceNoWritten.cfg`, `CopiesOneCopy.cfg`, `BitmapsDroppedWritten.cfg`, `BitmapsTornWritten.cfg`. The
four known faults of the log pass since [D55](DECISIONS.md#d55-the-log-a-write-back-waits-for-both-copies-of-its-bit-a-copy-invalid-sets-every-bit-of-its-block), renamed so too: `SliceLostLog.cfg`, `SliceOneLog.cfg`,
`BitmapsLogTorn.cfg`, `BitmapsLogUnread.cfg`. The two of what a refused flush drops pass since [D56](DECISIONS.md#d56-kept-entries-the-data-and-the-parity-written-back-stay-in-ram-until-a-flush-covers-them): `SyncDroppedData.cfg`,
`SyncDroppedParity.cfg`.

A misdirected write lands only on a place of the model it is in, as the others are in none. A copy of the entries of the slice is written whole unless `TornEntries`, which lets a crash tear it at the border of the sector of X, the generations of D59 being in every sector; the slice writes a block of a bitmap whole or not at all, and leaves out the CRCs of the
parity, failed writes other than a flush, and unread metadata blocks; the last two are in the model of the copies. That
leaves out the parity and the bitmaps themselves, a write back of a part of a chunk, and the tombstone, which counts as
zeros there. The model of the bitmaps has the torn blocks and the refused writes of both bitmaps; it leaves out a table
read only, which the slice has, and a bitmap taken over by the next table (D27), which the model of the change of the table has. The model of the sync has one stripe with both its
members, one of them deferred at most (D = m = 1, without the guard of a group after an error), and leaves out the tombstone
and the copies of the bitmaps; of a write back of several members it refuses the data of one at most, and a crash takes the bit of the slot of a parity and the generation of its block of entries each by itself, though they are in one block of the header, more than the device does; a last flush of a sync that fails is in the slice, and in the models of the sync and of the copies since D52. The slice and the sync open a table after a shut one as after a restart of the host, so what the shut one gave a read is handed on in the model of the copies alone (157). The slice does not try a stripe given up again once a sync has written its kept data (159), which the sync has.

Each of the 306 mutations of `model/MUTATIONS` gives the violation it expects, in about 134 minutes of checking for
all of them with tlx, most on one worker to three beside other checks (8037 s added up on 2026-12-25 and 26, with D68); 20 take more than a minute, the longest 17 minutes. One of the sync, `sync-without-the-second-flush`,
breaks two invariants at one depth: with more than one worker tlx may name `CrcKept` first, and `tools/tlc.py` then says MISSED; with
`--workers 1` it names the one expected.

After a change of a model a quick look comes first, since 2026-12-23. `--limit SECONDS` stops each configuration, or each mutation with
`--mutations`, or both with `--all`, after so long. A search breadth first finds the shortest way to what breaks: of the 210 mutations 189 were caught on 2026-12-24
within half a minute and 204 within one, the known faults within 40 s. The five models of K10h with their mutations, 306 runs then, took 39
minutes so through the queue below; whole they take more than five hours, by the times of each. What has not broken by then has not passed:
the tool says how far it came, and its exit code is 2, as for a run stopped over its memory; the other 6 mutations take up to ten minutes.
So before a commit the rest is run whole, with `--left`: what has come out as it should is not run again, what broke is.

The runs go through one queue, planned by what each took the last time: the core-seconds and the most RAM, which the tool measures of every
run and keeps with its result, on this host only. Those that need over half of the memory go first, then the longest. Each gets as large a share
of the cores as it needs of the memory, as a run on fewer would hold its part of it for hours while cores stand idle, and no fewer than have it
done by the time the whole queue could be. While a large one waits for room, only those start that are done by then or fit beside it. What other
programs use, and another `tools/tlc.py`, is not free, nor is what `--spare` leaves. A run that needs more RAM than it was given goes back with
twice that; `--workers` and `--memory` set them by hand. With `--limit` a run gets the cores that have it done in that time, three at most.
On 2026-12-24 a run of tlx of 14 to 20 GB left up to 8 GB more in use than any process held, gone with the run, so runs were stopped short of memory. With no transparent huge pages for it and all it starts
(`prctl(PR_SET_THP_DISABLE, 1)` before the command) that fell to 2 GB beside a run of 15 GB: likely parts of such pages given back that the kernel frees only when it is pressed.

Why many at once: on this host, 6 cores of two threads each, one run of 3 million states gives 151 thousand states a second on 3 workers, 252 on 6 and
296 on 11; three such runs at once on 3 workers each give 348 in all, eleven on one each 404 (`SliceTornLostLeadNew.cfg`,
2026-12-23); of 8 million, 366 on 11 against 386 for three on 3.

A result is kept in `~/.cache/dcorr-tla/results.ndjson` by what it is of: the code of the configuration and of the modules it checks, as a
mutation changes them, without the comments; a change of that code has none. `--status` names what has no whole result, and the mutations
whose configuration has not passed by itself: one that breaks without the mutation catches it for nothing (118).

A change of the protocol changes the model first, then its decision, as D37, D39 or D44, then the code; a new rule gets
a mutation in `model/MUTATIONS` that breaks it, and the checker must find it.

A trace of the driver ([D40](DECISIONS.md#d40-trace-validation-of-the-driver-against-the-model)) is checked by
`model/Trace.tla`: `tools/tlc.py --trace` projects it on each stripe it touches, writes each distinct projection as
a module of its own and has the checker take its events one by one as steps of the model, one run of the checker
per projection; it names the first event no behaviour takes, with its line in the file. tlx interprets the model
there (`-interp`): a projection has a thousand states or so, and compiling the model took twice as long as checking
it, under a second interpreted. The projections of a trace are checked at once, as many as the cores of this host
(`--jobs`): a trace of the farm with 300 distinct projections took 45 s instead of 715 s one at a time.

The same trace is projected on each bit of a block of a bitmap that changed, and checked by `model/BitmapsTrace.tla`
against `model/Bitmaps.tla`
([D48](DECISIONS.md#d48-the-models-one-contract-on-top-a-model-per-mechanism-slices-across-them)); `--on stripes`,
`--on bitmaps` or `--on copies` checks one kind alone. The traces of the 78 tests of `test_bitmap.py`, `test_log.py`
and `test_lower_errors.py` gave 372 distinct projections on the blocks, checked in 13 s. At most 16 bits of each block
are checked, and the output says how many were left out: a test of 300 stripes written at moments of their own gave
1200 such projections, which took 8 minutes.

And it is projected on each sector of a chunk whose CRCs the driver wrote, and checked by `model/CopiesTrace.tla` against
`model/CopiesDriver.tla`, the copies as the driver keeps them until it follows D61, at most 16 chunks of a metadata block. The traces of 55 tests of `test_metadata.py`, `test_log.py` and
`test_lower_errors.py` gave 275 such projections, checked in 7 s. The check of a long trace keeps all its events in memory,
so run one beside the VMs under a limit, as `systemd-run --user --scope -p MemoryMax=4G`. Both checks of the bitmaps and of
the copies refuse a table that reads a block before it has told the lower device to flush
([D50](DECISIONS.md#d50-a-table-flushes-the-lower-device-before-it-reads-anything)): the flushes a table sends at its resume
come before its event `Resume`, and the projection puts them after it.

The 97 traces of `model/traces`, written by hand, are the positive control of all three: the 46 `ok-*` pass and each of
the 51 `bad-*` fails at the line its first line names, in seconds with tlx. Since
[D54](DECISIONS.md#d54-the-order-of-the-sync-both-copies-of-the-bitmap-and-the-trailing-copies-before-the-ack-each-copy-of-the-bitmap-read-back),
which the driver does not follow yet, 11 of them, those of the bitmaps (`ok-bitmap*` and four `bad-bitmap*`), written for the
order of the sync of today, fail against `model/Bitmaps.tla` (run on 2026-12-21): they are written again when the driver takes
that order, with the tracepoints of its new steps.

The tests write the traces of the driver with `--trace-dir`, see [TESTS.md](TESTS.md#running), and `deploy/farm.py
trace` checks those of the tests of parity, of the rebuild, of the bitmaps and of the copies of the metadata, see [The
farm](#the-farm). A trace of a test in the development VM:

```bash
deploy/vm.sh test test_parity.py --trace-dir /tmp/traces
mkdir -p /tmp/traces && deploy/vm.sh ssh 'sudo tar -C /tmp/traces -cf - .' | tar -C /tmp/traces -xf -
tools/tlc.py --trace /tmp/traces/*.ndjson
```

The tests marked `untraced` are left out by `deploy/farm.py trace`: those that change the log on the lower device
behind the driver, as their trace is refused at the resume that finds it.
