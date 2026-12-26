# T7. The site of the documentation

To come.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- T7 the site of the documentation, the user's choice of 2026-12-10, after K12 and before the merge (from stage 6 into
  correction; the item of TODO.md, D41). `tools/build-site.py`: pages from docs/ outside the tree, the long documents cut,
  names turned into links (about 470 mentions of decisions in docs/en, fewer than 80 are links), the reference from the
  code and the model, "Mentioned in" on each page; a term linked at its first mention on a page, in Russian by explicit
  links at first, as terms are declined. Sections: Start; What it can do (the
  functional requirements); How it works (the story, the layout, the mechanisms); Why
  (decisions); Proof (invariants, counter-diagrams, mutations, tests); Reference (glossary, interface, counters);
  Development. The site says its structure itself (the user, 2026-12-10): a page "How to read this" with the chain
  requirement - mechanism - rule - checks - code as a diagram whose nodes are links, and on each page its place in the
  chain, up and down. A banner on a diagram behind the code and on a Russian page behind the English one. Built locally; the
  action for GitHub Pages comes with the merge into `main`.
  Agreed on 2026-12-10, in T7 too: a reference of the messages of the driver, about 60 errors and warnings in src/: what
  happened, whether the data is whole, what to do, `tools/check-docs.py` checking that none is missing; the commands of the
  quick start run in the VM by a test and their output compared, the guides of stage 7 as they come, not DEMO.md, frozen
  (CLAUDE.md), its sections 6 and 7 from before the rebuild at a read; routes of reading: in 15 minutes, the user, the
  developer; a page of the sources, made from RESEARCH, with the decisions and requirements that lean on each, and
  the source itself one step away from a claim. No Doxygen, no versions of the site before 1.0.0.

## The numbers of the models kept by the tool (the user, 2026-12-23: not urgent)

The distinct states and the times in the tables of `docs/en/DEPLOY.md` are written by hand or by a script of the day, and go out of date
unseen when a model changes. `tools/tlc.py` keeps the verdict of each configuration, with its states, its time, the day, the checker and a
fingerprint of what it was run on: the modules it takes in and the configuration, without the comments. `tools/check-docs.py` then names
the rows whose number is not that of the last verdict, and those whose fingerprint is not that of the model of today. The same for the
mutations. The site makes the tables from it. To settle: whether the file is kept in git, and where.

Since 2026-12-23 the tool keeps them, a line of JSON each, by that fingerprint, in `~/.cache/dcorr-tla/results.ndjson`, outside git, and the rows of that day were
made from it. Left: the comparison in `tools/check-docs.py`, and where the file is kept.

## The models explained (the user, 2026-12-23)

The user: following every change of the models is very hard; T7 has to work out how to explain them in a form one can follow, in more
detail than the mechanisms and invariants with excerpts of the TLA+ of [PROTOCOL.md](../../docs/en/PROTOCOL.md), and of use to outside
experts too. What follows is a draft of ours, to be agreed before it is written:

- *Layers, each enough by itself.* What is promised and against which faults, with no TLA+; the story of one write on the drive, step by
  step; a mechanism a page; then the module. A reader stops where it is enough.
- *A mechanism by what breaks without it.* One form for each: the danger, the shortest history that shows it as a table of steps (RAM, the
  cache of the drive, the medium), the rule, its excerpt of the TLA+, the mutation that takes it out, its price, the findings behind it.
  The histories come from the counterexamples of the mutations, made by a program, so that they do not fall behind the model.
- *A page of a model, for an expert.* What it covers and what it leaves out, the assumptions about the drive, a table of the variables and
  of the actions with the function of the driver each stands for, the bounds and why they are enough, how to run it.
- *The matrix as the way in.* From a cell, a fault and a mechanism, to the configuration, the history and the decision.
- *The changes of the models.* For each step half a page: what rule changed, why, the history before and after; no diff.

Its source is the map of the mechanisms, step 9 of [the matrix of faults](K10i-fault-matrix.md): it is made in this form right after the matrix,
as a reference table for ourselves (the user, 2026-12-23), so T7 only lays it out and adds the layers and the pages of the models. Then an
outside expert reads it.

## The models before outside experts (the user, 2026-12-24)

How to put the specification before outside experts, for a review after the release. It goes on from the layers above; thoughts of that day, written down at the user's word and not begun:

- *Not the whole at once.* The modules of the protocol have 3,202 lines without comments and blank ones, 5,300 with them: nobody reads that, and "looks sound" is no review. Counted in the same way that day: the system specification of ZooKeeper 1,994, the consensus of CCF 1,002, that of etcd 530, the first one of Raft 293; by what was published, DynamoDB 939, and about 1,800 for the
  cache coherence of the Alpha. Ours is a sum of several models of one protocol, seen from different sides; the largest module has 784.
- *What is promised, and against which faults, comes first*, on a page or two: what a read may give after a crash, what a drive may do, what is not stood, what `strict` changes. `model/Contract.tla`, 28 lines of code, is its formal half. The best criticism is expected here: who knows drives and file systems finds an error in what we take for granted of a drive sooner than in a step of a model.
- *Then the way of one write*, in prose with a diagram, each rule with its reason and what breaks without it; then `model/ChunkSlice.tla` as the main model, one chunk through the whole protocol, and the others as single places of it enlarged, with a map from a rule to its lines, its mutation and its findings.
- *To break it themselves.* One command of minutes with small configurations, another of hours with all; and one that takes a rule out and shows the history that follows, step by step. That convinces more than any text.
- *The weak places told by us*: what the models leave out, what is reasoned and not run, up to how many writes, crashes and faults they were checked, every finding, those of the models among them; and what ties the models to the code, the traces of the driver. That is asked first.
- *Three or four questions, not "look at it all"*, and other ones to other people. To those of the kernel and of file systems: is what we take for granted of a flush, of FUA and of a lost cache right? To those of TLA+: does a step know more than the driver can? Nine errors of 2026-12-24, 145 to 153, six of them of the models, came mostly from such questions, asked of each other.
- *Before that the models are cleaned*, as they are written for ourselves: the history of the decisions out of the comments, what the driver no longer does out, the parts that two models tell twice drawn apart, the lines shorter.
