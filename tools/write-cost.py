#!/usr/bin/env python3
"""Counts what a write costs below: the bytes and requests the driver sends to the lower device, by kind.

Runs on a VM of its own on this host, a copy of the development VM of deploy/vm.sh with its own directory, port and a
larger test disk, so that neither the development VM nor the farm is touched. For each configuration (k + m, the size
of a group, D of deferred parity) the device is formatted afresh for each workload, and each phase of a workload is
traced: block_rq_issue of the lower device through trace-cmd, every request put in its place of the layout (data,
parity, leading and trailing copies of the metadata, of the bitmap of written chunks and of the bitmap of dirty
stripes, superblock), then summed. A phase ends with a flush, the wait until nothing is dirty, deferred or marked for
its resync, and a second flush and wait, so that what the writes leave to do is counted with them. From the same trace:
how far apart a data member and the parities of its stripe are written, in time and in bytes written between them,
with and without a flush between them.

    tools/write-cost.py setup [--disk-size 8G]       # copy the image of the development VM, which must be stopped
    tools/write-cost.py run [-c CONFIG...] [-w WORKLOAD...] [--seq-mib N] [--random-mib N] [--keep]
    tools/write-cost.py report RESULTS.jsonl...      # the tables again, from the results of runs
    tools/write-cost.py stop                         # shut the VM down

A configuration is K+M/GROUP/D[/U], as 30+2/1G/0, 4+2/32M/m or 4+2/1G/0/1024 (D a number or m, U the interleave unit
of D45, 128 if not given). The workloads: one (a single chunk, to check the counting by eye), seq (a first write in a
row, its rewrite, then small random rewrites over it), rand (small random first writes), seq-fsync (a first write in a
row with a flush every --fsync-mib). The results go to ~/.cache/dcorr-cost/<time>/results.jsonl, one line per phase.
The bytes do not depend on the kernel; the times do, and on the debug kernel of the VM they are only relative. See
docs/en/DEPLOY.md.
"""

import argparse
import bisect
import datetime
import getpass
import json
import os
import re
import shlex
import shutil
import signal
import statistics
import subprocess
import sys
import time
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
DEV_VM_DIR = Path(os.environ.get("CORRDM_VM_DIR", Path.home() / "vms" / "corrdm"))
COST_VM_DIR = Path.home() / "vms" / "corrdm-cost"
COST_PORT = 2226
RESULTS_DIR = Path.home() / ".cache" / "dcorr-cost"
# DEFAULT_INTERLEAVE_CHUNKS of src/dcorr-format.h, the default of dcorrsetup
DEFAULT_INTERLEAVE = 128
DEFAULT_CONFIGS = ("30+2/1G/0", "30+2/1G/m", "30+2/32M/0", "30+2/32M/m",
                   "4+2/1G/0", "4+2/1G/m", "4+2/32M/0", "4+2/32M/m")
WORKLOADS = {
    "one": ("one",),
    "seq": ("seq-first", "seq-rewrite", "rand-rewrite"),
    "rand": ("rand-first",),
    "seq-fsync": ("seq-fsync",),
}
DEFAULT_WORKLOADS = ("one", "seq", "rand", "seq-fsync")
GUEST_TIMEOUT = 4 * 3600

# In the guest.
NAME = "dcorr-cost"
LOWER = "/dev/vdb"
UPPER = f"/dev/mapper/{NAME}"
TRACE_FILE = "/var/tmp/dcorr-cost.dat"
TRACE_LOG = "/var/tmp/dcorr-cost.log"
TRACEFS = "/sys/kernel/tracing"
IDLE_SECONDS = 1800
# What a request is, as block_rq_issue prints it: the device, the flags, the bytes, the command, the sector and the
# sectors (TP_printk of include/trace/events/block.h).
REQUEST = re.compile(r"\s(\d+\.\d+):\s+block_rq_issue:\s+(\d+),(\d+)\s+(\S+)\s+(\d+)\s+\([^)]*\)\s+(\d+)\s+\+\s+(\d+)"
                     r".*\[([^\]]*)\]\s*$")
