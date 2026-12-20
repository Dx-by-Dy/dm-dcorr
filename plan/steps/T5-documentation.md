# T5. The documentation

Done but for the slides: `fd1b0af` to `fea38f4`, `5176446`, `1f440c1`, `8afa50d`, `276c2d8`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

  its rows of tools/write-cost.json go into the next commit (the first of T5). T5 PLAN agreed on 2026-12-13 (the user):
  T5a trial of the site (now, in /tmp, no commit), T5b REQUIREMENTS.md (the list agreed first, the log through the whole
  chain), T5c diagrams 1-6, the story, the old diagrams redrawn, a glossary section for the mechanisms of parity, T5d
  docs/en/PROTOCOL.md (rules, invariants, counter-diagrams; DIAGRAMS.md keeps the mechanisms) and check-docs.py, T5e
  diagrams 7-10, T5f FMEA, "How to lose data all the same", the journal of findings, sources, T5g docs/ru, T5h slides.
  Whether e and f come before the presentation: looked at again at step e by the time left. The main mutations (7):
  clear-before-parity, writeback-before-log, unverified-old-data, rmw-during-recompute, rebuild-with-pending-parity,
  rebuild-deferred-from-parity, no-tombstone.
  T5a DONE 2026-12-13 (/tmp/t5a: scripts/make.sh, probe.py, pygments-tla): Zensical 0.1.6 builds both languages in
  0.5 s each, no Starlight needed. Of 406 headings the anchors equal GitHub's (toc.slugify = pymdownx.slugs.slugify,
  case lower, Cyrillic kept) except the repeated headings (GitHub -1, the site _1: RESEARCH "What follows for this
  driver" and "Comparison", both languages). Mermaid renders (from unpkg, online), wide sequence diagrams shrink to
  small print. The switch of language keeps the page (same file names), not the anchor. Search in Russian works by
  prefix, no morphology (чётность 62 results, чётности 76); its counter says "results" in English. No TLA+ lexer in
  Pygments: one of 40 lines as a plugin (entry point pygments.lexers) highlights ```tla fences. Links out of docs/
  (tests, src, model, DEMO) end up broken without a warning: build-site.py rewrites them to GitHub (T7). Rules for T5
  proposed: headings unique in a document (check-docs), the two repeated renamed; excerpts of the model in ```tla;
  messages of sequence diagrams short. The user accepted the three rules (2026-12-13).
  T5b, the list agreed on 2026-12-13 after the user's rewrite (memory requirements-wording): FR1-FR26, Q1-Q3, Q4 since 2026-12-15 (Q = NFR,
  the name kept), "What the driver does not protect from" moved out of ARCHITECTURE (threat model links to it), "Where
  data is lost all the same" a section of REQUIREMENTS.md and the page of T5f is that section (the FMEA adds the
  combinations); drive-managed SMR "supported, without a policy of its own" (FR17). DONE, NOT committed: REQUIREMENTS.md,
  PROTOCOL.md (the chain of FR11: rules The bit before the write, The clear after the parity, The resync at the first
  resume; invariants LogCovers, LogKnownDurable; counter-diagrams clear-before-parity, writeback-before-log; example
  stripe S = A, B, P of 2 + 1 as M1.cfg), DIAGRAMS "The log of dirty stripes" (state diagram), ARCHITECTURE (glossary
  group Documentation: Requirement, Quality, Rule, Counter-diagram; Purpose and the log link down; Out of scope moved),
  README rows, TODO items (requirements scattered -> hangs only in part; failures -> the new section), DEPLOY
  (check-docs), RESEARCH repeated headings renamed in both languages with their links (ECC, DECISIONS,
  TODO_OPTIMIZATION, ru too). check-docs.py: unique headings, tla excerpts, mutations with invariants, functions,
  requirements; each new check failed on a broken copy in /tmp/t5b-ctl (7 controls). check-docs: 2 problems, the
  missing docs/ru pairs of REQUIREMENTS and PROTOCOL (until T5g). Finding of the chain: no mutation of the model breaks
  the resync at the first resume (LogCovers is checked before Recover). The user, 2026-12-13: the form is good; the tree
  is not seen yet (proposed: check-docs --tree in T5d); the mutation no-resync-at-resume with an invariant after
  Recover goes to K10h; T5b committed as `fd1b0af`, without the clean run, its rows into T5c.
  T5c AGREED 2026-12-13: T5c and T5d merged, by mechanism, each its diagram, its rules of D37/D39 in PROTOCOL.md, its
  invariants and the counter-diagrams of its main mutations: T5c1 the life of a stripe, which way a write back goes,
  read-modify-write and the parity entry (D37 2-4, 6; unverified-old-data; NoGarbage, NoBadInParity,
  AtRestConsistent); T5c2 the stripe operation, deferred parity, catch-up, guard (D37 5, 7, D39; rmw-during-recompute;
  OpDataRight, DeferWithinD, NewMatches); T5c3 the rebuild at a read redrawn, discard and tombstone
  (rebuild-with-pending-parity, rebuild-deferred-from-parity, no-tombstone; RebuildRight, StrictRebuild,
  DiscardRebuild); T5c4 the story of one chunk (A of S first written, written back, sync, rewritten, crash between A
  and its parity, resync at the resume, B damaged, B rebuilt: the rebuild is the point), the old diagrams redrawn, the
  layout by levels in mermaid block-beta (the site matters, GitHub less: the user), the glossary section of the
  mechanisms of parity, check-docs --tree. Then T5e, T5f by the time left, T5g, T5h.
  T5c1 DONE: DIAGRAMS The life of a stripe, Which way a write back goes, Read-modify-write and the parity entry;
  PROTOCOL rules of D37 2-4, 6, invariants NoGarbage, NoBadInParity, AtRestConsistent, counter-diagram
  unverified-old-data; check-docs: a line \* ... alone in a tla block skips lines (the runs in order, one file), its
  controls failed as they should. Committed as `8f6399b`.
  T5c2 DONE: DIAGRAMS The stripe operation, Deferred parity and the catch-up; PROTOCOL rules Alone on its stripe,
  Only verified members, A stripe that cannot be recomputed, At most D deferred members, The catch-up from the parity
  of new data, A deferred member read before it is written again, Every deferred stripe caught up; invariants
  OpDataRight, DeferWithinD, DeferTracked, NewMatches, Liveness; counter-diagram rmw-during-recompute. Committed on
  the user's word as `8aa2aa3`.
  T5c3 DONE: DIAGRAMS The rebuild at a read redrawn (its "Behind the code since D44" gone), The tries with discarded
  members (a chain of tries and a table for try 3), Discard and its trap brought to the tombstone; PROTOCOL rules The
  rebuild waits for the parity, A value only as its CRC accepts, The deferred members unknown, The discarded members
  tried, A discard marks its stripe after the log, The tombstone until the parity follows; invariants RebuildRight,
  StrictRebuild, DiscardRebuild, CrcCovers, FreshRight, LogFresh; counter-diagrams rebuild-with-pending-parity and
  rebuild-deferred-from-parity (both give old data as good before the sync: FR1), no-tombstone. The clean run's rows
  into the commit that follows its end. Committed as `34893de`.
  T5c4 DONE, NOT committed: DIAGRAMS The story of one chunk (steps as a list, a table of the device after each:
  A, leading and trailing copy, bit of A, bit of S, P, A after a crash), The layout in five levels of block-beta
  (its "Behind the code since D45" gone), the stack, the write path, the sync and the failures redrawn (parity, the
  log, the resync, the tombstone; a ';' in a note of a sequence diagram breaks mermaid); the glossary: a group Parity
  (the terms of parity from Layout and Mechanisms), a column "Drawn in" in Layout, Metadata, Mechanisms and Parity;
  every rule linked from its mechanism (no "from X on"); check-docs --tree (found the write path, three invariants
  and four files of tests hanging on nothing, all hung since); REQUIREMENTS: a new state of loss, damage in a stripe
  written at a crash before its resync; TODO item -> "Some mechanisms have no diagram yet" (7-10); DEPLOY --tree.
  The first clean run ENDED 2026-12-13 (rc 0, /tmp/k10g-clean.log): 48 rows of tree 6944c1e in tools/write-cost.json,
  a series each; seq at 30+2 D=0 1.12-1.13 (paper 1.3, -13%), 4+2 D=0 1.61-1.67 (1.55), D=m 1.72-1.73 and 2.07-2.08
  (1.667, 2.0); rand 9.6-15.2. Its rows go into the next commit.
  The user on the layout (2026-12-13): the region (checked by its metadata) and the stripes and units (rebuilt) were
  not tied together, and why is u not R? Redrawn: a region with its 7 units of 128 and one of 95 (R = 991 is not a
  multiple of 128, as the user thought), then a band whose columns are regions with their CRCs and whose rows are
  units of stripes, with the logical chunks in them; "Why u is not R" from D45 (u = R cost 3.1 as no interleave, a
  band is 116 MiB; regions of u slots bring the copies within 0.5 MiB; R = 896 would leave a tenth unused).
  2026-12-14, the user's questions, answered and recorded (D46 a paragraph and a table, TODO stage 2, TODO_OPTIMIZATION
  "A region holds at most 1024 slots", DIAGRAMS): a region of whole units needs c a multiple of 31 at 1 GiB (R = 1024,
  8 units, nothing unused), as 64 slots with metadata are 66 blocks and the column (1023 MiB)/c holds 3 x 11 only
  through 1023 = 3 x 11 x 31; c = 32 cannot without loss (896: 9.7%, 960: 3.2% and no u = 128, 256: copies 1 MiB
  apart); a group of 1 GiB + 1 MiB is worse (a power of two column, R = 992). L = 8 because R <= 1024 (the metadata
  area in RAM) and a column of 32 MiB needs 8 such regions; the bound is in TODO_OPTIMIZATION.
  Then (2026-12-14) the user: the interleave broke the locality the region was sized for. Measured in the clean run:
  277 crowded flushes, 836 area loads for 576 regions, 104 MiB metadata read per 2 GiB in a row. Reasoned with the
  user: the distance of the copies protects (bound G / c, the members of a stripe), the unit in RAM is speed only
  (8-32 KiB a copy, the metadata of a unit lies in u / 64 neighbouring blocks); recorded in D46, TODO (trailing copy
  item), TODO_OPTIMIZATION (new item "The metadata cache works by region, a write in a row by interleave unit"; "64
  KiB for both copies" corrected to "a copy"). Package 5 for the reviewer built.
  docs/ru at T5g also: REQUIREMENTS, PROTOCOL, the glossary group Documentation, Purpose, the threat model link, the
  log diagram, the TODO items, DEPLOY check-docs, README rows.

- T5: put the requirement of 2026-12-11 among the requirements of the documentation: a chunk is rebuilt whenever what
  the driver can trust determines its data, each exception named with its reason (the TODO item "A rebuild fails in
  places where the information it can trust is enough"; items 1 to 3 of it, as numbered after K10d3c, stay exceptions until done).
- T5 the diagrams of the mechanisms, the user's choice of 2026-12-10, after K10 (K10e) and before K11; docs and
  `tools/check-docs.py` only, no run of the farm. The aim: understand the driver by pictures instead of the code.
  Rules, agreed:
  - The mechanisms of the glossary link to their diagrams, one diagram may cover several terms; the mechanisms of parity
    (resync, catch-up, rebuild, ...) move from "Layout" into a section of the glossary of their own.
  - The structures link to the diagrams of the layout, made at several levels and linked to each other (proposed:
    device, group, column and stripe, region, metadata block and entry).
  - One diagram answers one question, written above it: state for states, sequence for the order in time, flowchart for
    a choice; about 15 nodes, else split. One story goes through several diagrams, the same example in all of them.
  - Under a diagram its tests, as now, and the functions of the code it was checked against.
  - Diagrams are drawn and brought up to date when needed, not in every commit that changes their mechanism; one left
    behind gets a line above it, "Behind the code since ..." (the exception in "Commits" of CLAUDE.md, 2026-12-10).
  - The story has a table: a row per step, what the device holds after it (data, leading and trailing copy, bit of the
    chunk, log, parity), and what reads after a crash there.
  - A rule of the protocol shown in a diagram has its excerpt of model/Parity.tla beside it, and a link to its
    counter-diagram: the same story with the rule broken, up to the damage. The counter-diagram links back and names the
    mutation of model/MUTATIONS, the invariant it breaks and the tests of the driver that cover the rule; where there is
    no such test, it says so. Start with the 5 to 7 main mutations, chosen with the user, not all 37.
  - The invariants of the model in the words of the glossary, each with its excerpt of Parity.tla, its tests, and links to
    the mutations that break it and their counter-diagrams.
  - `tools/check-docs.py` checks for it: the links of the mechanisms, the functions named exist in src/, the mutations
    named exist in model/MUTATIONS with that invariant, an excerpt of TLA+ is found word for word in Parity.tla.
  - The functional requirements, what the driver can do, in one place (the user, 2026-12-10: they are scattered over the
    documents). Proposed: a document of its own, docs/en/REQUIREMENTS.md, a row per requirement: a number that never
    changes (FR1, ...), what the user gets in a sentence, its state (done, in progress, planned with its stage), its limits,
    and links to the mechanism, the decisions and the tests; what the driver does not do, in a list of its own. Gathered from
    README, ARCHITECTURE (Purpose, Threat model, Contract, Interface), DECISIONS and TODO, which then link to it instead of
    saying it again. The list is agreed with the user before the rows are filled. `tools/check-docs.py`: one that is done has
    a decision or a mechanism, and a test. It comes first in T5: the diagrams and the story link to it; a section of
    the site in T7. Draft groups: detection; correction; crash and power loss; work on a failing drive; an ordinary
    block device; settings; observation; maintenance.
  - The whole documentation hangs on the requirements (the user, 2026-12-10): requirement - mechanisms - checks. A
    requirement links to its mechanisms; a mechanism to its diagram, its decisions and its rules; a rule to its excerpt of
    the model, its invariant, its mutations with their counter-diagrams, its tests, and the functions of the driver that
    carry it out. Agreed: each link written once, downwards, the way back made by `tools/build-site.py`, so that no pair of links can disagree; `tools/check-docs.py` names
    what hangs on nothing: a requirement done without a mechanism or a check, a mechanism that serves no requirement, an
    invariant, a mutation or a file of tests that no rule or requirement reaches. For the mechanisms that serve only speed
    or safety of the driver itself (streets, the metadata in RAM, the limit in flight, the order of waits), a ninth group,
    the qualities: speed, bounded memory, no deadlock. In T7 a page with the whole table, a row per requirement.
    T5 starts with one requirement taken through the whole chain, that of the log, to try the form on it.
  - The code in the chain (the user, 2026-12-10): a function is named in the documents as `src/stripe_log.c`:
    `function`, never by a line, one or two for a rule, as K12 renames many; `tools/build-site.py` finds its line and links to it on GitHub at the commit the site is built
    from, and `tools/check-docs.py` checks that it exists. The way back: the decisions named in the comments of src/, and
    the events of src/trace.h, each an action of the model, so that an action leads to the place in the code that emits
    it. No new comments in src/ for the sake of the site.
  - Practices agreed on 2026-12-10, in T5: a table of failures (FMEA): what breaks, how it is detected, what the user sees,
    what becomes of the data, which test; from the threat model, with the combinations it lacks (a crash with a lost
    metadata block, two failures at once), and a page "How to lose data all the same" beside it. One aim to a page
    (Diataxis: a lesson, a guide, a reference or an explanation), ARCHITECTURE mixes the last two.
  - Sources (the user, 2026-12-10): where the documents say why the driver is needed or why a decision was made, a number or
    a claim from outside links to its source, as in RESEARCH. Agreed: the sources stay in RESEARCH alone, each once, with
    what was taken from it; the others link to its section there; our own measurement, a conclusion of ours and a
    claim of a source are told apart in the text.
  - A journal of findings (the user, 2026-12-10): each error found in the protocol, the model or the driver, a row: what it
    was and what it would have done to the data; what found it (the model, a trace, a test, a mutation, a run on the smallest
    pools, lockdep or KASAN, reading); whether the other ways would have found it, and how that is known; the commit and the
    decision; the cost of the check where it is known. Gathered from git, DECISIONS, TESTS and this file; what cannot be
    told any more is said so, not guessed. New findings go in as they come, from T5 on. For "Proof" on the site and for
    [local].
    The journal of findings, rewritten 2026-12-15 (agreed with the user): only those since the model (`49ff948`) are
    counted, 44, numbered 1 to 44 anew (the 48 of the first version were never committed); those before it are E1 to E22,
    a part only, not counted. Each has where the error was, in or out of the bounds of the models OF THAT DAY, and
    whether "another way" is a run or reasoning; each way has the day it exists since. A search by word in the sessions
    and every commit message since the model; not read line by line. No share of it goes on the slides as the worth of a way.
  [local]
  Out of date on 2026-12-10: the write path (no parity, no log), the sync (no resync before it, no clear of the log), the
  layout (parity "reserved"), the stack and the failures of the lower device (no parity pool, log, failed parity).
  Missing, in two commits, 1 to 6 with the rules and those out of date, then 7 to 10: 1 the life of a stripe; 2 which way a
  write back goes; 3 read-modify-write and the parity entry; 4 the stripe operation; 5 deferred parity, catch-up, guard;
  6 the log of dirty stripes; 7 a pass of the worker; 8 streets and jobs; 9 a metadata area in RAM; 10 who waits for whom.
  To settle at the start of T5: the main mutations; whether the counter-diagrams and the invariants go into DIAGRAMS.md or
  a document of their own; the split into commits, as the two above were counted without them.
  First of all in T5, a trial of the site (agreed 2026-12-10): the documents as they are through Zensical, in /tmp: the
  anchors with Cyrillic, mermaid, the search in Russian, the colours of TLA+, two sites with a switch of the language; if it
  fails, Starlight. Its result sets the rules of headings and links for T5.
  Proposed for after T5, not agreed: a tool that draws the trace (.ndjson) of a test as a diagram of one stripe.

What T5 leaves as rules: a rule in PROTOCOL.md has its excerpt of the model (```tla, a line \* ... skips lines), Keeps,
Broken by (mutation links with the invariant in brackets), Tests of the driver, In the driver (`src/FILE`: `function`); a
mechanism in ARCHITECTURE links each of its rules and diagrams, never "from X on"; a diagram has its question above, its
tests and functions under; one example everywhere, the stripe S = A, B, P of 2 + 1 as M1.cfg. New Russian terms: единица
чередования, надгробие, окно подтверждения, тест цены, чистый прогон, монитор контракта, гарантия интерфейса,
модель-срез, контрдиаграмма, находка; скраб (not скрабинг), очищенный бит (not сброшенный).
