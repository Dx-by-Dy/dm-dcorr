#!/usr/bin/env python3
"""Checks the documentation of the project for what can be checked cheaply.

- every relative link of a Markdown file points to a file that exists, and its anchor to a heading there;
- every document has its pair in the other language: docs/en/X.md and docs/ru/X.md, README.md and
  docs/ru/README.md (once docs/ru holds any Markdown file);
- every test named in the documents, as `test_...`, is defined in tests/;
- every mermaid block parses, with the mermaid CLI through npx (skipped with --no-mermaid);
- no two headings of a document have one anchor, as GitHub and the site would number them apart;
- every block of TLA+ (```tla) is found line for line in a file of model/, a line \\* ... alone in it skipping lines;
- every mutation named as a link to model/MUTATIONS is there, with the invariant named after it in brackets;
- every function named as `src/FILE`: `function`, ... is defined in that file;
- every requirement of docs/en/REQUIREMENTS.md has the state of its row in the table, and one done links to a
  mechanism or a decision, and to a test;
- every configuration of the model (X.cfg) named in the English documents is in model/cfg/, but in DECISIONS.md and
  FINDINGS.md, which keep the names of the day; each one there has its row in a table of docs/en/DEPLOY.md, a known
  fault with the invariant it breaks;
- every mutation of model/MUTATIONS has a configuration that is there and checks the invariant it is to break;
- the counts of docs/en/FINDINGS.md agree: each finding once under a way and once under where it was, the sums right;
- every invariant docs/en/PROTOCOL.md explains is defined in model/, and every decision (D1) named in the English
  documents, src/ and model/ is in docs/en/DECISIONS.md.

Of the files of plan/ only the links and the mermaid blocks are checked: they keep the names of the day they were written.

With --tree it prints instead the tree the documentation hangs on, from each requirement to its mechanisms, their
diagrams and rules, and from a rule to its invariants, mutations, tests and functions, then what hangs on nothing.

The rest, that the documents say the same as the code and as each other, is checked by hand before a commit.
Runs on the host, from anywhere in the repository; exits with 1 if anything is wrong.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile
import unicodedata

HISTORY = "plan/"
MERMAID_CLI = "@mermaid-js/mermaid-cli@11.4.2"
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
REFERENCE = re.compile(r"^\s*\[[^\]]+\]:\s*(\S+)", re.M)
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE = re.compile(r"^\s*(```|~~~)(.*)$")


def repository_root():
    return subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
    ).stdout.strip()


def markdown_files(root):
    """The Markdown files of the repository, tracked or new, without the ignored and local ones."""
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "*.md"],
        cwd=root, capture_output=True, text=True, check=True,
    ).stdout
    return sorted(path for path in out.splitlines() if os.path.exists(os.path.join(root, path)))


def split_fences(text, tla=None):
    """The lines outside code blocks, with their numbers, and the mermaid blocks with their first line; the blocks
    of TLA+ are added to the list tla, if given."""
    prose, mermaid = [], []
    fence, kind, block, start = None, None, [], 0
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE.match(line)
        if fence is None and match:
            fence, kind, block, start = match.group(1), match.group(2).strip(), [], number
            continue
        if fence is not None:
            if line.strip().startswith(fence):
                if kind == "mermaid":
                    mermaid.append((start, "\n".join(block)))
                elif kind == "tla" and tla is not None:
                    tla.append((start, block))
                fence = None
            else:
                block.append(line)
            continue
        prose.append((number, line))
    return prose, mermaid


def slug(heading):
    """The anchor GitHub gives a heading."""
    text = re.sub(r"`([^`]*)`", r"\1", heading)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = text.lower()
    kept = []
    for char in text:
        if char in " -_" or unicodedata.category(char)[0] in "LN":
            kept.append(char)
    return "".join(kept).replace(" ", "-")


def anchors(path, cache={}):
    if path not in cache:
        with open(path, encoding="utf-8") as file:
            prose, _ = split_fences(file.read())
        seen, result = {}, set()
        for _, line in prose:
            match = HEADING.match(line)
            if not match:
                continue
            base = slug(match.group(2))
            count = seen.get(base, 0)
            seen[base] = count + 1
            result.add(base if count == 0 else f"{base}-{count}")
        cache[path] = result
    return cache[path]


def check_links(root, path, prose):
    errors = []
    directory = os.path.dirname(os.path.join(root, path))
    for number, line in prose:
        line = re.sub(r"`[^`]*`", "", line)
        targets = LINK.findall(line) + REFERENCE.findall(line)
        for target in targets:
            if re.match(r"^[a-z]+:", target) or target.startswith("//"):
                continue
            file_part, _, anchor = target.partition("#")
            target_path = os.path.normpath(os.path.join(directory, file_part)) if file_part else os.path.join(root, path)
            if not os.path.exists(target_path):
                errors.append(f"{path}:{number}: no such file: {target}")
                continue
            if anchor and target_path.endswith(".md") and anchor not in anchors(target_path):
                errors.append(f"{path}:{number}: no heading for #{anchor} in {os.path.relpath(target_path, root)}")
    return errors


def check_unique_headings(path, prose):
    errors, seen = [], {}
    for number, line in prose:
        match = HEADING.match(line)
        if not match:
            continue
        base = slug(match.group(2))
        if base in seen:
            errors.append(f"{path}:{number}: heading repeats that of line {seen[base]}, anchor #{base}")
        else:
            seen[base] = number
    return errors


def model_lines(root):
    directory = os.path.join(root, "model")
    result = {}
    for name in sorted(os.listdir(directory)):
        if name.endswith(".tla"):
            with open(os.path.join(directory, name), encoding="utf-8") as file:
                result[name] = [line.rstrip() for line in file.read().splitlines()]
    return result


TLA_GAP = "\\* ..."


def tla_parts(block):
    """The runs of lines of a block of TLA+, cut at the lines that are a gap, \\* ... alone."""
    parts, part = [], []
    for line in block:
        if line.strip() == TLA_GAP:
            parts.append(part)
            part = []
        else:
            part.append(line.rstrip())
    return [run for run in parts + [part] if run]


def found_in_order(parts, text):
    at = 0
    for lines in parts:
        for i in range(at, len(text) - len(lines) + 1):
            if lines == text[i:i + len(lines)]:
                at = i + len(lines)
                break
        else:
            return False
    return True


def check_tla(path, blocks, model):
    """Each block of TLA+ is a run of lines of a file of the model, word for word; a line \\* ... alone in it skips
    lines of the model, the runs around it found in that order in one file."""
    errors = []
    for start, block in blocks:
        parts = tla_parts(block)
        if not parts or not any(found_in_order(parts, text) for text in model.values()):
            errors.append(f"{path}:{start}: block of TLA+ not found line for line in model/")
    return errors


def line_of(text, offset):
    return text.count("\n", 0, offset) + 1


def check_mutations(root, path, text):
    """A mutation named as [`name`](.../model/MUTATIONS) exists, with the invariant given in brackets after it."""
    with open(os.path.join(root, "model", "MUTATIONS"), encoding="utf-8") as file:
        mutations = dict(re.findall(r"^## (\S+) \S+ (\S+)$", file.read(), re.M))
    errors = []
    for match in re.finditer(r"\[`([^`]+)`\]\([^)]*model/MUTATIONS\)(?:\s*\((\w+)\))?", text):
        name, invariant = match.group(1), match.group(2)
        where = f"{path}:{line_of(text, match.start())}"
        if name not in mutations:
            errors.append(f"{where}: no mutation {name} in model/MUTATIONS")
        elif invariant and invariant != mutations[name]:
            errors.append(f"{where}: mutation {name} breaks {mutations[name]}, not {invariant}")
    return errors


def check_functions(root, path, text):
    """A function named as `src/FILE`: `name`, `name` and `name` is defined in that file."""
    errors = []
    for match in re.finditer(r"`(src/[\w/.-]+\.[ch])`:\s*((?:`\w+`(?:,\s*(?:and\s+)?|\s+and\s+)?)+)", text):
        source = os.path.join(root, match.group(1))
        where = f"{path}:{line_of(text, match.start())}"
        if not os.path.exists(source):
            errors.append(f"{where}: no such file: {match.group(1)}")
            continue
        with open(source, encoding="utf-8") as file:
            code = file.read()
        for name in re.findall(r"`(\w+)`", match.group(2)):
            if not re.search(rf"^[A-Za-z_].*\b{name}\s*\([^;]*$", code, re.M):
                errors.append(f"{where}: no function {name} defined in {match.group(1)}")
    return errors


def check_requirements(root):
    """The states of docs/en/REQUIREMENTS.md agree with its table, and one done hangs on a mechanism or a
    decision, and on a test."""
    path = "docs/en/REQUIREMENTS.md"
    full = os.path.join(root, path)
    if not os.path.exists(full):
        return []
    with open(full, encoding="utf-8") as file:
        text = file.read()
    table = dict(re.findall(r"^\| \[((?:FR|Q)\d+)\]\([^)]*\) \| [^|]* \| ([^|:]+?)(?::[^|]*)? \|$", text, re.M))
    errors = []
    sections = re.split(r"^### ", text, flags=re.M)[1:]
    numbers = []
    for section in sections:
        number = re.match(r"((?:FR|Q)\d+)\. ", section)
        if not number:
            continue
        number = number.group(1)
        numbers.append(number)
        where = f"{path}: {number}"
        state = re.search(r"^- \*\*State:\*\* (\w+)", section, re.M)
        if not state:
            errors.append(f"{where}: no state")
            continue
        state = state.group(1).rstrip(".")
        if table.get(number) != state:
            errors.append(f"{where}: state {state}, the table says {table.get(number)}")
        if state == "Done":
            hangs = re.search(r"^- \*\*(?:Mechanisms|Decisions):\*\* .*\]\(", section, re.M)
            tested = re.search(r"^- \*\*Tests:\*\* .*\]\([^)]*tests/", section, re.M)
            if not hangs:
                errors.append(f"{where}: done, but no mechanism nor decision")
            if not tested:
                errors.append(f"{where}: done, but no test")
    for number in table:
        if number not in numbers:
            errors.append(f"{path}: {number} in the table has no section")
    return errors


def read(root, path):
    with open(os.path.join(root, path), encoding="utf-8") as file:
        return file.read()


def english(files):
    return [path for path in files if path.startswith("docs/en/") or path == "README.md"]


def configurations(root):
    """The text of each configuration of the model, by its name."""
    result = {}
    for directory, _, names in os.walk(os.path.join(root, "model", "cfg")):
        for name in names:
            if name.endswith(".cfg"):
                with open(os.path.join(directory, name), encoding="utf-8") as file:
                    result[name] = file.read()
    return result


def check_configurations(root, files):
    """The configurations named are there, those there are in the tables of DEPLOY.md, and a known fault breaks the
    invariant its row says."""
    errors, there = [], configurations(root)
    for path in english(files):
        if path in ("docs/en/DECISIONS.md", "docs/en/FINDINGS.md"):
            continue
        for number, line in enumerate(read(root, path).splitlines(), 1):
            for name in re.findall(r"\b([A-Z]\w*\.cfg)\b", line):
                if name not in there:
                    errors.append(f"{path}:{number}: no configuration {name} in model/cfg/")
    deploy, rows = "docs/en/DEPLOY.md", {}
    for number, line in enumerate(read(root, deploy).splitlines(), 1):
        if line.startswith("| `"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            for name in re.findall(r"`(\w+\.cfg)`", cells[0]):
                rows[name] = (number, cells[-1])
    for name, text in sorted(there.items()):
        if name not in rows:
            errors.append(f"{deploy}: no row for {name}")
        known = re.search(r"^\\\* Known fault: (\w+)", text, re.M)
        if bool(known) != name.startswith("Known"):
            errors.append(f"model/cfg: {name}: the name and the line of a known fault disagree")
        elif known and name in rows and rows[name][1] != known.group(1):
            errors.append(f"{deploy}:{rows[name][0]}: {name} breaks {known.group(1)}, not {rows[name][1]}")
    return errors


def check_mutation_targets(root):
    """The configuration of each mutation is there and checks the invariant it is to break."""
    errors, there = [], configurations(root)
    for name, cfg, invariant in re.findall(r"^## (\S+) (\S+) (\S+)$", read(root, "model/MUTATIONS"), re.M):
        if cfg not in there:
            errors.append(f"model/MUTATIONS: {name}: no configuration {cfg}")
            continue
        checked = re.split(r"^INVARIANTS?\b", there[cfg], maxsplit=1, flags=re.M)[1:]
        if invariant not in ("deadlock", "temporal") and not re.search(rf"\b{invariant}\b", "".join(checked)):
            errors.append(f"model/MUTATIONS: {name}: {cfg} does not check {invariant}")
    return errors


def expand(text):
    """The numbers of a list as 1 to 4, 11."""
    result = []
    for first, last in re.findall(r"(\d+)(?: to (\d+))?", text):
        result += range(int(first), int(last or first) + 1)
    return result


def check_findings(root):
    """The counts of FINDINGS.md: every finding once under a way and once under where it was, the sums right."""
    path = "docs/en/FINDINGS.md"
    text = read(root, path)
    numbers = [int(number) for number in re.findall(r"^\| (\d+) \| \d\d-\d\d \|", text, re.M)]
    ways = [(name, int(count), int(within), int(out), [] if listed.startswith("None") else expand(listed))
            for name, count, within, out, listed in
            re.findall(r"^\| ([^|]+) \| [^|]+ \| (\d+) \| (\d+) \| (\d+) \| ([^|]*) \|$", text, re.M)]
    places = [(name, int(count), expand(listed))
              for name, count, listed in re.findall(r"^\| ([^|]+) \| (\d+) \| ([\d, to]+) \|$", text, re.M)]
    total = re.search(r"^(\d+) findings since", text, re.M)
    bounds = re.search(r"^(\d+) are within the bounds of the models, (\d+) out", text, re.M)
    if not (numbers and ways and places and total and bounds):
        return [f"{path}: the tables of counts are not in the form this check reads"]
    errors = []
    if numbers != list(range(1, len(numbers) + 1)):
        errors.append(f"{path}: the numbers of the findings do not go from 1 in turn")
    if int(total.group(1)) != len(numbers):
        errors.append(f"{path}: says {total.group(1)} findings, has {len(numbers)}")
    if (int(bounds.group(1)), int(bounds.group(2))) != (sum(w[2] for w in ways), sum(w[3] for w in ways)):
        errors.append(f"{path}: says {bounds.group(1)} within the models and {bounds.group(2)} out, the rows give "
                      f"{sum(w[2] for w in ways)} and {sum(w[3] for w in ways)}")
    for name, count, listed in [(w[0], w[1], w[4]) for w in ways] + places:
        if count != len(listed):
            errors.append(f"{path}: {name[:60]}: says {count}, lists {len(listed)}")
    for table, lists in (("the ways", [w[4] for w in ways]), ("where the error was", [p[2] for p in places])):
        listed = [number for numbers_of in lists for number in numbers_of]
        missing = sorted(set(numbers) - set(listed))
        twice = sorted({number for number in listed if listed.count(number) > 1})
        unknown = sorted(set(listed) - set(numbers))
        if missing or twice or unknown:
            errors.append(f"{path}: the table of {table}: missing {missing}, twice {twice}, unknown {unknown}")
    return errors


def check_names(root, files, model):
    """The invariants PROTOCOL.md explains are in the models, and the decisions named are in DECISIONS.md."""
    errors = []
    lines = [line for text in model.values() for line in text]
    for number, line in enumerate(read(root, "docs/en/PROTOCOL.md").splitlines(), 1):
        match = re.match(r"([A-Z][a-z]+[A-Z]\w*|Kept|Served|Given|Clean|Available)(?:, [^:]*)?: ", line)
        if match and not any(re.match(rf"{match.group(1)}\b.*==", text) for text in lines):
            errors.append(f"docs/en/PROTOCOL.md:{number}: no {match.group(1)} defined in model/")
    decisions = set(re.findall(r"^## (D\d+)\.", read(root, "docs/en/DECISIONS.md"), re.M))
    sources = [f"model/{name}" for name in model]
    for directory, _, names in os.walk(os.path.join(root, "src")):
        sources += [os.path.relpath(os.path.join(directory, name), root) for name in names if name.endswith((".c", ".h"))]
    for path in english(files) + sorted(sources):
        for number, line in enumerate(read(root, path).splitlines(), 1):
            for name in re.findall(r"\bD\d{1,2}\b", line):
                if name not in decisions:
                    errors.append(f"{path}:{number}: no decision {name}")
    return errors


def sections(text, level):
    """The sections of a document at a level of heading, by anchor: (title, text)."""
    result = {}
    parts = re.split(rf"^({'#' * level} .*)$", text, flags=re.M)
    for heading, body in zip(parts[1::2], parts[2::2]):
        title = heading[level + 1:].strip()
        body = re.split(rf"^#{{1,{level}}} ", body, maxsplit=1, flags=re.M)[0]
        result[slug(title)] = (title, body)
    return result


def field(body, name):
    """The text of an item - **name:** of a list, its lines joined."""
    match = re.search(rf"^- \*\*{name}:\*\*(.*?)(?=^- \*\*|\Z)", body, re.M | re.S)
    return " ".join(match.group(1).split()) if match else ""


def links_to(text, document):
    return re.findall(rf"\]\({re.escape(document)}#([^)]+)\)", text)


def test_files(text):
    return sorted(set(re.findall(r"\[`(test_\w+\.py)`\]", text)))


def print_tree(root):
    def read(path):
        with open(os.path.join(root, path), encoding="utf-8") as file:
            return file.read()
    requirements = sections(read("docs/en/REQUIREMENTS.md"), 3)
    architecture = {}
    for level in (2, 3):
        architecture.update(sections(read("docs/en/ARCHITECTURE.md"), level))
    diagrams = sections(read("docs/en/DIAGRAMS.md"), 2)
    protocol_text = read("docs/en/PROTOCOL.md")
    rules = sections(protocol_text.split("## Invariants")[0], 3)
    invariants = sections(protocol_text.split("## Invariants")[1].split("## Counter-diagrams")[0], 3)
    reached = {"mechanisms": set(), "rules": set(), "invariants": set(), "tests": set()}
    for anchor, (title, body) in requirements.items():
        if not re.match(r"(FR|Q)\d+\.", title):
            continue
        state = (re.search(r"^- \*\*State:\*\* (\w+)", body, re.M) or [None, "?"])[1]
        print(f"{title} [{state}]")
        tests = test_files(field(body, "Tests"))
        reached["tests"].update(tests)
        if tests:
            print(f"  tests {', '.join(tests)}")
        for mechanism in links_to(field(body, "Mechanisms"), "ARCHITECTURE.md"):
            reached["mechanisms"].add(mechanism)
            name, text = architecture.get(mechanism, (mechanism, ""))
            print(f"  mechanism {name}")
            for diagram in links_to(text, "DIAGRAMS.md"):
                print(f"    diagram {diagrams.get(diagram, (diagram,))[0]}")
            for rule in links_to(text, "PROTOCOL.md"):
                if rule not in rules:
                    continue
                reached["rules"].add(rule)
                rule_title, rule_body = rules[rule]
                print(f"    rule {rule_title}")
                kept = [i for i in links_to(field(rule_body, "Keeps"), "") if i in invariants]
                kept += [i for i in re.findall(r"\]\(#([^)]+)\)", field(rule_body, "Keeps")) if i in invariants]
                kept = sorted(set(kept))
                reached["invariants"].update(kept)
                if kept:
                    print(f"      keeps {', '.join(invariants[i][0] for i in kept)}")
                mutations = re.findall(r"\[`([^`]+)`\]\([^)]*MUTATIONS\)", field(rule_body, "Broken by"))
                print(f"      broken by {', '.join(mutations) if mutations else 'no mutation'}")
                rule_tests = test_files(field(rule_body, "Tests of the driver"))
                reached["tests"].update(rule_tests)
                print(f"      tests {', '.join(rule_tests) if rule_tests else 'none'}")
                functions = re.findall(r"`(\w+)`", re.sub(r"`src/[^`]+`", "", field(rule_body, "In the driver")))
                print(f"      code {', '.join(functions) if functions else 'none'}")
    print()
    print("Hangs on nothing:")
    io_path = sections(read("docs/en/ARCHITECTURE.md").split("## I/O path")[1].split("\n## ")[0], 3)
    loose = [title for anchor, (title, _) in io_path.items()
             if anchor not in reached["mechanisms"] and anchor != "rules"]
    print(f"  mechanisms of the I/O path no requirement reaches: {', '.join(loose) or 'none'}")
    print(f"  rules no mechanism reaches: {', '.join(t for a, (t, _) in rules.items() if a not in reached['rules']) or 'none'}")
    print(f"  invariants no rule reached keeps: "
          f"{', '.join(t for a, (t, _) in invariants.items() if a not in reached['invariants']) or 'none'}")
    named = set(re.findall(r"\[`([^`]+)`\]\([^)]*MUTATIONS\)", protocol_text))
    mutations = re.findall(r"^## (\S+) ", read("model/MUTATIONS"), re.M)
    print(f"  mutations PROTOCOL.md does not name: {', '.join(m for m in mutations if m not in named) or 'none'}")
    files = sorted(name for name in os.listdir(os.path.join(root, "tests")) if re.match(r"test_\w+\.py$", name))
    print(f"  files of tests no requirement or rule reaches: "
          f"{', '.join(f for f in files if f not in reached['tests']) or 'none'}")


def check_pairs(files):
    russian = [path for path in files if path.startswith("docs/ru/") and "/archive/" not in path]
    if not russian:
        return [], "no Russian documents yet, pairs not checked"
    english = [path for path in files if path.startswith("docs/en/")]
    errors = []
    for path in english:
        if path.replace("docs/en/", "docs/ru/", 1) not in files:
            errors.append(f"{path}: no Russian version")
    for path in russian:
        name = path.replace("docs/ru/", "", 1)
        if name == "README.md":
            continue
        if f"docs/en/{name}" not in files:
            errors.append(f"{path}: no English version")
    if "README.md" in files and "docs/ru/README.md" not in files:
        errors.append("README.md: no Russian version at docs/ru/README.md")
    return errors, None


def check_test_names(root, files):
    """Every `test_...` named in a document is a test function in tests/."""
    defined = set()
    for name in os.listdir(os.path.join(root, "tests")):
        if name.endswith(".py"):
            with open(os.path.join(root, "tests", name), encoding="utf-8") as file:
                defined |= set(re.findall(r"^def (test_\w+)", file.read(), re.M))
    errors = []
    for path in files:
        with open(os.path.join(root, path), encoding="utf-8") as file:
            for number, line in enumerate(file, 1):
                for name in re.findall(r"`(?:\w+\.py::)?(test_\w+)(?:\[[^\]]*\])?`", line):
                    if name not in defined:
                        errors.append(f"{path}:{number}: no test named {name}")
    return errors


def check_mermaid(blocks):
    errors = []
    if not blocks:
        return errors
    with tempfile.TemporaryDirectory() as directory:
        for path, start, text in blocks:
            source = os.path.join(directory, "diagram.mmd")
            with open(source, "w", encoding="utf-8") as file:
                file.write(text)
            result = subprocess.run(
                ["npx", "-y", MERMAID_CLI, "-q", "-i", source, "-o", os.path.join(directory, "diagram.svg")],
                capture_output=True, text=True,
            )
            if result.returncode:
                message = (result.stderr or result.stdout).strip().splitlines()
                errors.append(f"{path}:{start}: mermaid does not parse: {' '.join(message[:3])}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-mermaid", action="store_true", help="do not run the mermaid CLI")
    parser.add_argument("--tree", action="store_true", help="print the tree of the documentation and what hangs on nothing")
    args = parser.parse_args()

    root = repository_root()
    if args.tree:
        print_tree(root)
        return 0
    files = markdown_files(root)
    model = model_lines(root)
    errors, blocks = [], []
    for path in files:
        with open(os.path.join(root, path), encoding="utf-8") as file:
            text = file.read()
        tla = []
        prose, mermaid = split_fences(text, tla)
        errors += check_links(root, path, prose)
        blocks += [(path, start, text) for start, text in mermaid]
        if path.startswith(HISTORY):
            continue
        errors += check_unique_headings(path, prose)
        errors += check_tla(path, tla, model)
        prose_text = "\n".join(dict(prose).get(i + 1, "") for i in range(len(text.splitlines())))
        errors += check_mutations(root, path, prose_text)
        errors += check_functions(root, path, prose_text)
    errors += check_requirements(root)
    errors += check_configurations(root, files)
    errors += check_mutation_targets(root)
    errors += check_findings(root)
    errors += check_names(root, files, model)

    errors += check_test_names(root, [path for path in files if not path.startswith(HISTORY)])
    pair_errors, note = check_pairs(files)
    errors += pair_errors
    if note:
        print(f"note: {note}")
    if args.no_mermaid:
        print(f"note: {len(blocks)} mermaid blocks not checked")
    else:
        errors += check_mermaid(blocks)

    for error in errors:
        print(error)
    print(f"{len(files)} files, {len(blocks)} mermaid blocks, {len(errors)} problems")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