KINDS = ("data", "parity", "metadata-lead", "metadata-trail", "bitmap-lead", "bitmap-trail", "log-lead", "log-trail",
         "superblock", "other")
COUNTERS = ("streets", "stripe_ops", "rmw_chunks", "rmw_parity", "log_writes", "deferred_chunks", "defer_reads",
            "catch_ups", "new_parity_full", "barriers", "crowded_flushes", "settle_reads", "metadata_loads",
            "parity_waits", "free_waits")


def log(text):
    print(f"{datetime.datetime.now():%H:%M:%S} {text}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- configurations


def parse_config(text):
    """K+M/GROUP/D[/U] into a dict; GROUP in M or G, D a number or m, U the interleave unit (D45), 128 if not given."""
    match = re.fullmatch(r"(\d+)\+(\d+)/(\d+)([MG])/(\d+|m)(?:/(\d+))?", text)
    if not match:
        raise argparse.ArgumentTypeError(
            f"a configuration is K+M/GROUP/D[/U], as 30+2/1G/m or 4+2/1G/0/1024, not {text}")
    k, m, size, unit, d, interleave = match.groups()
    interleave = int(interleave) if interleave else DEFAULT_INTERLEAVE
    if not 1 <= interleave <= 1024:
        raise argparse.ArgumentTypeError(f"U must be from 1 to 1024 in {text}")
    k, m = int(k), int(m)
    group_mib = int(size) * (1024 if unit == "G" else 1)
    defer = m if d == "m" else int(d)
    if not 0 <= defer <= m:
        raise argparse.ArgumentTypeError(f"D must be from 0 to m in {text}")
    return {"name": text, "k": k, "m": m, "group_mib": group_mib, "defer": defer, "interleave": interleave}


# ---------------------------------------------------------------- the guest


def guest_imports():
    sys.path.insert(0, str(REPO_DIR / "tests"))
    global harness, conftest
    import harness  # noqa: F401
    import conftest  # noqa: F401


def sh(*argv, **options):
    return subprocess.run(argv, check=True, capture_output=True, text=True, **options).stdout


def disk_stat(device):
    """Reads and writes done, sectors of each, and requests in flight, from /sys/block/<device>/stat."""
    fields = list(map(int, Path(f"/sys/block/{device}/stat").read_text().split()))
    return {"reads": fields[0], "read_sectors": fields[2], "writes": fields[4], "write_sectors": fields[6],
            "in_flight": fields[8]}


def upper_block():
    return os.path.basename(os.path.realpath(UPPER))


def remove_devices():
    for name in (NAME, "dcorr"):
        if subprocess.run(["dmsetup", "info", name], capture_output=True).returncode == 0:
            sh("dmsetup", "remove", name)


def create_device(config):
    """Formats the lower device for the configuration and creates the target with its D; returns its layout."""
    remove_devices()
    columns = config["k"] + config["m"]
    redundancy = repr(config["m"] / columns)
    harness.format_device(LOWER, force=True, group_sectors=config["group_mib"] * 2048, columns=columns,
                          redundancy=redundancy, interleave=config["interleave"])
    table = harness.table_line(LOWER).strip()
    if config["defer"]:
        assert len(table.split()) == 4, f"the table line has optional arguments already: {table}"
        table += f" 2 defer_parity {config['defer']}"
    subprocess.run(["dmsetup", "create", NAME], input=table + "\n", text=True, check=True)
    lower_sectors = int(sh("blockdev", "--getsz", LOWER))
    layout = harness.layout(lower_sectors, config["group_mib"] * 2048, columns, config["m"], config["interleave"])
    capacity = int(table.split()[1])
    assert layout is not None and layout.capacity == capacity, f"the layout of the tests gives {layout}, not {table}"
    return layout


def flush():
    fd = os.open(UPPER, os.O_RDWR)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def wait_idle():
    """Waits until nothing is dirty, deferred, marked for its resync or in flight below, twice in a row."""
    deadline, calm = time.monotonic() + IDLE_SECONDS, 0
    lower = os.path.basename(LOWER)
    while calm < 2:
        status = conftest.device_status(NAME)
        busy = status["dirty"] or status["deferred_stripes"] or status["resync_pending"] or disk_stat(lower)["in_flight"]
        calm = 0 if busy else calm + 1
        assert time.monotonic() < deadline, f"the device did not settle: {status}"
        time.sleep(0.2)


def settle():
    flush()
    wait_idle()
    flush()
    wait_idle()


def fio(name, **options):
    argv = ["fio", f"--name={name}", f"--filename={UPPER}", "--direct=1", "--ioengine=libaio", "--numjobs=1",
            "--group_reporting", "--output-format=terse"]
    argv += [f"--{key}={value}" for key, value in options.items()]
    sh(*argv, timeout=GUEST_TIMEOUT)


def write_one():
    fd = os.open(UPPER, os.O_WRONLY | os.O_DIRECT)
    try:
        import mmap
        buffer = mmap.mmap(-1, 4096)
        buffer.write(os.urandom(4096))
        os.pwrite(fd, buffer, 0)
    finally:
        os.close(fd)


def phase_action(phase, args):
    seq = dict(rw="write", bs="1M", iodepth=4, offset=0, size=f"{args.seq_mib}M")
    rand = dict(rw="randwrite", bs="4k", iodepth=16, offset=0, size=f"{args.seq_mib}M", io_size=f"{args.random_mib}M",
                randseed=1234, random_generator="tausworthe64")
    return {
        "one": (write_one, 4096),
        "seq-first": (lambda: fio(phase, **seq), args.seq_mib << 20),
        "seq-rewrite": (lambda: fio(phase, **seq), args.seq_mib << 20),
        "rand-rewrite": (lambda: fio(phase, **rand), args.random_mib << 20),
        "rand-first": (lambda: fio(phase, **rand), args.random_mib << 20),
        # fsync= of fio counts writes: of 1 MiB each here
        "seq-fsync": (lambda: fio(phase, fsync=args.fsync_mib, **seq), args.seq_mib << 20),
    }[phase]


class Trace:
    """trace-cmd recording block_rq_issue of the lower device."""

    def __enter__(self):
        rdev = os.stat(LOWER).st_rdev
        devt = os.major(rdev) << 20 | os.minor(rdev)
        self.lost = self.overruns = 0
        self.log = open(TRACE_LOG, "w+")
        self.process = subprocess.Popen(
            ["trace-cmd", "record", "-b", "65536", "-e", "block:block_rq_issue", "-f", f"dev=={devt}",
             "-o", TRACE_FILE], stdout=self.log, stderr=subprocess.STDOUT)
        # trace-cmd says when it records only to a terminal, so its recorders are awaited by tracefs instead.
        deadline = time.monotonic() + 60
        while not (Path(TRACEFS, "tracing_on").read_text().strip() == "1"
                   and Path(TRACEFS, "events/block/block_rq_issue/enable").read_text().strip() == "1"):
            if self.process.poll() is not None or time.monotonic() > deadline:
                self.log.seek(0)
                raise RuntimeError("trace-cmd did not start: " + self.log.read())
            time.sleep(0.1)
        time.sleep(1)
        return self

    def __exit__(self, *exception):
        self.process.send_signal(signal.SIGINT)
        self.process.wait(timeout=600)
        self.log.seek(0)
        self.overruns = sum(int(n) for n in re.findall(r"overrun:\s*(\d+)", self.log.read()))
        self.log.close()

    def requests(self):
        """(time, flags, sector, sectors, command) of each request, in order of time."""
        report = subprocess.Popen(["trace-cmd", "report", "-i", TRACE_FILE], stdout=subprocess.PIPE, text=True,
                                  stderr=subprocess.DEVNULL)
        self.lost = 0
        for line in report.stdout:
            match = REQUEST.search(line)
            if match:
                stamp, _, _, flags, _, sector, sectors, command = match.groups()
                yield float(stamp), flags, int(sector), int(sectors), re.sub(r"[/:]\S*$", "", command)
            elif "LOST" in line:
                self.lost += int((re.findall(r"LOST (\d+)", line) or ["1"])[0])
        report.wait()


class Places:
    """Where each sector of the lower device belongs: kinds by intervals, slots by their region."""

    def __init__(self, layout):
        self.layout = layout
        spans = []
        for group in range(layout.groups):
            start = layout.group_start(group)
            spans.append((start, start + harness.SUPERBLOCK_SECTORS, "superblock", None))
            bitmap = layout.bitmap_blocks * harness.BITMAP_BLOCK_SECTORS
            dirty = layout.dirty_blocks * harness.BITMAP_BLOCK_SECTORS
            spans.append((layout.lead_bitmap_start(group), layout.lead_bitmap_start(group) + bitmap, "bitmap-lead", None))
            spans.append((layout.trail_bitmap_start(group), layout.trail_bitmap_start(group) + bitmap, "bitmap-trail",
                          None))
            spans.append((layout.dirty_start(group), layout.dirty_start(group) + dirty, "log-lead", None))
            spans.append((layout.trail_dirty_start(group), layout.trail_dirty_start(group) + dirty, "log-trail", None))
            for index in range(layout.regions_of_group(group)):
                region = group * layout.group_regions + index
                at, meta = layout.region_start(region), layout.region_metadata_sectors
                spans.append((at, at + meta, "metadata-trail", None))
                spans.append((at + meta, at + 2 * meta, "metadata-lead", None))
                spans.append((at + 2 * meta, at + layout.region_sectors, "slots", region))
        spans.sort()
        for before, after in zip(spans, spans[1:]):
            assert before[1] <= after[0], f"places overlap: {before} {after}"
        self.spans = spans
        self.starts = [span[0] for span in spans]
        self.data_columns = layout.columns - layout.parity_columns

    def pieces(self, sector, sectors):
        """Splits a request into (kind, sectors, slot or None), a slot for each chunk of data or parity."""
        end = sector + sectors
        while sector < end:
            index = bisect.bisect_right(self.starts, sector) - 1
            span = self.spans[index] if index >= 0 else None
            if span is None or sector >= span[1]:
                following = self.starts[index + 1] if index + 1 < len(self.starts) else end
                stop = min(end, following)
                yield "other", stop - sector, None
                sector = stop
                continue
            start, stop, kind, region = span
            stop = min(stop, end)
            if kind != "slots":
                yield kind, stop - sector, None
                sector = stop
                continue
            base = start + 0
            while sector < stop:
                chunk_end = min(stop, base + ((sector - base) // harness.DATA_SECTORS + 1) * harness.DATA_SECTORS)
                slot = region * self.layout.region_chunks + (sector - base) // harness.DATA_SECTORS
                column = self.layout.slot_column(slot)
                yield ("parity" if column >= self.data_columns else "data"), chunk_end - sector, slot
                sector = chunk_end


def summarize(values):
    if not values:
        return None
    ordered = sorted(values)
    return {"n": len(ordered), "median": statistics.median(ordered),
            "p90": ordered[min(len(ordered) - 1, int(0.9 * len(ordered)))], "max": ordered[-1]}


def request_flags(flags):
    """The operation of a request and whether a flush comes before it and FUA after, from the flags block_rq_issue
    prints (blk_fill_rwbs in block/blk-core.c): F for a flush before, the operation (W, R, D, DE, F, N), F for FUA."""
    before = len(flags) > 1 and flags[0] == "F" and flags[1] in "WRDFN"
    rest = flags[1:] if before else flags
    op, rest = rest[:1], rest[1:]
    if op == "D" and rest.startswith("E"):
        rest = rest[1:]
    return op, before, rest.startswith("F")


def analyse(trace, places, m):
    """Sums the requests by kind and finds how far apart the members of a stripe are written."""
    layout = places.layout
    sums = {kind: {"read_bytes": 0, "write_bytes": 0, "reads": 0, "writes": 0} for kind in KINDS}
    flushes = fua = preflush = discards = 0
    written = 0
    flushes_seen = 0
    waiting = {}  # stripe -> list of [time, bytes written before, flushes seen, parities still to come]
    distances = {"by age": {"ms": [], "mib": []}, "with a flush between": {"ms": [], "mib": []}}
    last = {"by age": {"ms": [], "mib": []}, "with a flush between": {"ms": [], "mib": []}}
    parity_seen = {}  # stripe -> time of the last parity of it written
    first_time = last_time = None
    readers = {}
    for stamp, flags, sector, sectors, command in trace.requests():
        first_time = stamp if first_time is None else first_time
        last_time = stamp
        op, before, after = request_flags(flags)
        if before:
            preflush += op != "F"
            flushes_seen += 1
        if op == "F":
            flushes += 1
            flushes_seen += not before
            continue
        if op == "D":
            discards += 1
            continue
        if op not in "RW":
            continue
        if op == "W" and after:
            fua += 1
        if op == "R":
            readers[command] = readers.get(command, 0) + sectors * 512
        counted = set()
        for kind, piece, slot in places.pieces(sector, sectors):
            entry = sums[kind]
            entry["read_bytes" if op == "R" else "write_bytes"] += piece * 512
            if kind not in counted:
                entry["reads" if op == "R" else "writes"] += 1
                counted.add(kind)
            if op != "W" or slot is None:
                continue
            stripe = layout.stripe_number(slot)
            if kind == "data":
                waiting.setdefault(stripe, []).append([stamp, written, flushes_seen, set(range(m)),
                                                       parity_seen.get(stripe)])
            else:
                parity_seen[stripe] = stamp
                parity = layout.slot_column(slot) - places.data_columns
                kept = []
                for member in waiting.get(stripe, []):
                    if parity in member[3]:
                        member[3].discard(parity)
                        bucket = "with a flush between" if flushes_seen > member[2] else "by age"
                        ms, mib = (stamp - member[0]) * 1000, (written - member[1]) / 2**20
                        distances[bucket]["ms"].append(ms)
                        distances[bucket]["mib"].append(mib)
                        if not member[3]:
                            last[bucket]["ms"].append(ms)
                            last[bucket]["mib"].append(mib)
                    if member[3]:
                        kept.append(member)
                if kept:
                    waiting[stripe] = kept
                else:
                    waiting.pop(stripe, None)
        if op == "W":
            written += sectors * 512
    never = sum(len(members) for members in waiting.values())
    # A member with no parity after it: how long before it a parity of its stripe was written, if ever
    before = [(member[0] - member[4]) * 1000 for members in waiting.values() for member in members
              if member[4] is not None]
    return {
        "kinds": sums,
        "flushes": flushes, "fua_writes": fua, "preflush_writes": preflush, "discards": discards,
        "traced_seconds": (last_time - first_time) if first_time is not None else 0,
        "to_each_parity": {bucket: {unit: summarize(values) for unit, values in d.items()}
                           for bucket, d in distances.items()},
        "to_the_last_parity": {bucket: {unit: summarize(values) for unit, values in d.items()}
                               for bucket, d in last.items()},
        "members_without_parity": never,
        "members_without_parity_parity_before_ms": summarize(before),
        "read_bytes_by_command": readers,
    }


def run_phase(config, phase, places, args):
    action, user_bytes = phase_action(phase, args)
    lower, upper = os.path.basename(LOWER), upper_block()
    status_before, lower_before, upper_before = conftest.device_status(NAME), disk_stat(lower), disk_stat(upper)
    log(f"{config['name']} {phase}")
    # udev probes a block device closed after a write, through the driver; its reads wait until the trace is over.
    sh("udevadm", "control", "--stop-exec-queue")
    try:
        with Trace() as trace:
            start = time.monotonic()
            action()
            written = time.monotonic() - start
            settle()
            seconds = time.monotonic() - start
    finally:
        sh("udevadm", "control", "--start-exec-queue")
        sh("udevadm", "settle")
    status_after, lower_after, upper_after = conftest.device_status(NAME), disk_stat(lower), disk_stat(upper)
    result = analyse(trace, places, config["m"])
    result.update({
        "config": config["name"], "k": config["k"], "m": config["m"], "group_mib": config["group_mib"],
        "defer": config["defer"], "interleave": config["interleave"], "phase": phase, "user_bytes": user_bytes,
        "upper_write_bytes": (upper_after["write_sectors"] - upper_before["write_sectors"]) * 512,
        "lower_write_bytes": (lower_after["write_sectors"] - lower_before["write_sectors"]) * 512,
        "lower_read_bytes": (lower_after["read_sectors"] - lower_before["read_sectors"]) * 512,
        "lower_writes": lower_after["writes"] - lower_before["writes"],
        "lower_reads": lower_after["reads"] - lower_before["reads"],
        "counters": {name: status_after[name] - status_before[name] for name in COUNTERS},
        "write_seconds": written, "seconds": seconds, "overruns": trace.overruns, "lost": trace.lost,
    })
    traced = sum(entry["write_bytes"] for entry in result["kinds"].values())
    if traced != result["lower_write_bytes"] or trace.overruns or trace.lost:
        log(f"warning: the trace saw {traced} bytes written, the disk {result['lower_write_bytes']}, "
            f"{trace.overruns} overruns, {trace.lost} lost")
    if result["kinds"]["other"]["write_bytes"] or result["kinds"]["other"]["read_bytes"]:
        log("warning: requests outside every place of the layout")
    return result


def guest(args):
    guest_imports()
    if subprocess.run(["systemd-detect-virt", "--vm", "--quiet"]).returncode:
        sys.exit("error: not a virtual machine, refusing to overwrite /dev/vdb")
    for config in args.config:
        for workload in args.workload:
            places = Places(create_device(config))
            for phase in WORKLOADS[workload]:
                print(json.dumps(run_phase(config, phase, places, args)), flush=True)
    remove_devices()


# ---------------------------------------------------------------- the host


def vm_environment(args):
    return {**os.environ, "CORRDM_VM_DIR": str(args.vm_dir), "CORRDM_SSH_PORT": str(args.port),
            "CORRDM_TEST_DISK_DIR": str(args.vm_dir / "disk"), "CORRDM_TEST_DISK_SIZE": args.disk_size,
            "CORRDM_CPUS": str(args.cpus), "CORRDM_MEMORY": args.memory, "CORRDM_GUEST_USER": getpass.getuser(),
            "CORRDM_TEST_TIMEOUT": str(GUEST_TIMEOUT)}


def vm_sh(args, *arguments, **options):
    return subprocess.run([str(REPO_DIR / "deploy" / "vm.sh"), *arguments], env=vm_environment(args), check=True,
                          **options)


def running(directory):
    pid_file = directory / "vm.pid"
    if not pid_file.exists():
        return False
    comm = Path(f"/proc/{pid_file.read_text().strip()}/comm")
    return comm.exists() and comm.read_text().startswith("qemu")


def setup(args):
    if running(DEV_VM_DIR):
        sys.exit(f"error: the development VM in {DEV_VM_DIR} is running; stop it first (deploy/vm.sh stop)")
    if running(args.vm_dir):
        sys.exit(f"error: the VM in {args.vm_dir} is running; stop it first (tools/write-cost.py stop)")
    args.vm_dir.mkdir(parents=True, exist_ok=True)
    log(f"flattening {DEV_VM_DIR}/root.qcow2 into {args.vm_dir}/root.qcow2")
    subprocess.run(["qemu-img", "convert", "-O", "qcow2", str(DEV_VM_DIR / "root.qcow2"),
                    str(args.vm_dir / "root.qcow2.new")], check=True)
    (args.vm_dir / "root.qcow2.new").rename(args.vm_dir / "root.qcow2")
    for name in ("id_ed25519", "id_ed25519.pub", "seed.iso"):
        shutil.copy2(DEV_VM_DIR / name, args.vm_dir / name)
    disk = args.vm_dir / "disk" / "vdb.img"
    if disk.exists():
        disk.unlink()
        log(f"removed the old test disk {disk}; the next start creates one of {args.disk_size}")


def git_state():
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_DIR, capture_output=True, text=True)
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "src", "tools", "tests"], cwd=REPO_DIR,
                           capture_output=True, text=True)
    return head.stdout.strip() + ("+changes" if dirty.stdout.strip() else "")


