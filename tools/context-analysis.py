#!/usr/bin/env python3
"""Runs the context analysis of Clang over the sources of the driver, as CONFIG_WARN_CONTEXT_ANALYSIS would.

The kernel of the VM is built by GCC and without that option, and kbuild cannot build a module with Clang over
a kernel built by GCC: it passes flags only GCC knows. So the module is built by GCC first, and this tool takes
the command of each object from its .cmd file, keeps what the preprocessor and the target need, and runs Clang
on the source with -fsyntax-only and the flags of scripts/Makefile.context-analysis. Nothing is built by Clang,
so nothing it would produce is ever loaded.

Run by `make check` in the VM, from the root of the tree, after the module was built; exits with 1 on any
warning or error of Clang, or when an object has no command.
Usage: tools/context-analysis.py KDIR OBJECT...
"""

import os
import re
import shlex
import subprocess
import sys

# What a command of GCC holds that Clang needs as well: include paths, defines, the language and the
# options of the target that change what the headers declare. The rest is code generation or warnings.
KEPT = re.compile(
    r"-nostdinc|-I.+|-D.+|-U.+|-std=.+|-fms-extensions|-fshort-wchar|-funsigned-char|-fno-common"
    r"|-fno-strict-aliasing|-m64|-mcmodel=kernel|-mno-(sse|sse2|mmx|3dnow|avx|80387|red-zone)"
)
WITH_ARGUMENT = {"-include", "-isystem"}


def analysis_flags(kdir):
    """The flags of scripts/Makefile.context-analysis of the kernel, with its suppressions for headers."""
    return [
        "-DWARN_CONTEXT_ANALYSIS",
        "-fexperimental-late-parse-attributes",
        "-Wthread-safety",
        "-Wthread-safety-pointer",
        "-Wthread-safety-beta",
        f"--warning-suppression-mappings={kdir}/scripts/context-analysis-suppression.txt",
    ]


def clang_command(cmd_file, kdir):
    """The command of Clang for the object whose .cmd file this is."""
    with open(cmd_file) as file:
        first = file.readline()
    _, _, command = first.partition(":=")
    words = shlex.split(command)
    if not words:
        raise ValueError(f"{cmd_file}: no command")
    source = words[-1]
    kept = []
    i = 1
    while i < len(words) - 1:
        word = words[i]
        if word in WITH_ARGUMENT:
            kept += [word, words[i + 1]]
            i += 2
            continue
        if KEPT.fullmatch(word):
            kept.append(word)
        i += 1
    return source, ["clang", "-fsyntax-only", "-Wno-everything", *kept, *analysis_flags(kdir), source]


def main():
    if len(sys.argv) < 3:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    kdir, objects = sys.argv[1], sys.argv[2:]
    try:
        subprocess.run(["clang", "--version"], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        print("error: clang is not installed; run deploy/vm.sh provision", file=sys.stderr)
        return 1
    failed = 0
    for obj in objects:
        cmd_file = os.path.join(os.path.dirname(obj), f".{os.path.basename(obj)}.cmd")
        if not os.path.exists(cmd_file):
            print(f"error: {cmd_file} is missing; build the module first", file=sys.stderr)
            return 1
        source, command = clang_command(cmd_file, kdir)
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0 or result.stderr.strip():
            failed += 1
            sys.stderr.write(result.stderr)
    print(f"context analysis: {len(objects)} files, {failed} with findings")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
