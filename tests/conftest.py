"""Fixtures: a fresh dcorr device per test, and a check of the kernel log around each test.

Tests run as root in the development VM, see deploy/vm.sh. Each device sits on a small
dm-linear region of the test disk, so zeroing it for every test stays fast.
"""

import errno
import json
import os
import re
import subprocess
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass

import pytest

import harness
from drive import Drive
from harness import (
    COLUMNS,
    GROUP_SECTORS,
    PARITY_COLUMNS,
    REGION_ORDER,
    KERNEL_REPORT,
    POOLS,
    BlockDevice,
    capacity,
    declare_hang,
    format_device,
    layout,
    lockdep_on,
    run,
)

TEST_DISK = "/dev/vdb"
REINIT_DEVICE = "dcorr"
LOWER_NAME = "dcorr-test-lower"
UPPER_NAME = "dcorr-test"
# The crash tests put dm-log-writes between the driver and the lower device, with a log of its own.
LOG_NAME = "dcorr-test-log"
LOG_DEVICE_NAME = "dcorr-test-logdev"
# The tests of lower device errors put dm-dust or dm-flakey there.
FAULTY_NAME = "dcorr-test-faulty"
# The tests that need a second device of the driver: its name, and its own lower device further on the disk.
OTHER_NAME = "dcorr-test-other"
OTHER_LOWER_NAME = "dcorr-test-other-lower"
OTHER_LOWER_OFFSET_MIB = 128
# Removed in this order, the devices on top first.
TEST_DEVICES = (UPPER_NAME, OTHER_NAME, LOG_NAME, FAULTY_NAME, LOG_DEVICE_NAME, LOWER_NAME, OTHER_LOWER_NAME)
DEFAULT_LOWER_MIB = 32  # two groups of 16 MiB, the size harness.py formats with

HUNG_TASK_SECONDS = 30
TEST_SECONDS = 180
# Twice CACHE_AGE_MS in src/cache_internal.h, with a margin: the data, then the parity entries that took its deltas.
WRITE_BACK_SECONDS = 5
# The resync of the stripes dirty in the log after the first resume of a table, up to a group of 16 MiB
RESYNC_SECONDS = 20
SLOW_TEST_SECONDS = 600

# Bugs already recorded in TODO.md. They are listed after the run and do not fail a test;
# any other report does. Delete an entry when its bug is fixed.
KNOWN_KERNEL_REPORTS = {
}

known_report_counts = {}
kernel_log_overruns = 0
# Whether lockdep was on when the session started, and whether it turned itself off during it
lockdep_at_start = None
lockdep_lost = False


def dmsetup_remove(name):
    run("dmsetup", "remove", "--retry", name, check=False)


def device_exists(name):
    return run("dmsetup", "info", name, check=False).returncode == 0


def wait_until_closed(name, seconds=60):
    """Waits until nothing holds a device open. The reads of a process that has exited, as fio when its time is
    up, keep the device open until they complete."""
    deadline = time.monotonic() + seconds
    while run("dmsetup", "info", "-c", "--noheadings", "-o", "open", name).stdout.strip() != "0":
        assert time.monotonic() < deadline, f"{name} is still open after {seconds} s"
        time.sleep(0.1)


STATUS_FIELDS = (
    "map_waits",
    "free_waits",
    "busy_waits",
    "read_waits",
    "dirty",
    "failed",
    "metadata_loads",
    "metadata_waits",
    "trail_errors",
    "crowded_flushes",
    "barriers",
    "settle_reads",
    "settle_mismatches",
    "unwritten_reads",
    "read_only_blocks",
    "single_blocks",
    "bad_superblocks",
    "bitmap_write_errors",
    "refused_writes",
    "discards",
    "discarded_chunks",
    "read_errors",
    "crc_mismatches",
    "write_errors",
    "metadata_read_errors",
    "flush_errors",
    "streets",
    "stripe_ops",
    "stale_stripes",
    "rmw_chunks",
    "rmw_parity",
    "parity_waits",
    "resync_pending",
    "log_writes",
    "log_errors",
    "deferred_chunks",
    "defer_reads",
    "catch_ups",
    "new_parity_full",
    "deferred_stripes",
    "guarded_groups",
    "rebuilt",
    "rebuild_failed",
    "shut",
)