def run(args):
    if not (args.vm_dir / "root.qcow2").exists():
        sys.exit(f"error: no VM in {args.vm_dir}, run: tools/write-cost.py setup")
    out = args.out or RESULTS_DIR / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    results = out / "results.jsonl"
    tree = git_state()
    log(f"results in {results}, tree {tree}")
    vm_sh(args, "start")
    # A run cut short leaves its device, which deploy/vm.sh reinit does not know.
    vm_sh(args, "ssh", f"sudo dmsetup remove {NAME} 2>/dev/null || true")
    vm_sh(args, "reinit")
    guest_argv = ["sudo", "python3", "corrdm/tools/write-cost.py", "guest", "--seq-mib", str(args.seq_mib),
                  "--random-mib", str(args.random_mib), "--fsync-mib", str(args.fsync_mib),
                  "-c", *[config["name"] for config in args.config], "-w", *args.workload]
    rows = []
    try:
        with open(results, "a") as file:
            process = subprocess.Popen([str(REPO_DIR / "deploy" / "vm.sh"), "ssh", shlex.join(guest_argv)],
                                       env=vm_environment(args), stdout=subprocess.PIPE, text=True)
            for line in process.stdout:
                row = json.loads(line)
                row["tree"] = tree
                file.write(json.dumps(row) + "\n")
                file.flush()
                rows.append(row)
                print_rows([row], header=len(rows) == 1)
            code = process.wait(timeout=GUEST_TIMEOUT)
            if code:
                sys.exit(f"error: the guest failed with {code}; results so far in {results}")
    finally:
        if not args.keep:
            vm_sh(args, "stop")
    print()
    report_rows(rows)
    log(f"results in {results}")


