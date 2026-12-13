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
  mechanism or a decision, and to a test.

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
    args = parser.parse_args()

    root = repository_root()
    files = markdown_files(root)
    model = model_lines(root)
    errors, blocks = [], []
    for path in files:
        with open(os.path.join(root, path), encoding="utf-8") as file:
            text = file.read()
        tla = []
        prose, mermaid = split_fences(text, tla)
        errors += check_links(root, path, prose)
        errors += check_unique_headings(path, prose)
        errors += check_tla(path, tla, model)
        prose_text = "\n".join(dict(prose).get(i + 1, "") for i in range(len(text.splitlines())))
        errors += check_mutations(root, path, prose_text)
        errors += check_functions(root, path, prose_text)
        blocks += [(path, start, text) for start, text in mermaid]
    errors += check_requirements(root)

    errors += check_test_names(root, files)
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
