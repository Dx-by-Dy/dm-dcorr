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
