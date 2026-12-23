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

The slice of one chunk, `model/ChunkSlice.tla`, was run whole on 2026-12-22 with D54 to D61: three copies a group of the bitmap
of written chunks (`Copies = 3`), the copies of the entries torn by sectors, a write the device lost kept in its cache for
reads, a lying flush and a misdirected write. The times here and in the tables of the copies, the bitmaps, the sync and the
change of the table are of that day, with others at once on this host and 1 to 11 workers each, so they say what
takes long and not how long it takes alone. `SliceStaleEntries.cfg` and `SliceLostUnreadLog.cfg` do not fit the 30 GB of this
host, so they are simulated until a larger one: a line `\* Simulated: why` in each has `tools/tlc.py` simulate them in a check,
and check them whole in a mutation, whose violation comes early. TLC gave the same states on the model of 2026-12-19, and is
not run on that of D54 and later yet.
The slice was run again whole with D62 and D63 on 2026-12-23, and gave the same states, as those rules act only where a flush of an emulated FUA, or the cache of the drive, is
refused, lies or is lost, or where no place shows the block published. Since 2026-12-22 a
configuration checks `AckedAvailable` too where it can hold: not where a write of the data may be lost, as what is left of 91
breaks it (`KnownAckedLostData.cfg`), but `AckedUnlessBlind` in the two of the stranded chunk and in `SliceLieOpenThree.cfg`,
which leaves out that case alone.