def mib(value):
    return value / 2**20


def print_rows(rows, header=True):
    if header:
        print(f"{'config':<12} {'phase':<13} {'user':>7} {'below':>8} {'x':>5} {'data':>7} {'parity':>7} "
              f"{'meta':>7} {'log':>6} {'bitmap':>6} {'read':>7} {'writes':>7} {'flush':>5} {'fua':>5} {'s':>6}")
    for row in rows:
        kinds = row["kinds"]
        meta = kinds["metadata-lead"]["write_bytes"] + kinds["metadata-trail"]["write_bytes"]
        logs = kinds["log-lead"]["write_bytes"] + kinds["log-trail"]["write_bytes"]
        bitmap = kinds["bitmap-lead"]["write_bytes"] + kinds["bitmap-trail"]["write_bytes"]
        below = sum(entry["write_bytes"] for entry in kinds.values())
        reads = sum(entry["read_bytes"] for entry in kinds.values())
        writes = sum(entry["writes"] for entry in kinds.values())
        print(f"{row['config']:<12} {row['phase']:<13} {mib(row['user_bytes']):7.1f} {mib(below):8.1f} "
              f"{below / row['user_bytes']:5.2f} {mib(kinds['data']['write_bytes']):7.1f} "
              f"{mib(kinds['parity']['write_bytes']):7.1f} {mib(meta):7.1f} {mib(logs):6.2f} {mib(bitmap):6.2f} "
              f"{mib(reads):7.1f} {writes:7d} {row['flushes']:5d} {row['fua_writes']:5d} {row['seconds']:6.1f}",
              flush=True)


