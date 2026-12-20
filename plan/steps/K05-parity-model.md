# K5. The model of parity

Done: `49ff948`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K5 the TLA+ model of parity in the cache and of the stripe cache, the log of dirty stripes, the sync and the crash: no deadlock, every
  write back ends, a stripe is clean in the log only once its parity is durable.
