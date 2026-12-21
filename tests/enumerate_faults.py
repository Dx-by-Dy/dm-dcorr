"""Every fault of the alphabet at every request of short scenarios, up to two of them: see enumeration.py.

Not collected with the tests, as it takes the farm for hours; run by name: deploy/farm.py run -p ordinary --timeout 2700
enumerate_faults.py, then tools/check-enumeration.py on the directory of the run. A test here fails when its part of the enumeration is
not whole. What the reads gave wrong is in its output, for the tool: the open findings give some.
"""

import itertools
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

import pytest

from enumeration import OPERATIONS, part_of
from harness import declare_hang

# Beyond SLOW_TEST_SECONDS, within what deploy/farm.py gives a session, the long ones with its --timeout
TEST_SECONDS = 900
LONG_TEST_SECONDS = 2700
pytestmark = pytest.mark.slow(seconds=TEST_SECONDS)
PARTS = 3  # of a job
WORKERS = 3  # each with a device of its own, at once in one VM
# So long before the end of a test a worker stops by itself and writes down what is left, and one that has not is stuck
STOP_BEFORE_SECONDS = 120
STUCK_BEFORE_SECONDS = 40

SEQUENCES = [" ".join(sequence) for n in (1, 2, 3) for sequence in itertools.product(OPERATIONS, repeat=n)]
SHORT = [sequence for sequence in SEQUENCES if len(sequence.split()) <= 2]
CHOSEN = ["WA F", "WA F WA F", "WB F DA F", "DA F WA F", "WA S WA F", "WA F H WA F", "WA WC F", "WA F WC F", "WC DA F"]
LONGEST = "WA F H WA F"
DEFERRED = "WA WB F"
WHOLE_STRIPE = "WS F"
# Where a flush drops the blocks of many places, each kept or not, one fault has hundreds of runs: so many tests for those. A
# first fault goes to a shard by its name (enumeration.part_of), so these are the shards of the flushes that drop, found by the counts
# of the runs of 2026-12-21; the losses of DA WC and WC DA are near the time of a test in every shard
LONG_PAIRS = {(LONGEST, 10): 6, (LONGEST, 33): 6, (LONGEST, 114): 2, ("WA S WA F", 10): 2, ("WA S WA F", 33): 2, ("WA S WA F", 34): 2, ("WA WC F", 33): 6,
              ("WB F DA F", 33): 2, ("WC DA F", 34): 4}
LONG_WHOLE_STRIPE = {(WHOLE_STRIPE, 9): 3, (WHOLE_STRIPE, 18): 3}
LONG_LOSSES = {("DA L", 1): 6, ("DA S", 1): 6, **{(scenario, shard): 2 for scenario in ("DA WC", "WC DA") for shard in range(12)}}
LONG_LOSSES_OF_CHOSEN = {("WA WC F", 9): 12, ("WC DA F", 18): 6, ("WC DA F", 10): 3}


class Worker(threading.Thread):
    """A process of enumeration.py, given the next of the jobs each time it ends one."""

    def __init__(self, number, jobs, deferred, seconds, eager=False):
        super().__init__(daemon=True)
        program = os.path.join(os.path.dirname(__file__), "enumeration.py")
        self.errors = tempfile.TemporaryFile("w+")
        self.process = subprocess.Popen([sys.executable, "-B", program, str(number), str(seconds),
                                         *(["deferred"] if deferred else []), *(["eager"] if eager else [])],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errors, text=True)
        self.jobs = jobs
        self.lines = []

    def run(self):
        with self.process:
            while True:
                try:
                    job = self.jobs.pop(0)
                except IndexError:
                    break
                try:
                    self.process.stdin.write(json.dumps(job) + "\n")
                    self.process.stdin.flush()
                except BrokenPipeError:
                    break
                for line in self.process.stdout:
                    self.lines.append(line)
                    if line.startswith('{"k":"done"'):
                        break
            self.process.stdin.close()


@pytest.fixture
def enumerate_jobs(request):
    seconds = request.node.get_closest_marker("slow").kwargs["seconds"]

    def enumerate_jobs(jobs, deferred=False, eager=False):
        waiting = list(jobs)
        workers = [Worker(number, waiting, deferred, seconds - STOP_BEFORE_SECONDS, eager) for number in range(WORKERS)]
        for worker in workers:
            worker.start()
        deadline = time.monotonic() + seconds - STUCK_BEFORE_SECONDS
        for worker in workers:
            worker.join(max(0, deadline - time.monotonic()))
            if worker.is_alive():
                declare_hang(f"a worker of the enumeration is still running after {seconds - STUCK_BEFORE_SECONDS}s")
        for worker in workers:
            print("".join(worker.lines), end="")
            worker.errors.seek(0)
            assert worker.process.returncode == 0, worker.errors.read()
        records = [json.loads(line) for worker in workers for line in worker.lines]
        assert sum(record["k"] == "done" for record in records) == len(jobs)
        left = sum(len(record["left"]) for record in records if record["k"] == "left")
        assert not left, f"out of time with {left} runs and what comes of them left"
        diverged = [record for record in records if record.get("diverged")]
        assert not diverged, f"{len(diverged)} runs diverged, the first: {diverged[0]}"

    return enumerate_jobs


def parts(*job, piece=0, pieces=1):
    """A job cut in parts, so that the one fault with many runs after it does not wait for one worker. piece: those of one of
    so many tests."""
    return [[*job, part, PARTS * pieces] for part in range(PARTS * piece, PARTS * (piece + 1))]


