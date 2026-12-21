#!/usr/bin/env python3
"""Checks that an enumeration of faults is whole, and sums up what its reads gave wrong.

    tools/check-enumeration.py RUN...      # directories of runs of deploy/farm.py, or files with the output of workers

The records come from tests/enumeration.py; this program shares no code with it, so that a branch it forgot is found
here. An enumeration is whole when every choice that a record shows was taken in some record: each outcome of each
request since the last fault, up to the budget, each case of each block decided, and each moment of a loss of power,
tried itself or with the same state of the drive and the same promises. Two faults that exclude each other count when the run has the
requests of the run of the one that happened, which must be among the records too. Of a run that leaves more than ten
blocks dropped or kept to its reads, only the choices count where up to three blocks are unlike all the others. A run that did
not read a block it decided is checked like any other, and the losses of power of a run are looked for by the case each block
it read took, as workers may read the blocks of one epoch in another order and so name one run otherwise. An enumeration with
no shortcuts (`eager`) is checked as the others, and what it read compared with the ordinary one of the same scenario. Records of several runs of the same
driver make one enumeration together, so a part cut short is completed by a run of it alone. Given directories, the
enumerations docs/en/TESTS.md promises must all be there. Exit code 1 when something is missing.
"""

import argparse
import collections
import itertools
import json
import sys
from pathlib import Path

OUTCOMES = {"r": {"once", "unread", "damaged"}, "w": {"refused", "refused landed", "refused torn", "lost"},
            "f": {"refused", "drops"}}
OPERATIONS = ("WA", "WB", "WC", "DA", "F", "RA", "S", "L", "H")
CHOSEN = {"WA F", "WA F WA F", "WB F DA F", "DA F WA F", "WA S WA F", "WA F H WA F", "WA WC F", "WA F WC F", "WC DA F"}


MANY_BLOCKS = 10
FEW = 3


def promised():
    """(scenario, faults, losses, deferred parity) of every enumeration of the farm."""
    of = {n: {" ".join(sequence) for sequence in itertools.product(OPERATIONS, repeat=n)} for n in (1, 2, 3)}
    return ({(s, 1, False, False) for s in of[1] | of[2] | of[3] | {"WS F"}} | {(s, 1, False, True) for s in of[1] | of[2]}
            | {(s, 1, True, False) for s in of[1] | of[2] | CHOSEN} | {(s, 2, False, False) for s in CHOSEN} | {("WA WB F", 2, False, True)})


def read(paths):
    """The records of each worker, a list for each, as each ends its jobs with one of its own."""
    files = []
    for path in map(Path, paths):
        files += sorted(path.glob("logs/**/*enumerate_faults*.log")) if path.is_dir() else [path]
    ended = set()
    for file in files:
        with open(file, errors="replace") as lines:
            records = []
            for line in lines:
                if not line.startswith('{"k":'):
                    continue
                record = json.loads(line)
                records.append(record)
                if record["k"] == "done":
                    # The report of a test holds its output twice, after the call and after the end
                    if line not in ended:
                        ended.add(line)
                        yield record, records
                    records = []
        if records:
            yield None, records


def name(faults, decisions):
    return frozenset(faults.items()), frozenset(decisions.items())


def cases_left(record, decided, has):
    """The cases of the blocks a record decided by default that no other record took."""
    before = dict(decided)
    for key, cases, *_ in record["m"]:
        if key in decided:
            continue
        for case in cases[1:]:
            if not has({**before, key: case}):
                yield key, case
        before[key] = cases[0]


def taken(record):
    """The case each block a run read took, whatever it decided of blocks it did not read: the run, in any worker."""
    return {key: record["d"][key] if record["d"].get(key) in cases else cases[0] for key, cases, *_ in record["m"]}


def many(record):
    """The blocks of a run without decisions of which only some choices are tried."""
    blocks = [key for key, cases, *_ in record["m"]]
    return blocks if len(blocks) > MANY_BLOCKS and all(sorted(cases) == ["dropped", "kept"] for _, cases, *_ in record["m"]) else []