def device_status(name=UPPER_NAME):
    """The counters of the driver in dmsetup status, see dcorr_status in dm-dcorr.c.

    map_waits: reads that waited in dcorr_map for a place among the reads and jobs in flight;
    free_waits: writes that waited for a free entry of the cache;
    busy_waits: writes that waited for an entry under write back;
    read_waits: reads of the lower device that waited for the write back of their chunk;
    dirty: entries with data or parity not yet on the lower device; failed: entries whose write back failed;
    metadata_loads: metadata areas of regions read from the lower device;
    metadata_waits: waits for a metadata area to be let go, as all were in use;
    trail_errors: metadata blocks of the trailing copy that failed to write;
    crowded_flushes: flushes the driver made by itself, as too many metadata areas were busy;
    barriers: flushes it made before writing back a chunk written back since the last flush;
    settle_reads: chunks it read before a write back, as their two copies of the metadata differed;
    settle_mismatches: sectors so read that matched neither copy, or did not read;
    unwritten_reads: chunks read as zeros without a read of the lower device, as never written;
    read_only_blocks: blocks of the bitmap invalid in both copies when the device was created;
    single_blocks: blocks of the bitmap with one valid copy then, repaired by the next flush;
    bad_superblocks: copies of the superblock of groups 2 and on that are invalid or differ;
    bitmap_write_errors: copies of blocks of the bitmap that failed to write;
    refused_writes: writes and discards refused in the range of a block invalid in both copies;
    discards: discards that reached the target, those covering no whole chunk among them;
    discarded_chunks: whole chunks they covered, which read as zeros since;
    read_errors: reads of data from the lower device that failed;
    crc_mismatches: sectors read from the lower device that matched neither CRC of their chunk;
    write_errors: write backs that failed, at the leading metadata block or at the data;
    metadata_read_errors: metadata blocks of a copy of the metadata that failed to read, at each read of it;
    flush_errors: flushes of the lower device that failed;
    streets: streets of data written back, each a write back job over a run of dirty sectors of neighbouring chunks;
    stripe_ops: stripes whose parity a stripe operation computed, the resync of stripes marked after a failure or a
    discard;
    stale_stripes: stripes whose parity was left not matching their data, as a member failed its CRC or its read in a
    stripe operation and could not be rebuilt, or a write back of parity failed;
    rmw_chunks: chunks of data written back by read-modify-write;
    rmw_parity: parity entries written back by read-modify-write;
    parity_waits: times the worker waited for the pool of parity entries;
    resync_pending: stripes marked for their resync now, those that cannot be recomputed included;
    log_writes: copies of blocks of the bitmap of dirty stripes written, as bits were set or cleared;
    log_errors: copies of blocks of the bitmap of dirty stripes that failed to write, and blocks of it read with a
    copy or both invalid;
    deferred_chunks: chunks of data written back with the parity of their stripe deferred;
    defer_reads: chunks so written back that were read first, a member deferred already or a chunk written in part;
    catch_ups: stripes caught up, their deferred members taken from the parity of their new data;
    new_parity_full: chunks written back by read-modify-write with D above 0, as the pool of the parity of new data
    was full;
    deferred_stripes: stripes with deferred members now, an entry of the parity of new data each;
    guarded_groups: groups under guard, where no member is deferred until the table is replaced, as an error was
    met in each, every group after a failed flush;
    rebuilt: sectors of data rebuilt from the other members of their stripe and its parity, at a read or in a stripe
    operation;
    rebuild_failed: reads with an erasure that could not be rebuilt, and failed;
    shut: 1 if the lower device refused the flushes of the last resume, so that the table only reads, else 0.
    """
    fields = run("dmsetup", "status", name).stdout.split()
    assert fields[2] == "dcorr", fields
    return dict(zip(STATUS_FIELDS, map(int, fields[3:]), strict=True))


def device_events(name=UPPER_NAME):
    """The number of the last device mapper event of the device, as dmsetup wait counts them."""
    return int(run("dmsetup", "info", "-c", "--noheadings", "-o", "events", name).stdout.strip())


def wait_for_event(name=UPPER_NAME, after=0, seconds=10):
    """Waits until the device has raised an event after the one numbered `after`; False if it does not."""
    try:
        subprocess.run(["dmsetup", "wait", name, str(after)], check=True, capture_output=True, timeout=seconds)
    except subprocess.TimeoutExpired:
        return False
    return device_events(name) > after