| Configuration | What | Distinct states | tlx |
| ------------- | ---- | --------------- | --- |
| `SliceNew.cfg` | a chunk never written, three writes or discards, two crashes | 53,023,845 | 178 s |
| `SliceOld.cfg` | the same, the chunk written before | 112,121,024 | 452 s |
| `SliceFaults.cfg` | two writes, two crashes, damage and a failed flush of the lower device, which may drop a write of the metadata | 178,748,816 | 808 s |
| `SliceTables.cfg` | two writes, two crashes, under tables read only too, which write nothing (D53) | 8,352,999 | 44 s |
| `SliceRestart.cfg` | three writes or discards, a restart of the host and a crash | 72,684,827 | 304 s |
| `SliceOpening.cfg` | the same, two flushes of a resume refused, each of which may drop any write: the table may be shut (D50) | 194,803,552 | 1082 s |
| `SliceWindow.cfg` | a write of data lost, no crash: no read in the ack window takes the old data (D51) | 2,677 | 4 s |
| `SliceDroppedOld.cfg` | a flush refused and a write of data dropped with it: the same after the next flush from above (D51) | 270,617 | 6 s |
| `SliceDroppedRebuild.cfg` | a flush refused and the parity dropped with it, then the data damaged: the old data not rebuilt (D51) | 733,639 | 6 s |
| `SliceLastFlush.cfg` | the last flush of a sync refused, a write back cut by a crash: the chunk stays written since the last flush, and its write back waits for a sync (D52) | 6,085,485 | 30 s |
| `SliceReadOnly.cfg` | a crash, a table read only, then damage and a restart of the host: the old data not rebuilt, as it marks the stripe by the log (D53) | 31,221 | 5 s |
| `SliceLostTrail.cfg` | a write of the trailing copy lost, a deferred write cut by a crash, a table read only: no data older than an acknowledged flush (D53) | 237,469 | 6 s |
| `SliceLostData.cfg` | a write of data lost, a crash after the ack: the old data does not read as good (36, D54) | 1,539,833 | 9 s |
| `SliceLostLead.cfg` | a write of the leading copy lost, the parity deferred, a crash after the ack: the old data not rebuilt (36, D54) | 2,982,414 | 17 s |
| `SliceOneWritten.cfg` | the newer copy of the bitmap of written chunks unread after a crash: no zeros for data a flush acknowledged (37, D54) | 3,511,564 | 19 s |
| `SliceLostWritten.cfg` | a write of a copy of that bitmap lost in the cache of the device, then a crash: the same (37, D57) | 2,389,324 | 16 s |
| `SliceOldWritten.cfg` | the same after two crashes, with no flush from above: not the new data, then zeros (D54) | 8,616,756 | 66 s |
| `SliceNoWritten.cfg` | both copies of that bitmap unread at one resume, read at the next: the table opens only once one reads (D54) | 5,086,603 | 36 s |
| `SliceTornLostLogNew.cfg` | a chunk never written, a copy of the bitmap torn by a crash or the next change of its block, the write of a copy of the log lost (an outside review, 80 to 82) | 5,188,766 | 29 s |
| `SliceTornLostLogOld.cfg` | the same, the chunk written before | 13,723,295 | 63 s |
| `SliceTornLostLeadNew.cfg` | a chunk never written, a copy of the bitmap torn, the write of a leading copy lost (80) | 3,225,133 | 17 s |
| `SliceTornLostLeadOld.cfg` | the same, the chunk written before | 9,772,283 | 48 s |
| `SliceTornLostBitmapNew.cfg` | a chunk never written, a copy of the bitmap torn, the write of a copy of the bitmap lost (81, D57) | 5,302,740 | 31 s |
| `SliceTornLostBitmapOld.cfg` | the same, the chunk written before | 15,859,670 | 87 s |
| `SliceTornLostBitmapThreeNew.cfg` | the same with three writes or discards, a chunk never written | 55,078,426 | 172 s |
| `SliceTornLostBitmapThreeOld.cfg` | the same, the chunk written before | 159,885,992 | 561 s |
| `SliceTornRefusedNew.cfg` | a chunk never written, a copy of the bitmap torn, a flush refused at a sync or at a resume, with what it drops (82) | 6,661,982 | 40 s |
| `SliceTornRefusedOld.cfg` | the same, the chunk written before | 25,484,138 | 126 s |
| `SliceTornUnreadNew.cfg` | a chunk never written, a copy of the bitmap torn, a copy unread at a resume | 10,689,084 | 61 s |
| `SliceTornUnreadOld.cfg` | the same, the chunk written before | 28,561,050 | 162 s |
| `SliceLostTwoCrashesNew.cfg` | a chunk never written, one write of data or of a copy lost, two crashes (the case of an outside review of 2026-12-13) | 21,770,252 | 100 s |
| `SliceLostTwoCrashesOld.cfg` | the same, the chunk written before | 43,102,713 | 187 s |
| `SliceLostTwoCrashesNewNoFlush.cfg` | the first of them with no flush from above | 4,967,932 | 36 s |
| `SliceDiscardLost.cfg` | a discard, writes, one write of data lost, two crashes (49) | 218,337,773 | 793 s |
| `SliceDroppedCrash.cfg` | a refused flush that drops the data or the parity, then a crash (60) | 7,742,641 | 35 s |
| `SliceDroppedTwoCrashes.cfg` | a refused flush that drops any write, two crashes | 67,107,603 | 282 s |
| `SliceUnreadLost.cfg` | a write of data lost, a crash, a copy of a bitmap unread | 20,967,716 | 90 s |
| `SliceStaleEntries.cfg` | a first write back cut by a crash, zeros read, then one copy of the bitmap torn and the other unread (77) | simulated: 200,000 behaviours to depth 300 | 85 s |
| `SliceLostLog.cfg` | a write of the first copy of the log lost, a crash before the second, then damage: the old data not rebuilt (D55) | 211,370 | 6 s |
| `SliceOneLog.cfg` | the newer copy of the log unread after a crash, then damage: the same (D55) | 206,271 | 6 s |
| `SliceLostUnreadLog.cfg` | a write of either copy of the log lost and either unread at a resume, two crashes, then damage: the same (87, D55) | simulated: 200,000 behaviours to depth 300 | 65 s |
| `SliceTwoLostNew.cfg` | a chunk never written, two writes of one write back lost, of the data and its copies, a crash: no wrong data, the copy lost stale by the table (76, D59; a known fault until then) | 11,149,234 | 47 s |
| `SliceTwoLostOld.cfg` | the same, the chunk written before | 19,017,037 | 72 s |
| `SliceTornEntriesNew.cfg` | the same as `SliceTwoLostNew.cfg`, with a crash that may tear a write of a copy of the entries by sectors, a later one for a neighbour among them: no wrong data, as the sector of X has its own generation (101, D59) | 19,826,748 | 59 s |
| `SliceTornEntriesOld.cfg` | the same, the chunk written before | 30,797,038 | 83 s |
| `SliceTornCrashesNew.cfg` | `SliceNew.cfg` with crashes that may tear a write of a copy of the entries by sectors: no read fails, as the table gets the least generation of the sectors (D59) | 150,115,823 | 592 s |
| `SliceTornCrashesOld.cfg` | the same, the chunk written before | 300,556,526 | 1085 s |
| `SliceTornEntriesOne.cfg` | one write of data or of a copy lost, two crashes that may tear a write of a copy of the entries; of no wrong data only | 113,649,330 | 447 s |
| `SliceMisdirectedOld.cfg` | two writes, a crash, any write lost and landing on any other place, misdirected, a block of the bitmap of written chunks telling its place; of no wrong data only (2026-12-22) | 110,368,554 | 355 s |
| `SliceMisdirectedNew.cfg` | the same, a chunk never written, a block of that bitmap not telling its place among the six | 58,939,108 | 171 s |
| `SliceMisdirectedBitmaps.cfg` | two writes, two crashes, a write of a block of a bitmap lost and landing on another, the data or the parity | 371,006,128 | 1479 s |
| `SliceLieLast.cfg` | two writes, a restart of the host and a crash, the last flush of a sync or the one after the writes of a resume lying, one fault of its batch (2026-12-22) | 10,015,636 | 52 s |
| `SliceLieOpen.cfg` | a restart of the host, the flush of the resume lying, a settle, a crash (97, D61; a known fault until then) | 10,322,093 | 69 s |
| `SliceLieOpenThree.cfg` | the same with three writes, the first acknowledged: a write back over a chunk with two CRCs in force settles it first (97, 109, D61) | 152,453,729 | 700 s |
| `SliceAckedLostTrail.cfg` | the trailing copy lost in a write back, the flush after it acknowledged, a rewrite cut by a crash: the leading copy has the CRC in force before too (83, D61; a known fault until then) | 1,816,756 | 13 s |
| `SliceAckedLostLead.cfg` | the leading copy lost, a crash before the sync: the trailing copy has the new CRC before the data goes (92, D61; a known fault until then) | 1,816,756 | 13 s |
| `SliceAckedLostLeadNew.cfg` | zeros acknowledged by a discard, the leading copy of the first write back after it lost, crashes (93, D61; a known fault until then) | 6,841,910 | 39 s |
| `SliceAckedLostOld.cfg` | one lost write of either copy of the entries, two crashes and a restart of the host, the chunk written before: what a flush acknowledged reads (83, 92, D61) | 126,927,793 | 826 s |
| `SliceAckedLostNew.cfg` | the same, a chunk never written (93, D61) | 44,710,949 | 314 s |
| `SliceRestartLost.cfg` | a write of the data or a copy lost and kept in the cache of the device, a restart of the host, a crash: a read waits for the settle (94, D61; a known fault until then) | 30,224,212 | 188 s |
| `SliceMisdirectedLead.cfg` | a write of the bitmap of written chunks lost lands on the leading copy of a first write back after a discard, a crash (93 by a misdirected write, D61; a known fault until then) | 8,421,822 | 36 s |
| `SliceMisdirectedTrail.cfg` | a write of the log lost lands on the trailing copy after the ack, a rewrite cut (83 by a misdirected write, D61; a known fault until then) | 5,770,194 | 28 s |
| `SliceStrandedCrash.cfg` | one write of the data lost, two crashes: with one CRC in force the data or the parity passes it (91 by a discard, 103, 104, D61) | 13,491,945 | 56 s |
| `SliceStrandedRestart.cfg` | one write of the data lost, a restart of the host and a crash: the same (102, 104, D61) | 10,255,105 | 62 s |
| `SliceFuaRefusedOld.cfg` | a flush of an emulated FUA refused, of a write of the chunk or of another, dropping any of the cache; a crash (112) | 7,704,935 | 66 s |
| `SliceFuaRefusedNew.cfg` | the same, a chunk never written (112) | 4,021,739 | 42 s |
| `SliceFuaCancel.cfg` | a copy of the bitmap of written chunks unread, the flush of an emulated FUA of its cancel refused, two crashes | 16,921,727 | 191 s |
| `SliceFuaLie.cfg` | a flush of an emulated FUA lying after a write of the data in place, of the log or of a cancel, two crashes: the next one makes it good | 3,782,446 | 44 s |
| `SliceFuaLiePair.cfg` | the same after the pair, a crash; of no wrong data only (114) | 1,838,798 | 20 s |
| `SliceCacheLostOld.cfg` | the cache lost with nothing told, two writes or discards, a crash: no wrong data, as the publication is read back (115, D63) | 10,304,712 | 87 s |
| `SliceCacheLostNew.cfg` | the same, a chunk never written (115, D63) | 5,638,759 | 65 s |
| `SliceCacheLostTwice.cfg` | the same, the cache lost twice: published again once, then the sync fails (117, D63) | 33,118,582 | 304 s |

