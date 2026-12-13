# Adoption: coupling advice in a foreign repo

This page is the setup and evidence record for running the coupling advisory in a repository that is not this one.
The proof behind it is `tests/tools/adoption_proof_test.py`, which builds a minimal foreign repo in a scratch directory and runs every command below there.
The source repository remains the second exercised repo through its own advisory tests and the landed narrowing sculpt it records.

## Setup

Replace `<dotfiles>` in the copy command with wherever your copy of the source file lives.
The copy is one file because `coupling.py` imports only the Python standard library and no sibling module, which is also why the work template installs it singly.

```bash
cp <dotfiles>/lib/tools/coupling.py tools/coupling.py
```

Commit `tools/coupling.py` in the adopting repo so every contributor runs the same bytes.
In the proof fixture the vendored file was committed and tracked, and the only advisory finding was the intended cycle, so the copy itself added no finding.
A copy kept outside the repo also runs, but then teammates can drift onto different versions without any record of it.

## Required dependencies

You need `python3` (3.10 or newer, for `sys.stdlib_module_names`) and `git` on PATH.
You need no pip packages, no pre-commit, no Docker, no budget file and no test-impact records for the advisory commands below.
The proof ran with a scratch HOME, an emptied environment with no PYTHONPATH and no source checkout on PATH, and no hooks installed in the fixture repo.
The fixture repo was created with an empty git template, so no machine guard hooks were present to run or to refuse anything.

## Commands

Read the coverage line first, because it bounds every finding that follows.

```bash
python3 -B tools/coupling.py --advisory
python3 -B tools/coupling.py --advisory --json
```

Use the JSON form when another tool consumes the finding, since it carries the same evidence as structured fields.

```bash
python3 -B tools/coupling.py app shared
python3 -B tools/coupling.py
```

The two-folder form lists the exact reads behind one folder link, and the plain form prints the repo-wide measure with the cheapest cuts.
The proof used both to measure its sculpt before and after, under the same commands.

## Cold, partial and offline behavior

Cold means no cache, records or hooks are required before the first run.
The proof asserted that the advisory created no coupling cache, no local records directory and nothing under the scratch HOME.
That cache belongs to the gated `--against` comparison in the source repo, not to the advisory.
Offline means the tool reads tracked files with local `git` calls only, and the proof needed no network and no Docker.

Partial is always the stated coverage status, even when a run looks clean.
The readers resolve Python imports and spelled paths, JavaScript and TypeScript strings and bare words, shell, Lua, PowerShell, and the JSON, TOML and YAML files that name paths as data.
They do not resolve a path built at run time, a file reached through an installed link, a glob under a one-word directory, or prose.
An unsupported input is named in `coverage.unsupported_files` rather than passed over in silence.
In the proof the tracked Rust file `native/engine.rs` was exactly that named file, and its claimed read of `app/main.py` was not resolved.
No findings therefore means no cycle was found in the reads this tool resolved, not that the checkout is clean.

## Diagnostics versus findings

If the command exits nonzero, stop and read stderr.
Outside a checkout the proof observed exit 2 and no JSON.
Run it again from the repository root before reasoning about findings.

A finding is only a cycle group: folders that reach one another, each edge with a source file and line, a consequence, and a next step.
The advisory exits 0 even when it reports a cycle, because it is advice rather than a gate.
Diagnostics are everything around the finding: the coverage line and unsupported list, the plain measure with its cuts, and the two-folder listings.
Diagnostics can show a risk that is not a finding.
In the proof, the ownerless root `state.py` was read by both `app` and `shared`, visible in the listings, but no advisory finding named it because it closes no cycle.
Leave `state.py` in place.
The reads show two callers but cannot establish which one owns writes or the cache lifetime.
Trace updates and resets before proposing a move.

## The sculpt the proof measured

The fixture's broad import was `from shared import billing, legacy, store, tax` in `app/main.py`, although `main` used only `billing` and `store`.
Before the sculpt, the `app` to `shared` listing named all four file edges and the plain report weighed that folder link at 4 reads.
Narrowing the import to the two used names removed the `legacy` and `shared/tax.py` edges and dropped the link weight to 2, under the same two commands.
The subprocess smoke test ran the app as a module and checked that it printed `6` before and after the change.
The advisory cycle persisted because `shared/billing.py` still reads `app/config.py`.
Reverting the commit restored every file byte for byte and the same smoke test passed again.

In Dotfiles, commit `c7e7930f` narrowed adapter imports in `harness/apply.py`.
In a disposable checkout of its parent, a Devin-only check loaded all five adapters.
Applying only the import change reduced that to Devin alone.
The same 142 harness tests and 32 subtests passed on each side, and reversing the patch restored the original Git tree.

## Packaging and update ownership

The supported choice is a vendored copy committed in the adopting repo, updated only by copying the single file again and re-running the commands above.
The evidence for that choice is what the proof actually exercised: one stdlib-only file copied alone ran correctly with no source checkout on PATH or PYTHONPATH, a scratch HOME, and no hooks, records or network.
An absolute path into a source checkout would have reintroduced exactly the checkout coupling the proof removed, and would break for any contributor without that checkout.
The template route that installs this tool singly into a gate directory serves template-derived repos, and the proof's copy is the same single-file move under a plainer name.
No update pain appeared at copy time in the fixture, because the copy was made fresh and byte-compared against the source file in the same test.
The pain that a long-lived vendored copy carries is staleness: nothing fetches a newer reader, so an old copy keeps reporting partial coverage without announcing that its readers are aging.
Guard against that pain the way the proof did, by byte-comparing the vendored file against the upstream file in a test of your own, and re-copying deliberately when the comparison changes.
