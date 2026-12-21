#!/usr/bin/env python3
"""A farm of development VMs that runs the tests, each session of pytest on the next free VM.

The VMs are copies of the development VM of deploy/vm.sh, on this host and on others over SSH, each driven by
deploy/vm.sh with its own directory, port and test disk. A run takes a snapshot of the working tree, boots every
VM afresh, builds the driver in each for the ordinary or the smallest pools, and hands out the tests, the longest
known first: a long test alone, short ones of a file together in one session. The time, outcome, output and kernel
log of each test are kept apart, and a hang or a lost VM resets that VM and the run goes on. mutate runs the tests
on mutants of the snapshot, each with a patch applied, the positive controls of the tests. trace runs the tests of
parity with the trace of the protocol and checks each trace against the model on this host with tools/tlc.py (D40).
--keep leaves the VMs running at the end, and --reuse takes such VMs as they are, with lockdep still on, instead of
booting them again: the driver is still built afresh, but lockdep at the end is then not that of a fresh boot.
See docs/en/DEPLOY.md.

    deploy/farm.py setup                  # copy the image of the development VM to every host
    deploy/farm.py run [-p POOLS] [-m EXPR] [--failed] [--keep] [--reuse] [TESTS...]
    deploy/farm.py mutate [-p POOLS] [-m EXPR] [--keep] [--reuse] PATCHES... [-t TESTS...]
    deploy/farm.py trace [-p POOLS] [-m EXPR] [--patch PATCH] [--keep] [--reuse] [TESTS...]
    deploy/farm.py stop                   # shut every VM of the farm down
"""

import argparse
import concurrent.futures
import datetime
import getpass
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
FARM_DIR = Path(os.environ.get("CORRDM_FARM_DIR", Path.home() / "vms" / "corrdm-farm"))
# Where the farm lives on a remote host, under its home.
REMOTE_FARM_DIR = "vms/corrdm-farm"
# The hosts are this machine's own, so their list stays out of git (.gitignore).
HOSTS_FILE = Path(os.environ.get("CORRDM_FARM_HOSTS", REPO_DIR / "farm.hosts"))
DURATIONS_FILE = FARM_DIR / "durations.json"
FIRST_PORT = 2231
POOLS = ("ordinary", "smallest")
# The parts of the tree deploy/vm.sh syncs into the VM, and what it leaves out.
TREE_PARTS = ("Makefile", "src", "tools", "tests", "benchmarks", "deploy")
TREE_EXCLUDES = (".*", "*.o", "*.ko", "*.mod", "*.mod.c", "*.cmd", "modules.order", "Module.symvers",
                 "__pycache__", "results", "figures", "vdb", "dcorrsetup")
# A test overrunning SLOW_TEST_SECONDS (tests/harness.py) declares a hang itself; these are the limits beyond it.
TEST_TIMEOUT = 900
HOST_SLACK = 60
COMMAND_TIMEOUT = 600
KERNEL_LOG_TIMEOUT = 30
SERIAL_TAIL_BYTES = 256 * 1024
# The time of a test never run before, for the order of the queue: such a test goes early, as it may be long.
UNKNOWN_SECONDS = 60
HANG_EXIT = 3
# pytest.exit, as when tests/conftest.py refuses a VM with lockdep off: the VM is at fault, not the tests.
REFUSED_EXIT = 2
REFUSALS_IN_A_ROW = 2
# Tests that took less than this go together in one pytest session, by file, up to this much in all.
BATCH_SECONDS = 30
REPORT_END = "dcorr-farm-report-end"
FARM_MARK = "dcorr-farm: start "
OK_OUTCOMES = ("passed", "skipped")
# How long a VM with nothing to take waits before it looks again.
IDLE_SECONDS = 5
# The outcome of the tests of a mutant that does not build or load.
UNBUILT = "unbuilt"
# No tree copied into the VM since it booted.
UNSYNCED = object()
# The tests trace runs by default, those of the protocol of parity and of the log, and how many traces it checks at
# once, each with its share of the cores of this host for the projections it checks at once, a checker of one worker
# each: a trace of a test that touches hundreds of stripes took ten minutes one projection at a time.
TRACE_TESTS = ("test_parity.py", "test_defer.py", "test_log.py", "test_rebuild.py")
# Those whose traces it checks on the bitmaps and the copies of the metadata alone: their stripes are too wide for the
# model of parity.
TRACE_COPY_TESTS = ("test_bitmap.py", "test_lower_errors.py", "test_metadata.py", "test_crash.py", "test_discard.py",
                    "test_corruption.py")
TRACE_CHECKS = 4
TRACE_JOBS = max(1, (os.cpu_count() or 1) // TRACE_CHECKS)
# The outcome of a test that passed but whose trace the model refuses.
REFUSED = "refused"
TRACE_FILE_MARK = "dcorr-farm-trace "


def now():
    return datetime.datetime.now().strftime("%H:%M:%S")


@dataclass
class Host:
    """A machine that runs VMs of the farm: this one, or one reached over SSH."""
    destination: str
    vms: int
    cpus: str
    memory: str
    ssh_options: list = field(default_factory=list)
    farm: str = ""

    @property
    def local(self):
        return self.destination == "local"

    @property
    def label(self):
        return "local" if self.local else self.destination.split("@")[-1]

    def ssh(self, *options):
        return ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4",
                *options, *self.ssh_options, self.destination]

    def run(self, argv, timeout=COMMAND_TIMEOUT, stdout=subprocess.PIPE):
        """Runs argv on the host; returns (exit code, output), 124 when it overruns, as timeout(1) does."""
        if not self.local:
            argv = [*self.ssh(), "--", shlex.join(argv)]
        try:
            done = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.STDOUT,
                                  text=True, errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired as expired:
            output = expired.stdout or ""
            return 124, output if isinstance(output, str) else output.decode(errors="replace")
        return done.returncode, done.stdout or ""

    def check(self, argv, timeout=COMMAND_TIMEOUT):
        code, output = self.run(argv, timeout)
        if code != 0:
            raise RuntimeError(f"{self.label}: {shlex.join(argv)} failed with {code}:\n{output}")
        return output

    def rsync_to(self, sources, target, *options):
        """Copies sources to target on the host, deleting what is not in them."""
        if self.local:
            command = ["rsync", "-a", "--delete", *options, *map(str, sources), target]
        else:
            ssh = shlex.join(["ssh", "-o", "BatchMode=yes", *self.ssh_options])
            command = ["rsync", "-a", "--delete", "-e", ssh, *options, *map(str, sources),
                       f"{self.destination}:{target}"]
        subprocess.run(command, check=True)


