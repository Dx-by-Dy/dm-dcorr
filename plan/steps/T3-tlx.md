# T3. tlx instead of TLC

Done: `3a24fce`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- T3 tlx instead of TLC, the user's choices of 2026-12-08: tlx only (not tla-mc); once qualified, tlx's verdict is
  enough for a step, TLC checks every configuration once at the end of the correction stage; no decision, DEPLOY
  is enough. Committed as `3a24fce` (2026-12-08, fast-forward of the branch t3-tlx,
  its worktree removed); K9a's DEPLOY rows go over it. tools/tlc.py: --checker tlx|tlc, tlx by default, run with -tlc; the release
  archive v0.2.1 for Linux x86_64 fetched and checked by SHA-256 (archive and binary); TLC simulates the
  configurations with PROPERTIES (tlx bug, filed by the user as tlaplus-x/tlx#190: in simulation a behaviour that
  ends stuttering where <>[]P holds is reported as violating it; whole checks are right); the result lines name the
  checker. Qualification on the model of f752f14, all equal to TLC: M1 24,319,027 18 s, M1d 100,555,312 77 s, Faults
  292,610,154 226 s, S2 381,610,110 437 s, Faultsd 590,456,825 599 s, S2d 886,844,137 1411 s, M2 1,284,819,038 1455 s
  (spilled to disk); 22 of 22 mutations; 22 own traces; 130 traces of the farm runs 20261206-155149-trace and
  -160941-trace (mutant) identical to TLC per trace and in all 721 per-stripe lines; simulation of mutations: tlx 15
  of 20, TLC 14 of 20. New: Live whole 48,635,427 139 s, Lived whole 201,100,116 598 s, both passed (TLC never ran them
  whole since D40). Sim 152 s, M2d simulated 19 s. Without -tlc: "Optimizations: none applicable" (Stripes symmetry
  blocked by CHOOSE in CrashSlot, declared SYMMETRY not certified), same counts and times, so -tlc stays. Docs
  en/ru: DEPLOY (checker, qualification, table with tlx and TLC columns, only M2d and Sim simulated), README, TODO
  (Models), glossary row Trace; check-docs 0 problems.
  The tlx source at ~/.cache/dcorr-tla/src/tlx (main built) kept to recheck #190.