The model of the copies of the metadata, `model/Copies.tla`, two chunks in one metadata block, with D61, the fix of 111 and D62, run on
2026-12-23, but for `CopiesNew.cfg`, which is of before D62: it refuses nothing, and where nothing is refused the others have the states of before. The pair of copies written at once, with the mark and the generations, made it many times
larger than it was. TLC gave the same states on the model of 2026-12-19. On this one it ran `CopiesNew.cfg` alone, for which tlx ran out of
the 32 GB of RAM of this host: with the two values taken for one another (`Symmetry`, sound as long as `NoTie` holds, checked with it), so
its count is of about half the states, and with `--checker tlc --memory 12g` (16g since the queue, which tells the checker three quarters):


| Configuration | What | Distinct states | tlx |
| ------------- | ---- | --------------- | --- |
| `CopiesTwo.cfg` | both chunks written before, three writes or discards, a restart of the host and a crash | 170,907,798 | 2798 s |
| `CopiesNew.cfg` | one of them never written, three writes or discards, a restart of the host and two crashes | 384,069,445, with symmetry | 98 min, by TLC |
| `CopiesFails.cfg` | two requests refused, of the write backs and the flushes before the copies, a crash | 55,632,946 | 1043 s |
| `CopiesRestart.cfg` | the same with a restart of the host too | 332,008,752 | 3444 s |
| `CopiesOpening.cfg` | two writes or discards, a restart of the host, a crash, two flushes of a resume refused, which may drop some of one write | 33,301,193 | 764 s |
| `CopiesRefused.cfg` | any one request refused, a refused flush dropping a write of the block or not, two crashes; of no wrong data only | 60,803,922 | 1080 s |
| `CopiesLastFlush.cfg` | two flushes refused, the last of a sync among them, each dropping a write of data or of a copy, a reload, no crash: the pin marks stay until a last flush succeeds (D52); of no wrong data only | 3,175,819 | 31 s |
| `CopiesUnread.cfg` | a copy of the block that stops reading, twice, a crash | 11,374,686 | 134 s |
| `CopiesDamage.cfg` | damage to the data or an entry, any one request refused, a crash; of no wrong data only | 72,957,756 | 943 s |
| `CopiesLost.cfg` | a write lost, two crashes, no discard and no flush from above; of no wrong data only | 6,186,722 | 83 s |
| `CopiesLostDiscard.cfg` | a write lost beside discards, no crash and no flush from above; of no wrong data only | 648,910 | 7 s |
| `CopiesOldEntries.cfg` | a crash before the entries of a chunk discarded are zeroed, its next data lost: the data discarded does not read again (D51) | 308,344 | 5 s |
| `CopiesOneCopy.cfg` | a write of the trailing copy refused, the next write back cut by a crash: a copy of the CRC still accepts the data (46, D54) | 761,267 | 16 s |
| `CopiesLostAck.cfg` | a write of data or of a copy lost, flushes from above, two crashes (36, D54) | 27,565,151 | 366 s |
| `CopiesLostNew.cfg` | a chunk never written, the same (the case of an outside review of 2026-12-13, D54) | 16,502,485 | 316 s |
| `CopiesMisdirectedData.cfg` | as `CopiesLostAck.cfg`, the write lost landing on the data of the other chunk or on a copy, misdirected (2026-12-22) | 65,622,016 | 1096 s |
| `CopiesMisdirectedLead.cfg` | a write of the trailing copy lost lands on the leading one: the same block, or an older one the table or the other copy tells (99, D61; a known fault until then) | 9,391,125 | 124 s |
| `CopiesMisdirectedTrail.cfg` | the same, a write of the leading copy landing on the trailing one | 9,391,125 | 120 s |
| `CopiesRefusedCopy.cfg` | a crash, then a write of one copy of the block refused: no read fails (D61; a known fault until then) | 2,760,607 | 53 s |
| `CopiesRefusedBoth.cfg` | two writes of copies of the block refused, of one pair or of two, a crash (D61; a known fault until then) | 9,847,684 | 289 s |
| `CopiesUnreadLead.cfg` | a crash, the leading copy then unread, a write back cut by a crash (D61; a known fault until then) | 12,549,991 | 277 s |
| `CopiesLostCopy.cfg` | the write of one copy of the block lost, flushes from above, two crashes (83, 92, D61) | 25,635,261 | 563 s |
| `CopiesShutDamage.cfg` | a crash amid a write back, a table shut that reads, a restart of the host, damage to the data: the old data not rebuilt after the new was read (105) | 120,676 | 3 s |
| `CopiesLostFails.cfg` | a write of the data lost and a flush refused: the chunk stays fresh, so the CRC before accepts nothing (D51, D52) | 4,807 | under 1 s |
| `CopiesFuaRefusedNew.cfg` | a flush of an emulated FUA refused, of the block or of another, or the last one of a sync, dropping either copy or both, one chunk never written; a crash (112, 113, 116) | 18,746,136 | 370 s |
| `CopiesFuaRefusedOld.cfg` | the same, both chunks written before (112, 113, 116) | 20,002,248 | 416 s |
| `CopiesReload.cfg` | any flush of a sync or of a suspend refused, dropping either copy or both, the next table takes over, a crash: a chunk nobody wrote keeps its CRC (116) | 5,884,575 | 86 s |
| `CopiesZeroRefused.cfg` | the last flush of a sync refused, dropping the block it zeroed entries in, a crash: the neighbours keep their CRC (116) | 3,068,270 | 51 s |

