#!/usr/bin/env python3
"""Check the TLA+ models of the driver (model/, D37, D48) with a model checker, tlx or TLC.

    tools/tlc.py [CONFIG...]           check the model with each configuration, all by default; a directory of
                                       model/cfg, as sync, stands for those in it
    tools/tlc.py --mutations [NAME...] check that TLC fails on each mutation of model/MUTATIONS
    tools/tlc.py --trace FILE...       check that each trace of the driver is a behaviour of the model;
                                       exit 1 when the model refuses one, 2 when one could not be checked
    tools/tlc.py --traces [NAME...]    check the traces of model/traces: ok-* pass, bad-* fail where they say
    tools/tlc.py --status [NAME...]    say which configurations and mutations have a result on the files as they
                                       are, and which have none; nothing is run

The runs go through one queue, --all for the configurations and the mutations together, planned by what each took of the
cores and of the memory the last time, which the tool measures: as many at once as the host has room for but what
--spare leaves free, a core and 3 GB by default. One that needs more memory than it was given goes back with twice that.

With --limit 60 each configuration, or mutation, is stopped after a minute: most of what breaks breaks early, so it
comes first after a change of a model. What has not broken by then has not passed: it is told apart, and the exit code
is 2, as for one stopped over its memory. With --left what has come out as it should is not run again, and what broke
is, so a check whole after the quick one, or after one cut short, does nothing twice. The results are kept in
~/.cache/dcorr-tla by the code they are of, without its comments: a change of it has none.

The configurations are in model/cfg, a directory for each model, and are named without it: no two have one name.
A configuration checks model/Parity.tla, or the module a line of its own names, as
'\\* Module: ParityContract'. One with a line '\\* Known fault: NoSilent' reproduces a fault of the driver as it is, not
fixed yet: it passes while the checker finds that invariant broken.

A configuration named Sim*.cfg is too large to check whole: TLC simulates it instead, following random
behaviours from the start to a depth, and checks the invariants and deadlock on each; --simulate does so
with the configurations given, for a quicker look at the large ones. One with a line '\\* Simulated: why' grew too
large for the memory of this host: a check simulates it too, a mutation still checks it whole.

A trace (D40) is a file of events of the protocol, one JSON object a line, as the tracepoints of the
driver give them. It is projected on each stripe it touches, and model/Trace.tla checks each
projection: TLC takes its events one by one as steps of the actions of model/Parity.tla, choosing
what the driver does not see, and the trace passes once some behaviour takes them all.

The checker runs on the host: it is a model checker, not the driver. tlx, a checker of TLA+ in Rust
that gives the results of TLC with -tlc, is the default; --checker tlc runs TLC itself, the reference.
Each is fetched once, at a pinned version checked by its SHA-256, into ~/.cache/dcorr-tla, and every
run works in a temporary directory there, removed after it, so nothing is left in the tree. tlx needs
a C compiler, cc, for its native code; TLC needs Java 11 or later.
"""

import argparse
import bisect
import collections
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

VERSION = "1.8.0"
SHA256 = "71c10e61d3ffe3b55549a9915142f5e2da106449d83119ee5418524ac719aae7"
URL = f"https://github.com/tlaplus/tlaplus/releases/download/v{VERSION}/tla2tools.jar"

TLX_VERSION = "0.3.0"
TLX_ARCHIVE = f"tlx-x86_64-unknown-linux-gnu-v{TLX_VERSION}"
TLX_URL = f"https://github.com/tlaplus-x/tlx/releases/download/v{TLX_VERSION}/{TLX_ARCHIVE}.tar.gz"
# The archive as SHA256SUMS of the release gives it, and the binary in it.
TLX_ARCHIVE_SHA256 = "02f8158864a0c9dd3796ba0d02ffbd37e46a3853830409ca76bb25212140c534"
TLX_SHA256 = "9d8ee5f36185d9e112a02c1ca28a94f58c62586e138d5c7121aa5736d3fbe2d5"

# The heap of a TLC run on a projected trace: the default, a quarter of the RAM, grows to 8 GB and takes
# 15 s for a run of 1 s, and a few runs at once ran this host out of memory.
TRACE_HEAP = "1g"

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "model"
CONFIGS = MODEL / "cfg"
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "dcorr-tla"
JAR = CACHE / f"tla2tools-{VERSION}.jar"
TLX = CACHE / f"tlx-{TLX_VERSION}" / "tlx"

# The checker of the runs, set by --checker.
CHECKER = "tlx"

# The projections of a trace checked at once, set by --jobs: each is a run of the checker of one worker.
JOBS = os.cpu_count()

# What the queue leaves free of the host, set by --spare: cores, and bytes of RAM.
SPARE = (1, 3 << 30)

# The results of the runs, a line of JSON each: of a configuration, or of a mutation of one.
RESULTS = CACHE / "results.ndjson"

# A run that did not end has one of these for a verdict: it was stopped by --limit, or took more than its share of the
# memory. It is no result, whatever it had not found.
UNDONE = ("time", "memory")

# The runs of the checker under way. They are stopped with the tool, as one left alone goes on for hours.
RUNNING = set()

# Whether the progress of each run is left out, as several go on at once: the queue tells of all of them.
QUIET = False

# What a trace is projected on, set by --on: its stripes, against model/Parity.tla, the blocks of the bitmaps, against
# model/Bitmaps.tla, and the metadata blocks, against model/Copies.tla. A crash of a stripe
# of 30 + 2 has too many outcomes for the first.
PROJECTIONS = ("stripes", "bitmaps", "copies")
ON = PROJECTIONS


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_jar():
    if not JAR.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        print(f"==> Fetching TLC {VERSION}")
        tmp = JAR.with_suffix(".tmp")
        with urllib.request.urlopen(URL) as response, open(tmp, "wb") as f:
            shutil.copyfileobj(response, f)
        tmp.rename(JAR)
    if sha256(JAR) != SHA256:
        sys.exit(f"tlc: {JAR} does not match its SHA-256, remove it and run again")


def fetch_tlx():
    if not TLX.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        print(f"==> Fetching tlx {TLX_VERSION}")
        with tempfile.TemporaryDirectory(prefix="fetch-", dir=CACHE) as tmp:
            archive = Path(tmp) / "tlx.tar.gz"
            with urllib.request.urlopen(TLX_URL) as response, open(archive, "wb") as f:
                shutil.copyfileobj(response, f)
            if sha256(archive) != TLX_ARCHIVE_SHA256:
                sys.exit(f"tlc: {TLX_URL} does not match its SHA-256")
            with tarfile.open(archive) as tar:
                member = tar.getmember(f"{TLX_ARCHIVE}/tlx")
                binary = Path(tmp) / "tlx"
                with tar.extractfile(member) as src, open(binary, "wb") as dst:
                    shutil.copyfileobj(src, dst)
            binary.chmod(0o755)
            TLX.parent.mkdir(exist_ok=True)
            binary.rename(TLX)
    if sha256(TLX) != TLX_SHA256:
        sys.exit(f"tlc: {TLX} does not match its SHA-256, remove it and run again")


def config_path(cfg):
    """The file of a configuration, whatever directory of model/cfg it is in."""
    found = list(CONFIGS.glob(f"*/{cfg}"))
    if len(found) != 1:
        sys.exit(f"tlc: {len(found)} configurations {cfg} in {CONFIGS}, not one")
    return found[0]


def named_configs(names):
    """The configurations named, each by its name, its path or the directory of model/cfg it is in; all without names."""
    configs = []
    for name in names or sorted(path.name for path in CONFIGS.iterdir()):
        name = Path(name).name
        if (CONFIGS / name).is_dir():
            configs += sorted(path.name for path in (CONFIGS / name).glob("*.cfg"))
        else:
            configs.append(config_path(name).name)
    return configs


def module_of(cfg):
    """The module a configuration checks: Parity, unless a line of its own names another, '\\* Module: NAME'."""
    found = re.search(r"^\\\* Module: (\w+)$", config_path(cfg).read_text(), re.M)
    return found[1] if found else "Parity"


def known_fault(cfg):
    """The invariant a configuration is known to break, as '\\* Known fault: NAME' in a line of its own, or None:
    the model of the driver as it is reproduces a fault not fixed yet."""
    found = re.search(r"^\\\* Known fault: (\w+)$", config_path(cfg).read_text(), re.M)
    return found[1] if found else None


def simulated(cfg):
    """Whether a configuration is too large to check whole on this host, as '\\* Simulated: WHY' in a line of its own:
    a check simulates it, as a Sim*.cfg; a mutation still checks it whole, as its violation comes early."""
    return re.search(r"^\\\* Simulated: ", config_path(cfg).read_text(), re.M) is not None


