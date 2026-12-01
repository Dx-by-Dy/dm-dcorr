"""The driver under load while its lower device fails at random.

Reads, writes, flushes and discards run from several jobs, and fail_make_request fails a share of the bios
the lower device gets. What the driver returns is not checked: anything may fail. What is checked is that
the load ends in time, that the kernel reports nothing, which the fixture kernel_log of conftest.py checks
for every test, and that the device can be removed afterwards. Run also on the smallest pools
(deploy/vm.sh test -s), where every pool runs out all the time.
"""

import os
from contextlib import contextmanager

import pytest

from conftest import UPPER_NAME, device_exists
from harness import run

FAULT = "/sys/kernel/debug/fail_make_request"
LOWER_MIB = 64
LOAD_SECONDS = 60
# Time for the load to end after LOAD_SECONDS, on the smallest pools too: well below TEST_SECONDS of conftest.py.
END_SECONDS = 60


def write_attribute(path, value):
    with open(path, "w") as file:
        file.write(str(value))


@contextmanager
def lower_failing(path, percent):
    """Fails about `percent` percent of the bios that the block device at `path` gets, while the block runs."""
    disk = os.path.basename(os.path.realpath(path))
    flag = f"/sys/block/{disk}/make-it-fail"
    for name, value in {"verbose": 0, "interval": 1, "times": -1, "space": 0, "probability": percent}.items():
        write_attribute(f"{FAULT}/{name}", value)
    write_attribute(flag, 1)
    try:
        yield
    finally:
        write_attribute(flag, 0)
        write_attribute(f"{FAULT}/probability", 0)


def load(path, seconds):
    """fio from three jobs: random reads and writes of mixed sizes with an fsync every 16 writes, and discards."""
    common = [
        f"--filename={path}",
        "--direct=1",
        "--time_based=1",
        f"--runtime={seconds}",
        "--continue_on_error=all",
        "--randrepeat=0",
    ]
    jobs = [
        ["--name=mixed", "--rw=randrw", "--bssplit=4k/50:16k/25:128k/25", "--ioengine=libaio", "--iodepth=16",
         "--numjobs=2", "--fsync=16"],
        ["--name=discard", "--rw=randtrim", "--bs=64k", "--ioengine=psync"],
    ]
    arguments = []
    for job in jobs:
        arguments += job + common
    return run("fio", *arguments, timeout=seconds + END_SECONDS, check=False)


@pytest.mark.parametrize("percent", [1, 20])
def test_random_lower_errors_under_load(make_stack, percent):
    """The load ends, nothing is reported, and the device is removed."""
    stack = make_stack(LOWER_MIB)
    with lower_failing(stack.lower_path, percent):
        result = load(stack.upper_path, LOAD_SECONDS)
    assert "Run status group" in result.stdout, result.stdout + result.stderr
    stack.close()
    # udev may still hold the device for a moment after fio closes it, as for every other test
    removed = run("dmsetup", "remove", "--retry", UPPER_NAME, check=False)
    assert removed.returncode == 0, removed.stderr
    assert not device_exists(UPPER_NAME)