The model of the bitmaps, `model/Bitmaps.tla`, one block of either bitmap with the bits of two chunks or two stripes, takes
three minutes at most on each (run again on 2026-12-23, with D54, D55, D57 with `Copies = 3`, D63, and a lost write kept in the cache); TLC gave the same states on the model of
2026-12-17, and is not run on that of D54 yet:

| Configuration | What | Distinct states | tlx |
| ------------- | ---- | --------------- | --- |
| `BitmapsWritten.cfg` | the bitmap of written chunks: four writes or discards, two crashes | 470,300 | 6 s |
| `BitmapsWrittenFails.cfg` | three writes or discards, two crashes, any two requests refused, a refused flush dropping nothing | 2,967,392 | 77 s |
| `BitmapsRestart.cfg` | the same with a restart of the host in place of one crash | 7,206,086 | 144 s |
| `BitmapsWrittenOpening.cfg` | three writes or discards, a restart of the host, a crash, two flushes of a resume refused, which may drop copies of the block | 1,046,119 | 21 s |
| `BitmapsLog.cfg` | the log: four writes, two crashes | 115,767 | 2 s |
| `BitmapsLogFails.cfg` | three writes, two crashes, any two requests refused, a refused flush dropping copies of the block or not | 1,668,364 | 11 s |
| `BitmapsLogRestart.cfg` | three writes, a restart of the host and two crashes | 172,589 | 1 s |
| `BitmapsLogOpening.cfg` | three writes, a restart of the host, a crash, two flushes of a resume refused, which may drop copies of the block | 220,569 | 2 s |
| `BitmapsDroppedWritten.cfg` | the last flush of a sync refused and the second copy of the bitmap of written chunks dropped with it, then a crash tears the first (51, D54) | 42,909 | 2 s |
| `BitmapsCacheLost.cfg` | the cache lost with nothing told, twice at most, a crash: the block is published again once, as one place is read back, then the sync fails (115, 117, D63) | 141,756 | 1 s |
| `BitmapsTornWritten.cfg` | the write of a copy of that bitmap lost, then a crash tears the copies of the next publication (D57) | 38,650 | 1 s |
| `BitmapsWrittenUnread.cfg` | the bitmap of written chunks: three writes or discards, two crashes, a copy unread at a resume (37, 77) | 883,392 | 10 s |
| `BitmapsWrittenUnreadFails.cfg` | the same and one request refused (79) | 5,912,284 | 100 s |
| `BitmapsWrittenUnreadThree.cfg` | the same with four writes or discards and three crashes | 6,883,031 | 105 s |
| `BitmapsLogTorn.cfg` | the log: the write of the trailing copy lost, then a crash tears the leading one at the next change of the block (D55) | 58,818 | under 1 s |
| `BitmapsLogUnread.cfg` | the log: a crash tears a copy, the other unread at the resume (52, D55) | 62,187 | under 1 s |
| `BitmapsLogUnreadTwice.cfg` | the log: three writes, two crashes, a copy unread at two resumes (D55) | 331,296 | 2 s |
| `BitmapsLogUnreadLost.cfg` | the log: three writes, two crashes, a copy unread and a write lost (87, D55) | 1,009,256 | 5 s |
| `BitmapsLogLostRefused.cfg` | the log: three writes, two crashes, a write lost and one request refused (88, D55) | 2,588,657 | 14 s |
| `BitmapsWrittenUnreadLost.cfg` | the bitmap of written chunks: three writes or discards, two crashes, a copy unread and a write lost: the cancel in two writes with FUA (D58; a known fault until then) | 6,922,063 | 67 s |
| `BitmapsWrittenUnreadRestart.cfg` | the same with a restart of the host in place of a crash: a mark T read at the next resume written again (D58) | 15,004,164 | 173 s |
| `BitmapsMisdirected.cfg` | as `BitmapsTornWritten.cfg`, the copy lost landing on another, misdirected, its place not told (2026-12-22) | 169,068 | 2 s |
| `BitmapsLogMisdirected.cfg` | as `BitmapsLogUnreadLost.cfg`, the copy lost landing on the other (2026-12-22) | 1,528,059 | 7 s |