def modules_under(name):
    """The modules of model/ a module is made of: itself and those it extends or has an instance of."""
    path = MODEL / f"{name}.tla"
    if not path.exists():
        return []
    text = path.read_text()
    used = [x.strip() for line in re.findall(r"^EXTENDS (.*)$", text, re.M) for x in line.split(",")]
    used += re.findall(r"^INSTANCE (\w+)", text, re.M)
    return list(dict.fromkeys([name, *(module for x in used for module in modules_under(x))]))


def code_of(text):
    """A module or a configuration without its comments: blanks take their place, as the layout of TLA+ counts."""
    out, depth, i = [], 0, 0
    while i < len(text):
        if text.startswith("(*", i) or depth and text.startswith("*)", i):
            depth += 1 if text[i] == "(" else -1
            out.append("  ")
            i += 2
        elif depth:
            out.append("\n" if text[i] == "\n" else " ")
            i += 1
        elif text.startswith("\\*", i):
            i = text.find("\n", i) if "\n" in text[i:] else len(text)
        elif text[i] == '"':
            end = text.index('"', i + 1) + 1
            out.append(text[i:end])
            i = end
        else:
            out.append(text[i])
            i += 1
    return "\n".join(line.rstrip() for line in "".join(out).split("\n") if line.strip())


def key_of(cfg, changed=None):
    """What a result is of: the code of the configuration and of the modules it checks, as a mutation changes them."""
    spec = module_of(cfg)
    texts = {f"{name}.tla": (MODEL / f"{name}.tla").read_text() for name in modules_under(spec)} | (changed or {})
    code = [spec, code_of(config_path(cfg).read_text()), {name: code_of(text) for name, text in sorted(texts.items())}]
    return hashlib.sha256(json.dumps(code).encode()).hexdigest()


def keep_result(key, name, verdict, **more):
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    line = {"key": key, "name": name, "verdict": verdict, "checker": CHECKER, "when": time.strftime("%F %T"), **more}
    with open(RESULTS, "a") as f:
        f.write(json.dumps(line) + "\n")


def whole(result):
    return result is not None and result["verdict"] not in (*UNDONE, "error")


def results(by="key"):
    """The last result of each code, or of each name whatever the code was; a whole one before one of a run that did not
    end."""
    found = {}
    if RESULTS.exists():
        for line in RESULTS.read_text().splitlines():
            result = json.loads(line)
            if whole(result) or not whole(found.get(result[by])):
                found[result[by]] = result
    return found


def watch(run, limit, most, took):
    """Measure a run of the checker as it goes, into took: the core-seconds and the most bytes of RAM it held. Stop it
    after limit seconds, or over most bytes, and say which in took["why"]: -maxmem of tlx does not hold it, a model that
    grew without end took 11 GB with 4 given."""
    start, tick = time.monotonic(), os.sysconf("SC_CLK_TCK")
    while run.poll() is None:
        try:
            fields = Path(f"/proc/{run.pid}/stat").read_text().rsplit(")", 1)[1].split()
            took["cpu"] = round((int(fields[11]) + int(fields[12])) / tick, 1)
            took["held"] = int(fields[21]) * os.sysconf("SC_PAGE_SIZE")
            took["rss"] = max(took.get("rss", 0), took["held"])
        except (OSError, IndexError):
            pass
        if limit and time.monotonic() - start > limit:
            took["why"] = "time"
        elif most and took.get("held", 0) > most:
            took["why"] = "memory"
        if "why" in took:
            run.kill()
            return
        time.sleep(0.2)


def stop(signum, _):
    """End with the tool what it runs."""
    for run in list(RUNNING):
        run.kill()
    sys.exit(128 + signum)


def run_tlc(cfg, workers, traces=0, depth=0, files=None, spec=None, heap=None, interp=False, limit=None,
            most=None, took=None):
    """Run the checker on a copy of the model, with files written into it, over its own if they are there,
    on the module spec, that of the configuration by default, its memory bounded by heap if given, tlx
    interpreting the model rather than compiling it if interp, stopped after limit seconds or over most bytes
    of RAM if given, what it took measured into took; return (verdict, its output)."""
    spec = spec or module_of(cfg)
    # The states of TLC take gigabytes: on the disk, not in /tmp, which may be in RAM.
    (CACHE / "runs").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="run-", dir=CACHE / "runs") as tmp:
        for tla in MODEL.glob("*.tla"):
            shutil.copy(tla, tmp)
        for name, text in (files or {}).items():
            (Path(tmp) / name).write_text(text)
        if not files or cfg not in files:
            shutil.copy(config_path(cfg), tmp)
        simulate = cfg.startswith("Sim") or cfg in SIMULATE and not files
        if simulate:
            # TLC follows num behaviours in each worker: share them out.
            workers = os.cpu_count() if workers == "auto" else int(workers)
        if CHECKER == "tlx":
            # -tlc: the counts of states and the verdicts of TLC, without the reductions of tlx's own.
            command = [str(TLX), "check", "-tlc", *(["-interp"] if interp else []),
                       *(["-maxmem", heap.upper()] if heap else [])]
        else:
            command = ["java", "-XX:+UseParallelGC", *([f"-Xmx{heap}"] if heap else []), "-cp", str(JAR),
                       "tlc2.TLC"]
        # No checkpoints, every 30 minutes by default: nothing here recovers from one, and one of a billion states
        # takes 100 GB and stops the search for 6 minutes.
        command += ["-workers", str(workers), "-metadir", str(Path(tmp) / "states"), "-checkpoint", "0",
                    "-config", cfg, f"{spec}.tla"]
        if simulate:
            command[-1:-1] = ["-simulate", f"num={-(-traces // workers)}", "-depth", str(depth)]
        lines, took = [], {} if took is None else took
        with subprocess.Popen(command, cwd=tmp, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True) as tlc:
            RUNNING.add(tlc)
            threading.Thread(target=watch, args=(tlc, limit, most, took), daemon=True).start()
            for line in tlc.stdout:
                lines.append(line)
                if line.startswith("Progress") and not QUIET:
                    print(f"    {cfg}: {line.strip()}", flush=True)
                # A worker that dies of an exception leaves TLC waiting for it forever.
                if line.startswith("Exception in thread"):
                    tlc.kill()
        RUNNING.discard(tlc)
    out = "".join(lines)
    # A simulation that finds nothing does not say so: it only ends with code 0.
    if "No error has been found" in out or simulate and tlc.returncode == 0:
        verdict = "passed"
    elif m := re.search(r"Invariant (\w+) is violated", out):
        verdict = m.group(1)
    elif "Deadlock reached" in out:
        verdict = "deadlock"
    elif re.search(r"Temporal propert(y \w+ was|ies were) violated", out):
        verdict = "temporal"
    elif "why" in took:
        verdict = took["why"]
    else:
        # tlx stops by itself once it cannot keep to its memory.
        verdict = "memory" if re.search(r"The search stopped: out of memory|OutOfMemoryError", out) else "error"
    return verdict, out


# The configurations simulated besides Sim*.cfg, given by --simulate.
SIMULATE = set()


def states(out):
    found = re.findall(r"([\d,]+) distinct states found", out)
    return found[-1] if found else "?"


def traces_of(out):
    found = re.findall(r"([\d,]+) traces generated", out)
    return found[-1] if found else "?"


def checker_of(out):
    return "tlx" if out.startswith("tlx version") else "TLC"


def tail(out, lines=40):
    return "\n".join(out.splitlines()[-lines:])


def undone(verdict, out, limit):
    """How far a run that did not end came."""
    depth = re.findall(r"^Progress\((\d+)\)", out, re.M)
    how = f"not broken in {limit} s" if verdict == "time" else "STOPPED, over its memory"
    return f"{how}, not whole: {states(out)} distinct states, depth {depth[-1] if depth else '?'}"


Job = collections.namedtuple("Job", "name cfg expected files cpu need")
Run = collections.namedtuple("Run", "name workers need ends")


