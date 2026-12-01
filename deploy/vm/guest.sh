# Runs as root inside the development VM, sent over SSH by guest_run in deploy/vm/connection.sh:
#   bash -s -- TREE COMMAND [ARGS]
# TREE is the copy of the working tree in the VM. Never run it on the host: it overwrites /dev/vdb.
#
# The whole script is read before main runs, so commands below cannot eat the rest of it from stdin.

# Rebuilds and reloads the driver and dcorrsetup, then creates the dcorr device on /dev/vdb, zeroed at
# the start and formatted.
# -d builds the debug version, -s the smallest pools (src/pools.h); both may be given.
guest_reinit() {
    local device build=()
    cd "$TREE"

    while [ $# -gt 0 ]; do
        case $1 in
            -d) build+=(DCORR_DEBUG_ENABLED=1) ;;
            -s) build+=(DCORR_SMALL_POOLS=1) ;;
            *) echo "error: unknown reinit option $1" >&2; exit 2 ;;
        esac
        shift
    done

    # The test devices stay behind when a test run was cut short.
    for device in dcorr dcorr-test dcorr-test-other dcorr-test-log dcorr-test-faulty dcorr-test-logdev dcorr-test-lower \
        dcorr-test-other-lower; do
        if dmsetup info "$device" >/dev/null 2>&1; then
            dmsetup remove "$device"
        fi
    done
    if lsmod | grep -q '^dm_dcorr '; then
        rmmod dm_dcorr
    fi

    make clean
    make "${build[@]}"
    insmod dm-dcorr.ko

    dd if=/dev/zero of=/dev/vdb bs=1G count=1
    tools/dcorrsetup format --force /dev/vdb
    tools/dcorrsetup table /dev/vdb | dmsetup create dcorr
}

# Prints the reports in the kernel log, as the tests tell them (KERNEL_REPORT in tests/harness.py), and fails if
# there is any. deploy/vm.sh test runs it after the reinit, whose log no test reads.
guest_reports() {
    cd "$TREE/tests"
    dmesg | PYTHONDONTWRITEBYTECODE=1 python3 -c '
import sys
from harness import KERNEL_REPORT
reports = [line for line in sys.stdin if KERNEL_REPORT.search(line)]
sys.stdout.writelines(reports)
sys.exit(1 if reports else 0)
'
}

# Runs the tests, passing the arguments to pytest. Exit code 3 means a hang: the kernel is
# stuck, reboot with deploy/vm.sh reset.
#
# Runs pytest in the background because a process stuck in the kernel cannot exit,
# even after a SIGKILL. The tests leave a file when they declare a hang (harness.py).
guest_test() {
    local hang_file=/run/dcorr-tests.hung hang_exit_code=3 pid
    cd "$TREE/tests"
    rm -f "$hang_file"

    PYTHONDONTWRITEBYTECODE=1 pytest "$@" &
    pid=$!

    while kill -0 "$pid" 2>/dev/null; do
        if [ -e "$hang_file" ]; then
            exit "$hang_exit_code"
        fi
        sleep 1
    done
    wait "$pid"
}

main() {
    set -e
    if ! systemd-detect-virt --vm --quiet; then
        echo "error: not a virtual machine, refusing to overwrite /dev/vdb" >&2
        exit 1
    fi
    TREE=$1
    local command=$2
    shift 2
    case $command in
        reinit) guest_reinit "$@" ;;
        reports) guest_reports ;;
        test) set +e; guest_test "$@" ;;
        *) echo "error: unknown guest command $command" >&2; exit 2 ;;
    esac
}

main "$@"