The model of the sync, `model/Sync.tla`, a stripe of 2 + 1 through the passes of the worker and its syncs, one member deferred
at most (`Defers = TRUE`, but in `SyncLostRestart.cfg`, as with the only parity deferred a lost write is beyond the protection, and in
`SyncParityDropped.cfg`, to keep it small), with D61 to D64 and D66, run whole on 2026-12-23: with the bits and the table in one block it has fewer states than before. TLC gave the same states on the
model of 2026-12-19, and is not run on that of D54 and later yet:


| Configuration | What | Distinct states | tlx |
| ------------- | ---- | --------------- | --- |
| `SyncOrder.cfg` | both members written before, three writes or discards, a restart of the host and a crash | 70,315,411 | 572 s |
| `SyncNew.cfg` | one of them never written, three writes or discards, two crashes | 4,872,509 | 98 s |
| `SyncFails.cfg` | two writes or discards, a crash, any two refused of the writes of data and the flushes but the last of a sync | 18,371,904 | 357 s |
| `SyncRestart.cfg` | the same with a restart of the host too | 63,551,344 | 513 s |
| `SyncOpening.cfg` | two writes or discards, a restart of the host, a crash, two flushes of a resume refused, each of which may drop a write | 8,283,311 | 478 s |
| `SyncDamage.cfg` | damage to the data of a member, two writes or discards, a crash; of no wrong data only | 2,834,028 | 39 s |
| `SyncSame.cfg` | every write of the value there before, two of them refused: the status a flush completes with | 85,032 | 6 s |
| `SyncRewrites.cfg` | the same, with a write over an entry that failed too, no flush from above | 1,458,702 | 40 s |
| `SyncLost.cfg` | three writes, one write of data or parity lost, no discard and no crash; of the data acknowledged only | 5,439,400 | 44 s |
| `SyncLostMember.cfg` | a write of a member lost, deferred or not, a discard of another before the sync: the new data rebuilt (D51) | 362,453 | 9 s |
| `SyncSameChange.cfg` | a write of a member lost, another damaged, both changed by the same difference: the old data not rebuilt (D51) | 89,936 | 3 s |
| `SyncDropped.cfg` | a flush refused and the parity dropped with it, then a member damaged: the old data not rebuilt (D51) | 1,022,452 | 24 s |
| `SyncLastFlush.cfg` | two writes or discards, a crash, any two refused of the flushes of a sync, the last among them (D52) | 8,434,988 | 218 s |
| `SyncOverFailed.cfg` | a write back refused, and a write from above over its entry before the pass ends: the flush completes with an error (54) | 326,448 | 17 s |
| `SyncDroppedData.cfg` | a flush amid a pass refused and the data dropped with it, then a crash: the kept entry written again before the flush from above is acknowledged (53, D56) | 2,055,198 | 46 s |
| `SyncDroppedParity.cfg` | a flush refused and the parity dropped with it: the kept parity written again before the bit of the stripe is cleared (53, D56) | 234,762 | 13 s |
| `SyncParityDropped.cfg` | a write back of the data refused though the drive took it into its cache, then a flush that drops it: no parity is computed from it before a sync (120, D66); two writes, no crash | 467,643 | 16 s |
| `SyncDroppedAll.cfg` | a flush refused that drops any of the cache, the data with its parity among it, then a crash (74, D56) | 2,151,742 | 39 s |
| `SyncDroppedTwice.cfg` | the same with two flushes refused (D56) | 6,168,892 | 82 s |
| `SyncFailsDropped.cfg` | any two refused of the writes of the data and the flushes, as by a dying drive, each flush dropping any of the cache; two writes or discards, a crash (D56, D66) | 6,474,536 | 124 s |
| `SyncLetGo.cfg` | the same, the kept entries let go as after the third refusal in a row; of no wrong data only (D56) | 9,734,095 | 231 s |
| `SyncLetGoParity.cfg` | two flushes refused, each dropping the parity, the kept entries let go: the stripe stays in the log until its resync (D56) | 4,989,704 | 289 s |
| `SyncMisdirected.cfg` | two writes or discards, a crash, a write of data or parity lost and landing on another member or the parity, misdirected; of no wrong data and the status only (2026-12-22) | 2,812,932 | 20 s |
| `SyncLieLast.cfg` | three writes or discards, a crash, the last flush of a sync lying, one fault of its batch (2026-12-22) | 4,801,293 | 74 s |
| `SyncLieOpen.cfg` | a restart of the host, the flush of the resume lying, a write back or a settle, a crash (97, D61; a known fault until then) | 13,806,778 | 123 s |
| `SyncLostFails.cfg` | a write of the data lost and a flush refused: the member stays fresh (D51, D52) | 23,116 | 1 s |
| `SyncLostRestart.cfg` | a restart of the host, a write of the data lost, that of the settle among them, a crash: the flush of the resume (D50, 110) | 95,032 | 3 s |
| `SyncFuaRefused.cfg` | a flush of an emulated FUA refused, of the stripe or of another, dropping any of the cache; a crash (112) | 2,453,256 | 42 s |
| `SyncFuaRefusedNew.cfg` | the same with discards and a member never written (112) | 984,919 | 18 s |
| `SyncCacheLost.cfg` | the cache lost with nothing told, two writes or discards, a crash: no wrong data, as the publication is read back (115, D63) | 877,969 | 31 s |
| `SyncCacheLostTwice.cfg` | the same, the cache lost twice: published again once, then the sync fails (117, D63), and no data of before a discard (118, D64) | 2,057,480 | 35 s |
| `SyncLieTwice.cfg` | the last flush of a sync and the first of the next lie, two writes or discards, a crash: no data of before a discard (118, D64) | 896,891 | 33 s |