def read_hosts():
    """The hosts of the farm, from farm.hosts in the repository: a line per host, DESTINATION VMS CPUS MEMORY [SSH OPTIONS]."""
    if not HOSTS_FILE.exists():
        sys.exit(f"error: no {HOSTS_FILE}; write a line per host there, DESTINATION VMS CPUS MEMORY [SSH OPTIONS],\n"
                 f"as: local 3 4 6G, or: user@host 3 4 6G -i ~/.ssh/key")
    hosts = []
    for line in HOSTS_FILE.read_text().splitlines():
        words = shlex.split(line, comments=True)
        if not words:
            continue
        destination, vms, cpus, memory, *options = words
        host = Host(destination, int(vms), cpus, memory, [os.path.expanduser(option) for option in options])
        if host.local:
            host.farm = str(FARM_DIR)
        else:
            host.farm = host.check(["sh", "-c", f'echo "$HOME/{REMOTE_FARM_DIR}"']).strip()
        hosts.append(host)
    return hosts


@dataclass
class Vm:
    host: Host
    index: int
    # What the driver loaded was built from: the pools, and the mutant or None for the snapshot of the tree.
    pool: str = ""
    mutation: str = None
    # The tree copied into the VM, a mutant or None, or UNSYNCED.
    synced: object = UNSYNCED
    # The pools and the mutant the VM works on or builds, so that the free VMs spread over them.
    target: tuple = None
    log: object = None
    alive: bool = True
    refusals: int = 0
    # Taken as it was left running, not booted by this run.
    reused: bool = False

    @property
    def name(self):
        return f"{self.host.label}/vm{self.index}"

    @property
    def key(self):
        return self.pool, self.mutation

    def tree(self, mutation=None):
        """The snapshot of the tree on the host of the VM, or a mutant of it."""
        return f"{self.host.farm}/tree" if mutation is None else f"{self.host.farm}/mutants/{mutation}"

    @property
    def directory(self):
        return f"{self.host.farm}/vm{self.index}"

    def environment(self):
        return [f"CORRDM_VM_DIR={self.directory}", f"CORRDM_SSH_PORT={FIRST_PORT + self.index}",
                f"CORRDM_TEST_DISK_DIR=/dev/shm/corrdm-farm/vm{self.index}", f"CORRDM_CPUS={self.host.cpus}",
                f"CORRDM_MEMORY={self.host.memory}", f"CORRDM_GUEST_USER={getpass.getuser()}",
                f"CORRDM_TEST_TIMEOUT={TEST_TIMEOUT}"]

    def vm_sh(self, *arguments, timeout=COMMAND_TIMEOUT, mutation=None):
        """Runs deploy/vm.sh of the snapshot of the tree, or of a mutant, for this VM; returns (exit code, output)."""
        argv = ["env", *self.environment(), f"{self.tree(mutation)}/deploy/vm.sh", *arguments]
        return self.host.run(argv, timeout)

    def note(self, text):
        self.log.write(f"== {now()} {text}\n")
        self.log.flush()

    def step(self, *arguments, timeout=COMMAND_TIMEOUT, mutation=None):
        """Runs a command of deploy/vm.sh, logging it; raises when it fails."""
        self.note("vm.sh " + shlex.join(arguments) + (f", mutant {mutation}" if mutation else ""))
        code, output = self.vm_sh(*arguments, timeout=timeout, mutation=mutation)
        self.log.write(output)
        self.log.flush()
        if code != 0:
            raise RuntimeError(f"{self.name}: vm.sh {shlex.join(arguments)} failed with {code}")
        return output

    def build(self, pool, mutation=None):
        """Builds and loads the driver for the pools, from the snapshot of the tree or a mutant of it, copied into the
        VM first unless it is there already."""
        if self.synced != mutation:
            self.step("sync", mutation=mutation)
            self.synced = mutation
        self.step("reinit", "--no-sync", *(["-s"] if pool == "smallest" else []))
        self.pool, self.mutation = pool, mutation

    def boot(self, pool, reuse=False):
        """Boots the VM afresh, or with reuse takes it as it is if it is running with lockdep on, copies the snapshot
        of the tree into it and builds the driver."""
        if reuse and self.lockdep_on():
            self.note("running with lockdep on: reused, not booted again")
            self.reused = True
        else:
            self.step("reset")
        self.synced = UNSYNCED
        self.build(pool)

    def recover(self):
        """Boots the VM afresh after a hang or a report, for the next test; marks it dead if that fails."""
        try:
            self.step("reset")
            self.build(self.pool, self.mutation)
        except RuntimeError as error:
            self.note(f"giving up on the VM: {error}")
            print(f"{now()} {self.name}: lost, see {self.log.name}", flush=True)
            self.alive = False

    def lockdep_on(self):
        code, output = self.vm_sh("ssh", "sudo grep debug_locks /proc/lockdep_stats", timeout=KERNEL_LOG_TIMEOUT)
        return code == 0 and output.split()[-1:] == ["1"]

    def serial_tail(self):
        code, output = self.host.run(["tail", "-c", str(SERIAL_TAIL_BYTES), f"{self.directory}/serial.log"],
                                     timeout=KERNEL_LOG_TIMEOUT)
        return output


def safe_name(test):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", test)[:150]