def wait_for_write_back(name=UPPER_NAME, seconds=WRITE_BACK_SECONDS):
    """Waits until the cache has written everything back by age, without a flush."""
    deadline = time.monotonic() + seconds
    while device_status(name)["dirty"]:
        assert time.monotonic() < deadline, "the cache did not write back by age"
        time.sleep(0.1)


def wait_for_resync(name=UPPER_NAME, seconds=RESYNC_SECONDS):
    """Waits until no stripe is marked for its resync, with no flush, as after the first resume of a table whose log
    of dirty stripes has bits set; returns the counters then."""
    deadline = time.monotonic() + seconds
    while (status := device_status(name))["resync_pending"]:
        assert time.monotonic() < deadline, f"the marked stripes were not recomputed without a flush: {status}"
        time.sleep(0.1)
    return status


def drop_metadata(name=UPPER_NAME):
    """Makes the driver forget the metadata it keeps in RAM, as a suspend does.

    A test that changes metadata on the lower device needs it, or the driver goes on with the copy.
    After the resume udev reads the start and the end of the device, which reads the metadata of
    the first region and of the last one again, and of the one before it when the end of the device is
    near the start of the last region; the other regions stay out of RAM.
    """
    run("dmsetup", "suspend", name)
    run("dmsetup", "resume", name)
    run("udevadm", "settle")


# The report of a run for deploy/farm.py, which runs several tests in one session and keeps each apart.
farm_report = None
FARM_MARK = "dcorr-farm: start "


def pytest_addoption(parser):
    parser.addoption("--farm-report", metavar="FILE",
                     help="clear the kernel log, then write a JSON line per phase of each test to FILE and mark the "
                     "start of each test in the kernel log, for deploy/farm.py")
    parser.addoption("--trace-dir", metavar="DIR",
                     help="write the trace of the protocol of each test (D40) to DIR, a file TEST.ndjson each, for "
                     "tools/tlc.py --trace")


def pytest_configure(config):
    global farm_report
    path = config.getoption("--farm-report")
    if path:
        farm_report = open(path, "w", buffering=1)
        subprocess.run(["dmesg", "-C"], check=True)


def pytest_runtest_logstart(nodeid, location):
    if farm_report:
        with open("/dev/kmsg", "w") as kmsg:
            kmsg.write(FARM_MARK + nodeid + "\n")
        farm_report.write(json.dumps({"test": nodeid, "when": "start"}) + "\n")


def pytest_runtest_logreport(report):
    if farm_report:
        record = {"test": report.nodeid, "when": report.when, "outcome": report.outcome,
                  "seconds": report.duration, "text": report.longreprtext,
                  "sections": [[name, content] for name, content in report.sections]}
        farm_report.write(json.dumps(record) + "\n")


def pytest_runtest_setup(item):
    if item.get_closest_marker("normal_pools") and POOLS.small_pools:
        pytest.skip("needs the pools of the ordinary build, not the smallest (src/pools.h)")


def pytest_sessionfinish(session):
    """Fails the run if lockdep turned itself off during it: it did so at a report, which no test may have seen."""
    global lockdep_lost
    if lockdep_at_start and lockdep_on() is False:
        lockdep_lost = True
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter):
    if lockdep_lost:
        terminalreporter.write_line(
            "lockdep turned itself off during the run, so the kernel reported something: see serial.log", red=True
        )
    if known_report_counts:
        terminalreporter.section("known kernel reports, see TODO.md")
        for item, count in sorted(known_report_counts.items()):
            terminalreporter.write_line(f"{count:5} {item}")
    if kernel_log_overruns:
        terminalreporter.write_line(
            f"Kernel log overran {kernel_log_overruns} times, some reports may have been missed",
            yellow=True,
        )