The model of the change of the table, `model/Table.tla`, the steps of `model/Sync.tla` with a suspend and what follows it, one
member deferred at most, with D61 to D66, run whole on 2026-12-23. TLC gave the same states on the model of 2026-12-19, and is not run on that
of D54 and later yet:


| Configuration | What | Distinct states | tlx |
| ------------- | ---- | --------------- | --- |
| `TableClean.cfg` | two suspends, each with a resume, a reload or a removal after it; two writes or discards, a crash | 1,993,370 | 44 s |
| `TableFails.cfg` | a suspend, then a reload or a removal; two writes or discards, a crash, any two refused of the writes of data and the flushes | 35,452,539 | 635 s |
| `TableResumes.cfg` | a suspend, then the same table resumed; two writes or discards, a crash, any two refused of the writes of data and the flushes | 31,939,416 | 398 s |
| `TableRestart.cfg` | a suspend with any of the three after it; two writes or discards, a restart of the host and a crash | 4,201,227 | 101 s |
| `TableOpening.cfg` | two suspends with any of the three after each; a write or discard, a restart of the host, a crash, two flushes of a resume refused, each of which may drop a write | 470,628 | 12 s |
| `TableForgotten.cfg` | the sync of a suspend refused and a write dropped with it, then a resume, a reload or a removal; two writes or discards, no crash: the pin marks handed over (D52) | 2,145,468 | 40 s |
| `TableHandedOver.cfg` | a write back or a flush of a suspend refused, the flush dropping any of the cache, then the same table resumed or a reload; two writes or discards, a crash: what failed and what was dropped goes on in RAM (75, D65) | 12,100,713 | 340 s |
| `TableReadOnly.cfg` | the same with a table read only between the old one and the next; a write or discard, two changes of the table, a crash (D53, D65) | 304,649 | 18 s |
| `TableShut.cfg` | one of these refused at a suspend, then the flush of the resume of the next table, which is shut, and a table after it; a write or discard, no crash (D50, D65) | 321,464 | 23 s |
| `TableThreeRefused.cfg` | up to three of the write backs and the flushes of a suspend refused, as by a dying drive, each flush dropping any of the cache, then a reload; two writes, no member deferred, no crash (D65, D66); with two it found 120 | 5,153,637 | 169 s |
| `TableDropped.cfg` | the same with damage after it, a resume or a reload; a write or discard | 33,415 | 4 s |
| `TableLastFlush.cfg` | two flushes refused, as by a dying drive, each of which may drop a write, then a resume or a reload; two writes or discards, no crash (D52) | 8,813,554 | 526 s |
| `TableFuaRefused.cfg` | a flush of an emulated FUA refused, dropping any of the cache, then a suspend with a resume, a reload or a removal; no crash (112) | 520,482 | 35 s |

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
| `KnownLetGo.cfg` | two flushes refused, each dropping any of the cache, the kept entries let go as after the third in a row: data a later flush from above acknowledges is lost, a read of it failing (D56, a limit) | AckedGiven |
| `KnownSyncLieSilent.cfg` | the flush before the ack lies, a crash drops the bit of a member written for the first time: zeros for data a flush acknowledged (96) | NoSilent |
| `KnownSyncLieData.cfg` | the first flush of a sync lies, a crash keeps the bit and drops the data: a read fails | Given |
| `KnownSyncCacheLost.cfg` | the cache lost with nothing told before the first flush of a sync, in the stripe: data the sync acknowledges is nowhere (115) | AckedGiven |