def trace_name(test):
    """The name of the file of the trace of a test, as the fixture protocol_trace of tests/conftest.py writes it."""
    return re.sub(r"[^\w.-]+", "_", test.replace("::", "__")) + ".ndjson"


def session_outcome(code):
    """What ended a session early, from its exit code: the test it was in gets this outcome."""
    return {HANG_EXIT: "hang", 124: "timeout", 255: "lost"}.get(code, "error")


def outcome_of(phases):
    """The outcome of a test from the reports of its phases, setup, call and teardown."""
    for phase in phases:
        if phase["outcome"] == "failed":
            return "failed" if phase["when"] == "call" else "error"
    if any(phase["outcome"] == "skipped" for phase in phases):
        return "skipped"
    return "passed"


def read_report(text):
    """The tests a session started, in order, each with the reports of its phases."""
    tests = {}
    for line in text.splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict) or "when" not in record or "test" not in record:
            continue
        if record["when"] == "start":
            tests[record["test"]] = []
        elif record["test"] in tests:
            tests[record["test"]].append(record)
    return tests


def split_kernel_log(text):
    """The kernel log of a session cut at the mark of the start of each test (FARM_MARK in tests/conftest.py)."""
    parts = {}
    test = None
    lines = []
    for line in text.splitlines(keepends=True):
        if FARM_MARK in line:
            if test is not None:
                parts[test] = "".join(lines)
                lines = []
            test = line.split(FARM_MARK, 1)[1].strip()
        lines.append(line)
    if test is not None:
        parts[test] = "".join(lines)
    elif lines:
        parts[None] = "".join(lines)
    return parts