def best(record):
    """Of the records of one run the one that says most."""
    return not record.get("diverged"), "e" in record, "p" in record


def check_runs(records, budget, loss):
    """What is missing among the records of the runs of one enumeration."""
    runs = {}
    requests = collections.defaultdict(list)
    for record in records:
        named = name(record["f"], record["d"])
        # Of the same run every worker has its own, as each formats a drive, with a salt of its own in the checksums
        requests[named].append((record.get("e"), record["r"]) if "only" not in record else None)
        if named not in runs or best(record) > best(runs[named]):
            runs[named] = record
    if name({}, {}) not in runs:
        yield "no run without a fault"
    of_many = {}
    for (faults, decisions), record in runs.items():
        if not decisions and not record.get("diverged") and many(record):
            blocks = of_many[faults] = many(record)
            for size in range(FEW + 1):
                for unlike in map(set, itertools.combinations(blocks, size)):
                    for common, other in (("dropped", "kept"), ("kept", "dropped")):
                        chosen = {key: other if key in unlike else common for key in blocks}
                        if name(record["f"], chosen) not in runs:
                            yield f"{record['f']}: not all {common} but {sorted(unlike)}"
    for record in runs.values():
        blocks = of_many.get(frozenset(record["f"].items()))
        if blocks and not record["d"].keys() >= set(blocks):
            if record["d"]:
                continue  # beyond the bound, of a run before there was one
            record = {**record, "m": []}
        if record.get("diverged"):
            yield f"diverged: {record['f']} {record['d']}"
            continue
        if "only" in record:
            alone = requests[name(record["only"], record["d"])]
            if not (record["only"].items() < record["f"].items() and (record["e"], record["r"]) in alone):
                yield f"{record['f']} {record['d']}: not the run of {record['only']} alone"
            continue
        faults, decisions = record["f"], record["d"]
        for key, case in cases_left(record, decisions, lambda chosen: name(faults, chosen) in runs):
            yield f"{faults} {decisions}: not {key} {case}"
        if len(faults) >= budget:
            continue
        epochs = {key: epoch for key, epoch in record["p"]}
        floor = max([epochs[key] for key in faults] + [epoch for key, _, epoch in record["m"] if key in decisions], default=0)
        for key, epoch in record["p"]:
            if key in faults or epoch < floor:
                continue
            for outcome in OUTCOMES[key[0]] | ({"lies"} if loss and key[0] == "f" else set()):
                if name({**faults, key: outcome}, decisions) not in runs:
                    yield f"{faults} {decisions}: not {key} {outcome}"


def check_losses(jobs):
    """What is missing among the losses of power: a state is tried once, whatever led to it. jobs: the records of each."""
    tried = collections.defaultdict(dict)
    runs = set()
    ended = []  # the losses of a run, with the run as the same worker saw it
    for records in jobs:
        beside = {}
        for record in records:
            run = record.get("s"), name(record.get("f", {}), record.get("d", {}))
            if record["k"] == "loss":
                tried[record["state"]][frozenset(record["c"].items())] = record
            elif record["k"] == "losses":
                ended.append((record, beside[run]))
            elif record["k"] == "run" and "p" in record and not record.get("diverged"):
                beside[run] = record
        # Workers may read the blocks of one epoch in another order and so name one run otherwise
        runs.update((record["s"], name(record["f"], taken(record))) for record in beside.values())
    for scenario, (faults, decisions) in runs - {(run["s"], name(run["f"], taken(run))) for _, run in ended}:
        yield f"{scenario} {dict(faults)} {dict(decisions)}: no losses tried"
    for record, run in ended:
        keys = [key for key, _ in run["p"]]
        since = max((keys.index(key) for key in record["f"]), default=-1) + 1
        moments = {at for at, how, cut, _ in record["at"] if how == "power" and not cut}
        for key in [*keys[since:], "end"]:
            if key not in moments:
                yield f"{record['s']} {record['f']} {record['d']}: no loss at {key}"
        for at, how, cut, state in record["at"]:
            if frozenset() not in tried[state]:
                yield f"{record['s']} {record['f']} {record['d']}: the state at {at} not tried"
    # A state no such record names was left half way by a worker out of time: its run is missing above, unless done again
    for state in {state for record, _ in ended for *_, state in record["at"]}:
        losses = tried[state]
        for chosen, record in losses.items():
            for key, case in cases_left(record, dict(chosen), lambda other: frozenset(other.items()) in losses):
                yield f"the loss {state} {dict(chosen)}: not {key} {case}"