@pytest.fixture(scope="session", autouse=True)
def environment():
    """Refuses to run outside the VM and frees the test disk."""
    if subprocess.run(["systemd-detect-virt", "--vm", "--quiet"]).returncode != 0:
        pytest.exit("not a virtual machine, refusing to overwrite the test disk", returncode=2)
    if os.geteuid() != 0:
        pytest.exit("the tests must run as root", returncode=2)
    global lockdep_at_start
    lockdep_at_start = lockdep_on()
    if lockdep_at_start is False:
        pytest.exit("lockdep is off after a report earlier in this boot, run: deploy/vm.sh reset", returncode=2)
    if "dcorr" not in run("dmsetup", "targets").stdout:
        pytest.exit("the dcorr target is not loaded, run: deploy/vm.sh reinit", returncode=2)
    for name in (*TEST_DEVICES, REINIT_DEVICE):
        if device_exists(name):
            dmsetup_remove(name)
    # Report stuck tasks soon and every time, so a hang is in the log before the test gives up.
    run("sysctl", f"kernel.hung_task_timeout_secs={HUNG_TASK_SECONDS}", "kernel.hung_task_warnings=-1")


@pytest.fixture(autouse=True)
def default_interleave(request, monkeypatch):
    """The interleave unit the test formats with and lays out by default: REGION_ORDER for one marked region_order,
    else INTERLEAVE. Autouse, so it comes before the fixtures that format."""
    if request.node.get_closest_marker("region_order"):
        monkeypatch.setattr(harness, "INTERLEAVE", REGION_ORDER)
    return harness.INTERLEAVE


@pytest.fixture(autouse=True)
def watchdog(request):
    """Declares a hang when a test overruns, even with its main thread stuck in the kernel."""
    slow = request.node.get_closest_marker("slow")
    limit = slow.kwargs.get("seconds", SLOW_TEST_SECONDS) if slow else TEST_SECONDS
    timer = threading.Timer(limit, declare_hang, [f"the test is still running after {limit}s"])
    timer.daemon = True
    timer.start()
    yield
    timer.cancel()


@pytest.fixture(autouse=True)
def kernel_log(watchdog):
    """Fails the test on a kernel report that TODO.md does not know about."""
    fd = os.open("/dev/kmsg", os.O_RDONLY | os.O_NONBLOCK)
    os.lseek(fd, 0, os.SEEK_END)
    yield
    unknown = []
    for message in read_kmsg(fd):
        if not KERNEL_REPORT.search(message):
            continue
        for item, known in KNOWN_KERNEL_REPORTS.items():
            if known.search(message):
                known_report_counts[item] = known_report_counts.get(item, 0) + 1
                break
        else:
            unknown.append(message)
    os.close(fd)
    assert not unknown, "kernel reports:\n" + "\n".join(unknown)


# The trace of the protocol (D40): the tracepoints of src/trace.h, in an instance of tracefs of its own, turned on for
# each test with --trace-dir. The clock is global, so that the events of the CPUs merge in the order they happened.
TRACEFS = "/sys/kernel/tracing"
TRACE_INSTANCE = f"{TRACEFS}/instances/dcorr"
TRACE_BUFFER_KB = 49152
# The fields of each event in the trace, as tools/tlc.py reads them; read, ok, log, dirty,
# writable and fua are booleans, members a list, crcs the list of the CRCs in hex.
TRACE_FIELDS = {
    "Write": ("stripe", "m"), "LogSet": ("stripe",), "LogClear": ("stripe",), "Loaded": ("stripe",),
    "StartRMW": ("stripe", "m", "read"), "RmwRead": ("stripe", "m", "ok"), "DataDone": ("stripe", "m", "ok"),
    "StartPlain": ("stripe", "m"), "StartDefer": ("stripe", "m", "read"), "DeferRead": ("stripe", "m", "ok"),
    "StartParity": ("stripe", "m", "read"), "ParRead": ("stripe", "m", "ok"), "ParDone": ("stripe", "m", "ok"),
    "StartOp": ("stripe", "members"), "OpRead": ("stripe", "m"),
    "OpReadDone": ("stripe", "m", "read", "ok", "members"),
    "OpCompute": ("stripe",), "OpWrite": ("stripe", "m"), "ResyncEmpty": ("stripe",), "MarkResync": ("stripe",),
    "Rebuild": ("stripe", "m", "read", "ok", "members"), "RepairDone": ("stripe", "m", "ok"),
    "DiscardReq": ("stripe", "m"), "Discard": ("stripe", "m"), "DiscardFails": ("stripe", "m"), "Outside": ("stripe",),
    "LogWrite": ("block",), "LogDone": ("block", "ok"),
    "Resume": ("k", "m", "d", "group_slots", "group_stripes", "block_stripes"), "SetD": ("d",), "Guard": ("group",),
    "SyncStart": ("ok",), "SyncBits": ("ok",), "SyncClear": (), "SyncLog": (),
    "Flush": ("ok",), "TakeOver": (), "MarksTaken": (),
    "BlockWrite": ("log", "block", "copy", "generation"), "BlockDone": ("log", "block", "copy", "generation", "ok"),
    "BitSet": ("log", "block", "bit"), "BitClear": ("log", "block", "bit"),
    "BlockTake": ("log", "block", "lead", "trail", "generation", "first", "dirty", "writable"),
    "Suspend": ("ok",), "CopyLoad": ("block", "lead", "trail"), "CopyAgain": ("block", "copy"),
    "CopyRefused": ("block", "copy"), "CopyWrite": ("block", "copy", "fua"), "CopyDone": ("block", "copy", "ok"),
    "EntryLoad": ("slot", "block", "copy", "crcs"), "EntrySet": ("slot", "block", "copy", "mask", "crcs"),
    "ZeroMark": ("slot", "block"), "ChunkRead": ("slot", "block", "mask", "ok", "crcs"),
    "ChunkWrite": ("slot", "block", "mask"), "ChunkEnd": ("slot", "block", "mask", "ok"),
}
TRACE_LINE = re.compile(r": (?:dcorr_\w+: (?P<event>e=.*)|tracing_mark_write: dcorr: (?P<mark>\w+))$")
TRACE_LOST = re.compile(r"^(?:overrun|dropped events): (\d+)$", re.M)


