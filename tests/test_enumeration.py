"""The enumeration of faults is what it says: the shortcuts of enumeration.py against every case taken one by one, a short
scenario whole on the driver, and tools/check-enumeration.py refusing a log with a branch cut out.

The enumeration itself, hours of the farm, is enumerate_faults.py.
"""

import io
import itertools
import json
import os
import subprocess
import sys
from contextlib import redirect_stdout

import pytest

from enumeration import Bench, ChoiceDrive, Drivestate, Sector, branches, emit, explore, few
from harness import SECTOR_SIZE

CHECKER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "check-enumeration.py")
BLOCK = 8


def data(mark, sectors=BLOCK):
    return bytes([mark]) * (SECTOR_SIZE * sectors)


def drive_alone(state, decisions):
    """The choices of a drive with no device: its requests come from the test."""
    drive = object.__new__(ChoiceDrive)
    drive.store = state
    drive.label = lambda op, sector, sectors, fua: f"{op[:1]}:{sector}"
    drive.data_at = {}
    drive.begin({}, decisions, None)
    return drive


def cached():
    """Block 0 written twice, block 1 once and block 2 with FUA, with no flush."""
    state = Drivestate(bytes(BLOCK * SECTOR_SIZE * 4))
    for block, mark, fua in ((0, 1, False), (0, 2, False), (1, 3, False), (2, 4, True)):
        state.write(block * BLOCK, BLOCK, data(mark), fua)
    return state


def follows(read):
    """A reader whose reads depend on what it finds: block 1 only where block 0 has the second version, then block 2."""
    first = read(0)
    return (first, read(1) if first[0] == 2 else None, read(2))


def found_lazily(lose):
    found, stack = set(), [{}]
    while stack:
        chosen = stack.pop()
        state = cached()
        lose(state)
        drive = drive_alone(state, chosen)
        found.add(follows(lambda block: drive._answer("read", block * BLOCK, BLOCK, False, b"")[1]))
        stack += [other for other, *_ in branches([(key, cases, epoch) for key, cases, epoch in drive.met], chosen)]
    return found


def found_one_by_one(first, second):
    """Every version of block 0 with every version of block 1, whether read or not."""
    found = set()
    for one, two in itertools.product(first, second):
        blocks = {0: one, 1: two, 2: data(4)}
        found.add(follows(blocks.get))
    return found


