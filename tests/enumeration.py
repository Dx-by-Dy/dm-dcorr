"""The enumeration of faults: every fault of an alphabet at every request of a scenario, on the emulated drive.

The drive of ChoiceDrive asks at each request what happens to it: that is a choice point. A run of a scenario is named by its
choices, the faults and what became of the blocks a drive may have dropped, and explore() goes through the tree of them, depth
first, up to a number of faults. The faults after the first are looked for in the run that had the first, as the driver
sends other requests then. Requests are named by their place and the number of the occurrence, not by arrival, as the order
of arrival between two flushes is not that of the next run; a run whose requests before its last choice are not those of the run it comes
from is done again, and written down as diverged if it stays so: never as covered. Two faults may exclude each other, as a
read that fails keeps the driver from the next one: then the run is that of the faults that happened, and is compared with it.

What a drive did to a block nobody has read yet is decided at its first read, so blocks that make no difference are not
enumerated. After a loss of power the next table sees only the drive, so each state of the drive with the same promises
is tried once.

Each worker is a process of its own with a device of its own: enumeration.py DEVICE SECONDS [deferred] < JOBS, one JSON object a line out, which
tools/check-enumeration.py checks for completeness and sums up. What is out of its bounds: docs/en/TESTS.md.
"""

import errno
import hashlib
import itertools
import json
import os
import subprocess
import sys
import threading
import time
from collections import Counter
from typing import NamedTuple

from drive import Drive
from harness import DATA_SECTORS, QUIET_SECTOR, SECTOR_SIZE, BlockDevice, capacity, format_device, layout, pattern, run

BLOCK = 8  # sectors
QUIET_SECONDS = 0.03
ACK_SECONDS = 0.005
TRIES = 4
TRIES_OF_ONE = 16  # of a run whose only fault did not happen: a read in the background is not sent every time
MANY_BLOCKS = 10  # of more than so many left dropped or kept to the reads of one run, not every choice is tried, see few()
FEW = 3  # one more than a stripe may lose
LOWER_MIB = 32
READ_FAULTS = ("once", "unread", "damaged")
WRITE_FAULTS = ("refused", "refused landed", "refused torn", "lost")
FLUSH_FAULTS = ("refused", "drops")
LIES = "lies"  # a flush acknowledged that makes nothing durable: seen only by a loss of power
OPERATIONS = ("WA", "WB", "WC", "DA", "F", "RA", "S", "L", "H")
ZEROS = bytes(SECTOR_SIZE)
NO_UDEV = ("--noudevsync", "--noudevrules")


def outcomes(key, lies=False):
    """The faults of the request of that name."""
    if key.startswith("flush"):
        return FLUSH_FAULTS + ((LIES,) if lies else ())
    return READ_FAULTS if key.startswith("r") else WRITE_FAULTS


class Sector(NamedTuple):
    """What the layer above was promised for one sector: the history of model/Contract.tla."""

    can: frozenset
    last: bytes | None = None
    powered: bool = False
    lost: bytes | None = None
    flushing: bool = False
    covers: bytes | None = None
    later: frozenset = frozenset()

    def stored(self, value):
        return self._replace(can=self.can | {value}, last=value, powered=False, lost=None,
                             later=self.later | {value} if self.flushing else self.later)

    def not_stored(self):
        """The write or the discard failed: the sector has the value before or the new one until it is read."""
        return self._replace(last=None, powered=True)

    def flush_submitted(self):
        return self._replace(flushing=True, covers=self.last, later=frozenset())

    def flush_completed(self, ok):
        if ok and self.flushing and self.covers is not None:
            return self._replace(can=self.later | {self.covers}, flushing=False, lost=None)
        return self._replace(flushing=False)

    def power_lost(self):
        return self._replace(last=None, powered=False, lost=None, flushing=False)

    def ram_lost(self):
        """The host restarted, the drive did not: the next read settles what reads give, not what is durable."""
        return self._replace(last=None, powered=self.powered or self.last is not None, lost=None, flushing=False)

    def allowed(self):
        return self.can if self.last is None else {value for value in self.can if value in (self.last, self.lost)}

    def returned(self, value):
        if self.last is None and not self.powered:
            return self._replace(can=frozenset({value}))
        return self._replace(last=value if self.powered else self.last, powered=False)


