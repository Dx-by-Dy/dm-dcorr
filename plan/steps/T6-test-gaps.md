# T6. The gaps of the tests

To come.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- T6 the gaps of the tests against what is usual for block drivers, the user's choice of 2026-12-10, before K12, so that the
  refactoring starts from code they have checked (section Testing of TODO.md); present the plan first. T6a KCSAN: a
  kernel of its own beside the debug one, as it excludes KASAN; how the VM and the farm get it is to be found out. T6b the
  coverage by gcov, the lines never run gone through. T6c crashes with the writes between two flushes reordered,
  tests/logwrites.py. T6d xfstests and blktests, each against the lower device alone, and again
  with the full run of K12, so that a failure there is known as old or new. The
  ordinary kernel and real drives in stage 7; ARM and the review by kernel developers after the release (stage 9).
  Sources for T5, RESEARCH and D40, on trace validation: arxiv.org/abs/2404.16075 (the method; discrepancies in every
  program tried), arxiv.org/abs/2406.17455 (CCF, six bugs), arxiv.org/abs/2006.00915 (MongoDB, given up for the server),
  ShardStore of SOSP '21 (executable models), docs.kernel.org/trace/rv (monitors in the kernel). Found by a search and read
  in its summaries only: read them before they are cited. No such check of a block driver of Linux was found.