def trace_write(name, value):
    with open(f"{TRACE_INSTANCE}/{name}", "w") as f:
        f.write(value)


def trace_mark(name):
    """Puts an event the driver does not emit into the trace, in its place among the others: Crash where a test takes
    the copy of a crash, Altered where it writes copies of the blocks of a bitmap itself, Damaged before any write
    of its own to a lower device, Replaced where it puts the whole lower device back to a state of its past, or
    formats it. Nothing without --trace-dir."""
    if os.path.isdir(TRACE_INSTANCE) and open(f"{TRACE_INSTANCE}/tracing_on").read().strip() == "1":
        trace_write("trace_marker", f"dcorr: {name}")


def mark_changed(path, formatted=False):
    """Marks in the trace that the test writes to a device itself, or formats it, unless it is one of the driver."""
    if os.path.basename(path) not in (UPPER_NAME, OTHER_NAME):
        trace_mark("Replaced" if formatted else "Damaged")


harness.changed = mark_changed


def trace_event(line):
    """The event of a line of the trace of tracefs as tools/tlc.py reads it, or None for another line."""
    match = TRACE_LINE.search(line)
    if not match:
        return None
    if match["mark"]:
        return {"e": match["mark"]}
    fields = dict(item.split("=", 1) for item in match["event"].split())
    name = fields["e"]
    event = {"e": name, "dev": int(fields["dev"])}
    for field in TRACE_FIELDS[name]:
        if field == "members":
            mask = int(fields[field], 16)
            event[field] = [bit + 1 for bit in range(64) if mask >> bit & 1]
        elif field == "crcs":
            event[field] = fields[field].split(",")
        elif field in ("read", "ok", "log", "dirty", "writable", "fua"):
            event[field] = fields[field] == "1"
        else:
            event[field] = int(fields[field])
    return event


@pytest.fixture(autouse=True)
def protocol_trace(request, kernel_log):
    """With --trace-dir, takes the trace of the protocol of the test, the devices it made removed, into
    DIR/TEST.ndjson; a trace that lost events fails the test."""
    directory = request.config.getoption("--trace-dir")
    if not directory:
        yield
        return
    os.makedirs(TRACE_INSTANCE, exist_ok=True)
    trace_write("tracing_on", "0")
    trace_write("events/dcorr/enable", "0")
    trace_write("trace_clock", "global")
    trace_write("buffer_size_kb", str(TRACE_BUFFER_KB))
    trace_write("trace", "")
    trace_write("events/dcorr/enable", "1")
    trace_write("tracing_on", "1")
    yield
    trace_write("tracing_on", "0")
    trace_write("events/dcorr/enable", "0")
    lost = 0
    for cpu in os.listdir(f"{TRACE_INSTANCE}/per_cpu"):
        with open(f"{TRACE_INSTANCE}/per_cpu/{cpu}/stats") as stats:
            lost += sum(int(n) for n in TRACE_LOST.findall(stats.read()))
    events = []
    with open(f"{TRACE_INSTANCE}/trace") as trace:
        for line in trace:
            if "LOST" in line and "EVENTS" in line:
                lost += 1
            event = trace_event(line.rstrip("\n"))
            if event:
                events.append(event)
    os.makedirs(directory, exist_ok=True)
    name = re.sub(r"[^\w.-]+", "_", request.node.nodeid.replace("::", "__"))
    with open(os.path.join(directory, name + ".ndjson"), "w") as out:
        for event in events:
            out.write(json.dumps(event) + "\n")
    assert not lost, f"the trace of the protocol lost events: {lost}"


