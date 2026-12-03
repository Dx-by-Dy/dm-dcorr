#!/usr/bin/env python3
"""Check the TLA+ model of the protocol of parity (model/, D37) with TLC.

    tools/tlc.py [CONFIG...]           check the model with each configuration, all by default
    tools/tlc.py --mutations [NAME...] check that TLC fails on each mutation of model/MUTATIONS

A configuration named Sim*.cfg is too large to check whole: TLC simulates it instead, following random
behaviours from the start to a depth, and checks the invariants and deadlock on each.

TLC runs on the host: it is a model checker, not the driver. The jar of TLC is fetched once, at a
pinned version checked by its SHA-256, into ~/.cache/dcorr-tla, and every run works in a temporary
directory there, removed after it, so nothing is left in the tree. Java 11 or later is needed.
"""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

VERSION = "1.8.0"
SHA256 = "71c10e61d3ffe3b55549a9915142f5e2da106449d83119ee5418524ac719aae7"
URL = f"https://github.com/tlaplus/tlaplus/releases/download/v{VERSION}/tla2tools.jar"

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "model"
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "dcorr-tla"
JAR = CACHE / f"tla2tools-{VERSION}.jar"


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


def run_tlc(spec_text, cfg, workers, traces=0, depth=0):
    """Run TLC on a copy of the model; return (verdict, the last lines of the output)."""
    # The states of TLC take gigabytes: on the disk, not in /tmp, which may be in RAM.
    (CACHE / "runs").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="run-", dir=CACHE / "runs") as tmp:
        for tla in MODEL.glob("*.tla"):
            shutil.copy(tla, tmp)
        (Path(tmp) / "Parity.tla").write_text(spec_text)
        shutil.copy(MODEL / cfg, tmp)
        simulate = cfg.startswith("Sim")
        if simulate:
            # TLC follows num behaviours in each worker: share them out.
            workers = os.cpu_count() if workers == "auto" else int(workers)
        command = ["java", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
                   "-workers", str(workers), "-metadir", str(Path(tmp) / "states"),
                   "-config", cfg, "Parity.tla"]
        if simulate:
            command[-1:-1] = ["-simulate", f"num={-(-traces // workers)}", "-depth", str(depth)]
        lines = []
        with subprocess.Popen(command, cwd=tmp, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True) as tlc:
            for line in tlc.stdout:
                lines.append(line)
                if line.startswith("Progress"):
                    print(f"    {cfg}: {line.strip()}", flush=True)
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
    else:
        verdict = "error"
    return verdict, out


def states(out):
    found = re.findall(r"([\d,]+) distinct states found", out)
    return found[-1] if found else "?"


def traces_of(out):
    found = re.findall(r"([\d,]+) traces generated", out)
    return found[-1] if found else "?"


def tail(out, lines=40):
    return "\n".join(out.splitlines()[-lines:])


def check(configs, workers, traces, depth):
    spec = (MODEL / "Parity.tla").read_text()
    failed = 0
    for cfg in configs:
        start = time.monotonic()
        verdict, out = run_tlc(spec, cfg, workers, traces, depth)
        took = time.monotonic() - start
        if cfg.startswith("Sim"):
            print(f"{cfg}: {verdict}, {traces_of(out)} behaviours to depth {depth}, {took:.0f}s")
        else:
            print(f"{cfg}: {verdict}, {states(out)} distinct states, {took:.0f}s")
        if verdict != "passed":
            failed += 1
            print(tail(out))
    return failed


def read_mutations():
    """Each mutation: '## NAME CONFIG EXPECTED', lines saying what it breaks, then one or more
    blocks of '<<<', a text of Parity.tla, '===', its replacement, '>>>'. EXPECTED is the
    invariant TLC must find violated, 'deadlock' or 'temporal'."""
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


def check_mutations(names, workers):
    spec = (MODEL / "Parity.tla").read_text()
    missed = 0
    for name, cfg, expected, edits in read_mutations():
        if names and name not in names:
            continue
        mutated = spec
        for old, new in edits:
            if mutated.count(old) != 1:
                break
            mutated = mutated.replace(old, new)
        else:
            old = None
        if old is not None:
            print(f"{name}: a text to replace occurs {mutated.count(old)} times, not once")
            missed += 1
            continue
        start = time.monotonic()
        verdict, out = run_tlc(mutated, cfg, workers)
        took = time.monotonic() - start
        caught = verdict == expected
        print(f"{name}: {'caught' if caught else 'MISSED'}, {verdict} "
              f"(expected {expected}), {cfg}, {took:.0f}s")
        if not caught:
            missed += 1
            print(tail(out))
    return missed


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mutations", action="store_true",
                        help="check that TLC fails on the mutations of model/MUTATIONS")
    parser.add_argument("--workers", default="auto", help="TLC workers, auto by default")
    parser.add_argument("--traces", type=int, default=200000,
                        help="behaviours a simulation follows, 200000 by default")
    parser.add_argument("--depth", type=int, default=300,
                        help="the length of a behaviour of a simulation, 300 by default")
    parser.add_argument("names", nargs="*", help="configurations, or names of mutations")
    args = parser.parse_args()
    fetch_jar()
    if args.mutations:
        bad = check_mutations(args.names, args.workers)
    else:
        configs = args.names or sorted(p.name for p in MODEL.glob("*.cfg"))
        bad = check(configs, args.workers, args.traces, args.depth)
    print("==> PASSED" if bad == 0 else "==> FAILED")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
