# K3. The layout

Done: `3c683e1`, `4698c89`.

Moved here word for word from the plan kept in one file until 2026-12-20; what is local is marked `[local]`.

- K3 [full] the layout: c and m in the superblock, columns over the group, R at run time (the pool of metadata areas, the
  gather places of the cache, `layout.h`, `dcorr-format.h`), areas padded, `dcorrsetup format` with r and c, L and
  R chosen, `tests/harness.py`; parity not written yet, 30+2 behaves as today.

K3b chose, without asking, as small details of agreed scope: a field `dirty_blocks` in the superblock (D31 says the
superblock gives the size of the log); `--redundancy` a fraction or a percentage with `%`, m rounded half up;
`--columns` alone keeps r = 1/16; glossary rows Redundancy, Band, Bitmap of dirty stripes. The user's choices of 2026-12-01: L the smallest number of regions to a column for which
R <= 1024 (the pool as today), then the largest R that fits, with the areas padded to whole metadata blocks (c = 32,
16, 8, 4 give R = 991 at G = 1 GiB, c = 20 gives 975, c = 10 gives 1015; D31 corrected); a street stays inside a region, so
the rule "a column not shorter than the longest street" holds by itself and becomes a consequence in D31; the tests
keep groups of 16 MiB with c = 32, m = 2 (R = 116 there); a short last group is cut into c columns of L' = its
regions / c, unused if L' = 0; K3a (R and L at run time, padded areas, jobs and streets from the start of a region,
dcorrsetup with c = 32 and m = 2, harness and tests on R from the layout) and K3b (`--columns`, `--redundancy`, the
ranges, tests of the layout, glossary: column and band, D31) are two commits, one full run at the end of K3; after
K3a the not-slow tests on both builds. In TODO: R chosen by measurement (TODO_OPTIMIZATION), the trailing copy in
the next column instead of the next region (TODO). Before that, **K2 committed as `fb1a1c0`.** Then **K3**, in the rhythm of streets: present the step and its open questions, agree, then do it; one commit
per step; the runs below; the user looks at the diff before each commit.