def cut(scenarios, shards, long):
    """The (scenario, shard, piece, pieces) of the tests, a long shard in several of them, each with more time."""
    more = pytest.mark.slow(seconds=LONG_TEST_SECONDS)
    return [pytest.param(scenario, shard, piece, pieces, marks=[more] if pieces > 1 else []) for scenario in scenarios for shard in range(shards(scenario))
            for pieces in [long.get((scenario, shard), 1)] for piece in range(pieces)]


@pytest.mark.parametrize("part", range(273))
def test_single_faults(enumerate_jobs, part):
    enumerate_jobs([job for scenario in SEQUENCES[part::273] for job in parts(scenario, 1, 0, 1, False)])


@pytest.mark.parametrize("scenario, shard, piece, pieces", cut([WHOLE_STRIPE], lambda scenario: 24, LONG_WHOLE_STRIPE))
def test_single_faults_of_a_whole_stripe(enumerate_jobs, scenario, shard, piece, pieces):
    enumerate_jobs(parts(scenario, 1, shard, 24, False, piece=piece, pieces=pieces))


def tests_of_pairs(scenario):
    return 120 if scenario == LONGEST else 40


@pytest.mark.parametrize("scenario, shard, piece, pieces", cut(CHOSEN, tests_of_pairs, LONG_PAIRS))
def test_pairs(enumerate_jobs, scenario, shard, piece, pieces):
    enumerate_jobs([job for i in range(shard, 120, tests_of_pairs(scenario))
                    for job in parts(scenario, 2, i, 120, False, piece=piece, pieces=pieces)])


@pytest.mark.parametrize("shard", range(40))
def test_pairs_deferred(enumerate_jobs, shard):
    enumerate_jobs([job for i in range(shard, 120, 40) for job in parts(DEFERRED, 2, i, 120, False)], deferred=True)


@pytest.mark.parametrize("part", range(10))
def test_single_faults_deferred(enumerate_jobs, part):
    enumerate_jobs([job for scenario in SHORT[part::10] for job in parts(scenario, 1, 0, 1, False)], deferred=True)


@pytest.mark.parametrize("scenario, shard, piece, pieces", cut(SHORT, lambda scenario: 12, LONG_LOSSES))
def test_a_loss_after_a_fault(enumerate_jobs, scenario, shard, piece, pieces):
    enumerate_jobs([job for i in range(shard, 24, 12) for job in parts(scenario, 1, i, 24, True, piece=piece, pieces=pieces)])


@pytest.mark.parametrize("scenario, shard, piece, pieces", cut(CHOSEN, lambda scenario: 24, LONG_LOSSES_OF_CHOSEN))
def test_a_loss_after_a_fault_of_a_chosen_scenario(enumerate_jobs, scenario, shard, piece, pieces):
    enumerate_jobs([job for i in range(shard, 96, 24) for job in parts(scenario, 1, i, 96, True, piece=piece, pieces=pieces)])


# Again what comes of the flushes that drop, as when the drive kept at one changes: the losses after a fault of those alone, in the
# shards where a flush#1 to flush#11 that drops falls (enumeration.part_of)
DROPPING_FLUSHES = [[f"flush#{number}", "drops"] for number in range(1, 12)]


def shards_of(faults, shards, tests):
    return sorted({part_of(fault, shards) % tests for fault in faults})


AGAIN_PIECES = {"DA L": 6, "DA S": 6, "DA WC": 2, "WC DA": 2, "WA WC F": 12, "WC DA F": 6}


@pytest.mark.parametrize("scenario, piece, pieces", [(scenario, piece, AGAIN_PIECES.get(scenario, 1))
                                                     for scenario in SHORT + [scenario for scenario in CHOSEN if scenario not in SHORT]
                                                     for piece in range(AGAIN_PIECES.get(scenario, 1))])
@pytest.mark.slow(seconds=LONG_TEST_SECONDS)
def test_again_a_loss_after_a_dropping_flush(enumerate_jobs, scenario, piece, pieces):
    shards, tests = (24, 12) if scenario in SHORT else (96, 24)
    enumerate_jobs([[*job, "drops"] for shard in shards_of(DROPPING_FLUSHES, shards, tests) for i in range(shard, shards, tests)
                    for job in parts(scenario, 1, i, shards, True, piece=piece, pieces=pieces)])


# The reference: small enumerations again with no shortcuts, every block decided at once and no states of a loss joined,
# whose reads tools/check-enumeration.py compares with those of the ordinary ones
REFERENCE_SINGLE = ["WA F", "WA WB F", "DA F", "WA F WA"]
REFERENCE_LOSSES = ["WA", "WA F"]
REFERENCE_PAIRS = "WA F"


@pytest.mark.parametrize("scenario", REFERENCE_SINGLE)
def test_without_shortcuts_single_faults(enumerate_jobs, scenario):
    enumerate_jobs(parts(scenario, 1, 0, 1, False), eager=True)


@pytest.mark.parametrize("scenario, shard", [(scenario, shard) for scenario in REFERENCE_LOSSES for shard in range(24)])
@pytest.mark.slow(seconds=LONG_TEST_SECONDS)
def test_without_shortcuts_a_loss_after_a_fault(enumerate_jobs, scenario, shard):
    enumerate_jobs(parts(scenario, 1, shard, 24, True), eager=True)


@pytest.mark.parametrize("shard", range(40))
@pytest.mark.slow(seconds=LONG_TEST_SECONDS)
def test_without_shortcuts_pairs(enumerate_jobs, shard):
    enumerate_jobs([job for i in range(shard, 120, 40) for job in parts(REFERENCE_PAIRS, 2, i, 120, False)], eager=True)