class History:
    """The promises for the chunks of a scenario, each sector on its own, as a chunk may be torn."""

    def __init__(self, values):
        """values: the data each chunk has at the start, durable, by the name of the chunk."""
        self.lock = threading.Lock()
        self.sectors = {}
        for chunk, data in values.items():
            for i in range(DATA_SECTORS):
                value = data[i * SECTOR_SIZE : (i + 1) * SECTOR_SIZE]
                self.sectors[chunk, i] = Sector(frozenset({value}), value)

    def copy(self):
        copy = object.__new__(History)
        copy.lock = threading.Lock()
        with self.lock:
            copy.sectors = dict(self.sectors)
        return copy

    def change(self, step, chunk=None):
        with self.lock:
            for at, sector in self.sectors.items():
                if chunk is None or at[0] == chunk:
                    self.sectors[at] = step(sector, at[1])

    def stored(self, chunk, data):
        self.change(lambda sector, i: sector.stored(data[i * SECTOR_SIZE : (i + 1) * SECTOR_SIZE]), chunk)

    def write_lost(self, chunk, i, before):
        with self.lock:
            self.sectors[chunk, i] = self.sectors[chunk, i]._replace(lost=before)

    def returned(self, chunk, data):
        """A read gave the data; returns the sectors whose value was not allowed."""
        wrong = []
        with self.lock:
            for i in range(DATA_SECTORS):
                value = data[i * SECTOR_SIZE : (i + 1) * SECTOR_SIZE]
                if value not in self.sectors[chunk, i].allowed():
                    wrong.append(i)
                self.sectors[chunk, i] = self.sectors[chunk, i].returned(value)
        return wrong

    def identity(self):
        with self.lock:
            return tuple((at, tuple(sorted(s.can)), *s[1:6], tuple(sorted(s.later))) for at, s in self.sectors.items())


class Open(NamedTuple):
    """A block of which nobody knows yet what the drive kept: the names of the cases, each with the sectors it changes, the first the
    default; flushed: what was kept is durable."""

    cases: tuple
    flushed: bool