The last four rows are of the model of the sync, the others of the slice and of `model/SliceImage.tla`; the copies have none left.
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

A misdirected write lands only on a place of the model it is in, as the others are in none. A copy of the entries of the slice is written whole unless `TornEntries`, which lets a crash tear it at the border of the sector of X, the generations of D59 being in every sector; the slice writes a block of a bitmap whole or not at all, and leaves out a lost write of the parity, the CRCs of the
parity, failed writes other than a flush, and unread metadata blocks; the last two are in the model of the copies. That
leaves out the parity and the bitmaps themselves, a write back of a part of a chunk, and the tombstone, which counts as
zeros there. The model of the bitmaps has the torn blocks and the refused writes of both bitmaps; it leaves out a table
read only, which the slice has, and a bitmap taken over by the next table (D27), which the model of the change of the table has. The model of the sync has one stripe with both its
members, one of them deferred at most (D = m = 1, without the guard of a group after an error), and leaves out the tombstone
and the copies of the bitmaps; a last flush of a sync that fails is in the slice, and in the models of the sync and of the copies since D52.

Each of the 190 mutations of `model/MUTATIONS` gives the violation it expects, in about 49 minutes of checking for
all of them with tlx, most on one worker to three beside other checks (2955 s added up on 2026-12-23, with D67); 5 take more than a minute, the longest six. Two of the sync, `sync-no-barrier` and `sync-without-the-second-flush`,
break two invariants at one depth: with more than one worker tlx may name `CrcKept` first, and `tools/tlc.py` then says MISSED; with
`--workers 1` it names the one expected.