def test_a_loss_of_power_decided_at_the_first_read_gives_every_state():
    """What a reader may find after a loss of power is the same when a block is decided at its first read and when every version of
    every block is tried; a torn block is tried too, one at a time."""
    halves = {mark: data(mark, BLOCK // 2) + bytes(SECTOR_SIZE * BLOCK // 2) for mark in (2, 3)}
    whole = [bytes(SECTOR_SIZE * BLOCK), data(1), data(2)], [bytes(SECTOR_SIZE * BLOCK), data(3)]
    expected = found_one_by_one(*whole)
    expected |= found_one_by_one([halves[2]], whole[1]) | found_one_by_one(whole[0], [halves[3]])
    assert found_lazily(lambda state: state.lose_power()) == expected
    assert found_lazily(lambda state: state.lose_power(torn=False)) == found_one_by_one(*whole)


def test_a_flush_that_drops_decided_at_the_first_read_gives_every_state():
    """So with a refused flush: each block of the cache dropped or kept in its last version."""
    expected = found_one_by_one([bytes(SECTOR_SIZE * BLOCK), data(2)], [bytes(SECTOR_SIZE * BLOCK), data(3)])
    assert found_lazily(lambda state: state.drop()) == expected


def test_a_block_kept_at_a_refused_flush_may_be_torn_by_a_loss_of_power():
    """A block the drive kept at a refused flush is still in its cache, not yet written: a loss of power after may lose it, land it
    or tear it, one block torn at a time, though nobody read it in between."""
    zeros = bytes(SECTOR_SIZE * BLOCK)
    halves = {mark: data(mark, BLOCK // 2) + bytes(SECTOR_SIZE * BLOCK // 2) for mark in (2, 3)}
    whole = [zeros, data(2)], [zeros, data(3)]
    expected = found_one_by_one(*whole) | found_one_by_one([halves[2]], whole[1]) | found_one_by_one(whole[0], [halves[3]])

    def drop_then_lose(state, torn=True):
        state.drop()
        state.lose_power(torn)

    assert found_lazily(drop_then_lose) == expected
    assert found_lazily(lambda state: drop_then_lose(state, torn=False)) == found_one_by_one(*whole)


def test_a_write_over_an_open_block_closes_it():
    """Once written over, what the drive had kept of a block makes no difference: nothing is left to decide."""
    state = cached()
    state.lose_power()
    state.write(0, BLOCK, data(9), True)
    drive = drive_alone(state, {})
    assert drive._answer("read", 0, BLOCK, False, b"")[1] == data(9)
    assert not drive.met


def test_the_history_allows_what_the_contract_does():
    """The rules of model/Contract.tla for one sector, on the cases that tell them apart."""
    old, new = b"old", b"new"
    written = Sector(frozenset({old}), old).stored(new)
    assert written.allowed() == {new}
    assert written.power_lost().allowed() == {old, new}
    flushed = written.flush_submitted().flush_completed(True)
    assert flushed.power_lost().allowed() == {new}
    assert written.flush_submitted().flush_completed(False).power_lost().allowed() == {old, new}
    # A write after the flush was submitted is not covered by it
    assert written.flush_submitted().stored(b"later").flush_completed(True).power_lost().allowed() == {new, b"later"}
    # The first read after a loss of power settles the value for good, after a restart of the host only for the reads
    assert written.power_lost().returned(old).power_lost().allowed() == {old}
    settled = written.ram_lost().returned(old)
    assert settled.allowed() == {old} and settled.power_lost().allowed() == {old, new}


def check(tmp_path, records):
    log = tmp_path / "records"
    log.write_text("".join(json.dumps(record, separators=(",", ":")) + "\n" for record in records))
    return subprocess.run([sys.executable, CHECKER, str(log)], capture_output=True, text=True)


def without(records, kind, choice):
    """The records less the last one of its kind that has a choice of that sort: a branch cut out."""
    last = max(i for i, record in enumerate(records) if record["k"] == kind and record.get(choice))
    return records[:last] + records[last + 1 :]


def excluding():
    """A scenario of two reads, the second sent only where the first succeeds: their faults exclude each other."""
    def record(faults, points, **more):
        sent = f"requests of {sorted(more.get('only', faults).items())}"
        return {"k": "run", "s": "two reads", "f": faults, "d": {}, "m": [], "r": [], "e": sent, "p": points, **more}

    both = [["r:a#1", 0], ["r:b#1", 0]]
    faults = ("once", "unread", "damaged")
    return [record({}, both), *(record({"r:a#1": fault}, both[:1]) for fault in faults),
            *(record({"r:b#1": fault}, both) for fault in faults),
            *(record({"r:b#1": one, "r:a#1": other}, [], only={"r:a#1": other}) for one in faults for other in faults),
            {"k": "done", "s": "two reads", "budget": 2, "loss": False, "deferred": False}]


def test_faults_that_exclude_each_other_count_only_with_the_run_of_the_one(tmp_path):
    """The checker takes a pair of which one fault happened for the run of that one, and only if their requests are alike."""
    records = excluding()
    whole = check(tmp_path, records)
    assert whole.returncode == 0, whole.stdout + whole.stderr
    pair = next(record for record in records if "only" in record)
    for change in ({"e": "other requests"}, {"only": {}}, {"only": pair["f"]}):
        refused = check(tmp_path, [{**record, **change} if record is pair else record for record in records])
        assert refused.returncode == 1 and "MISSING" in refused.stdout, refused.stdout + refused.stderr
    refused = check(tmp_path, [record for record in records if record is not pair])
    assert refused.returncode == 1 and "MISSING" in refused.stdout, refused.stdout + refused.stderr


def test_of_many_blocks_a_flush_dropped_the_choices_near_alike_are_tried(tmp_path):
    """Of 16 blocks the engine tries all dropped or all kept but for up to three, and the checker misses each one left out."""
    blocks = [(f"block:D{i}#1", ["dropped", "kept"], 1) for i in range(16)]
    chosen = [decisions for decisions, *_ in few(blocks, {})]
    assert len({frozenset(decisions.items()) for decisions in chosen}) == len(chosen) == 2 * (1 + 16 + 120 + 560)

    def record(faults, decisions, met):
        return {"k": "run", "s": "many", "f": faults, "d": decisions, "m": met, "r": [], "e": "", "p": []}

    drops = {"flush#1": "drops"}
    done = {"k": "done", "s": "many", "budget": 1, "loss": False, "deferred": False}
    records = [record({}, {}, []), record(drops, {}, blocks), *(record(drops, decisions, blocks) for decisions in chosen)]
    whole = check(tmp_path, [*records, done])
    assert whole.returncode == 0, whole.stdout + whole.stderr
    for left_out in range(2, len(records), 200):
        refused = check(tmp_path, [*records[:left_out], *records[left_out + 1 :], done])
        assert refused.returncode == 1 and "1 missing" in refused.stdout, refused.stdout + refused.stderr


class Drifting:
    """A bench of a flush that drops 14 data blocks and 2 parities: where every data block is kept, the parities are not
    read; and the runs of choices see a read in the background in another epoch before the flush, as in the write of a
    whole stripe."""

    data = [f"block:D{i}#1" for i in range(14)]
    parities = ["block:P0#1", "block:P1#1"]

    def run(self, scenario, faults, decisions, loss):
        read = [*self.data, *self.parities]
        if all(decisions.get(key) == "kept" for key in self.data):
            read = self.data
        dropped = faults.get("flush#1") == "drops"
        return {"met": [(key, ["dropped", "kept"], 1) for key in read] if dropped else [], "hit": set(faults),
                "epochs": ["moved" if decisions else "before", "after"], "results": [], "whole": "", "wrong": [],
                "points": [("flush#1", 0)], "snapshots": []}


def test_a_drifted_run_of_many_blocks_counts_with_blocks_not_read(tmp_path):
    """Of a flush that dropped many blocks, the run with every data block kept reads no parity: it drifted, and counts as the
    run without them, not as diverged, and the enumeration is whole."""
    records = []
    explore(Drifting(), "many", 1, emit=lambda **record: records.append(record))
    assert not [record for record in records if record.get("diverged")]
    kept = {key: "kept" for key in Drifting.data + Drifting.parities}
    assert any(record["d"] == kept and record.get("drift") and record.get("vacuous") for record in records)
    whole = check(tmp_path, [*records, {"k": "done", "s": "many", "budget": 1, "loss": False, "deferred": False}])
    assert whole.returncode == 0, whole.stdout + whole.stderr


def bench(run):
    """A bench of no drive whose runs are given by run(faults, decisions): (the blocks read, each with its epoch, and the
    epochs)."""
    class Bench:
        def run(self, scenario, faults, decisions, loss):
            read, epochs = run(faults, decisions)
            return {"met": [(key, ["dropped", "kept"], epoch) for key, epoch in read], "hit": set(faults), "epochs": epochs,
                    "results": [], "whole": "", "wrong": [], "points": [("flush#1", 0), ("flush#4", 2)], "snapshots": []}
    return Bench()


def explored(run, budget, tmp_path):
    """The records of the enumeration of a bench, and what the checker says of them."""
    records = []
    explore(bench(run), "bench", budget, emit=lambda **record: records.append(record))
    done = {"k": "done", "s": "bench", "budget": budget, "loss": False, "deferred": False}
    return records, check(tmp_path, [*records, done])


def test_of_many_blocks_of_two_flushes_the_requests_between_follow_the_first(tmp_path):
    """Two flushes drop 6 blocks each, together more than MANY_BLOCKS: what was kept of the first changes the requests before
    the second, which is no divergence; the choices near alike are tried, and the enumeration is whole."""
    first, second = [f"block:A{i}#1" for i in range(6)], [f"block:B{i}#1" for i in range(6)]

    def run(faults, decisions):
        read = [(key, 1) for key in first if faults.get("flush#1") == "drops"]
        read += [(key, 3) for key in second if faults.get("flush#4") == "drops"]
        between = sum(decisions.get(key) == "kept" for key in first)
        return read, ["start", "first", f"{between} kept", "second", "end"]

    records, whole = explored(run, 2, tmp_path)
    assert not [record for record in records if record.get("diverged")]
    assert whole.returncode == 0, whole.stdout + whole.stderr


def test_a_run_that_did_not_read_a_block_it_decided_goes_on_with_those_it_read(tmp_path):
    """Of 12 blocks a flush dropped, where the first is kept the driver reads another block instead of the last: that run
    does not read all it decided, and the cases of the block it read are tried all the same, which the checker asks for."""
    dropped = [f"block:A{i}#1" for i in range(12)]

    def run(faults, decisions):
        if faults.get("flush#1") != "drops":
            return [], ["start", "end"]
        read = dropped[:-1] + ["block:X#1"] if decisions.get(dropped[0]) == "kept" else dropped
        return [(key, 1) for key in read], ["start", "end"]

    records, whole = explored(run, 1, tmp_path)
    assert any(record["d"].get("block:X#1") == "kept" for record in records)
    assert whole.returncode == 0, whole.stdout + whole.stderr
    cut = [record for record in records if record["d"].get("block:X#1") != "kept"]
    refused = check(tmp_path, [*cut, {"k": "done", "s": "bench", "budget": 1, "loss": False, "deferred": False}])
    assert refused.returncode == 1 and "block:X#1 kept" in refused.stdout, refused.stdout + refused.stderr


class Background:
    """A bench of four writes and a flush, before which some runs read a block in the background."""

    def __init__(self, read):
        self.read = read

    def run(self, scenario, faults, decisions, loss):
        points = [("r:x#1", 0)] * self.read + [("w:a#1", 0), ("w:b#1", 0), ("w:c#1", 0), ("w:d#1", 0), ("flush#1", 0)]
        return {"met": [], "hit": set(faults), "epochs": ["writes", "end"], "results": [], "whole": "", "wrong": [],
                "points": points, "snapshots": []}


def test_the_shards_of_the_first_fault_are_the_same_in_every_worker(tmp_path):
    """Two workers, each a shard of the single faults, one of which saw a read in the background the other did not: together
    they try every fault of either."""
    records = []
    for shard, read in ((0, False), (1, True)):
        explore(Background(read), "S", 1, shard=shard, shards=2, emit=lambda **record: records.append(record))
        records.append({"k": "done", "s": "S", "budget": 1, "shard": shard, "shards": 2, "loss": False, "deferred": False})
    whole = check(tmp_path, records)
    assert whole.returncode == 0, whole.stdout + whole.stderr


def test_the_losses_of_a_run_count_whatever_the_order_its_blocks_were_read(tmp_path):
    """Records written by hand: one worker reads B before A and names a run by A alone, another names the same run by both
    and tries its losses: whole; not whole when the two runs differ in a block."""
    def job(part, *runs):
        records = []
        for decisions, order, losses in runs:
            met = [[key, ["dropped", "kept"], 0] for key in order]
            records.append({"k": "run", "s": "S", "f": {}, "d": decisions, "m": met, "r": [], "e": "", "p": []})
            if losses:
                records += [{"k": "loss", "s": "S", "f": {}, "d": decisions, "at": "end", "how": "power", "state": "s",
                             "c": {}, "m": [], "r": []},
                            {"k": "losses", "s": "S", "f": {}, "d": decisions, "at": [["end", "power", False, "s"]]}]
        # Each worker ends its part with a line of its own, as the checker takes a line seen before for the second copy of a report
        return [*records, {"k": "done", "s": "S", "budget": 1, "part": part, "parts": 2, "loss": True, "deferred": False}]

    a, b = "block:A#1", "block:B#1"
    common = [({}, [a, b], True), ({a: "dropped", b: "kept"}, [a, b], True), ({a: "kept", b: "kept"}, [a, b], True)]
    first = job(0, *common, ({a: "kept"}, [b, a], False))
    whole = check(tmp_path, [*first, *job(1, ({a: "kept", b: "dropped"}, [a, b], True))])
    assert whole.returncode == 0, whole.stdout + whole.stderr
    refused = check(tmp_path, [*first, *job(1, ({a: "kept", b: "kept"}, [a, b], True))])
    assert refused.returncode == 1 and "no losses tried" in refused.stdout, refused.stdout + refused.stderr


@pytest.mark.parametrize("scenario, budget, loss, cut", [
    pytest.param("RA", 1, False, ("run", "f"), id="faults of a read"),
    pytest.param("WA", 0, True, ("loss", "c"), id="losses of power of a write", marks=pytest.mark.slow),
])
def test_a_short_enumeration_is_whole_and_a_cut_one_is_not(watchdog, tmp_path, scenario, budget, loss, cut):
    """The checker finds the enumeration of a short scenario whole, and not whole once one branch is taken out of its log."""
    bench = Bench(0)
    output = io.StringIO()
    try:
        with redirect_stdout(output):
            for part in range(2):
                runs = explore(bench, scenario, budget, loss=loss, part=part, parts=2)
                emit(k="done", s=scenario, budget=budget, shard=0, shards=1, part=part, parts=2, loss=loss, deferred=False, runs=runs)
    finally:
        bench.close()
    records = [json.loads(line) for line in output.getvalue().splitlines()]
    whole = check(tmp_path, records)
    assert whole.returncode == 0, whole.stdout + whole.stderr
    assert not any("w" in record for record in records), whole.stdout
    refused = check(tmp_path, without(records, *cut))
    assert refused.returncode == 1 and "MISSING" in refused.stdout, refused.stdout + refused.stderr