class Drivestate:
    """The medium over a base that does not change, the cache with the versions of its blocks, the blocks still open."""

    def __init__(self, base):
        self.base = base
        self.medium = {}
        self.cache = {}
        self.versions = {}
        self.open = {}
        self.bad = set()

    def copy(self):
        copy = Drivestate(self.base)
        copy.medium = dict(self.medium)
        copy.cache = dict(self.cache)
        copy.versions = {block: [dict(version) for version in versions] for block, versions in self.versions.items()}
        copy.open = dict(self.open)
        copy.bad = set(self.bad)
        return copy

    def durable(self, sector):
        found = self.medium.get(sector)
        return found if found is not None else self.base[sector * SECTOR_SIZE : (sector + 1) * SECTOR_SIZE]

    def sector(self, sector):
        found = self.cache.get(sector)
        return found if found is not None else self.durable(sector)

    def close(self, sector):
        """The sector is written over: what was open of it makes no difference any more."""
        block = sector // BLOCK
        if block not in self.open:
            return
        cases = tuple((name, {at: data for at, data in change.items() if at != sector})
                      for name, change in self.open[block].cases)
        if any(change for _, change in cases):
            self.open[block] = self.open[block]._replace(cases=cases)
        else:
            del self.open[block]

    def land(self, sector, data, fua):
        self.close(sector)
        self.bad.discard(sector)
        block = sector // BLOCK
        if fua:
            self.medium[sector] = data
            self.cache.pop(sector, None)
            for version in self.versions.get(block, ()):
                version.pop(sector, None)
        else:
            self.cache[sector] = data

    def write(self, sector, sectors, data, fua):
        """Lands the first sectors of a write."""
        for i in range(sectors):
            self.land(sector + i, data[i * SECTOR_SIZE : (i + 1) * SECTOR_SIZE], fua)
        if not fua:
            for block in range(sector // BLOCK, (sector + sectors - 1) // BLOCK + 1):
                cached = {at: self.cache[at] for at in range(block * BLOCK, (block + 1) * BLOCK) if at in self.cache}
                if cached:
                    self.versions.setdefault(block, []).append(cached)

    def flush(self):
        self.medium.update(self.cache)
        self.cache.clear()
        self.versions.clear()
        self.open = {block: entry._replace(flushed=True) for block, entry in self.open.items()}

    def _open(self, block, cases, flushed):
        """Leaves a block open over what was open of it: each case before with each now, those alike once."""
        before = self.open.pop(block, None)
        both = []
        seen = set()
        for (old_name, old), (name, change) in itertools.product(before.cases if before else (("", {}),), cases):
            merged = {**old, **change}
            contents = tuple(merged.get(at, self.durable(at)) for at in range(block * BLOCK, (block + 1) * BLOCK))
            if contents not in seen:
                seen.add(contents)
                both.append((f"{old_name}+{name}" if old_name else name, merged))
        if len(both) > 1:
            self.open[block] = Open(tuple(both), flushed)

    def drop(self):
        """A refused flush drops of the cache any blocks: which, is open."""
        cached, self.cache, self.versions = self.versions, {}, {}
        for block, versions in cached.items():
            if versions[-1]:
                self._open(block, (("dropped", {}), ("kept", versions[-1])), False)
        return [at for versions in cached.values() for at in versions[-1]]

    def lose_power(self, torn=True):
        """Of each block of the cache any version, or none, is on the medium, or the first half of the last one. So of a block
        kept at a refused flush and not read since: it is still in the cache, so it may be torn too."""
        cached, self.cache, self.versions = self.versions, {}, {}
        opened, self.open = self.open, {}
        for block, entry in opened.items():
            cases = entry.cases
            if torn and not entry.flushed:
                cases += tuple((f"{name}+torn", {at: data for at, data in change.items() if at % BLOCK < BLOCK // 2})
                               for name, change in entry.cases if change)
            self._open(block, cases, True)
        for block, versions in cached.items():
            cases = [("lost", {})] + [(f"landed {i + 1}", version) for i, version in enumerate(versions)]
            if torn:
                cases.append(("torn", {at: data for at, data in versions[-1].items() if at % BLOCK < BLOCK // 2}))
            self._open(block, cases, True)

    def lose_cache(self):
        """The power goes and the whole cache with it."""
        self.cache.clear()
        self.versions.clear()
        self.open = {block: entry._replace(flushed=True) for block, entry in self.open.items()}

    def identity(self):
        return (tuple(sorted((at, data) for at, data in self.medium.items()
                             if data != self.base[at * SECTOR_SIZE : (at + 1) * SECTOR_SIZE])),
                tuple(sorted(self.cache.items())),
                tuple(sorted((block, tuple(tuple(sorted(v.items())) for v in versions)) for block, versions in self.versions.items())),
                tuple(sorted((block, entry.flushed, tuple((name, tuple(sorted(change.items()))) for name, change in entry.cases))
                             for block, entry in self.open.items())),
                tuple(sorted(self.bad)))


class Snapshot(NamedTuple):
    after: str  # the request it was taken before, or the end
    cut: bool  # that request, a write with FUA, half landed
    state: Drivestate
    history: History


class ChoiceDrive(Drive):
    """The emulated drive, each request of which does what the run says, else what it asks for."""

    def __init__(self, sectors, path):
        self.store = Drivestate(bytes(sectors * SECTOR_SIZE))
        self.label = lambda op, sector, sectors, fua: f"{op}{sector}"
        self.data_at = {}
        self.taken = 0
        self.eager = False  # every block dropped decided at once, not at its first read: the reference without shortcuts
        self.begin({}, {}, None, deaf=True)
        super().__init__(sectors, path)

    def begin(self, faults, decisions, history, deaf=False, snapshots=False):
        """Starts a run. deaf: the requests count for nothing, as while a table is created or goes."""
        self.faults_of_run = dict(faults)
        self.decisions = dict(decisions)
        self.history = history
        self.deaf = deaf
        self.snapshots = [] if snapshots else None
        self.busy = False  # an operation from above is on its way
        self.seen = Counter()
        self.points = []  # (name, epoch)
        self.met = []  # (name, cases, epoch) of the blocks decided
        self.epochs = [[]]
        self.hit = set()
        self.torn = any(case.endswith("torn") for case in self.decisions.values())
        self._snapshot_of = None

    def _take(self, op, sector, sectors, fua, data):
        with self._lock:
            self.taken += 1
            return self._answer(op, sector, sectors, fua, data)

    def _answer(self, op, sector, sectors, fua, data):
        state = self.store
        if self.deaf:
            if op == "write":
                state.write(sector, sectors, data, fua)
            elif op == "flush":
                state.flush()
            return 0, b"".join(state.sector(sector + i) for i in range(sectors)) if op == "read" else b""

        name = "flush" if op == "flush" else self.label(op, sector, sectors, fua)
        self.seen[name] += 1
        key = f"{name}#{self.seen[name]}"
        if self.snapshots is not None:
            if self.busy:
                time.sleep(ACK_SECONDS)  # what was acknowledged before this request is known above by now
            self.snapshot(key, (sector, sectors, data) if op == "write" and fua else None)
        self.points.append((key, len(self.epochs) - 1))
        self.epochs[-1].append(key + hashlib.md5(data).hexdigest()[:8])
        fault = self.faults_of_run.get(key)
        if fault:
            self.hit.add(key)
        if op == "read":
            return self._read(sector, sectors, fault)
        if op == "write":
            return self._write(sector, sectors, fua, data, fault), b""
        self.epochs.append([])
        if not fault:
            state.flush()
        elif fault == "drops":
            before = {at: state.durable(at) for at in state.cache}
            for at in state.drop():
                self._lost(at, before[at])
            self.decide_all()
        return errno.EIO if fault in FLUSH_FAULTS else 0, b""

    def decide_all(self):
        """Without shortcuts, what the drive did to each block open is decided now, read or not."""
        if self.eager:
            for block in sorted(self.store.open):
                self._decide(block)

    def _lost(self, sector, before):
        if self.history and sector in self.data_at:
            chunk, i = self.data_at[sector]
            self.history.write_lost(chunk, i, before)

    def _write(self, sector, sectors, fua, data, fault):
        lands = {None: sectors, "refused landed": sectors, "refused torn": sectors // 2}.get(fault, 0)
        if fault == "lost":
            for i in range(sectors):
                self._lost(sector + i, self.store.sector(sector + i))
        self.store.write(sector, lands, data, fua) if lands else None
        return errno.EIO if fault and fault != "lost" else 0

    def _read(self, sector, sectors, fault):
        state = self.store
        if fault == "once":
            return errno.EIO, b""
        if fault == "unread":
            state.bad.update(range(sector, sector + sectors))
        if fault == "damaged":
            for at in range(sector, sector + sectors):
                wrong = bytes(byte ^ 0x5A for byte in state.sector(at))
                state.close(at)
                (state.cache if at in state.cache else state.medium)[at] = wrong
        if state.bad.intersection(range(sector, sector + sectors)):
            return errno.EIO, b""
        for block in range(sector // BLOCK, (sector + sectors - 1) // BLOCK + 1):
            if block in state.open:
                self._decide(block)
        return 0, b"".join(state.sector(sector + i) for i in range(sectors))

    def _decide(self, block):
        """The first read of a block whose contents are open."""
        entry = self.store.open.pop(block)
        name = "block:" + self.label("", block * BLOCK, BLOCK, False)
        self.seen[name] += 1
        key = f"{name}#{self.seen[name]}"
        cases = {case: change for case, change in entry.cases if not (self.torn and case.endswith("torn"))
                 or self.decisions.get(key) == case}
        case = self.decisions.get(key)
        if case not in cases:
            case = next(iter(cases))
        self.met.append((key, list(cases), len(self.epochs) - 1))
        for at, data in cases[case].items():
            if entry.flushed:
                self.store.medium[at] = data
            else:
                self.store.cache[at] = data
                self.store.versions.setdefault(block, [{}])[-1][at] = data
            if case.endswith("kept") and self.history and at in self.data_at:
                self.history.write_lost(*self.data_at[at], None)

    def snapshot(self, key, cut=None):
        """Keeps the state for a loss of power here, once every fault of the run has happened."""
        if self.hit != set(self.faults_of_run):
            return
        self.snapshots.append(Snapshot(key, False, self.store.copy(), self.history.copy()))
        if cut:
            sector, sectors, data = cut
            state = self.store.copy()
            state.write(sector, sectors // 2, data, True)
            self.snapshots.append(Snapshot(key, True, state, self.history.copy()))


class Bench:
    """A device of the driver on a drive of its own, and the runs of scenarios on it."""

    def __init__(self, number, deferred=False, eager=False):
        self.name = f"dcorr-enum{number}"
        self.eager = eager
        run("dmsetup", "remove", self.name, check=False)  # left by a worker that was killed
        self.drive = ChoiceDrive(LOWER_MIB * 2048, f"/dev/nbd{number}")
        format_device(self.drive.path)
        self.drive.eager = eager
        options = " 2 defer_parity 2" if deferred else ""
        self.table = f"0 {capacity(self.drive.sectors)} dcorr {self.drive.path}{options}\n"
        self.upper = None
        self.layout = lay = layout(self.drive.sectors)
        slot = lay.slot(QUIET_SECTOR)
        column = lay.slot_column(slot)
        stripe = lay.stripe_members(slot)
        self.chunks = {"A": QUIET_SECTOR, "B": lay.logical(stripe[column + 1]), "C": QUIET_SECTOR + DATA_SECTORS}
        others = [member for i, member in enumerate(stripe[: lay.columns - lay.parity_columns]) if i not in (column, column + 1)]
        self.rest = {f"M{i}": lay.logical(member) for i, member in enumerate(others)}
        self.places = self._places(stripe, lay.stripe_members(lay.slot(self.chunks["C"])))
        self.drive.label = self.label
        self.values = {"A": pattern("old", DATA_SECTORS), "B": ZEROS * DATA_SECTORS, "C": ZEROS * DATA_SECTORS}
        self.names = {ZEROS: "zeros"}
        self._name("old", self.values["A"])
        for chunk, logical in {**self.chunks, **self.rest}.items():
            start = lay.slot_sector(lay.slot(logical))
            self.drive.data_at.update({start + i: (chunk, i) for i in range(DATA_SECTORS)})
        self.up()
        self.upper.write(self.chunks["A"], self.values["A"])
        self.upper.flush()
        self.upper.flush()
        self.down()
        self.drive.store.flush()
        base = bytearray(self.drive.store.base)
        for at, data in self.drive.store.medium.items():
            base[at * SECTOR_SIZE : (at + 1) * SECTOR_SIZE] = data
        self.start = Drivestate(bytes(base))
        self.ends = {}  # what the next table read after the loss that ends a run, by the state it found
        self.states = set()  # the states after a loss of power tried so far, see lose()

    def _name(self, name, data):
        for i in range(DATA_SECTORS):
            self.names[data[i * SECTOR_SIZE : (i + 1) * SECTOR_SIZE]] = name
        return data

    def _places(self, *stripes):
        lay, places = self.layout, {}

        def put(start, count, name):
            for at in range(start // BLOCK, (start + count) // BLOCK):
                places[at] = name

        for group in range(lay.groups):
            put(lay.group_start(group), 8, f"SB{group}")
            for i in range(lay.bitmap_blocks):
                put(lay.lead_bitmap_start(group) + i * 8, 8, f"W1.{group}.{i}")
                put(lay.trail_bitmap_start(group) + i * 8, 8, f"W2.{group}.{i}")
            for i in range(lay.dirty_blocks):
                put(lay.dirty_start(group) + i * 8, 8, f"G1.{group}.{i}")
                put(lay.trail_dirty_start(group) + i * 8, 8, f"G2.{group}.{i}")
        for region in range(lay.regions):
            for i in range(lay.region_metadata_sectors // 8):
                put(lay.lead_area_start(region) + i * 8, 8, f"L{region}.{i}")
                put(lay.trail_area_start(region) + i * 8, 8, f"T{region}.{i}")
        for mark, stripe in zip(("", "'"), stripes):
            for i, slot in enumerate(stripe):
                put(lay.slot_sector(slot), 8, f"{'D' if i < lay.columns - lay.parity_columns else 'P'}{i}{mark}")
        return places

    def label(self, op, sector, sectors, fua):
        place = self.places.get(sector // BLOCK, f"at{sector}") + (f"+{sector % BLOCK}" if sector % BLOCK else "")
        size = "" if sectors == BLOCK else f"x{sectors}"
        return f"{op[:1]}{'F' if fua else ''}:{place}{size}" if op else place

    def up(self):
        run("dmsetup", "create", *NO_UDEV, self.name, stdin=self.table)
        minor = run("dmsetup", "info", "-c", "--noheadings", "-o", "minor", self.name).stdout.strip()
        self.upper = BlockDevice(f"/dev/dm-{minor}")

    def down(self):
        if self.upper:
            self.upper.close()
            self.upper = None
        run("dmsetup", "remove", *NO_UDEV, "--retry", self.name, check=False)

    def close(self):
        self.drive.begin({}, {}, None, deaf=True)
        self.down()
        self.drive.close()

    def quiet(self):
        """Waits until the driver sends nothing more."""
        taken, since = self.drive.taken, time.monotonic()
        while time.monotonic() - since < QUIET_SECONDS:
            time.sleep(0.004)
            if self.drive.taken != taken:
                taken, since = self.drive.taken, time.monotonic()

    def put(self, state):
        """A new table over a drive in that state, whatever is on its way for the one before."""
        self.drive.deaf = True
        self.down()
        with self.drive._lock:
            self.drive.store = state
        self.up()

    # The operations of a scenario

    def above(self, do):
        """An operation from above: what it raised, or None."""
        self.drive.busy = True
        try:
            do()
            return None
        except OSError as error:
            return errno.errorcode.get(error.errno, str(error.errno))
        finally:
            self.drive.busy = False

    def write(self, chunk, name):
        data = self._name(name, pattern(name, DATA_SECTORS))
        self.history.stored(chunk, data)
        failed = self.above(lambda: self.upper.write({**self.chunks, **self.rest}[chunk], data))
        if failed:
            self.history.change(lambda sector, i: sector.not_stored(), chunk)
        return failed

    def flush(self):
        self.history.change(lambda sector, i: sector.flush_submitted())

        def flush():
            self.upper.flush()
            self.history.change(lambda sector, i: sector.flush_completed(True))

        failed = self.above(flush)
        if failed:
            self.history.change(lambda sector, i: sector.flush_completed(False))
        return failed

    def read(self, chunk, phase):
        try:
            data = self.upper.read({**self.chunks, **self.rest}[chunk], DATA_SECTORS)
        except OSError as error:
            self.wrong.append([phase, chunk, "error " + errno.errorcode.get(error.errno, str(error.errno))])
            return "error"
        allowed = [sorted(self.names.get(v, "?") for v in self.history.sectors[chunk, i].allowed()) for i in range(DATA_SECTORS)]
        wrong = self.history.returned(chunk, data)
        got = [self.names.get(data[i * SECTOR_SIZE : (i + 1) * SECTOR_SIZE], "garbage") for i in range(DATA_SECTORS)]
        if wrong:
            self.wrong.append([phase, chunk, f"WRONG {'/'.join(dict.fromkeys(got[i] for i in wrong))}, not "
                                             f"{'/'.join(allowed[wrong[0]])}"])
        return "/".join(dict.fromkeys(got))

    def step(self, operation, i):
        if operation in ("WA", "WB", "WC"):
            return self.write(operation[1], f"new{i}")
        if operation == "WS":
            return [self.write(chunk, f"{chunk}-{i}") for chunk in self.written if chunk != "C"]
        if operation == "DA":
            self.history.stored("A", ZEROS * DATA_SECTORS)
            failed = self.above(lambda: self.upper.discard(self.chunks["A"], DATA_SECTORS))
            if failed:
                self.history.change(lambda sector, i: sector.not_stored(), "A")
            return failed
        if operation == "F":
            return self.flush()
        if operation == "RA":
            return self.read("A", f"step {i}")
        if operation in ("S", "L"):
            if operation == "L":
                run("dmsetup", "reload", *NO_UDEV, self.name, stdin=self.table)
            done = [run("dmsetup", command, *NO_UDEV, self.name, check=False).returncode for command in ("suspend", "resume")]
            if done[1]:
                done.append(run("dmsetup", "resume", *NO_UDEV, self.name, check=False).returncode)
                if done[-1]:
                    raise RuntimeError("the table does not resume")
            return "failed" if any(done) else None
        if operation == "H":
            with self.drive._lock:
                self.drive.deaf = True
                state = self.drive.store.copy()
            self.down()
            self.history.change(lambda sector, i: sector.ram_lost())
            with self.drive._lock:
                self.drive.store = state
                self.drive.deaf = False
            self.up()
            return None
        raise ValueError(operation)

    def requests(self):
        """The requests of the run so far, with their data, those between two flushes in any order."""
        return digest(digest(sorted(names)) for names in self.drive.epochs)

    def run(self, scenario, faults, decisions, snapshots=False):
        """One run: the operations, a flush, the chunks read, then a loss of power that takes the whole cache, and the chunks read
        by the next table. The choice points are those until the loss."""
        operations = scenario.split()
        self.written = dict(self.values, **{chunk: ZEROS * DATA_SECTORS for chunk in self.rest} if "WS" in operations else {})
        self.history = History(self.written)
        self.wrong = []
        results = []
        self.put(self.start.copy())
        self.quiet()
        with self.drive._lock:
            self.drive.begin(faults, decisions, self.history, snapshots=snapshots)
        try:
            for i, operation in enumerate(operations):
                results.append(self.step(operation, i))
                self.quiet()
            results.append(self.flush())
            self.quiet()
            results += [self.read(chunk, "end") for chunk in self.written]
            self.quiet()
            if snapshots:
                with self.drive._lock:
                    self.drive.snapshot("end")
            kept = self.drive.snapshots
            with self.drive._lock:
                self.drive.deaf = True
                self.drive.snapshots = None
                state = self.drive.store.copy()
                state.lose_cache()
            self.history.change(lambda sector, i: sector.power_lost())
            marked = len(self.drive.points)
            whole = self.requests()
            found = identity_of(state, self.history)
            # The next table knows only the drive: what it read from the same one before, it reads again. Not with
            # blocks open, whose cases are choices of this run.
            if found not in self.ends or state.open or self.eager:
                self.down()
                with self.drive._lock:
                    self.drive.store = state
                    self.drive.faults_of_run = {}
                    self.drive.deaf = False
                self.up()
                before = len(self.wrong)
                ends = [self.read(chunk, "after a loss") for chunk in self.written]
                self.quiet()
                self.ends[found] = ends, self.wrong[before:]
            else:
                self.wrong += self.ends[found][1]
            results += self.ends[found][0]
        except (RuntimeError, subprocess.CalledProcessError) as error:
            kept = self.drive.snapshots or []
            marked = len(self.drive.points)
            whole = self.requests()
            self.wrong.append(["table", "", f"the table failed: {' '.join(str(getattr(error, 'stderr', '') or error).split())[:200]}"])
        with self.drive._lock:
            self.drive.deaf = True
            return {"points": self.drive.points[:marked], "met": self.drive.met, "hit": self.drive.hit,
                    "epochs": [digest(sorted(names)) for names in self.drive.epochs],
                    "whole": whole,
                    "results": results, "wrong": self.wrong, "snapshots": kept}

    def recover(self, snapshot, how, decisions):
        """The next table after the power, or the host alone, went at the moment of a snapshot: the chunks read, a flush, read again."""
        state = snapshot.state.copy()
        self.history = snapshot.history.copy()
        self.written = dict.fromkeys(chunk for chunk, _ in self.history.sectors)
        self.wrong = []
        if how == "power":
            state.lose_power(torn=not snapshot.cut)
            self.history.change(lambda sector, i: sector.power_lost())
        else:
            self.history.change(lambda sector, i: sector.ram_lost())
        results = []
        self.drive.deaf = True
        self.down()
        with self.drive._lock:
            self.drive.store = state
            self.drive.begin({}, decisions, self.history)
            self.drive.decide_all()
        try:
            self.up()
            results += [self.read(chunk, "first") for chunk in self.written]
            self.quiet()
            results.append(self.flush())
            self.quiet()
            results += [self.read(chunk, "again") for chunk in self.written]
        except (RuntimeError, subprocess.CalledProcessError) as error:
            self.wrong.append(["table", "", f"the table failed: {' '.join(str(getattr(error, 'stderr', '') or error).split())[:200]}"])
        with self.drive._lock:
            self.drive.deaf = True
            return {"met": self.drive.met, "results": results, "wrong": self.wrong}


def emit(**record):
    print(json.dumps(record, separators=(",", ":")), flush=True)


def identity_of(state, history):
    return hashlib.md5(repr((state.identity(), history.identity())).encode()).hexdigest()[:16]


def branches(met, decisions):
    """The other cases of the blocks first decided in a run, those decided before each as they were. Each with the epoch
    until which the requests are those of the run, and the one of its last decision, both that of the block."""
    before = dict(decisions)
    for key, cases, epoch in met:
        if key in decisions:
            continue
        for case in cases[1:]:
            yield {**before, key: case}, epoch, epoch
        before[key] = cases[0]


def few(fresh, decisions):
    """Of many blocks, each dropped or kept, the choices where up to FEW are unlike all the others. Each names every block.
    The requests are those of the run until the first block it decides otherwise, as the blocks may be of two flushes,
    and what was decided at the first changes what the driver sends before the second."""
    keys = [key for key, _, _ in fresh]
    last = max(epoch for _, _, epoch in fresh)
    for common, other in (("dropped", "kept"), ("kept", "dropped")):
        for count in range(FEW + 1):
            for unlike in itertools.combinations(keys, count):
                choice = {key: other if key in unlike else common for key in keys}
                changed = [epoch for key, cases, epoch in fresh if choice[key] != cases[0]]
                yield {**decisions, **choice}, min(changed, default=last), last


def taken(met, decisions):
    """The case each block read in a run took: the name of the run whatever the order its blocks were read in, which
    is not the same in every worker, and whatever it decided of blocks it did not read."""
    return {key: decisions[key] if decisions.get(key) in cases else cases[0] for key, cases, *_ in met}


def digest(names):
    return hashlib.md5("".join(names).encode()).hexdigest()[:10]


def part_of(choices, parts):
    """Which of the parts the run, or the faults, of those choices belong to: the same in every worker."""
    return int(digest([json.dumps(choices, sort_keys=True)]), 16) % parts


def shared(scenario, fault):
    """Whether every part takes the run of that fault and some of what comes of it, as of a flush that drops many blocks."""
    return fault == "drops" and "WS" in scenario.split()


def identity(faults, decisions):
    return frozenset(faults.items()), frozenset(decisions.items())


def explore(bench, scenario, budget, shard=0, shards=1, loss=False, part=0, parts=1, emit=emit, deadline=float("inf"), only=None):
    """Every run of a scenario with up to budget faults; of those with a fault, the shard of the faults of the run
    without one, and of these the part of the last faults, or with loss of the runs whose losses are tried.
    loss: after each run the power, or the host, goes at each moment since its last fault. Past the
    deadline what is left is written down, and the enumeration is not whole. only: the first faults of that outcome alone, to
    do again what comes of them."""
    seen = set()
    eager = getattr(bench, "eager", False)  # with no shortcuts, no bound either
    stack = [({}, {}, [], 0)]
    runs = 0
    while stack:
        if time.monotonic() > deadline:
            emit(k="left", s=scenario, left=[child[:2] for child in stack])
            break
        faults, decisions, expected, floor = stack.pop()
        for attempt in range(TRIES_OF_ONE if len(faults) == 1 == budget else TRIES):
            done = bench.run(scenario, faults, decisions, loss)
            runs += 1
            unmet = set(decisions) - {key for key, _, _ in done["met"]}
            hit = done["hit"] == set(faults)
            diverged = not hit or done["epochs"][: len(expected)] != expected
            if not diverged or (attempt and hit and budget == 1):
                break
        record = {"k": "run", "s": scenario, "f": faults, "d": decisions, "m": done["met"], "r": done["results"], "e": done["whole"]}
        if done["wrong"]:
            record["w"] = done["wrong"]
        if attempt:
            record["tries"] = attempt + 1
        if diverged and not hit:
            # One fault may keep another from happening; then this run is the one of those that did, all its requests alike
            happened = {key: fault for key, fault in faults.items() if key in done["hit"]}
            alone = bench.run(scenario, happened, decisions, loss)
            runs += 1
            if alone["hit"] == set(happened) and alone["whole"] == done["whole"] and alone["results"] == done["results"]:
                emit(**record, only=happened)
                emit(k="run", s=scenario, f=happened, d=decisions, m=alone["met"], r=alone["results"], e=alone["whole"],
                     p=alone["points"], **({"w": alone["wrong"]} if alone["wrong"] else {}))
                continue
        if diverged and hit and budget == 1:
            # The only fault happened at its request; what the driver sent before it in the background came in another epoch.
            # Blocks the run did not read are no reason against it: of a flush that dropped many, a choice names every one
            record["drift"] = True
        elif diverged:
            emit(**record, diverged=True, hit=sorted(done["hit"]))
            continue
        if unmet:
            # Like the run without them, which no worker may have named so; what comes of it is enumerated all the same
            record["vacuous"] = True
        if len(faults) < budget or loss:
            record["p"] = done["points"]
        emit(**record)
        if loss and (faults or shard == 0 and not only) and part_of([faults, taken(done["met"], decisions)], parts) == part:
            lose(bench, scenario, faults, decisions, done["snapshots"], emit, deadline)

        fresh = [met for met in done["met"] if met[0] not in decisions]
        if len(fresh) > MANY_BLOCKS and all(set(cases) == {"dropped", "kept"} for _, cases, _ in fresh) and not eager:
            divided = not loss and any(shared(scenario, fault) for fault in faults.values())
            others = [choice for choice in few(fresh, decisions) if not divided or part_of([faults, choice[0]], parts) == part]
        else:
            others = branches(done["met"], decisions)
        children = [(faults, other, done["epochs"][:same], max(floor, last)) for other, same, last in others]
        if len(faults) < budget:
            fresh = sorted(point for point in done["points"] if point[1] >= floor and point[0] not in faults)
            choices = [(key, epoch, fault) for key, epoch in fresh for fault in outcomes(key, loss)]
            for key, epoch, fault in choices:
                more = {**faults, key: fault}
                # By the fault, not by its place in the list, which a read in the background some runs send shifts
                if not faults and (part_of([key, fault], shards) != shard or only and fault != only):
                    continue
                if not loss and len(more) == budget and part_of(more, parts) != part and not shared(scenario, fault):
                    continue
                children.append((more, decisions, done["epochs"][:epoch], epoch))
        for child in reversed(children):
            if identity(*child[:2]) not in seen:
                seen.add(identity(*child[:2]))
                stack.append(child)
    return runs


def lose(bench, scenario, faults, decisions, snapshots, emit, deadline=float("inf")):
    """The power, or the host alone, goes at each snapshot whose state and promises were not tried yet. Cut by the deadline
    it writes down no moments, which the checker misses."""
    tried = []
    eager = getattr(bench, "eager", False)
    for snapshot in snapshots:
        for how in ("power", "host"):
            if how == "host" and (snapshot.cut or not (snapshot.state.cache or snapshot.state.open)):
                continue  # a write does not stop half way for a host that goes; with nothing cached the two are one
            state = snapshot.state.copy()
            history = snapshot.history.copy()
            if how == "power":
                state.lose_power(torn=not snapshot.cut)
                history.change(lambda sector, i: sector.power_lost())
            else:
                history.change(lambda sector, i: sector.ram_lost())
            name = identity_of(state, history)
            tried.append([snapshot.after, how, snapshot.cut, name])
            if name in bench.states and not eager:
                continue
            stack = [{}]
            while stack:
                if time.monotonic() > deadline:
                    emit(k="left", s=scenario, left=[[faults, decisions]])
                    return
                chosen = stack.pop()
                done = bench.recover(snapshot, how, chosen)
                unmet = set(chosen) - {key for key, _, _ in done["met"]}
                record = {"k": "loss", "s": scenario, "f": faults, "d": decisions, "at": snapshot.after, "how": how,
                          "state": name, "c": chosen, "m": [met[:2] for met in done["met"]], "r": done["results"]}
                if snapshot.cut:
                    record["cut"] = True
                if unmet:
                    record["vacuous"] = True
                if done["wrong"]:
                    record["w"] = done["wrong"]
                emit(**record)
                stack += [other for other, *_ in branches(done["met"], chosen)]
            bench.states.add(name)
    emit(k="losses", s=scenario, f=faults, d=decisions, at=tried)


def main():
    """A worker: the jobs of the standard input, each a line [scenario, budget, shard, shards, loss, part, parts], on one
    device."""
    number, seconds, deferred, eager = int(sys.argv[1]), float(sys.argv[2]), "deferred" in sys.argv[3:], "eager" in sys.argv[3:]
    deadline = time.monotonic() + seconds
    bench = Bench(number, deferred, eager)
    try:
        for scenario, budget, shard, shards, loss, part, parts, *only in map(json.loads, sys.stdin):
            started = time.monotonic()
            runs = explore(bench, scenario, budget, shard, shards, loss, part, parts, deadline=deadline, only=only[0] if only else None)
            emit(k="done", s=scenario, budget=budget, shard=shard, shards=shards, part=part, parts=parts, loss=loss, deferred=deferred,
                 runs=runs, seconds=round(time.monotonic() - started, 1), **({"eager": True} if eager else {}),
                 **({"only": only[0]} if only else {}))
    finally:
        bench.close()


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    main()