@contextmanager
def kernel_messages():
    """Collects into a list the kernel messages logged while the block runs."""
    fd = os.open("/dev/kmsg", os.O_RDONLY | os.O_NONBLOCK)
    os.lseek(fd, 0, os.SEEK_END)
    messages = []
    try:
        yield messages
    finally:
        messages.extend(read_kmsg(fd))
        os.close(fd)


def warned(action, text, attempts=8):
    """Whether the driver logs a message with this text when the action runs.

    The messages that I/O can repeat are rate limited, 10 in 5 s for each place in the code of a device,
    and earlier tests may have used them up, so the action runs again for up to that long.
    """
    for _ in range(attempts):
        with kernel_messages() as messages:
            action()
        if any(text in message for message in messages):
            return True
        time.sleep(1)
    return False


def read_kmsg(fd):
    global kernel_log_overruns
    while True:
        try:
            record = os.read(fd, 8192).decode(errors="replace")
        except OSError as error:
            if error.errno == errno.EAGAIN:
                return
            if error.errno == errno.EPIPE:  # the ring buffer overran our position
                kernel_log_overruns += 1
                continue
            raise
        yield record.partition(";")[2].partition("\n")[0]


@dataclass
class Stack:
    """A dcorr device on top of a fresh, zeroed and formatted lower device."""

    lower_sectors: int
    lower_path: str
    upper_path: str
    table: str
    lower: BlockDevice | None = None
    upper: BlockDevice | None = None
    columns: int = COLUMNS
    parity_columns: int = PARITY_COLUMNS
    group_sectors: int = GROUP_SECTORS
    # None: that of the test, harness.INTERLEAVE
    interleave: int | None = None

    @property
    def sectors(self):
        return self.lower_layout.capacity

    @property
    def lower_layout(self):
        return layout(self.lower_sectors, self.group_sectors, self.columns, self.parity_columns, self.interleave)

    def status(self):
        return device_status()

    def drop_metadata(self):
        drop_metadata()

    def map_waits(self):
        """How many times the driver made a read wait for a place among the reads and jobs in flight."""
        return self.status()["map_waits"]

    def open(self):
        self.lower = BlockDevice(self.lower_path)
        self.upper = BlockDevice(self.upper_path)

    def close(self):
        for device in (self.upper, self.lower):
            if device:
                device.close()

    def recreate_upper(self):
        """Removes the dcorr device and creates it again on the same data."""
        self.upper.close()
        dmsetup_remove(UPPER_NAME)
        run("dmsetup", "create", UPPER_NAME, stdin=self.table)
        self.upper = BlockDevice(self.upper_path)


def create_dcorr(path, lower_sectors, format=True, group_sectors=GROUP_SECTORS):
    """Puts the driver on a device as UPPER_NAME, formatting the device first unless told otherwise."""
    if format:
        format_device(path, group_sectors=group_sectors)
    run("dmsetup", "create", UPPER_NAME, stdin=f"0 {capacity(lower_sectors, group_sectors)} dcorr {path}\n")


def make_lower(sectors, name=LOWER_NAME, offset_mib=0):
    """A zeroed dm-linear region of the test disk, at the start unless told otherwise."""
    run("dmsetup", "create", name, stdin=f"0 {sectors} linear {TEST_DISK} {offset_mib * 2048}\n")
    path = f"/dev/mapper/{name}"
    # Direct, so that nothing of this stays in the page cache of the test disk.
    run("dd", "if=/dev/zero", f"of={path}", "bs=1M", "oflag=direct", "iflag=count_bytes", f"count={sectors * 512}")
    return path