def outcome(record):
    return json.dumps([record["r"], record.get("w", [])])


def compare(enumerations, reference, ordinary):
    """What an enumeration with no shortcuts read that the ordinary one did not ("missing"), and the other way ("more"): for each
    set of faults the reads of the runs, and of a scenario the reads after each loss of power, as the ordinary one tries a state
    once. Only the first is missing: a block the drive kept at a refused flush and nobody read before the loss that ends a run
    may still land in the ordinary one, as at any loss of power, while with no shortcuts it went with the cache."""
    for (scenario, budget, loss, deferred, eager), records in enumerations.items():
        if not eager:
            continue
        others = enumerations.get((scenario, budget, loss, deferred, False))
        if not others:
            yield "missing", f"{scenario}, {budget} faults: no ordinary enumeration to compare with"
            continue
        reads = {}
        for which, of in (("no shortcuts", records), ("ordinary", others)):
            reads[which] = collections.defaultdict(set)
            for record in of:
                if not record.get("diverged"):
                    reads[which][name(record["f"], {})].add(outcome(record))
        for faults in sorted(set(reads["no shortcuts"]) | set(reads["ordinary"]), key=str):
            alone, too = reads["no shortcuts"][faults] - reads["ordinary"][faults], reads["ordinary"][faults] - reads["no shortcuts"][faults]
            if alone:
                yield "missing", f"{scenario}, {budget} faults: {dict(faults[0])}: {len(alone)} reads only with no shortcuts, as {sorted(alone)[0]}"
            if too:
                yield "more", f"{scenario}, {budget} faults: {dict(faults[0])}: {len(too)} reads only ordinary, as {sorted(too)[0]}"
        if loss:
            after = {which: after_losses(of[scenario, deferred]) for which, of in (("no shortcuts", reference), ("ordinary", ordinary))}
            for moment in sorted(set(after["no shortcuts"]) | set(after["ordinary"])):
                alone = after["no shortcuts"][moment] - after["ordinary"][moment]
                too = after["ordinary"][moment] - after["no shortcuts"][moment]
                if alone:
                    yield "missing", f"{scenario}, losses: {moment}: {len(alone)} reads only with no shortcuts, as {sorted(alone)[0]}"
                if too:
                    yield "more", f"{scenario}, losses: {moment}: {len(too)} reads only ordinary, as {sorted(too)[0]}"