class Run:
    """A run of the tests on the snapshot of the tree, on each of the pools chosen.

    Its queues of sessions go by key, the pools and the mutant, None here, see Mutate."""

    def __init__(self, hosts, arguments):
        self.hosts = hosts
        self.arguments = arguments
        self.stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.directory = FARM_DIR / "runs" / self.name()
        self.lock = threading.Lock()
        self.collected = threading.Event()
        self.queues = {key: [] for key in self.keys()}
        self.total = 0
        self.done = 0
        self.results = []
        self.durations = json.loads(DURATIONS_FILE.read_text()) if DURATIONS_FILE.exists() else {}
        self.vms = [Vm(host, index) for host in hosts for index in range(1, host.vms + 1)]
        self.collecting = False
        self.batches = 0
        self.collect_error = None

    def name(self):
        return self.stamp

    def keys(self):
        return [(pool, None) for pool in self.arguments.pools]

    # The snapshot of the tree: every VM tests the tree as it was at the start, while it changes on the host.
    def snapshot(self):
        tree = FARM_DIR / "tree"
        tree.mkdir(parents=True, exist_ok=True)
        excludes = [f"--exclude={pattern}" for pattern in TREE_EXCLUDES]
        Host("local", 0, "", "").rsync_to([REPO_DIR / part for part in TREE_PARTS], f"{tree}/", *excludes)
        for host in self.hosts:
            if not host.local:
                host.check(["mkdir", "-p", f"{host.farm}/tree"])
                host.rsync_to([tree / part for part in TREE_PARTS], f"{host.farm}/tree/")
        state = subprocess.run(["git", "-C", str(REPO_DIR), "log", "-1", "--format=%h %s"], capture_output=True,
                               text=True).stdout
        state += subprocess.run(["git", "-C", str(REPO_DIR), "status", "--short"], capture_output=True,
                                text=True).stdout
        (self.directory / "tree.txt").write_text(state)

    def prepare(self):
        """What a run needs on every host beyond the snapshot of the tree: nothing here, see Mutate."""

    def selection(self):
        """The marker expression of the tests a run takes at most."""
        return "not known_hang"

    def session_arguments(self, session):
        """What a session gives pytest beyond the report and the tests: nothing here, see Trace."""
        return []

    def after_session(self, vm, key, session):
        """What a run takes from the VM once a session ended, before its results: nothing here, see Trace."""

    def finish(self):
        """What a run waits for once every VM is done: nothing here, see Trace."""

    def estimate(self, pool, test):
        return self.durations.get(pool, {}).get(test, UNKNOWN_SECONDS)

    def collect(self, vm):
        """Lists the tests on the first VM ready, and queues them for each pool, the longest first."""
        if self.arguments.failed:
            tests = self.failed_before
        else:
            selection = self.selection() + (f" and ({self.arguments.m})" if self.arguments.m else "")
            arguments = ["run", "--collect-only", "-q", "-m", selection, *self.arguments.tests]
            code, output = vm.vm_sh(*arguments)
            found = [line for line in output.splitlines() if re.match(r"\S+\.py::", line)]
            if code != 0 or not found:
                raise RuntimeError(f"no tests collected (exit {code}):\n{output}")
            tests = {key: found for key in self.queues}
        with self.lock:
            for key in self.queues:
                self.queues[key] = self.jobs(key[0], tests.get(key, []))
            self.total = sum(len(tests.get(key, [])) for key in self.queues)
        print(f"{now()} {self.total} runs: {self.describe_queues()}", flush=True)

    def describe_queues(self):
        return ", ".join(f"{sum(map(len, queue))} on the {pool} pools in {len(queue)} sessions"
                         for (pool, _), queue in self.queues.items())

    def jobs(self, pool, tests):
        """The sessions of pytest for the tests: a test that took BATCH_SECONDS or more alone, the others of a file
        together up to that much, the longest sessions first."""
        jobs = []
        files = {}
        for test in tests:
            files.setdefault(test.split("::")[0], []).append(test)
        for group in files.values():
            batch, total = [], 0
            for test in group:
                seconds = self.estimate(pool, test)
                if seconds >= BATCH_SECONDS:
                    jobs.append([test])
                    continue
                if batch and total + seconds > BATCH_SECONDS:
                    jobs.append(batch)
                    batch, total = [], 0
                batch.append(test)
                total += seconds
            if batch:
                jobs.append(batch)
        return sorted(jobs, key=lambda job: -sum(self.estimate(pool, test) for test in job))

    def failed_tests(self):
        latest = FARM_DIR / "runs" / "latest" / "results.jsonl"
        if not latest.exists():
            raise RuntimeError(f"--failed: no {latest}")
        tests = {}
        for line in latest.read_text().splitlines():
            result = json.loads(line)
            key = (result["pool"], None)
            if result["outcome"] not in OK_OUTCOMES and key in self.queues:
                tests.setdefault(key, []).append(result["test"])
        return tests

    def next_job(self, vm):
        """The next session for the VM, with its key: of what the VM has built when any is left, else None, for a
        rebuild for the key that the fewest VMs work on among those with more sessions left than VMs building for
        them. With none such but sessions left, it waits, as a build may fail or a session come back; (None, None)
        once no session is left."""
        def working(key, building=False):
            return sum(other is not vm and other.alive and other.target == key and (not building or other.key != key)
                       for other in self.vms)

        while True:
            with self.lock:
                if self.queues.get(vm.key):
                    vm.target = vm.key
                    return vm.key, self.queues[vm.key].pop(0)
                waiting = [key for key, queue in self.queues.items() if queue]
                if not waiting:
                    return None, None
                free = [key for key in waiting if len(self.queues[key]) > working(key, building=True)]
                vm.target = min(free, key=working) if free else None
                if free:
                    return vm.target, None
            time.sleep(IDLE_SECONDS)

    def worker(self, vm, pool):
        vm.log = open(self.directory / "vms" / f"{vm.name.replace('/', '-')}.log", "w")
        try:
            vm.boot(pool, self.arguments.reuse)
        except RuntimeError as error:
            vm.note(str(error))
            print(f"{now()} {vm.name}: could not boot, see {vm.log.name}", flush=True)
            vm.alive = False
        if not vm.alive:
            vm.log.close()
            return
        with self.lock:
            first = not self.collecting
            self.collecting = True
        if first:
            try:
                self.collect(vm)
            except Exception as error:
                self.collect_error = str(error)
            finally:
                self.collected.set()
        self.collected.wait()
        while vm.alive and not self.collect_error:
            key, tests = self.next_job(vm)
            if key is None:
                break
            if tests is None:
                self.build(vm, key)
                continue
            try:
                self.run_job(vm, key, tests)
            except Exception:
                vm.note("the farm failed on a session:\n" + traceback.format_exc())
                print(f"{now()} {vm.name}: the farm failed on a session of {len(tests)} tests, see {vm.log.name}",
                      flush=True)
                vm.alive = False
        vm.log.close()

    def build(self, vm, key):
        """Builds the driver of the key in the VM; gives up on the VM if the snapshot of the tree does not build.

        A mutant that does not build or load, after a reset too, as a stuck kernel may have been the cause, has its
        tests recorded as unbuilt; the VM goes on."""
        pool, mutation = key
        try:
            vm.build(pool, mutation)
            return
        except RuntimeError as error:
            failure = str(error)
        if mutation is not None:
            vm.note(f"{failure}; reset, then again")
            try:
                vm.step("reset")
            except RuntimeError as error:
                failure = str(error)
            else:
                vm.synced = UNSYNCED
                try:
                    vm.build(pool, mutation)
                    return
                except RuntimeError as error:
                    vm.note(str(error))
                    self.unbuilt(vm, key)
                    return
        vm.note(f"{failure}; giving up on the VM")
        print(f"{now()} {vm.name}: could not build for the {pool} pools, see {vm.log.name}", flush=True)
        vm.alive = False

    def unbuilt(self, vm, key):
        pool, mutation = key
        vm.note(f"the mutant {mutation} does not build or load for the {pool} pools")
        with self.lock:
            jobs, self.queues[key] = self.queues[key], []
        for test in (test for job in jobs for test in job):
            self.record({"test": test, "pool": pool, "mutation": mutation, "vm": vm.name, "outcome": UNBUILT,
                         "seconds": 0.0, "exit": None, "session": None, "log": vm.log.name, "notes": []})

    def record(self, result):
        """Keeps the result of a test, in results.jsonl too, and prints it."""
        where = result["pool"] if result.get("mutation") is None else f"{result['mutation']}/{result['pool']}"
        with self.lock:
            self.done += 1
            self.results.append(result)
            with open(self.directory / "results.jsonl", "a") as results:
                results.write(json.dumps(result) + "\n")
            line = (f"{now()} [{self.done}/{self.total}] {result['outcome']:7} {result['seconds']:6.1f}s {where:8} "
                    f"{result['vm']:22} {result['test']}")
            if result["outcome"] not in OK_OUTCOMES:
                line += f"\n    {result['log']}" + "".join(f"\n    {note}" for note in result["notes"])
            print(line, flush=True)

    def run_job(self, vm, key, tests):
        """Runs a batch of tests in one pytest session; tests it never started go back to the queue."""
        pool, mutation = key
        with self.lock:
            self.batches += 1
            session = self.batches
        report = f"/run/dcorr-farm-{session}.jsonl"
        limit = TEST_TIMEOUT + sum(self.estimate(pool, test) for test in tests) + HOST_SLACK
        started = time.monotonic()
        code, output = vm.vm_sh("run", f"--farm-report={report}", *self.session_arguments(session), *tests,
                                timeout=limit)
        seconds = time.monotonic() - started
        fetched, text = vm.vm_sh("ssh", f"sudo cat {report}; sudo rm -f {report}; echo {shlex.quote(REPORT_END)}; sudo dmesg",
                                 timeout=KERNEL_LOG_TIMEOUT)
        report_text, _, kernel = text.partition(REPORT_END + "\n") if fetched == 0 else ("", "", "")
        phases = read_report(report_text)
        if code == REFUSED_EXIT and not any(len(records) > 0 for records in phases.values()):
            vm.refusals += 1
            reason = re.findall(r"^! .* !$", output, re.MULTILINE)
            vm.note(f"session refused ({reason[-1] if reason else output[-500:]}); its tests queued again")
            with self.lock:
                self.queues[key].insert(0, tests)
            if vm.refusals >= REFUSALS_IN_A_ROW:
                vm.note("refused twice in a row, giving up on the VM")
                print(f"{now()} {vm.name}: refused twice in a row, see {vm.log.name}", flush=True)
                vm.alive = False
            else:
                print(f"{now()} {vm.name}: session refused, reset; see {vm.log.name}", flush=True)
                vm.recover()
            return
        vm.refusals = 0
        self.after_session(vm, key, session)
        kernel_parts = split_kernel_log(kernel)
        ended = session_outcome(code) if code not in (0, 1) else None
        notes = []
        serial = ""
        if ended in ("hang", "timeout", "lost") or fetched != 0:
            serial = vm.serial_tail()
            notes.append(f"reset after {ended or 'a lost VM'}")
        if not phases and len(tests) > 1 and ended in ("hang", "timeout", "lost"):
            # No report says which test it was: run each again alone.
            with self.lock:
                self.queues[key][:0] = [[test] for test in tests]
            vm.note(f"batch of {len(tests)} ended by {ended} with no report; each queued again alone")
            vm.recover()
            return
        records = []
        for test in tests:
            if test in phases:
                outcome = outcome_of(phases[test])
                finished = any(phase["when"] == "teardown" for phase in phases[test])
                if not finished:
                    outcome = ended or "error"
                test_seconds = sum(phase["seconds"] for phase in phases[test])
            elif phases or not ended:
                continue
            else:
                outcome, test_seconds = ended, seconds
            records.append((test, outcome, test_seconds))
        # A test cut short has no report of its last phase: it took what the session took beyond the others.
        finished_seconds = sum(test_seconds for test, outcome, test_seconds in records if outcome in OK_OUTCOMES + (
            "failed", "error") and any(phase["when"] == "teardown" for phase in phases.get(test, [])))
        records = [(test, outcome, test_seconds if any(phase["when"] == "teardown" for phase in phases.get(test, []))
                    or test not in phases else max(test_seconds, seconds - finished_seconds))
                   for test, outcome, test_seconds in records]
        done = {test for test, _, _ in records}
        left = [test for test in tests if test not in done]
        if left and not records:
            # Nothing started and nothing to blame: the session failed before the tests, as at a bad node id.
            records = [(test, ended or "error", 0.0) for test in left]
            left = []
        if left:
            with self.lock:
                self.queues[key].insert(0, left)
        if not notes and any(outcome not in OK_OUTCOMES for _, outcome, _ in records) and not vm.lockdep_on():
            notes.append("lockdep turned itself off, reset")
        for test, outcome, test_seconds in records:
            path = self.directory / "logs" / (mutation or "") / pool / f"{safe_name(test)}.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w") as log:
                mutant = f"mutant {mutation}, " if mutation else ""
                log.write(f"{test}\n{mutant}pools {pool}, {vm.name}, {outcome}, {test_seconds:.1f}s; "
                          f"session of {len(tests)} tests, exit {code}, {seconds:.1f}s\n")
                log.write("".join(f"{note}\n" for note in notes))
                for phase in phases.get(test, []):
                    log.write(f"\n==> {phase['when']}: {phase['outcome']}, {phase['seconds']:.1f}s\n{phase['text']}")
                    for name, content in phase["sections"]:
                        log.write(f"\n--> {name}\n{content}")
                log.write("\n==> kernel log\n" + kernel_parts.get(test, kernel_parts.get(None, "")))
                if outcome not in OK_OUTCOMES:
                    log.write("\n==> pytest output of the session\n" + output)
                if serial and outcome not in OK_OUTCOMES:
                    log.write("\n==> end of serial.log\n" + serial)
            result = {"test": test, "pool": pool, "vm": vm.name, "outcome": outcome,
                      "seconds": round(test_seconds, 1), "exit": code, "session": session,
                      "log": str(path), "notes": notes}
            if mutation is not None:
                result["mutation"] = mutation
            self.record(result)
        if notes:
            vm.note(f"session {session}: " + "; ".join(notes))
            vm.recover()

    def summary(self, started):
        lines = [f"Run {self.stamp}: {self.done} of {self.total} runs in {time.monotonic() - started:.0f}s "
                 f"on {len(self.vms)} VMs"]
        for pool in self.arguments.pools:
            results = [result for result in self.results if result["pool"] == pool]
            counts = {}
            for result in results:
                counts[result["outcome"]] = counts.get(result["outcome"], 0) + 1
            lines.append(f"{pool} pools: " + ", ".join(f"{count} {outcome}" for outcome, count in sorted(counts.items()))
                         + f"; {sum(result['seconds'] for result in results):.0f}s of tests")
        bad = [result for result in self.results if result["outcome"] not in OK_OUTCOMES]
        if bad:
            lines.append("\nNot passed:")
            lines += [f"  {r['outcome']:7} {r['pool']:8} {r['test']}\n          {r['log']}" for r in bad]
        left = sum(len(job) for queue in self.queues.values() for job in queue)
        if left:
            lines.append(f"\n{left} runs never started")
        for pool in self.arguments.pools:
            results = sorted((result for result in self.results if result["pool"] == pool),
                             key=lambda result: -result["seconds"])
            lines.append(f"\nSlowest on the {pool} pools:")
            lines += [f"  {r['seconds']:7.1f}s {r['outcome']:7} {r['test']}" for r in results[:30]]
        return "\n".join(lines) + "\n"

    def save_durations(self):
        for result in self.results:
            if result["outcome"] in OK_OUTCOMES + ("failed", "error"):
                self.durations.setdefault(result["pool"], {})[result["test"]] = result["seconds"]
        DURATIONS_FILE.write_text(json.dumps(self.durations, indent=1, sort_keys=True))

    def lockdep_at_end(self):
        lines = []
        for vm in self.vms:
            if vm.alive:
                state = "on" if vm.lockdep_on() else "OFF"
                reused = ", reused: not booted by this run" if vm.reused else ""
                lines.append(f"  {vm.name}: lockdep {state}{reused}")
        return "\nAt the end, since the last boot of each VM:\n" + "\n".join(lines) + "\n"

    def mark_latest(self):
        latest = FARM_DIR / "runs" / "latest"
        latest.unlink(missing_ok=True)
        latest.symlink_to(self.name())

    def failed(self):
        """Whether the run failed, for its exit code."""
        bad = any(result["outcome"] not in OK_OUTCOMES for result in self.results)
        return bad or self.collect_error or self.done < self.total

    def start(self):
        started = time.monotonic()
        (self.directory / "vms").mkdir(parents=True)
        # Read before runs/latest points at this run, which has no results yet.
        self.failed_before = self.failed_tests() if getattr(self.arguments, "failed", False) else None
        self.mark_latest()
        print(f"{now()} run {self.name()}: {len(self.vms)} VMs, logs in {self.directory}", flush=True)
        self.snapshot()
        self.prepare()
        threads = []
        for number, vm in enumerate(self.vms):
            pool = self.arguments.pools[number % len(self.arguments.pools)]
            thread = threading.Thread(target=self.worker, args=(vm, pool), daemon=True)
            thread.start()
            threads.append(thread)
        try:
            for thread in threads:
                thread.join()
            self.finish()
        except KeyboardInterrupt:
            print(f"{now()} interrupted; the VMs are left running, stop them with: deploy/farm.py stop", flush=True)
        if not self.collected.is_set():
            self.collect_error = "no VM booted"
        if self.collect_error:
            print(f"error: {self.collect_error}", file=sys.stderr)
        self.save_durations()
        text = self.summary(started) + self.lockdep_at_end()
        (self.directory / "summary.txt").write_text(text)
        print("\n" + text, flush=True)
        if not self.arguments.keep:
            stop(self.hosts)
        return 1 if self.failed() else 0