@pytest.fixture
def make_stack():
    """Creates a device of the requested size; for the usual size use `stack`."""
    stacks = []

    def create(lower_mib=DEFAULT_LOWER_MIB, columns=COLUMNS, parity_columns=PARITY_COLUMNS, group_sectors=GROUP_SECTORS,
               interleave=None):
        sectors = lower_mib * 2048
        lower_path = make_lower(sectors)
        # m / c, which dcorrsetup rounds back to m
        format_device(lower_path, group_sectors=group_sectors, columns=columns,
                      redundancy=repr(parity_columns / columns), interleave=interleave)
        size = layout(sectors, group_sectors, columns, parity_columns, interleave).capacity
        table = f"0 {size} dcorr {lower_path}\n"
        run("dmsetup", "create", UPPER_NAME, stdin=table)
        stack = Stack(sectors, lower_path, f"/dev/mapper/{UPPER_NAME}", table, columns=columns,
                      parity_columns=parity_columns, group_sectors=group_sectors, interleave=interleave)
        stack.open()
        stacks.append(stack)
        return stack

    yield create

    for stack in stacks:
        stack.close()
    dmsetup_remove(UPPER_NAME)
    dmsetup_remove(LOWER_NAME)


@pytest.fixture
def stack(make_stack):
    return make_stack()


@pytest.fixture
def make_drive():
    """Creates an emulated drive of the requested size, see drive.py, with nothing on it."""
    drives = []

    def create(lower_mib=DEFAULT_LOWER_MIB):
        drives.append(Drive(lower_mib * 2048))
        return drives[-1]

    yield create

    dmsetup_remove(UPPER_NAME)
    for drive in drives:
        drive.close()


@dataclass
class EmulatedStack(Stack):
    """The driver on an emulated drive, which the test reaches as `drive`."""

    drive: Drive | None = None

    def up(self, *options):
        """Creates the device of the driver, as after a start of the host."""
        run("dmsetup", "create", *options, UPPER_NAME, stdin=self.table)
        self.upper = BlockDevice(self.upper_path, bool(options))

    def down(self):
        """Removes it, which writes back and syncs."""
        self.upper.close()
        dmsetup_remove(UPPER_NAME)

    def restart_host(self, *options, state=None):
        """The host goes at once and starts again, the drive powered all along: its cache is as it was, or as at a
        moment of the past, state."""
        trace_mark("Replaced")
        with self.drive.host_gone(state):
            self.down()
        self.up(*options)

    def lose_power(self, keeps=lambda sector: False, state=None):
        """The power goes: of the cache of the drive only the sectors keeps names are left; state: at a moment of
        the past, as drive.state_after gives it."""
        trace_mark("Replaced")
        state = state or self.drive.state()
        state.lose_power(keeps)
        with self.drive.host_gone(state):
            self.down()
        self.up()


@pytest.fixture
def emulated(make_drive):
    """The driver on an emulated drive of the usual size, formatted and durable, with no request counted yet."""
    drive = make_drive()
    format_device(drive.path)
    stack = EmulatedStack(drive.sectors, drive.path, f"/dev/mapper/{UPPER_NAME}",
                          f"0 {capacity(drive.sectors)} dcorr {drive.path}\n", drive=drive)
    stack.lower = BlockDevice(drive.path)
    stack.lower.flush()
    stack.up()
    drive.forget()
    yield stack
    stack.close()


@pytest.fixture
def other_stack():
    """A second device of the driver, OTHER_NAME, on a lower device of its own further on the test disk."""
    sectors = DEFAULT_LOWER_MIB * 2048
    lower_path = make_lower(sectors, name=OTHER_LOWER_NAME, offset_mib=OTHER_LOWER_OFFSET_MIB)
    format_device(lower_path)
    table = f"0 {capacity(sectors)} dcorr {lower_path}\n"
    run("dmsetup", "create", OTHER_NAME, stdin=table)
    other = Stack(sectors, lower_path, f"/dev/mapper/{OTHER_NAME}", table)
    other.open()
    yield other
    other.close()
    dmsetup_remove(OTHER_NAME)
    dmsetup_remove(OTHER_LOWER_NAME)
