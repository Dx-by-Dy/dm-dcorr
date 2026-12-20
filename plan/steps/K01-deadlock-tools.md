# K1. Tools against deadlocks

Done: `1b75e33`, `1b87bff`, `8afecc2`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K1 tools against deadlocks on the code of today: Clang context analysis, lockdep pseudo-locks on the waits, the
  debug build with the smallest pools and its runs in `deploy/vm.sh`, the positive control. Later steps extend the
  annotations to their new waits.