def report_rows(rows):
    print("MiB written below by kind (meta: both copies of the metadata, log: the bitmap of dirty stripes), x: "
          "below / user, read: MiB read below")
    print_rows(rows)
    print()
    print("From a data member to the last parity of its stripe written after it: median / p90 / max, "
          "in ms and in MiB written below between them")
    for row in rows:
        for bucket, units in row["to_the_last_parity"].items():
            if units["ms"] is None:
                continue
            ms, size = units["ms"], units["mib"]
            print(f"{row['config']:<12} {row['phase']:<13} {bucket:<21} n {ms['n']:7d}  "
                  f"ms {ms['median']:9.1f} {ms['p90']:9.1f} {ms['max']:9.1f}  "
                  f"MiB {size['median']:8.2f} {size['p90']:8.2f} {size['max']:8.2f}")
        if row["members_without_parity"]:
            print(f"{row['config']:<12} {row['phase']:<13} {row['members_without_parity']} members written with "
                  "no parity of their stripe after them")
            before = row.get("members_without_parity_parity_before_ms")
            if before:
                print(f"{'':<26} of them {before['n']} with a parity of their stripe written before them, "
                      f"by {before['median']:.1f} / {before['p90']:.1f} / {before['max']:.1f} ms (median / p90 / max)")