class Mutate(Run):
    """The tests run on mutants of the snapshot of the tree, a patch applied to each: the positive controls.

    Every VM boots once and builds the snapshot, the tests are listed there, then each VM takes the sessions of a
    mutant on some pools, copies that mutant into the VM and rebuilds the driver, and so on. A mutation is caught when
    a test fails, hangs or times out on it. Such a run keeps no durations and leaves runs/latest alone, as its failures
    are the point of it."""

    def __init__(self, hosts, arguments):
        self.patches = arguments.patches
        super().__init__(hosts, arguments)

    def name(self):
        return f"{self.stamp}-mutate"

    def keys(self):
        return [(pool, mutation) for mutation in self.patches for pool in self.arguments.pools]

    def describe_queues(self):
        sessions = sum(len(queue) for queue in self.queues.values())
        return f"{len(self.patches)} mutants on the {' and '.join(self.arguments.pools)} pools in {sessions} sessions"

    def prepare(self):
        make_mutants(self.patches, self.directory, self.hosts)

    def mark_latest(self):
        pass

    def save_durations(self):
        pass

    def lockdep_at_end(self):
        return ""

    def outcomes(self):
        """For each mutant and pools, its results that did not pass, and whether it did not build."""
        table = {}
        for key in self.queues:
            results = [result for result in self.results if (result["pool"], result.get("mutation")) == key]
            table[key] = (len(results), [result for result in results if result["outcome"] not in OK_OUTCOMES])
        return table

    def caught(self, mutation, table):
        return any(bad and all(result["outcome"] != UNBUILT for result in bad)
                   for (pool, name), (_, bad) in table.items() if name == mutation)

    def summary(self, started):
        table = self.outcomes()
        caught = sum(self.caught(mutation, table) for mutation in self.patches)
        lines = [f"Run {self.name()}: {self.done} of {self.total} runs in {time.monotonic() - started:.0f}s on "
                 f"{len(self.vms)} VMs; {caught} of {len(self.patches)} mutants caught"]
        for (pool, mutation), (count, bad) in table.items():
            head = f"{mutation:24} {pool:8}"
            if any(result["outcome"] == UNBUILT for result in bad):
                lines.append(f"{head} did not build or load, see {bad[0]['log']}")
            elif bad:
                lines.append(f"{head} caught, {len(bad)} of {count} not passed")
                lines += [f"    {result['outcome']:7} {result['test']}" for result in bad]
            else:
                lines.append(f"{head} NOT CAUGHT, {count} passed or skipped")
        left = sum(len(job) for queue in self.queues.values() for job in queue)
        if left:
            lines.append(f"\n{left} runs never started")
        lines.append(f"\nLogs in {self.directory}/logs/MUTANT/POOLS/")
        return "\n".join(lines) + "\n"

    def failed(self):
        table = self.outcomes()
        return (self.collect_error or self.done < self.total
                or not all(self.caught(mutation, table) for mutation in self.patches))