def plan(waiting, runs, cores, memory, all_cores, all_memory, now=0, limit=None, fixed=None):
    """Which of the jobs waiting to start now, as (job, workers), with so many cores and bytes free. Those that need
    over half of the memory go first, then the longest. Each gets a share of the cores as large as its share of the
    memory, as on fewer it would hold its memory for long while cores stand idle, and no fewer than have it done by
    the time all of the queue could be. While one waits for room, only those start that will be done by the time there
    is, on as many cores as that takes, or leave it room beside them. A tenth less memory than a job needs will do, as
    what is free goes up and down. With a limit each gets the cores that have it done in that time, three at most.
    fixed: the workers of each, if told."""
    started, runs, head = [], sorted(runs, key=lambda run: run.ends), None

    work = sum(job.cpu for job in waiting) + sum(run.workers * max(0, run.ends - now) for run in runs)

    def enough(job, memory):
        return 9 * job.need <= 10 * memory

    def share(job):
        by_memory, by_time = -(-all_cores * job.need // all_memory), -int(-job.cpu * all_cores // max(1, work))
        # Half as many again within a limit, as a run on more cores takes more of them for the same.
        least = min(3, -int(-1.5 * job.cpu // limit)) if limit else 1
        return fixed or min(all_cores, max(least, by_memory, by_time))

    waiting = sorted(waiting, key=lambda job: (2 * job.need < all_memory, -job.cpu / share(job)))
    for job in waiting:
        workers = share(job)
        if head is not None and not fixed and head > now:
            # Beside one that waits: as many cores as have it done by then.
            workers = max(workers, min(cores, -int(-job.cpu // (head - now))))
        done = now + job.cpu / workers
        fits = workers <= cores and enough(job, memory)
        if head is None and not fits:
            head, spare_cores, spare_memory = now, cores, memory
            for run in runs:
                if workers <= spare_cores and enough(job, spare_memory):
                    break
                head, spare_cores, spare_memory = run.ends, spare_cores + run.workers, spare_memory + run.need
            spare_cores, spare_memory = spare_cores - workers, spare_memory - job.need
            continue
        if head is not None and fits and done > head:
            if workers > spare_cores or job.need > spare_memory:
                continue
            spare_cores, spare_memory = spare_cores - workers, spare_memory - job.need
        if fits:
            job = job._replace(need=min(job.need, memory))
            started.append((job, workers))
            cores, memory = cores - workers, memory - job.need
            if head is None:
                runs = sorted([*runs, Run(job.name, workers, job.need, done)], key=lambda run: run.ends)
    return started


def ends(took, start, now):
    """When a run that took so long before will end: one over its time, by a third of what it has taken by now."""
    return start + took if start + took > now else now + max(1, (now - start) / 3)


def time_left(waiting, runs, all_cores, all_memory, now=0, limit=None, fixed=None):
    """How long the plan takes from now, in seconds, if each run takes what it took before."""
    begun, waiting, runs = now, {job.name: job for job in waiting}, list(runs)
    while waiting or runs:
        cores, memory = (all_cores - sum(run.workers for run in runs), all_memory - sum(run.need for run in runs))
        for job, workers in plan(waiting.values(), runs, cores, memory, all_cores, all_memory, now, limit, fixed):
            del waiting[job.name]
            runs.append(Run(job.name, workers, job.need, now + job.cpu / workers))
        if not runs:
            return None
        now = max(now, min(run.ends for run in runs))
        runs = [run for run in runs if run.ends > now]
    return now - begun


def cost(name, took):
    """The core-seconds and the bytes of RAM a run is taken to need: what it took the last time, with a third more RAM;
    a guess by its states where that was not measured, and where no run of it came to its end."""
    last = took.get(name)
    if not whole(last):
        # One stopped before its end takes more than it took by then.
        last = last or {}
        return max(300, 10 * (last.get("cpu") or 0)), max(3 << 30, 3 * (last.get("rss") or 0))
    workers = int(last["workers"]) if str(last.get("workers", "")).isdigit() else 3
    found = str(last.get("states", "")).replace(",", "")
    rss = last.get("rss") or (int(found) * 100 if found.isdigit() else 0) + (1 << 29)
    return max(5, last.get("cpu") or last.get("seconds", 60) * workers), max(1 << 30, rss * 4 // 3)


def host():
    """The cores of the host at work by now, in jiffies, and the bytes of RAM a program could have."""
    # Not the last two, the guests of virtual machines, which are in the first two as well.
    busy = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
    free = int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text())[1]) << 10
    return sum(busy) - busy[3] - busy[4], free


def queue(jobs, one, limit=None, workers=None, memory=None):
    """Run each job through one(job, workers, heap, most, took), as many at once as the host has room for, and give
    (job, verdict, output, seconds, took, workers) of each as it ends. What others use of the host is not free."""
    all_cores = max(1, os.cpu_count() - SPARE[0])
    if limit:
        # What a run on three cores takes in so short a time: of the memory 20 MB a core-second at most, as measured.
        jobs = [job._replace(cpu=min(job.cpu, 3 * limit), need=min(job.need, (1 << 30) + 3 * limit * (20 << 20)))
                for job in jobs]
    waiting, live = {job.name: job._replace(need=memory or job.need) for job in jobs}, {}

    def asked():
        return [job._replace(need=min(job.need, all_memory)) for job in waiting.values()]

    # What others use of the cores is measured first, over a second, then as the runs go on.
    busy = host()[0]
    time.sleep(1)
    others, before = (host()[0] - busy) / os.sysconf("SC_CLK_TCK"), None
    told = idle = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        try:
            while waiting or live:
                now, (busy, free) = time.monotonic(), host()
                mine = sum(took.get("cpu", 0) for *_, took in live.values())
                if before and now - before[0] > 1.5:
                    used = (busy - before[1]) / os.sysconf("SC_CLK_TCK") - max(0, mine - before[2])
                    used /= now - before[0]
                    # Cores given back count at once, a load that comes only as it stays.
                    others = max(0, used if used < others else others * 0.7 + 0.3 * used)
                    before = (now, busy, mine)
                before = before or (now, busy, mine)
                runs = [Run(job.name, w, job.need, ends(job.cpu / w, start, now)) for job, w, start, _ in live.values()]
                cores = all_cores - sum(run.workers for run in runs) - max(0, round(others) - SPARE[0])
                # All the memory there is for this queue, with what its own runs hold: others take it and give it back.
                all_memory = max(1 << 30, free - SPARE[1] + sum(took.get("held", 0) for *_, took in live.values()))
                free -= SPARE[1] + sum(max(0, job.need - took.get("held", 0)) for job, _, _, took in live.values())
                chosen = plan(asked(), runs, cores, free, all_cores, all_memory, now, limit, workers)
                if live or chosen:
                    idle = now
                elif free > 1 << 30:
                    # Nothing runs and nothing fits, as others have the host: the shortest goes on what there is, but
                    # one that would take hours so waits, up to ten minutes, for more.
                    short, w = min(waiting.values(), key=lambda job: job.cpu), max(1, cores)
                    if short.cpu / w < 3600 or now - idle > 600:
                        chosen = [(short._replace(need=min(short.need, free)), w)]
                for job, w in chosen:
                    del waiting[job.name]
                    free -= job.need
                    if not waiting and not memory and free > 0:
                        job = job._replace(need=job.need + free)
                    took = {}
                    # The checker is told three quarters, as it goes over what it is told where it cannot write it out.
                    heap = f"{(job.need >> 20) * 3 // 4}m"
                    live[pool.submit(one, job, w, heap, job.need, took)] = (job, w, now, took)
                if now - told > 60:
                    told = now
                    after = time_left(asked(), runs, all_cores, all_memory, now, limit, workers)
                    used = sum(w for _, w, *_ in live.values())
                    held = sum(took.get("held", 0) for *_, took in live.values()) >> 30
                    print(f"    {time.strftime('%T')}: {len(live)} running on {used} cores and {held} GB, "
                          f"{len(waiting)} waiting"
                          + (f", about {round(after / 60)} min left" if after else ""), flush=True)
                if not live:
                    time.sleep(2)
                    continue
                done, _ = concurrent.futures.wait(live, 2, concurrent.futures.FIRST_COMPLETED)
                for future in done:
                    job, w, start, took = live.pop(future)
                    before = None
                    verdict, out = future.result()
                    # Not again for a little more, which others may take and give back many times.
                    if verdict == "memory" and 5 * job.need <= 4 * all_memory and not memory:
                        print(f"{job.name}: over the {job.need / (1 << 30):.1f} GB it was given, again with twice that",
                              flush=True)
                        waiting[job.name] = job._replace(need=2 * job.need)
                        continue
                    yield job, verdict, out, time.monotonic() - start, took, w
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            for run in list(RUNNING):
                run.kill()
            raise


def told(right, wrong, left, limit):
    """Say how many came out as they should, and name the others; return the exit code."""
    print(f"==> {right} as they should, {len(wrong)} not{': ' if wrong else ''}{' '.join(wrong)}; "
          f"{len(left)} with no whole result{': ' if left else ''}{' '.join(left)}")
    if left and not wrong:
        print(f"==> NOT WHOLE: nothing broke{f' in {limit} s' if limit else ''}, which is not to say that they pass")
    else:
        print("==> FAILED" if wrong else "==> PASSED")
    return 1 if wrong else 2 if left else 0


def check(jobs, wrong, traces, depth, limit=None, workers=None, memory=None):
    """Run the jobs, configurations and mutations of them, through the queue, wrong being those that cannot be run; say
    of each how it came out, and return the exit code."""
    global QUIET
    QUIET = len(jobs) > 1
    SIMULATE.update(job.cfg for job in jobs if not job.files and simulated(job.cfg))

    def one(job, workers, heap, most, took):
        # Of the files as the run takes them: a model changed while it goes has no result of it.
        took["key"] = key_of(job.cfg, job.files)
        return run_tlc(job.cfg, workers, traces, depth, files=job.files, heap=heap, limit=limit, most=most, took=took)

    right, wrong, left = 0, list(wrong), []
    for job, verdict, out, seconds, took, used in queue(jobs, one, limit, workers, memory):
        name, cfg, took_text = job.name, job.cfg, f"{checker_of(out)}, {seconds:.0f}s"
        simulation = not job.files and (cfg.startswith("Sim") or cfg in SIMULATE)
        # A simulation asked for a quicker look is no result of a configuration that is checked whole.
        if not simulation or cfg.startswith("Sim") or simulated(cfg):
            keep_result(took["key"], name, verdict, seconds=round(seconds), workers=str(used),
                        cpu=took.get("cpu"), rss=took.get("rss"),
                        **({"behaviours": traces_of(out)} if simulation else {"states": states(out)}))
        if verdict in UNDONE:
            left.append(name)
            print(f"{name}: {undone(verdict, out, limit)}, {took_text}", flush=True)
            continue
        found = verdict == job.expected
        if job.files:
            print(f"{name}: {'caught' if found else 'MISSED'}, {verdict} (expected {job.expected}), {cfg}, "
                  f"{seconds:.0f}s", flush=True)
        elif job.expected != "passed":
            print(f"{name}: {'known fault' if found else 'KNOWN FAULT NOT FOUND'}, {verdict}"
                  f"{'' if found else f' (expected {job.expected})'}, {took_text}", flush=True)
        elif simulation:
            print(f"{name}: {verdict}, {traces_of(out)} behaviours to depth {depth}, {took_text}", flush=True)
        else:
            print(f"{name}: {verdict}, {states(out)} distinct states, {took_text}", flush=True)
        right += found
        if not found:
            wrong.append(name)
            print(tail(out), flush=True)
    say_unproved({job.cfg for job in jobs if job.files})
    return told(right, wrong, left, limit)


def read_mutations():
    """Each mutation: '## NAME CONFIG EXPECTED', lines saying what it breaks, then one or more
    blocks of '<<<', a text of one module the configuration checks, '===', its replacement, '>>>'.
    EXPECTED is the invariant TLC must find violated, 'deadlock' or 'temporal'."""
    mutations = []
    for chunk in (MODEL / "MUTATIONS").read_text().split("\n## ")[1:]:
        lines = chunk.splitlines()
        name, cfg, expected = lines[0].split()
        edits = []
        i = 1
        while "<<<" in lines[i:]:
            j = lines.index("<<<", i)
            k = lines.index("===", j)
            end = lines.index(">>>", k)
            edits.append(("\n".join(lines[j + 1:k]), "\n".join(lines[k + 1:end])))
            i = end + 1
        mutations.append((name, cfg, expected, edits))
    return mutations


def mutate(cfg, edits):
    """The modules the edits change, by the name of their files; raise ValueError if a text to replace is not
    in exactly one place of the modules of the configuration."""
    texts = {f"{name}.tla": (MODEL / f"{name}.tla").read_text() for name in modules_under(module_of(cfg))}
    changed = {}
    for old, new in edits:
        found = {name: text.count(old) for name, text in texts.items() if old in text}
        if sum(found.values()) != 1:
            raise ValueError(f"a text to replace occurs {sum(found.values())} times, not once")
        name = next(iter(found))
        changed[name] = texts[name] = texts[name].replace(old, new)
    return changed


def chosen(names, configs=True, mutations=True):
    """The configurations and the mutations named, all without names, as jobs; and the mutations that do not apply. A
    name is one of a mutation, or of a configuration or a directory of them, which stands for its mutations too."""
    known, jobs, wrong = results("name"), [], []
    every = read_mutations()
    rest = [name for name in names if name not in {mutation[0] for mutation in every}]
    of = named_configs(rest) if rest or not names else []
    if configs:
        jobs += [Job(cfg, cfg, known_fault(cfg) or "passed", None, *cost(cfg, known)) for cfg in of]
    for name, cfg, expected, edits in every if mutations else []:
        if names and name not in names and cfg not in of:
            continue
        try:
            jobs.append(Job(name, cfg, expected, mutate(cfg, edits), *cost(name, known)))
        except ValueError as e:
            print(f"{name}: {e}")
            wrong.append(name)
    # Of two that take the same the one never run goes first, as what is new is what breaks.
    return sorted(jobs, key=lambda job: job.name in known), wrong


def say_unproved(configs):
    """Name the configurations of mutations that have not passed by themselves: one that breaks without the mutation
    catches it for nothing (118)."""
    known = results()
    unproved = sorted(cfg for cfg in configs if (known.get(key_of(cfg)) or {}).get("verdict") != "passed")
    if unproved:
        print("==> mutations on configurations with no pass of their own, which say nothing till then: "
              + " ".join(unproved))


def status(names):
    """Say which configurations and mutations have a whole result on the files as they are; return the exit code."""
    known, codes = results(), set()
    for what in "configurations", "mutations":
        jobs, wrong = chosen(names, configs=what == "configurations", mutations=what == "mutations")
        right, left = 0, []
        for job in jobs:
            result = known.get(key_of(job.cfg, job.files))
            if not whole(result):
                left.append(job.name)
            elif result["verdict"] == job.expected:
                right += 1
            else:
                wrong.append(job.name)
        print(f"{what}: {len(jobs)}")
        codes.add(told(right, wrong, left, None))
        say_unproved({job.cfg for job in jobs if job.files})
    return 1 if 1 in codes else max(codes)


# The events of a trace (D40): those of one stripe name its member m, those of the log its block; the
# others are of the table. The fields each must have, besides e and dev.
STRIPE_EVENTS = {
    "Write": ("m",), "LogSet": (), "LogClear": (), "Loaded": (),
    "StartRMW": ("m", "read"), "RmwRead": ("m", "ok"), "DataDone": ("m", "ok"), "StartPlain": ("m",),
    "StartDefer": ("m", "read"), "DeferRead": ("m", "ok"),
    "StartParity": ("m", "read"), "ParRead": ("m", "ok"), "ParDone": ("m", "ok"),
    "StartOp": ("members",), "OpRead": ("m",), "OpReadDone": ("m", "read", "ok", "members"), "OpCompute": (),
    "OpWrite": ("m",), "ResyncEmpty": (), "MarkResync": (),
    "Rebuild": ("m", "read", "ok", "members"), "RepairDone": ("m", "ok"),
    "DiscardReq": ("m",), "Discard": ("m",), "DiscardFails": ("m",), "Outside": (),
}
LOG_EVENTS = {"LogWrite": ("block",), "LogDone": ("block", "ok")}
TABLE_EVENTS = {
    "Resume": ("k", "m", "d", "group_stripes", "block_stripes"), "SetD": ("d",), "Guard": ("group",),
    "SyncStart": ("ok",), "SyncBits": ("ok",), "SyncClear": (), "SyncLog": (),
}
# The events of the blocks of the bitmaps, checked against model/Bitmaps.tla, not by the projections on a stripe.
BLOCK_EVENTS = {
    "BlockWrite": ("log", "block", "copy", "generation"), "BlockDone": ("log", "block", "copy", "generation", "ok"),
    "BitSet": ("log", "block", "bit"), "BitClear": ("log", "block", "bit"),
    "BlockTake": ("log", "block", "lead", "trail", "generation", "first", "dirty", "writable"),
    "Flush": ("ok",), "TakeOver": (), "Suspend": ("ok",),
}
# The events of the copies of the metadata, checked against model/Copies.tla.
COPY_EVENTS = {
    "CopyLoad": ("block", "lead", "trail"), "CopyAgain": ("block", "copy"), "CopyRefused": ("block", "copy"),
    "CopyWrite": ("block", "copy", "fua"), "CopyDone": ("block", "copy", "ok"),
    "EntryLoad": ("slot", "block", "copy", "crcs"), "EntrySet": ("slot", "block", "copy", "mask", "crcs"),
    "ZeroMark": ("slot", "block"), "ChunkRead": ("slot", "block", "mask", "ok", "crcs"),
    "ChunkWrite": ("slot", "block", "mask"), "ChunkEnd": ("slot", "block", "mask", "ok"),
    "MarksTaken": (),
}
# What a test marks: the copy of a crash taken; copies of the blocks of a bitmap, or anything on the lower device,
# about to be changed by the test itself; the whole lower device put back to a state of its past,
# or formatted.
MARKS = ("Crash", "Altered", "Damaged", "Replaced")
CHUNK_SECTORS = 8
# The CRCs no data has: zeros, and the tombstone of src/dcorr-format.h.
EMPTY_CRCS = ("0", "c1a0de5adeadda7a")
ALL_GROUPS = -1
# A sync flushes the lower device three times at most, so more flushes in a row tell nothing.
FLUSHES = 3
# The traces of bits checked for each block of a bitmap, spread over those that differ: each holds every write and flush
# of the block, and 300 bits that each change at a moment of their own took eight minutes.
BLOCK_TRACES = 16


class TraceError(Exception):
    pass


def read_trace(path):
    """The events of a trace with the number of the line of each; Note lines are comments."""
    events = []
    for n, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as e:
            raise TraceError(f"{path}:{n}: not JSON: {e}") from None
        name = event.get("e")
        if name == "Note":
            continue
        if name in MARKS:
            events.append((n, event))
            continue
        for table in (STRIPE_EVENTS, LOG_EVENTS, TABLE_EVENTS, BLOCK_EVENTS, COPY_EVENTS):
            if name in table:
                fields = table[name]
                break
        else:
            raise TraceError(f"{path}:{n}: unknown event {name!r}")
        need = ("dev",) + (("stripe",) if name in STRIPE_EVENTS else ()) + fields
        missing = [f for f in need if f not in event]
        if missing:
            raise TraceError(f"{path}:{n}: {name} lacks {', '.join(missing)}")
        events.append((n, event))
    return events


def project(events, stripe):
    """The trace of one stripe: (k, m, D of the first table, [(line, event)], the line of an
    Outside event or 0), the events in the form of model/Trace.tla. An Outside event of the stripe,
    a step the model does not have, ends its trace there. The end of a stripe operation is not an
    event of the driver: OpEnd goes after its last write of data done, or after OpCompute if it
    writes none. The trace follows one table at a time: a Crash, written by the test,
    ends it, and the first resume of another table takes its place, a crash at that point if no
    Crash came before; the events of other tables are dropped. The events of other stripes become
    the steps that touch this one: a write of its block of the log, an error of its group, and the
    sync waits for the write of the log only if it wrote the block."""
    out = []
    layout = None
    dev = None          # the table followed
    crashed = False     # it is ended, by a Crash, until the next resume
    d_now = None
    recover = None      # [line, the stripe is in the log] of the resume of the table, until its first other event
    set_bit = False     # a LogSet of the stripe waits for the write of its block
    in_clear = False    # the sync is clearing bits: its writes of the log are its own
    cleared = written = False
    values = 0
    op = None           # the members of the stripe operation going whose writes are not done
    outside = 0

    def emit(n, **event):
        out.append((n, event))

    def flush_recover():
        nonlocal recover, d_now
        if recover is not None:
            emit(recover[0], e="Recover", resync=recover[1])
            if recover[2] != d_now:
                emit(recover[0], e="SetD", d=recover[2])
                d_now = recover[2]
            recover = None

    for n, ev in events:
        name = ev["e"]
        if name in BLOCK_EVENTS or name in COPY_EVENTS or name in ("Altered", "Damaged", "Replaced"):
            continue
        if name == "Crash":
            if dev is not None and not crashed:
                flush_recover()
                emit(n, e="Crash")
                crashed = True
            continue
        if name == "Resume":
            if ev["dev"] == dev:
                continue
            shape = (ev["k"], ev["m"], ev["group_stripes"], ev["block_stripes"])
            if layout is None:
                layout = shape
                d_first = d_now = ev["d"]
                dev = ev["dev"]
                recover = None
                continue
            if shape != layout:
                raise TraceError(f"line {n}: the layout of the table changed")
            flush_recover()
            if not crashed:
                emit(n, e="Crash")
            dev, crashed = ev["dev"], False
            recover = [n, False, ev["d"]]
            set_bit = in_clear = False
            op = None
            continue
        if ev["dev"] != dev or crashed:
            continue
        k, m, group_stripes, block_stripes = layout
        if name == "Loaded":
            if ev["stripe"] == stripe:
                if recover is None:
                    raise TraceError(f"line {n}: the first table found the stripe in the log, "
                                     "the device was not new")
                recover[1] = True
            continue
        flush_recover()
        if name in STRIPE_EVENTS:
            if ev["stripe"] != stripe:
                continue
            if name == "LogSet":
                set_bit = True
            elif name == "LogClear":
                cleared = True
            elif name == "Outside":
                outside = n
                break
            else:
                fields = {f: ev[f] for f in STRIPE_EVENTS[name]}
                if name == "Write":
                    values += 1
                    fields["v"] = values
                emit(n, e=name, **fields)
                if name == "StartOp":
                    op = set(ev["members"])
                elif name in ("MarkResync",) or name == "OpReadDone" and not ev["ok"]:
                    op = None
                elif name == "OpCompute" and op is not None and not op:
                    emit(n, e="OpEnd")
                    op = None
                elif name == "DataDone" and op and ev["m"] in op:
                    op.discard(ev["m"])
                    if not op:
                        emit(n, e="OpEnd")
                        op = None
        elif name in LOG_EVENTS:
            # The blocks of the log go group by group, as stripe_log_locate numbers them
            group_blocks = -(-group_stripes // block_stripes)
            if ev["block"] != stripe // group_stripes * group_blocks + stripe % group_stripes // block_stripes:
                continue
            if name == "LogDone":
                emit(n, e="LogDone", ok=ev["ok"])
            elif in_clear:
                written = True
            else:
                emit(n, e="SetLog" if set_bit else "LogOther")
                set_bit = False
        elif name == "SetD":
            if ev["d"] != d_now:
                emit(n, e="SetD", d=ev["d"])
                d_now = ev["d"]
        elif name == "Guard":
            if ev["group"] in (ALL_GROUPS, stripe // group_stripes):
                emit(n, e="Guard")
        elif name == "SyncBits":
            emit(n, e=name, ok=ev["ok"])
            in_clear, cleared, written = True, False, False
        elif name == "SyncClear":
            emit(n, e=name, clear=cleared, write=written)
            in_clear = False
        elif name == "SyncLog":
            # The sync waits for the writes of the log it made: none of this block, no step.
            if written:
                emit(n, e=name)
        else:
            emit(n, e=name, **{f: ev[f] for f in TABLE_EVENTS[name]})
    if not outside:
        flush_recover()
    if layout is None:
        raise TraceError("no table resumed in the trace")
    return layout[0], layout[1], d_first, out, outside


def locate(stripe, group_stripes, block_stripes):
    """The block of the log of a stripe, and its bit in the block, as stripe_log_locate numbers them."""
    group_blocks = -(-group_stripes // block_stripes)
    offset = stripe % group_stripes
    return stripe // group_stripes * group_blocks + offset // block_stripes, offset % block_stripes


def change_of(ev, shape):
    """The change of a bit of a bitmap an event tells, as (log, block, bit, whether it was cleared), or None."""
    if ev["e"] in ("BitSet", "BitClear"):
        return ev["log"], ev["block"], ev["bit"], ev["e"] == "BitClear"
    if ev["e"] in ("LogSet", "LogClear") and shape:
        return (True, *locate(ev["stripe"], *shape), ev["e"] == "LogClear")
    return None


def block_traces(events):
    """The traces of the blocks of the bitmaps a trace writes or changes: (log, block, bit, the events that touch it,
    the (dev, block, bit) of the log its tables loaded, how many bits it stands for, how many more traces of the block
    were left out by BLOCK_TRACES).

    Bits that change between the same events of their block, as the chunks of one write do, have the same trace, so
    one stands for all; of the changes of the others one is kept between two events of the block, after its own. The
    bit is None for a block that is only written."""
    shape = next(((ev["group_stripes"], ev["block_stripes"]) for _, ev in events if ev["e"] == "Resume"), None)
    loaded = {(ev["dev"], *locate(ev["stripe"], *shape)) for _, ev in events if ev["e"] == "Loaded"}
    blocks = {(ev["log"], ev["block"]) for _, ev in events if ev["e"] == "BlockWrite"}
    blocks |= {change[:2] for _, ev in events if (change := change_of(ev, shape))}
    common = ("Crash", "Altered", "Replaced", "Flush", "TakeOver")
    for log, block in sorted(blocks):
        touching = []       # the events of the block but the changes
        gaps = [[]]         # the changes before each of them, and after the last
        for n, ev in events:
            if ev["e"] in common or ev["e"].startswith("Block") and (ev["log"], ev["block"]) == (log, block):
                touching.append((n, ev))
                gaps.append([])
            elif (change := change_of(ev, shape)) and change[:2] == (log, block):
                gaps[-1].append((n, ev, change[2], change[3]))
        own = {}
        for at, gap in enumerate(gaps):
            for _, _, bit, clear in gap:
                own.setdefault(bit, {}).setdefault(at, []).append(clear)
        kinds = {}
        for bit, changes in own.items():
            shown = tuple((at, tuple(clears), len(clears) < len(gaps[at])) for at, clears in changes.items())
            kinds.setdefault((shown, tuple(sorted(dev for dev, b, i in loaded if log and (b, i) == (block, bit)))),
                             []).append(bit)
        groups = list(kinds.values()) or [[None]]
        step = max(1, len(groups) / BLOCK_TRACES)
        taken = [groups[int(i * step)] for i in range(min(len(groups), BLOCK_TRACES))]
        for bits in taken:
            bit = bits[0]
            reduced = []
            for at, gap in enumerate(gaps):
                reduced += [(n, ev) for n, ev, which, _ in gap if which == bit]
                reduced += [(n, ev) for n, ev, which, _ in gap if which != bit][:1]
                reduced += touching[at:at + 1]
            yield log, block, bit, reduced, shape, loaded, len(bits), len(groups) - len(taken)


def project_block(events, shape, loaded, log, block, bit):
    """The trace of one bit of a block of a bitmap, in the form of model/BitmapsTrace.tla: pieces, each (the
    generation of both copies at its start, whether the bit is set there, [(line, event)]); events are those of
    block_traces.

    It follows one table at a time, as project does: a Crash ends it, and the BlockTake of the block by another
    table takes its place, a crash at that point if no Crash came before; a table that took over the bitmap of
    written chunks goes on with it. After Altered, where the test changed the lower device itself, the copies are
    what the next table reads, and the event Altered gives them before its BlockTake; so they are after Replaced, which
    starts a piece of its own. A piece starts where a table finds two copies of one generation and nothing is
    known of the block yet, or where it finds a new device: both copies of generation 1 after the block was written.
    The changes of the other bits are OtherSet and OtherClear. asked: whether the table told the lower device to flush
    before it took the block, as it has to at its resume (D50)."""
    pieces = []
    asked = set()       # the tables that sent a flush
    out = None          # the events of the piece going, or None before the first
    dev = None
    crashed = False
    altered = False
    replaced = False
    newest = 0

    for n, ev in events:
        name = ev["e"]
        if name == "Flush":
            asked.add(ev["dev"])
        if name == "Crash":
            if out is not None and not crashed:
                out.append((n, {"e": "Crash"}))
            crashed = dev is not None
            continue
        if name in ("Altered", "Replaced"):
            altered = True
            replaced |= name == "Replaced" and dev is not None
            continue
        if name == "TakeOver" and not log:
            if out is not None and not crashed:
                out.append((n, {"e": name}))
            dev = ev["dev"]
            continue
        if name == "BlockTake" and (ev["log"], ev["block"]) == (log, block):
            lead, trail = max(ev["lead"], 0), max(ev["trail"], 0)
            is_set = (ev["dev"], block, bit) in loaded
            if not replaced and lead == trail > 0 and (out is None or lead == 1 and newest > 1 and not altered):
                # A bit of the written bitmap that is first cleared was set before
                cleared = next((c[3] for _, e in events if (c := change_of(e, shape)) and c[2] == bit), False)
                out, newest = [], lead
                pieces.append((lead, is_set if log else cleared and lead > 1, out))
            elif out is not None or replaced:
                if replaced:
                    # Nothing before holds: the copies are what this table reads, whatever they were
                    out, crashed, newest = [], False, 0
                    pieces.append((1, False, out))
                if not crashed:
                    out.append((n, {"e": "Crash"}))
                if altered:
                    out.append((n, {"e": "Altered", "lead": lead, "trail": trail}))
                out.append((n, {"e": name, "lead": lead, "trail": trail, "generation": ev["generation"],
                                "first": ev["first"], "dirty": ev["dirty"], "writable": ev["writable"],
                                "bit": is_set, "asked": ev["dev"] in asked}))
                newest = max(newest, ev["generation"])
            dev, crashed, altered, replaced = ev["dev"], False, False, False
            continue
        if out is None or crashed or ev.get("dev") != dev:
            continue
        change = change_of(ev, shape)
        if change:
            out.append((n, {"e": ("Bit" if change[2] == bit else "Other") + ("Clear" if change[3] else "Set")}))
        elif name == "Flush":
            if not ev["ok"] or any(e != {"e": name, "ok": True} for _, e in out[-FLUSHES:]) or len(out) < FLUSHES:
                out.append((n, {"e": name, "ok": ev["ok"]}))
        elif name in ("BlockWrite", "BlockDone") and (ev["log"], ev["block"]) == (log, block):
            out.append((n, {f: ev[f] for f in ("e", "copy", "generation", "ok") if f in ev}))
            newest = max(newest, ev["generation"])
    return pieces


def tla_value(value):
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, list):
        return "{" + ", ".join(tla_value(v) for v in value) + "}"
    if isinstance(value, int):
        return str(value)
    return f'"{value}"'


def trace_files(k, m, d, events):
    """TraceData.tla and the configuration of model/Trace.tla for one projected trace."""
    records = [", ".join(f"{f} |-> {tla_value(v)}" for f, v in ev.items()) for _, ev in events]
    data = ("---- MODULE TraceData ----\n"
            f"TraceD == {d}\n"
            "Trace == <<\n    " + ",\n    ".join(f"[{r}]" for r in records) + "\n>>\n"
            "====\n")
    writes = sum(ev["e"] == "Write" for _, ev in events)
    discards = sum(ev["e"] == "DiscardReq" for _, ev in events)
    big = len(events) + 1
    cfg = f"""CONSTANTS
    K = {k}
    M = {m}
    Stripes = {{s1}}
    Values = {{{", ".join(str(v) for v in range(1, writes + 1))}}}
    DataEntries = {big}
    ParEntries = {big * m}
    Places = {big}
    DeferMax = {m}
    NewEntries = {big * m}
    Dropping = {{}}
    MaxWrites = {writes + discards}
    MaxCrashes = {big}
    MaxFailures = {big}
    MaxDamage = {big}
    MaxDChanges = {big}
    None = None
    Bad = Bad
    Garbage = Garbage
    Tomb = Tomb
    s1 = s1
INIT TraceInit
NEXT TraceNext
CHECK_DEADLOCK FALSE
INVARIANTS
    LogCovers
    AtRestConsistent
    NoGarbage
    NoBadInParity
    LogKnownDurable
    LogFresh
    DeferWithinD
    DeferTracked
    NewMatches
    CrcCovers
    FreshRight
    RebuildRight
    OpDataRight
    StrictRebuild
    DiscardRebuild
    TraceLeft
"""
    return {"TraceData.tla": data, "Trace.cfg": cfg}


def block_files(log, generation, is_set, events):
    """TraceData.tla and the configuration of model/BitmapsTrace.tla for one piece of the trace of a block."""
    taken = sorted({ev[copy] for _, ev in events if ev["e"] == "BlockTake" for copy in ("lead", "trail")})
    records = [", ".join(f"{f} |-> {tla_value(v)}" for f, v in ev.items()) for _, ev in events]
    data = ("---- MODULE TraceData ----\n"
            f"TraceGen == {generation}\nTraceBit == {tla_value(is_set)}\n"
            f"TraceTaken == {tla_value(taken)}\n"
            "Trace == <<\n    " + ",\n    ".join(f"[{r}]" for r in records) + "\n>>\n"
            "====\n")
    big = len(events) + 1
    cfg = f"""CONSTANTS
    Kind = "{"log" if log else "written"}"
    Bits = {{1}}
    Seed = {{}}
    Failing = {{"first", "second", "flush"}}
    Drops = FALSE
    Copies = 1
    Losing = {{}}
    Unreading = {{1, 2}}
    Discards = TRUE
    Flushes = FALSE
    Misdirect = FALSE
    Placed = TRUE
    MaxWrites = {big}
    MaxCrashes = {big}
    MaxRestarts = 0
    MaxFailures = {big}
    MaxLosses = 0
    MaxUnread = {big}
    None = None
    Torn = Torn
INIT TraceInit
NEXT TraceNext
CHECK_DEADLOCK FALSE
INVARIANTS
    WrittenSound
    TraceLeft
"""
    return {"TraceData.tla": data, "BitmapsTrace.cfg": cfg}


def copy_traces(events):
    """The traces of the chunks whose CRCs a trace tells: (block, slot, its events in order, how many more chunks of the
    block were left out by BLOCK_TRACES). Chunks whose events fall alike between those of their block stand for one
    another, as those of one write do."""
    shape = next((ev for _, ev in events if ev["e"] == "Resume" and "group_slots" in ev), None)
    if not shape:
        return
    per_group = -(-shape["group_slots"] // shape["block_stripes"])
    blocks = {}         # the metadata block: its own events, and those of each of its slots
    where = {}          # the metadata block of each slot
    common = []
    for at, (n, ev) in enumerate(events):
        name = ev["e"]
        if name in COPY_EVENTS and "block" in ev:
            own, slots = blocks.setdefault(ev["block"], ([], {}))
            if "slot" in ev:
                where[ev["slot"]] = ev["block"]
                slots.setdefault(ev["slot"], []).append((at, n, ev))
            else:
                own.append((at, n, ev))
        elif name in MARKS or name in ("Flush", "TakeOver", "MarksTaken", "Suspend", "Resume"):
            common.append((at, n, ev))
    for at, (n, ev) in enumerate(events):
        if ev["e"] in ("BitSet", "BitClear") and not ev["log"]:
            group, index = divmod(ev["block"], per_group)
            slot = group * shape["group_slots"] + index * shape["block_stripes"] + ev["bit"]
            if slot in where:
                blocks[where[slot]][1][slot].append((at, n, ev))
    for block, (own, slots) in sorted(blocks.items()):
        marks = [at for at, _, _ in own]
        kinds = {}
        for slot, its in slots.items():
            if all(ev["e"] == "EntryLoad" for _, _, ev in its):
                continue
            its.sort(key=lambda item: item[0])
            kinds.setdefault(tuple((bisect.bisect(marks, at), ev["e"], ev.get("mask"), ev.get("ok")) for at, _, ev in its),
                             []).append(slot)
        groups = list(kinds.values())
        step = max(1, len(groups) / BLOCK_TRACES)
        taken = [groups[int(i * step)] for i in range(min(len(groups), BLOCK_TRACES))]
        # The write backs of the other chunks matter only once a copy of the block has failed, which they repair
        failed = any(ev["e"] == "CopyRefused" or ev["e"] == "CopyLoad" and not (ev["lead"] and ev["trail"])
                     or ev.get("ok") is False for _, _, ev in own)
        ends = [item for its in slots.values() for item in its if failed and item[2]["e"] == "ChunkEnd" and item[2]["ok"]]
        for group in taken:
            slot = group[0]
            merged = sorted(common + own + slots[slot] + [item for item in ends if item[2]["slot"] != slot],
                            key=lambda item: item[0])
            yield block, slot, [(n, ev) for _, n, ev in merged], len(groups) - len(taken)


def project_copies(events, slot, sector):
    """The trace of one sector of a chunk, in the form of model/CopiesTrace.tla: pieces, each (the CRCs of both copies at
    its start, whether the bit of the chunk is set, whether the lower device has flushed since the table was created,
    [(line, event)]); events are those of copy_traces.

    It follows one table at a time, as project_block does. A piece starts where a table reads the block in both
    copies, and ends where the test changes the lower device itself. The CRCs are numbered as they come. The flushes a
    table sends at its first resume come before its event Resume (D50), and are put after it. A table that took the
    bitmap or the pin marks of the one before goes on from it, as TakeOver."""
    pieces = []
    opening = {}        # the first flushes of the tables not resumed yet, by table: whether each succeeded
    numbers = {}
    out = None
    dev = None
    crashed = False
    flushed = False
    loading = {}        # the entries just read, by copy, until the CopyLoad or the CopyAgain of their block
    over = None         # the table that took over the bitmap of the one before

    def number(ev):
        crc = ev["crcs"][sector]
        return 0 if crc in EMPTY_CRCS else numbers.setdefault(crc, len(numbers) + 1)

    def put(n, e, **fields):
        out.append((n, {"e": e, **fields}))

    copies = {1: "L", 2: "T"}
    for n, ev in events:
        name = ev["e"]
        if name == "Crash":
            if out is not None and not crashed:
                put(n, "Crash")
            crashed = dev is not None
            continue
        if name == "Altered":
            continue
        if name in ("Damaged", "Replaced"):
            out = None
            continue
        if name in ("TakeOver", "MarksTaken"):
            # The next table goes on from the RAM of this one: its bitmap, or its pin marks (D27, D52)
            over = ev["dev"]
            continue
        if name == "Resume" and ev["dev"] == dev and not crashed:
            # The same table read its bitmaps again, as it was shut at its last resume (D50)
            continue
        if name == "Resume":
            if out is not None:
                if over == ev["dev"] and not crashed:
                    put(n, "TakeOver")
                else:
                    if not crashed:
                        put(n, "Crash")
                    put(n, "Resume")
                for ok in opening.get(ev["dev"], []):
                    put(n, "Flush", ok=ok)
            dev, crashed, loading = ev["dev"], False, {}
            flushed = any(opening.pop(dev, []))
            continue
        if name == "Flush" and ev["dev"] != dev:
            opening.setdefault(ev["dev"], []).append(ev["ok"])
            continue
        if crashed or ev.get("dev") != dev:
            continue
        mine = ev.get("mask", 0xff) >> sector & 1 == 1
        if name == "Suspend":
            flushed = False
        if name == "Flush":
            flushed |= ev["ok"]
            if out is not None and (not ev["ok"] or len(out) < FLUSHES or
                                    any(e != {"e": name, "ok": True} for _, e in out[-FLUSHES:])):
                put(n, name, ok=ev["ok"])
        elif name == "EntryLoad":
            loading[copies[ev["copy"]]] = number(ev)
        elif name == "CopyLoad":
            readable = [c for c, reads in (("L", ev["lead"]), ("T", ev["trail"])) if reads]
            if out is not None:
                put(n, "Load", readable=readable, bit=bool(loading),
                    lead=loading.get("L", 0), trail=loading.get("T", 0))
            elif len(readable) == 2:
                out = []
                pieces.append((loading.get("L", 0), loading.get("T", 0), bool(loading), flushed, out))
            loading = {}
        elif out is None:
            continue
        elif name == "CopyAgain":
            copy = copies[ev["copy"]]
            put(n, "Again", copy=copy, bit=copy in loading, v=loading.get(copy, 0))
            loading = {}
        elif name in ("CopyWrite", "CopyDone", "CopyRefused"):
            put(n, name.removeprefix("Copy"), copy=copies[ev["copy"]], **{f: ev[f] for f in ("fua", "ok") if f in ev})
        elif name == "Suspend":
            put(n, name, ok=ev["ok"])
        elif name in ("BitSet", "BitClear"):
            put(n, name)
        elif ev["slot"] != slot:
            put(n, "OtherEnds")
        elif name == "ZeroMark":
            put(n, name)
        elif name == "EntrySet" and mine:
            put(n, "Set", copy=copies[ev["copy"]], v=number(ev))
        elif name == "ChunkWrite" and mine:
            put(n, "Data")
        elif name == "ChunkEnd":
            put(n, "End", ok=ev["ok"], mine=mine)
        elif name == "ChunkRead" and mine:
            known = ev["ok"] and ev["crcs"][sector] in numbers
            put(n, "Read", ok=ev["ok"], v=number(ev) if ev["ok"] else 0, known=known)
    return pieces


def copy_files(lead, trail, is_set, flushed, events):
    """TraceData.tla and the configuration of model/CopiesTrace.tla for one piece of the trace of a sector."""
    records = [", ".join(f"{f} |-> {tla_value(v)}" for f, v in ev.items()) for _, ev in events]
    data = ("---- MODULE TraceData ----\n"
            f"TraceLead == {lead}\nTraceTrail == {trail}\nTraceBit == {tla_value(is_set)}\n"
            f"TraceFlushed == {tla_value(flushed)}\n"
            "Trace == <<\n    " + ",\n    ".join(f"[{r}]" for r in records) + "\n>>\n"
            "====\n")
    big = len(events) + 1
    cfg = f"""CONSTANTS
    Chunks = {{1}}
    Values = {{}}
    Old = Old
    Written = {{}}
    Losing = {{}}
    Failing = {{"data", "L", "T", "flush", "last"}}
    Dropping = {{}}
    Unreading = {{}}
    Damaging = {{}}
    Misdirect = {{}}
    Discards = TRUE
    Flushes = FALSE
    MaxWrites = {big}
    MaxCrashes = {big}
    MaxRestarts = 0
    MaxLosses = 0
    MaxFailures = {big}
    MaxUnread = 0
    MaxDamage = 0
    None = None
    Empty = Empty
    Bad = Bad
    Untold = Untold
INIT TraceInit
NEXT TraceNext
CHECK_DEADLOCK FALSE
INVARIANTS
    ReadSound
    TraceLeft
"""
    return {"TraceData.tla": data, "CopiesTrace.cfg": cfg}


def copy_projections(events):
    """The projections of a trace on the metadata blocks, in the form of projections_of."""
    for block, slot, touching, left in copy_traces(events):
        for sector in range(CHUNK_SECTORS):
            for *start, projected in project_copies(touching, slot, sector):
                if any(ev["e"] not in ("Flush", "Suspend", "Crash", "Resume", "TakeOver") for _, ev in projected):
                    name = f"metadata block {block} slot {slot} sector {sector}"
                    name += f", {left} other chunks of the block not checked" if left else ""
                    yield name, "CopiesTrace", copy_files(*start, projected), projected, 0


def check_projection(spec, files):
    """Run TLC on one projected trace; return (None, out) if it passed, or (the index of the first
    event the model refused, or a broken invariant, out). tlx interprets the model: a projection has a
    thousand states or so, and compiling the model took twice as long as checking it."""
    verdict, out = run_tlc(f"{spec}.cfg", 1, files=files, spec=spec, heap=TRACE_HEAP, interp=True)
    if verdict == "TraceLeft":
        return None, out
    if verdict in ("passed", "deadlock"):
        taken = [int(x) for x in re.findall(r'<<"taken", (\d+)>>', out)]
        return max(taken, default=0), out
    return verdict, out


def projections_of(events):
    """Every projection of a trace, of those --on names, on a stripe, on a sector of a chunk or on a bit of a block of a
    bitmap: (its name,
    the module that checks it, its files, its events, the line of an Outside event or 0)."""
    stripes = {ev["stripe"] for _, ev in events if ev["e"] in STRIPE_EVENTS} if "stripes" in ON else ()
    for stripe in sorted(stripes):
        k, m, d, projected, outside = project(events, stripe)
        yield f"stripe {stripe}", "Trace", trace_files(k, m, d, projected), projected, outside
    if "copies" in ON:
        yield from copy_projections(events)
    if "bitmaps" not in ON:
        return
    for log, block, bit, touching, shape, loaded, alike, left in block_traces(events):
        name = f"{'log' if log else 'written'} block {block}" + (f" bit {bit}" if bit is not None else "")
        name += f" and {alike - 1} like it" if alike > 1 else ""
        name += f", {left} other traces of the block not checked" if left else ""
        for generation, is_set, projected in project_block(touching, shape, loaded, log, block, bit):
            if projected:
                yield name, "BitmapsTrace", block_files(log, generation, is_set, projected), projected, 0


def check_trace(path, verbose=True):
    """Check every projection of a trace, JOBS distinct ones at once; return the raw line of the first
    event refused, or 0 if it passed. A trace that cannot be read or projected raises TraceError."""
    seen = set()
    projections = []
    counts = collections.Counter()
    for name, spec, files, projected, outside in projections_of(read_trace(path)):
        if outside:
            print(f"    {name}: outside the model from line {outside}, checked up to it")
        counts[spec] += 1
        key = (spec, *files.values())
        if key not in seen:
            seen.add(key)
            projections.append((name, spec, files, projected))

    def check_one(projection):
        start = time.monotonic()
        result, out = check_projection(*projection[1:3])
        # The output is kept only where there is no verdict: it holds every state on the way, and those of a trace of
        # 1200 projections took 7 GB.
        return result, "" if result is None or isinstance(result, int) else out, time.monotonic() - start

    with concurrent.futures.ThreadPoolExecutor(max_workers=JOBS) as pool:
        checked = list(pool.map(check_one, projections))

    first_bad = 0
    for (name, _, _, projected), (result, out, took) in zip(projections, checked):
        if result is None:
            if verbose:
                print(f"    {name}: {len(projected)} events passed, {took:.0f}s")
            continue
        if isinstance(result, int):
            line, event = projected[result] if result < len(projected) else (0, {"e": "end"})
            print(f"    {name}: the model refuses event {result + 1} of {len(projected)}, "
                  f"line {line}: {json.dumps(event)}")
        else:
            # TLC itself failed, as when out of memory: no verdict on the trace.
            print(f"    {name}: {result}")
            print(tail(out))
            raise TraceError(f"TLC gave no verdict on {name}: {result}")
        if not first_bad or line < first_bad:
            first_bad = line
    if verbose:
        print(f"    {counts['Trace']} stripes, {counts['BitmapsTrace']} traces of blocks of the bitmaps, "
              f"{counts['CopiesTrace']} of copies of the metadata, "
              f"{len(projections)} distinct projections")
    return first_bad


def check_traces(paths):
    """Check each trace; return the number the model refused and the number that could not be checked."""
    refused = unchecked = 0
    for path in paths:
        print(f"{path}:")
        try:
            line = check_trace(path)
        except TraceError as e:
            print(f"    {e}")
            print(f"{path}: NOT CHECKED")
            unchecked += 1
            continue
        print(f"{path}: {'passed' if not line else f'FAILED at line {line}'}")
        refused += bool(line)
    return refused, unchecked


def check_own_traces(names):
    """The traces of model/traces: each ok-* must pass, and each bad-* fail at the line its first
    Note gives in its field fails, so that a trace the model would take whole cannot pass unseen."""
    wrong = 0
    for path in sorted((MODEL / "traces").glob("*.ndjson")):
        if names and path.stem not in names:
            continue
        first = json.loads(path.read_text().splitlines()[0])
        expected = first.get("fails", 0) if path.stem.startswith("bad-") else 0
        if path.stem.startswith("bad-") and not expected:
            print(f"{path.name}: its first line gives no line where it fails")
            wrong += 1
            continue
        try:
            line = check_trace(path, verbose=False)
        except TraceError as e:
            print(f"{path.name}: {e}")
            wrong += 1
            continue
        right = line == expected
        got = f"fails at line {line}" if line else "passes"
        print(f"{path.name}: {'as expected' if right else 'WRONG'}, {got}"
              + (f" (expected line {expected})" if expected and not right else ""))
        wrong += not right
    return wrong


def size(text):
    """The bytes of a size as 24g or 500m."""
    found = re.fullmatch(r"(\d+)([mg])", text.lower())
    if not found:
        raise argparse.ArgumentTypeError(f"{text!r} is no size, as 24g or 500m")
    return int(found[1]) << {"m": 20, "g": 30}[found[2]]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mutations", action="store_true",
                        help="check that TLC fails on the mutations of model/MUTATIONS")
    parser.add_argument("--trace", action="store_true",
                        help="check that each trace given is a behaviour of the model")
    parser.add_argument("--traces", dest="own_traces", action="store_true",
                        help="check the traces of model/traces: ok-* pass, bad-* fail where they say")
    parser.add_argument("--simulate", action="store_true",
                        help="simulate the configurations given, as Sim*.cfg, instead of checking them whole")
    parser.add_argument("--checker", choices=("tlx", "tlc"), default="tlx",
                        help="the model checker: tlx, by default, or TLC, the reference")
    parser.add_argument("--workers", type=int, help="workers of each run of the checker, planned by default")
    parser.add_argument("--jobs", type=int, default=os.cpu_count(),
                        help="projections of a trace checked at once, the cores of this host by default")
    parser.add_argument("--all", action="store_true",
                        help="check the configurations and the mutations in one queue")
    parser.add_argument("--spare", metavar="CORES,MEMORY", default="1,3g",
                        help="what the queue leaves free of this host, 1,3g by default; 0,0g gives it everything")
    parser.add_argument("--limit", type=int, metavar="SECONDS",
                        help="stop each configuration or mutation after so long, for a quick look at all of them")
    parser.add_argument("--left", action="store_true",
                        help="check only what has not come out as it should yet, on the files as they are")
    parser.add_argument("--status", action="store_true",
                        help="say what has a whole result on the files as they are and what has none, and run nothing")
    parser.add_argument("--on", choices=PROJECTIONS, action="append",
                        help="check a trace only on its stripes, against the model of parity, on the blocks of its "
                        "bitmaps or on the copies of its metadata, against theirs; all by default")
    parser.add_argument("--memory", type=size,
                        help="the most memory of each run of the checker, as 24g, planned by default")
    parser.add_argument("--behaviours", dest="traces", type=int, default=200000,
                        help="behaviours a simulation follows, 200000 by default")
    parser.add_argument("--depth", type=int, default=300,
                        help="the length of a behaviour of a simulation, 300 by default")
    parser.add_argument("names", nargs="*", help="configurations or directories of them, names of mutations, or traces")
    args = parser.parse_args()
    global CHECKER, JOBS, ON, SPARE
    CHECKER = args.checker
    ON = tuple(args.on or PROJECTIONS)
    JOBS = max(1, args.jobs)
    try:
        cores, memory = args.spare.split(",")
        SPARE = int(cores), size(memory)
    except (ValueError, argparse.ArgumentTypeError):
        parser.error(f"--spare {args.spare}: not cores and memory, as 1,3g")
    signal.signal(signal.SIGTERM, stop)
    if args.status:
        sys.exit(status(args.names))
    fetch_tlx() if CHECKER == "tlx" else fetch_jar()
    if args.simulate:
        SIMULATE.update(named_configs(args.names))
    if args.trace:
        refused, unchecked = check_traces(args.names)
        print("==> PASSED" if not refused + unchecked else "==> FAILED")
        sys.exit(2 if unchecked else 1 if refused else 0)
    if args.own_traces:
        bad = check_own_traces(args.names)
        print("==> PASSED" if bad == 0 else "==> FAILED")
        sys.exit(1 if bad else 0)
    mutations = {name for name, *_ in read_mutations()} & set(args.names)
    if mutations and not (args.all or args.mutations):
        parser.error(f"{' '.join(sorted(mutations))}: a mutation, run with --mutations or --all")
    jobs, wrong = chosen(args.names, configs=args.all or not args.mutations, mutations=args.all or args.mutations)
    if args.left:
        # What broke is run again: left out, it would be passed over as done.
        known, every = results(), len(jobs)
        jobs = [job for job in jobs if (known.get(key_of(job.cfg, job.files)) or {}).get("verdict") != job.expected]
        print(f"==> {every - len(jobs)} of {every} came out as they should before")
    sys.exit(check(jobs, wrong, args.traces, args.depth, args.limit, args.workers, args.memory))


if __name__ == "__main__":
    main()
