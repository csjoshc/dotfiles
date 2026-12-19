# Modularity vocabulary

Shared terms for reasoning about module depth, cited by `cleanup`
(ARCHITECTURE_DEPTH.md) and `pr-review` (Modularity lens). One definition, so
review and audit use the same words. Rooted in Ousterhout's *Philosophy of
Software Design* and Feathers' seam.

Use these terms exactly. Say module, interface, seam or adapter rather than
"component", "service", "API" or "boundary".

| Term | Definition |
|------|-----------|
| **Module** | Anything with an interface and an implementation, at any scale: function, class, package, tier-spanning slice |
| **Interface** | Everything a caller must know to use the module correctly: type signature, invariants, ordering, error modes, required config, performance |
| **Implementation** | The code inside the module. Distinct from adapter: a small adapter can have a large implementation, and the reverse |
| **Depth** | Leverage at the interface: behaviour a caller or test can exercise per unit of interface learned. Deep = lots behind a small interface. Shallow = interface nearly as complex as the implementation |
| **Seam** | Where an interface lives; a place behaviour can be altered without editing in place (Feathers) |
| **Adapter** | A concrete thing satisfying an interface at a seam. Names a role, not a substance |
| **Leverage** | What callers get from depth: one implementation pays back across N call sites and M tests |
| **Locality** | What maintainers get from depth: change, bugs, knowledge and verification concentrate in one place |
| **Leaf node** | A module with few named callers, none on a hot production path, so a change to it reaches production behaviour only through one declared seam |
| **Blast radius** | The callers, layers and stored state a change can reach, counted in named call sites rather than assumed to be small |

Depth is measured as leverage, not as a ratio of implementation lines to
interface lines, which would reward padding.

## Leaf nodes and blast radius

Where a change lands decides its blast radius more than how the code is written.
A change placed in a leaf reaches production through one seam a test can cross, so it can be reviewed, reverted and run beside the old path without a branch or worktree per attempt.
Leaves are found by placing the work, not by inserting an abstraction over production code.
An abstraction that exists only to make a slice look isolated has one adapter, which this vocabulary already treats as a hypothetical seam.
When a change cannot land as a leaf, name what makes the blast radius unavoidable instead of wrapping it.

A feature gate is a runtime switch, not a leaf.
It earns its place when both states are real, something flips it, and the off state stops the work in every layer rather than hiding one.

## Dependency direction

The [package gate](../../lib/tools/package_gate.py) checks the pushed and prospective merge trees against their bases.
Run `python3 -B lib/tools/coupling.py --packages --budget suite-budget.toml` to check the current package graph.
The production graph and shipped internal graphs have falling ceilings under `[nccd_packages]`, with 1.0 as the target.
Report cycles separately even when the score is low.
The folder graph from `coupling.py --against <base>` is diagnostic.
A fixture that mentions a path can change that graph without adding a runtime dependency.
Folder NCCD divides CCD (each folder plus every folder it reaches, summed over folders) by the CCD of a balanced binary tree of the same size.
Under 1.0 is flatter than that tree, and reaching it takes a shape rather than a series of cuts: one base, every other folder a leaf that reads only the base, and no folder but the test tree and the checkout root reading everything.
At 29 folders that shape scores 83 and 0.70, or 111 and 0.94 once `.` reads all too; a tangled tree of the same size scores 461 and 3.90.
The base is a package with an interface, not a bucket for whatever two folders happen to share: a helper library that many folders read and that reads back into them is what this measure is for.
Tests may read anything; shipped code reads no test tree, because a fixture a shipped script needs belongs in the folder that ships it.

## Chapter bundles

A tool packet over roughly 1,000 lines is authored as facet chapters under `<packet>_src/` and bundled by `lib/tools/coupling_bundle.py` into the single file its consumers copy alone.
The header chapter owns the shebang, docstring, imports and shared constants.
Later chapters own one facet each, the entry chapter comes last, and chapters are concatenation fragments in one namespace, never imported standalone.
The bundler refuses a top-level name two chapters define, and a pre-commit bundle-check entry for the packet's preset runs with the other bundle checks, so a chapter edit without regeneration fails the commit.
Bundling is deferred where no second consumer of the chapters exists yet; `push_gate.py` stays single-file until one appears.

A packet may instead be authored as real modules under `<packet>_pkg/` importing each other explicitly, as `edit_check` is in `lib/tools/edit_check_pkg/`.
The modules are the source of truth and the packet a build artifact regenerated in the same change, so edits in two different modules land as separate commits with no packet conflict: the second rebases by regenerating, not by hand-merging the packet.
The bundler strips the imports the packet's shared namespace makes redundant, refuses an intra-package import no earlier module defines, and records the approach and its limits at the code in `lib/tools/coupling_bundle.py`.
A module imports standalone with the tools directory on `sys.path`; running a module file directly fails its relative imports, so copy-alone use stays the packet.
Sibling harness-first standards live with their owners: config-only repo paths and gate evidence in `ARCHITECTURE.md`, staged hook targets in `HOOK_PRINCIPLES.md`.

## Why it matters for agents

Deep modules produce fewer structure-sensitive tests: when behaviour hides
behind a small interface, tests written at that interface exercise behaviour,
not file layout, so they survive refactors. Shallow modules push detail into
the interface, and tests written there couple to structure and break on
reformatting. Locality (a change ripples a short distance) and leverage (a
caller gets a lot from a small interface) are good for codebases and good for
agents working in them.

## Core principles

- **One owner per behavior.** Entry points for the same action call its shared operation; keep intentional differences explicit.
  Look for the rule in existing operations, schemas and contracts before implementing it again.
  Judge each decision separately, even inside a shared helper.
  If a requirement changes, which consumers would be wrong unless they followed it?
  Give that decision one owner. Identical code or output alone establishes no shared requirement.
  If callers can legitimately diverge, keep similar steps local unless a shared interface hides meaningful complexity.
  Compare what a maintainer must read, change and verify for the next likely edit.
  A helper that needs a flag per caller often makes independent changes harder.
- **Depth is a property of the interface, not the implementation.** A deep
  module can be built from small swappable parts, as long as they stay out of
  the interface.
- **The deletion test.** Imagine deleting the module. If complexity vanishes,
  it was a pass-through. If complexity reappears across N callers, it earned
  its keep.
- **The interface is the test surface.** Callers and tests cross the same
  seam. Wanting to test past the interface means the module is the wrong shape.
- **One adapter means a hypothetical seam, two adapters means a real one.**
  Introduce a seam only when something actually varies across it, typically
  production plus test.
