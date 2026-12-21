# cleanup tree — dependency topology

`cleanup tree <scope>` prints the dependency tree of a scope — files are the
nodes, an import, source or read edge between two of them a link — and three
overlays on it: complexity hotspots, the tests each hub reaches, and the loops
a reader should never find. It is a report, not a gate: it changes nothing and
emits no `REVIEW-FINDINGS`; loop rows it surfaces are HIGH and feed the Phase 0
table of a full audit that follows.

Run it before a full audit (its hubs and uncovered leaves tell the lenses where
to look first), or alone when the question is only "what depends on what here".

## Steps

1. **Graph the scope.** In this repo, `python3 -B lib/tools/coupling.py <folder>`
   for each top-level folder in scope (`coupling.py` with no folder prints the
   folder-level graph; `<folder> <folder>` the links between two). Elsewhere, the
   language's own graph: `npx madge --circular`, `pydeps`, or — for a scope of a
   few files — edges drawn by hand from `rg '^(import|from|require|source|use)\b'`.
   A graph that cannot be built is itself a finding: name the missing tool.

2. **Read the shape.** Report files, links, CCD and NCCD where the tool
   computes them, the folder count, and three node sets:
   - **Loops** — every cycle the tool prints. A loop is always worth naming.
   - **Hubs** — nodes reading more than three others (`reads more than three`
     in the coupling output): the fan-outs a change propagates from.
   - **Leaves** — files nothing else in scope reads: entry points, or orphans a
     cleanup can question. Derive them: every file minus every link's target.

   Two baselines share the word "tree" and are not interchangeable.
   `links - files + 1` measures against a spanning tree, which is N - 1 links; a chain is one, though a chain is the worst shape NCCD can score without a cycle.
   NCCD divides by a balanced binary tree, `(N+1)log2(N+1) - N` - 118 at 29 folders against a spanning tree's 28 - so the 1.0 standard refers to that one, and under 1.0 means flatter than balanced binary, not merely acyclic.
   Quote the folder count beside every number: the divisor grows with it, so nesting two folders turns their crossings into intra-folder reads and shrinks the divisor at once, and a fall that came with fewer folders is a change of denominator rather than of dependency.
   One base that reads nothing, with every other folder a leaf that reads it, scores 83 and 0.70 at 29 folders; add `.` and `tests` as the all-readers and it is 111 and 0.94; a tangled 29 scores 461 and 3.90.
   That gap is a packaging change, not a longer list of cuts.

3. **Complexity overlay.** `ruff check --select C901` on the scope (limit 10;
   `radon cc -n C` where ruff is absent). Each function over the limit is a
   hotspot node — name it with its score. In this repo the pre-commit ratchet
   (`lib/tools/complexity_ratchet.py`) blocks growth above 10.
   For committed changes, run `python3 -B lib/tests/tools/change_audit.py --base BASE HEAD` from the repo root.
   Use the branch point as BASE. More heads sharing that base can follow HEAD.
   It compares same-path functions by qualified name and occurrence, including scores below 10.
   Inspect new and renamed functions for moved decisions or duplication.
   Review new package edges, changed membership and tests reached, including nested suites.
   Added reads compare top-level units with passing records on both trees.
   Missing evidence is unknown. Recheck a representative change before treating broad reads as justified.

4. **Test blast radius.** For each hub (or each path the user named), which
   tests read it. In this repo: `python3 -B tests/scope.py --paths <paths>` for
   the test files, `test-impact radius` for the files whose change reruns most.
   Elsewhere, the repo's coverage or impact map if it has one. A hub with no
   recorded reader is HIGH: its change runs nothing.
   For a test-file hub, inspect `test-impact inputs <unit>` and trace broad reads to shared setup, aggregate imports or directory scans.
   Compare a representative leaf edit before and after narrowing setup: directly related units must still run and unrelated units should drop out.
   Preserve broad scope for checks that assert a whole-tree invariant.
   Check the [package rule](../standards/MODULARITY.md) before assigning severity.
   Trace a high folder score to an actual dependency before recommending a split.
   For a widely read file, distinguish runtime load, aggregate imports, batch recording and directory scans.
   Reproduce an avoidable rerun with a leaf edit and check that a shared edit still reaches both consumers.
   For contention, show the overlapping writes or the wait that prevented them.
   Reader counts and edit frequency alone establish neither cost.
   A lower number is a claim about dependencies, so read what moved before answering a ceiling: nesting siblings until a crossing is an intra-folder read, moving a read into a folder the reader already reached, substituting an installed name for a checkout path whose copy semantics differ, and leaving a hub folder out of scope each lower the measure without changing what a change has to know.
   The test for each is whether the knowledge moved or only the path string.
   Disposition of the thresholds in this step follows the [control map](../controls/CONTROL_MAP.md#blast-radius-and-suite-gates) rows.
   The scripts named there measure readers and coupling.
   This step, with the cleanup mechanical pass and pr-review, dispositions the judgment and hybrid remainder.

5. **Emit** one `REVIEW-PHASE-0` block — loops and uncovered hubs as their own
   rows — followed by a prose summary of at most ten lines: the shape
   (links vs tree), the hubs, the leaves, the hotspots, and the radius in one
   sentence each. A `tree` run ends here: no gate, no ledger, no findings
   block.

## Example (this repo, `coupling av`)

```
files 30, links 67 (a tree has 29)
CCD 134, balanced binary tree 124, NCCD 1.08
reads more than three: av/avlib/server.py 15, av/av.py 12, av/avlib/deliver.py 10, av/avlib/board.py 7
```

Read: 38 links above a tree — the graph is denser than a tree but not a tangle
(NCCD 1.08). Four hubs to watch; `tests/scope.py --paths av/avlib/server.py`
names the suite a change to the widest one must rerun.