def report(args):
    rows = []
    for path in args.results:
        with open(path) as file:
            rows += [json.loads(line) for line in file if line.strip()]
    report_rows(rows)


def stop(args):
    vm_sh(args, "stop")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    def vm_options(command):
        command.add_argument("--vm-dir", type=Path, default=COST_VM_DIR, help=f"the VM (default {COST_VM_DIR})")
        command.add_argument("--port", type=int, default=COST_PORT, help=f"its port of SSH (default {COST_PORT})")
        command.add_argument("--disk-size", default="8G", help="its test disk, made at its first start (default 8G)")
        command.add_argument("--cpus", type=int, default=4)
        command.add_argument("--memory", default="4G")

    def load_options(command):
        command.add_argument("--seq-mib", type=int, default=2048, help="MiB written in a row (default 2048)")
        command.add_argument("--random-mib", type=int, default=256,
                             help="MiB of random writes of 4 KiB, over the first --seq-mib (default 256)")
        command.add_argument("--fsync-mib", type=int, default=16, help="MiB between flushes in seq-fsync (default 16)")
        command.add_argument("-c", "--config", type=parse_config, nargs="+",
                             default=[parse_config(c) for c in DEFAULT_CONFIGS],
                             help="K+M/GROUP/D[/U], as 30+2/1G/m or 4+2/1G/0/1024, U the interleave unit, 128 if "
                                  "not given (default: 30+2 and 4+2, 1G and 32M, D 0 and m)")
        command.add_argument("-w", "--workload", nargs="+", choices=WORKLOADS, default=list(DEFAULT_WORKLOADS))

    command = commands.add_parser("setup", help="copy the image of the development VM into the VM of this tool")
    vm_options(command)
    command = commands.add_parser("run", help="count the cost of the workloads in each configuration")
    vm_options(command)
    load_options(command)
    command.add_argument("--out", type=Path, help=f"directory of the results (default {RESULTS_DIR}/<time>)")
    command.add_argument("--keep", action="store_true", help="leave the VM running at the end")
    command = commands.add_parser("report", help="print the tables of results again")
    command.add_argument("results", nargs="+", type=Path)
    command = commands.add_parser("stop", help="shut the VM down")
    vm_options(command)
    command = commands.add_parser("guest", help="(inside the VM, as root) format, write and trace")
    load_options(command)

    args = parser.parse_args()
    {"setup": setup, "run": run, "report": report, "stop": stop, "guest": guest}[args.command](args)


if __name__ == "__main__":
    main()