def after_losses(records):
    """The reads after a loss in each epoch of the runs of each set of faults, whatever the decisions: a state is tried once,
    under the first run that came to it, so its reads are found by its name, which no other worker shares (the salt of its
    checksums). By the epoch, not the moment, as the requests between two flushes come in another order in each worker. Not by
    what went: with nothing cached and nothing open a restart of the host is tried as the loss of power, and with no shortcuts
    nothing is open. The reads alone, not how they were judged, which follows from them and the promises, the name of the state
    with the drive; whether the history knows of a flush acknowledged just before races with the next request below.
    records: of each worker in order, a run before its losses."""
    of_state = collections.defaultdict(set)
    for record in records:
        if record["k"] == "loss":
            of_state[record["state"]].add(json.dumps(record["r"]))
    reads = collections.defaultdict(set)
    points = {}
    for record in records:
        if record["k"] == "run":
            points[name(record["f"], record["d"])] = dict(map(tuple, record["p"]))
        elif record["k"] == "losses":
            epochs = points.get(name(record["f"], record["d"]), {})
            for at, how, cut, state in record["at"]:
                epoch = epochs.get(at, max(epochs.values(), default=0) + 1)
                reads[json.dumps(record["f"], sort_keys=True), epoch, cut] |= of_state[state]
    return reads


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="+", metavar="RUN")
    parser.add_argument("--examples", type=int, default=1, help="how many runs to show for each kind of wrong read (default 1)")
    arguments = parser.parse_args()

    enumerations = collections.defaultdict(list)
    reference = collections.defaultdict(list)  # the losses of power of the enumerations with no shortcuts, by scenario
    ordinary = collections.defaultdict(list)
    missing = []
    losses = []
    totals = collections.Counter()
    wrong = collections.defaultdict(dict)
    for done, records in read(arguments.paths):
        if done is None:
            totals["cut short"] += 1  # what it has not done is missing below, unless another did it
            continue
        eager = done.get("eager", False)
        enumerations[done["s"], done["budget"], done["loss"], done["deferred"], eager] += [r for r in records if r["k"] == "run"]
        if eager:
            reference[done["s"], done["deferred"]] += [r for r in records if r["k"] in ("loss", "losses") or "p" in r]
        else:
            ordinary[done["s"], done["deferred"]] += [r for r in records if r["k"] in ("loss", "losses") or "p" in r]
        for record in records:
            totals[record["k"]] += 1
            totals["done again"] += "tries" in record
            totals["excluded"] += "only" in record
            totals["drift"] += "drift" in record
            for phase, chunk, what in record.get("w", ()) if "only" not in record and not eager else ():
                faults = tuple(sorted(f"{at.split('#')[0]} {fault}" for at, fault in record["f"].items()))
                # The same run, of two parts or of two runs of the farm, counts once
                found = (done["s"], done["deferred"], name(record["f"], record["d"]), record.get("state"), str(record.get("c")), phase, chunk)
                wrong[record["k"], "WRONG" in what, faults, what].setdefault(found, (done["s"], record, phase, chunk))
        if done["loss"]:
            losses.append(records)
    if any(Path(path).is_dir() for path in arguments.paths):
        missing += [f"nothing of {scenario}, {budget} faults{', losses' if loss else ''}{', deferred' if deferred else ''}"
                    for scenario, budget, loss, deferred in sorted(promised() - {key[:4] for key in enumerations if not key[4]})]
    missing += check_losses(losses)
    for (scenario, budget, loss, deferred, eager), records in enumerations.items():
        missing += [f"{scenario}{', losses' if loss else ''}{', deferred' if deferred else ''}{', no shortcuts' if eager else ''}: {what}"
                    for what in check_runs(records, budget, loss)]
    compared = list(compare(enumerations, reference, ordinary))
    missing += [what for kind, what in compared if kind == "missing"]
    more = [what for kind, what in compared if kind == "more"]

    print(f"{len(enumerations)} enumerations, {totals['run']} runs, {totals['loss']} losses of power, {totals['done again']} runs done "
          f"again, {totals['excluded']} of faults that exclude each other, {totals['drift']} with the requests before their fault in "
          f"other epochs, {totals['cut short']} workers cut short")
    for (kind, silent, faults, what), found in sorted(wrong.items(), key=lambda item: (not item[0][1], len(item[0][2]), -len(item[1]))):
        print(f"{'SILENT' if silent else 'error '} {len(found):6} {kind:4} {' + '.join(faults) or 'no fault'}: {what}")
        for scenario, record, phase, chunk in list(found.values())[: arguments.examples]:
            where = f", {record['how']} at {record['at']}{' half way' if record.get('cut') else ''}, {record['c']}" if kind == "loss" else ""
            print(f"           {scenario}: {record['f']} {record['d'] or ''}{where}: {phase}, {chunk}")
    for what in more[:10]:
        print(f"MORE {what}")
    for what in missing[:50]:
        print(f"MISSING {what}")
    print(f"NOT WHOLE: {len(missing)} missing" if missing else "whole")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