After a change of a model a quick look comes first, since 2026-12-23. `--limit SECONDS` stops each configuration, or each mutation with
`--mutations`, or both with `--all`, after so long. A search breadth first finds the shortest way to what breaks: of the 190 mutations 171 were caught that day
within half a minute and 185 within one, the known faults within 40 s. The five models of K10h with their mutations, 306 runs then, took 39
minutes so through the queue below; whole they take more than five hours, by the times of each. What has not broken by then has not passed:
the tool says how far it came, and its exit code is 2, as for a run stopped over its memory; the other 5 mutations take up to six minutes.
So before a commit the rest is run whole, with `--left`: what has come out as it should is not run again, what broke is.

The runs go through one queue, planned by what each took the last time: the core-seconds and the most RAM, which the tool measures of every
run and keeps with its result, on this host only. Those that need over half of the memory go first, then the longest. Each gets as large a share
of the cores as it needs of the memory, as a run on fewer would hold its part of it for hours while cores stand idle, and no fewer than have it
done by the time the whole queue could be. While a large one waits for room, only those start that are done by then or fit beside it. What other
programs use, and another `tools/tlc.py`, is not free, nor is what `--spare` leaves. A run that needs more RAM than it was given goes back with
twice that; `--workers` and `--memory` set them by hand. With `--limit` a run gets the cores that have it done in that time, three at most.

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