class Trace(Run):
    """The tests of parity with the trace of the protocol (D40), on the snapshot of the tree or on one mutant of it.

    Each session writes the trace of each of its tests in the VM; the farm takes them to the host once it ends, and
    checks the trace of each test that passed with tools/tlc.py --trace, TRACE_CHECKS at once, while the tests go on.
    A trace the model refuses makes its test refused. The traces of other tests than those of parity are checked on the
    bitmaps and the copies of the metadata alone. The tests marked untraced are left out: what they do is outside the model. Such a run
    keeps no durations, as the trace slows the tests, and leaves runs/latest alone."""

    def __init__(self, hosts, arguments):
        self.patches = arguments.patches
        super().__init__(hosts, arguments)
        self.checker = self.directory / "checker"
        self.checks = concurrent.futures.ThreadPoolExecutor(TRACE_CHECKS)
        # The traces of the tests whose sessions ended, by pools, mutant and the name of the file, until recorded.
        self.traces = {}

    def name(self):
        return f"{self.stamp}-trace"

    def keys(self):
        return [(pool, mutation) for mutation in self.patches or [None] for pool in self.arguments.pools]

    def selection(self):
        return "not known_hang and not untraced"

    def prepare(self):
        """Copies the model and tools/tlc.py of the tree as they are now, so that each trace is checked against the
        same model however the tree changes; makes the mutant, if any."""
        (self.checker / "tools").mkdir(parents=True)
        shutil.copytree(REPO_DIR / "model", self.checker / "model")
        shutil.copy2(REPO_DIR / "tools" / "tlc.py", self.checker / "tools" / "tlc.py")
        if self.patches:
            make_mutants(self.patches, self.directory, self.hosts)

    def session_arguments(self, session):
        return [f"--trace-dir={self.vm_traces(session)}"]

    @staticmethod
    def vm_traces(session):
        return f"/run/dcorr-farm-traces-{session}"

    def after_session(self, vm, key, session):
        """Takes the traces of the session out of the VM, each file after a line of its own name."""
        directory = self.vm_traces(session)
        script = (f"cd {directory} 2>/dev/null && for f in *.ndjson; do [ -f \"$f\" ] && "
                  f"echo {shlex.quote(TRACE_FILE_MARK)}\"$f\" && cat \"$f\"; done; rm -rf {directory}")
        code, output = vm.vm_sh("ssh", f"sudo sh -c {shlex.quote(script)}", timeout=COMMAND_TIMEOUT)
        if code != 0:
            vm.note(f"session {session}: the traces could not be taken (exit {code}):\n{output[-500:]}")
            return
        name, lines = None, []
        found = {}
        for line in output.splitlines(keepends=True):
            if line.startswith(TRACE_FILE_MARK):
                name, lines = line[len(TRACE_FILE_MARK):].strip(), []
                found[name] = lines
            elif name is not None:
                lines.append(line)
        with self.lock:
            for name, lines in found.items():
                self.traces[key, name] = "".join(lines)

    def record(self, result):
        """Records a test that did not pass at once; queues the check of the trace of one that passed."""
        if result["outcome"] != "passed":
            super().record(result)
            return
        key = (result["pool"], result.get("mutation"))
        with self.lock:
            text = self.traces.pop((key, trace_name(result["test"])), None)
        if text is None:
            super().record({**result, "outcome": "error", "notes": [*result["notes"], "no trace of the test"]})
            return
        path = self.directory / "traces" / (result.get("mutation") or "") / result["pool"] / trace_name(result["test"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.checks.submit(self.check, result, path)

    def check(self, result, path):
        """Checks the trace of a test against the model, adds the output of TLC to the log of the test and records
        the test, refused if the model refuses the trace."""
        try:
            started = time.monotonic()
            stripes = result["test"].split("::")[0].rsplit("/", 1)[-1] in TRACE_TESTS
            done = subprocess.run([sys.executable, str(self.checker / "tools" / "tlc.py"), "--trace",
                                   f"--jobs={TRACE_JOBS}", *([] if stripes else ["--on=bitmaps", "--on=copies"]), str(path)],
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
            output = done.stdout + done.stderr
            seconds = time.monotonic() - started
            with open(result["log"], "a") as log:
                log.write(f"\n==> tools/tlc.py --trace {path}: exit {done.returncode}, {seconds:.0f}s\n{output}")
            if done.returncode != 0:
                # tools/tlc.py exits 1 when the model refuses the trace, 2 when TLC could not check it.
                outcome = REFUSED if done.returncode == 1 else "error"
                lines = [line.strip() for line in output.splitlines() if "refuses" in line or "NOT CHECKED" in line]
                result = {**result, "outcome": outcome,
                          "notes": [*result["notes"], f"trace: {lines[0] if lines else f'exit {done.returncode}'}"]}
        except Exception:
            result = {**result, "outcome": "error", "notes": [*result["notes"], traceback.format_exc()]}
        super().record(result)

    def finish(self):
        self.checks.shutdown(wait=True)

    def summary(self, started):
        return super().summary(started) + f"\nTraces in {self.directory}/traces/\n"

    def mark_latest(self):
        pass

    def save_durations(self):
        pass


def make_mutants(patches, directory, hosts):
    """Makes a mutant of the snapshot for each patch, in mutants/ of the farm, and copies them to every host; the
    patches are kept in directory/patches."""
    tree = FARM_DIR / "tree"
    mutants = FARM_DIR / "mutants"
    shutil.rmtree(mutants, ignore_errors=True)
    (directory / "patches").mkdir()
    for mutation, patch in patches.items():
        shutil.copytree(tree, mutants / mutation, symlinks=True)
        shutil.copy2(patch, directory / "patches" / f"{mutation}.patch")
        done = subprocess.run(["patch", "-p1", "--batch", "--forward", "--no-backup-if-mismatch", "-r", "-", "-d",
                               str(mutants / mutation), "-i", str(patch)], capture_output=True, text=True)
        if done.returncode != 0:
            raise RuntimeError(f"{patch} does not apply to the snapshot of the tree:\n{done.stdout}{done.stderr}")
    for host in hosts:
        if not host.local:
            host.check(["mkdir", "-p", f"{host.farm}/mutants"])
            host.rsync_to([f"{mutants}/"], f"{host.farm}/mutants/")


def read_patches(paths):
    """The patches, by the name of their mutant, the name of the file without .patch; a directory gives its *.patch."""
    patches = {}
    for path in map(Path, paths):
        for patch in sorted(path.glob("*.patch")) if path.is_dir() else [path]:
            mutation = patch.name.removesuffix(".patch")
            if not patch.is_file():
                sys.exit(f"error: no patch {patch}")
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", mutation) or mutation in patches:
                sys.exit(f"error: {patch}: the name of a mutant must be unique, of letters, digits, '_', '.' and '-'")
            patches[mutation] = patch.resolve()
    if not patches:
        sys.exit("error: no patches")
    return patches


def setup(hosts, image):
    """Copies the image of the development VM to every host, and makes an overlay of it for each VM there."""
    image = Path(image)
    base = FARM_DIR / "base"
    base.mkdir(parents=True, exist_ok=True)
    stop(hosts)
    print(f"{now()} flattening {image} into {base}/root.qcow2", flush=True)
    subprocess.run(["qemu-img", "convert", "-O", "qcow2", str(image), str(base / "root.qcow2.new")], check=True)
    (base / "root.qcow2.new").rename(base / "root.qcow2")
    for name in ("id_ed25519", "id_ed25519.pub", "seed.iso"):
        shutil.copy2(image.parent / name, base / name)
    for host in hosts:
        if not host.local:
            print(f"{now()} copying the image to {host.label}", flush=True)
            host.check(["mkdir", "-p", f"{host.farm}/base"])
            host.rsync_to([f"{base}/"], f"{host.farm}/base/")
        for index in range(1, host.vms + 1):
            directory = f"{host.farm}/vm{index}"
            script = (f"set -e; rm -rf {directory}; mkdir -p {directory}; cd {directory}; "
                      f"qemu-img create -q -f qcow2 -b {host.farm}/base/root.qcow2 -F qcow2 root.qcow2; "
                      f"for f in id_ed25519 id_ed25519.pub seed.iso; do ln -s ../base/$f $f; done")
            host.check(["sh", "-c", script])
        print(f"{now()} {host.label}: {host.vms} VMs in {host.farm}", flush=True)


def stop(hosts):
    for host in hosts:
        for index in range(1, host.vms + 1):
            vm = Vm(host, index)
            if host.run(["test", "-f", f"{vm.directory}/root.qcow2"])[0] == 0:
                vm.vm_sh("stop")


def main():
    global TEST_TIMEOUT
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    setup_parser = commands.add_parser("setup", help="copy the image of the development VM to every host")
    setup_parser.add_argument("--image", default=str(Path.home() / "vms" / "corrdm" / "root.qcow2"))
    run_parser = commands.add_parser("run", help="run the tests, each on the next free VM")
    run_parser.add_argument("-p", "--pools", default=",".join(POOLS),
                            help="the pools to test on, a list of ordinary and smallest (default both)")
    run_parser.add_argument("-m", default="", help="a pytest marker expression, as: not slow")
    run_parser.add_argument("--failed", action="store_true", help="run again what did not pass in the last run")
    run_parser.add_argument("--keep", action="store_true", help="leave the VMs running at the end")
    run_parser.add_argument("--reuse", action="store_true",
                            help="take the VMs left running with lockdep on as they are, without booting them again")
    run_parser.add_argument("--timeout", type=int, default=TEST_TIMEOUT, help="the seconds a test may take before its VM "
                            f"counts as lost (default {TEST_TIMEOUT})")
    run_parser.add_argument("tests", nargs="*", help="pytest node ids or files, as in tests/")
    mutate_parser = commands.add_parser("mutate", help="run the tests on mutants of the tree, a patch applied to each")
    mutate_parser.add_argument("-p", "--pools", default=",".join(POOLS),
                               help="the pools to test on, a list of ordinary and smallest (default both)")
    mutate_parser.add_argument("-m", default="", help="a pytest marker expression, as: not slow")
    mutate_parser.add_argument("--keep", action="store_true", help="leave the VMs running at the end")
    mutate_parser.add_argument("--reuse", action="store_true",
                               help="take the VMs left running with lockdep on as they are, without booting them again")
    mutate_parser.add_argument("--timeout", type=int, default=TEST_TIMEOUT, help="the seconds a test may take before its VM "
                               f"counts as lost (default {TEST_TIMEOUT})")
    mutate_parser.add_argument("patches", nargs="+",
                               help="patches for patch -p1 at the top of the tree, or directories of *.patch")
    mutate_parser.add_argument("-t", "--tests", nargs="+", action="extend", default=[],
                               help="pytest node ids or files, as in tests/ (default every test)")
    trace_parser = commands.add_parser("trace", help="run the tests of parity and check their traces against the model")
    trace_parser.add_argument("-p", "--pools", default=",".join(POOLS),
                              help="the pools to test on, a list of ordinary and smallest (default both)")
    trace_parser.add_argument("-m", default="", help="a pytest marker expression, as: not slow")
    trace_parser.add_argument("--patch", help="a patch for patch -p1 at the top of the tree: trace its mutant instead, "
                              "as a positive control of the check")
    trace_parser.add_argument("--keep", action="store_true", help="leave the VMs running at the end")
    trace_parser.add_argument("--reuse", action="store_true",
                              help="take the VMs left running with lockdep on as they are, without booting them again")
    trace_parser.add_argument("tests", nargs="*",
                              help=f"pytest node ids or files, as in tests/ (default {' '.join(TRACE_TESTS + TRACE_COPY_TESTS)}); "
                              f"the traces of others than {', '.join(TRACE_TESTS)} are checked on the bitmaps and the copies of the metadata "
                              "alone")
    commands.add_parser("stop", help="shut every VM of the farm down")
    arguments = parser.parse_args()
    TEST_TIMEOUT = getattr(arguments, "timeout", TEST_TIMEOUT)

    hosts = read_hosts()
    if arguments.command == "setup":
        setup(hosts, arguments.image)
    elif arguments.command == "stop":
        stop(hosts)
    else:
        arguments.pools = arguments.pools.split(",")
        if any(pool not in POOLS for pool in arguments.pools):
            parser.error(f"pools must be among {', '.join(POOLS)}")
        if arguments.command == "mutate":
            arguments.patches = read_patches(arguments.patches)
            arguments.failed = False
            run = Mutate(hosts, arguments)
        elif arguments.command == "trace":
            arguments.patches = read_patches([arguments.patch]) if arguments.patch else {}
            arguments.tests = arguments.tests or list(TRACE_TESTS + TRACE_COPY_TESTS)
            arguments.failed = False
            run = Trace(hosts, arguments)
        else:
            run = Run(hosts, arguments)
        try:
            sys.exit(run.start())
        except RuntimeError as error:
            sys.exit(f"error: {error}")


if __name__ == "__main__":
    main()
