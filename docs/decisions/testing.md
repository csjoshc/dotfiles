---
tags: [decisions, tests, ci]
---
# Decisions: tests and CI

## DRY-003 - No hosted CI (2026-11-02 / 2026-11-07)

GitHub Actions stopped on 2026-11-04 (billing account not renewed); earlier Mac runners sat queued 15 min and were cancelled twice.

**Decision:** `tests/run.sh --strict` is the gate, run locally.
Off Linux, WSL and Windows suites run in a throwaway Ubuntu container replacing hosted jobs.
Push gate refuses non-main branch pushes until `.agent-local/logs` holds a finished `--strict` log.
Superseded: the push gate takes a `--changed` or `--fast` log and `--strict` runs on request ([DRY-025](#dry-025---the-full-run-is-on-request-pushes-gate-on-the-changed-scope-or-the-fast-tier-2026-11-15)).

Rejected: `act` (incomplete), Canonical WSL rootfs (plain `ubuntu:24.04` ran everything).

Mac bootstrap applies every harness part on each run.
WSL and native Windows still use opt-in flags.

## DRY-004 - Test suite budgeted in process starts, with `--fast` gate (2026-11-04)

A full run hit ~1,370 process starts (~7 ms each).
A pytest fast tier went from ~45 s to 15 s; total gate settled at ~26 s.
Spawn throughput stops scaling past 8 workers.

**Decision:** `--fast` skips slow/e2e tiers under 30 s for the edit loop.
`@pytest.mark.slow` marks tests needing real git hooks, tmux/mux servers, or wall-clock timeouts (>1 s).
Each worker beyond 8 only slowed every test.

Rejected: deleting tests (cost was process starts); more workers (no gain past 8); mocking scripts away (the scripts are what these tests run).

## DRY-005 - Push gate budgets separate from strict (2026-11-08)

Over 10 runs: 8 of 10 ended `(over budget only)` at a cost of 4 min per push.
3 flaked on Herdr/tmux anyway from Chrome + Docker VM load.
Ignoring the gate's budget checks paid no ROI.

**Decision:** `--strict` runs suites concurrently (like every other mode).
`--budgets` was the separate serialized run for test changes or slow suites.
Superseded: wall-clock budgets and `--budgets` were deleted, and load-dependent tests carry the `timing` marker instead (2026-11-09).

Rejected: budgets on CPU time / per-suite (less certain payoff than removing from push path); concurrent pre-commit hooks (6 s → 3 s at best, not worth complexity).

## DRY-019 - No task runner (just, make) beside `tests/run.sh` and `dt` (2026-11-09)

The question was whether `just` or `make` would tidy the test, lint and git-script steps.
The commands in daily use are `tests/run.sh` (its modes), `pre-commit run -a`, `uv run pytest -q -p no:xdist <file>`, `dt`, `git tidy` and `longrun.sh`.
Each already has one owner and one home: the `AGENTS.md` Tests section, `docs/dt.md`, and the `--help` usage of `tests/run.sh`.
Commands such as `tests/run.sh --strict` and `git tidy` are repeated as prose mentions across several docs.
A runner would not remove those mentions, and recipes would only add a second list.

**Decision:** not adopted; no `justfile`.
A recipe is a command string, so every recipe is a second spelling of an entry point that agents and hooks call by path.
Those spellings drift unless a test pins them, and then the test is upkeep for a front door nobody needed.
This repo already refused a wrapper CLI for the same reason (DRY-010).
The unused `brew "just"` line was removed from the Brewfile with this decision.

Strongest case for: a named recipe like `just strict` would replace the `longrun.sh start strict --serial strict:2 -- tests/run.sh --strict` incantation with one word, `just --list` is one discoverable menu, and `just` was already in the Brewfile and unused.
It loses because discovery is served by `tests/run.sh --help` and `dt --help`, and agents read `AGENTS.md` first anyway.
Reopen if a multi-flag command line such as the `longrun.sh start strict --serial strict:2 -- tests/run.sh --strict` incantation is copied verbatim into three docs, or agents repeatedly mistype it.

Rejected: a thin `justfile` of calls to existing scripts (a second front door, a drift test to maintain); `make` (file-target model does not fit, and a `.PHONY` list is the same menu with worse syntax); status quo plus a `just` list in the docs (same duplication).

*See also: [decisions index](../decisions.md)*

## DRY-023 - Pushes gate on the changed scope, not always the full suite (2026-11-09)

The pre-push hook demanded a finished `tests/run.sh --strict` log for every branch push, however small the change.
A push whose changed paths `tests/scope.py` maps to a subset of groups now may show a finished `tests/run.sh --changed=origin/main` log instead.

**Decision:** a path in `everything` or one no group covers still needs `--strict`, which runs once per PR.
Superseded: that fallback is `--fast` ([DRY-025](#dry-025---the-full-run-is-on-request-pushes-gate-on-the-changed-scope-or-the-fast-tier-2026-11-15)).
A missing, wrong-tree, running or failing log is refused with the exact command to run, and main-branch rules are unchanged.
Known limits: the gate reads `tests/suites.toml` from the working tree, not the pushed sha, and a selected suite that skipped for a missing prerequisite passes under `--changed`.
The suites map is the folder seam today (deep modules, simple interfaces, mocks at the folder interface); enforcing it is a follow-up.

Rejected: trusting `--changed` for every push (an unmapped path would ship untested).

## DRY-025 - The full run is on request; pushes gate on the changed scope or the fast tier (2026-11-15)

Superseded: the map and `--changed` are gone; a push passes with no stale test-impact unit, or on a `--fast` or `--strict` log ([DRY-031](#dry-031---the-hand-written-test-map-and---changed-are-gone-2026-11-15)).

With today's map applied to the 58 merges since 2026-11-10, 25 touched a path that needed `--strict`.
18 of those only edited the map (`tests/suites.d/*` or `tests/suites.toml`), which adding a test file requires.
A passing `--strict` run took 165 to 172 s and needs Docker; `--fast` took 51 s on the same machine and needs none.
5 of the 7 `--strict` logs still on disk exited non-zero.

**Decision:** a push whose paths map to a subset of groups still needs a `--changed=origin/main` log, which keeps the slow tests of those groups.
A path in `everything`, one no group covers, or a push git cannot scope needs `tests/run.sh --fast`: every group, without the slow and e2e tiers and the container suites.
`tests/suites.d/*` moved from `everything` to the `repo` group: a files table only picks which of its own group's test files a path runs, and `tests/repo/suites_map_test.py` fails a test file that names a path its entry leaves out.
A `--fast` log in which a suite skipped for a missing prerequisite does not count, since `--strict` no longer backs it up on every push.
`tests/run.sh --strict` runs at most once per PR, before the merge, and only when the user asks for it.
Cost accepted: for a change the map sends to every group, the slow and e2e tiers and the wsl and windows suites run only in that requested run.
A files-table edit that drops a read `tests/repo/reads.py` cannot see (a run-time path, Lua, PowerShell) is no longer caught by the push that makes it.

The `windows` group now covers only what its suite reads where `tests/run.sh` can run it (Linux, or the container).
A trace of every file syscall of the container run read `bootstrap.ps1`, `git/gitconfig` and the obsidian and vscode files outside its own folders.
It only checked that 43 sources named by `tests/terminal`'s catalog exist, which the `terminal` group checks natively.
The tests that read `wezterm/`, `wsl/`, `utils/lib` and `harness/managed.json` need native Windows and run by hand there.
`tests/container/windows_reads_test.py` repeats the read trace in the full run and fails a read that does not select the suite.

Replayed over the same 58 merges, by default before and after:

| Per push | Before | After |
|---|---|---|
| Full run, every tier and both containers | 25 | 0 |
| `--fast`, every group without the slow tier | 0 | 13 |
| Needs a Docker engine | 48 | 29 |
| Runs the windows suite | 37 | 3 |
| Runs the whole wezterm suite | 41 | 17 |
| Tracked paths whose change runs the windows suite | 152 | 69 |

Not done: the `wsl` suite still runs whole.
A per-file read trace showed 36 of its 38 test files read a median of 9 tracked files, while `test_layers.py` copies the checkout and `test_config.py` reads 522; the run is 25 to 30 s, so a files table would save little.
The `wezterm` group still covers every `wsl/` path: its Lua builds helper paths at run time and the suite runs natively on macOS, where this trace cannot run.

Rejected:
- pytest-testmon for selection: in a probe it recorded `av/avlib/*.py` for an in-process test and only the test file for `tests/git/ref_hook_test.py`, which runs `bin/guard/protect-refs.sh`. It cannot see shell, Lua, PowerShell or a script run as a subprocess, and the 533 `pure` tests it can see already run in about 8 s.
- A warning when the last full run is old: the user chose on request only.

## DRY-026 - Folder coupling is measured as NCCD, with no stored baseline (2026-11-15)

The target shape for the top-level folders is a tree: no cycle, two or three children per folder, and tests that need only their folder and what it reads.
`tests/seams.toml` held each folder's interface as a hand-kept list, and its reader saw Python and shell paths spelled from `$REPO`: 130 cross-folder reads.

**Decision:** the measure is Lakos's NCCD (Large-Scale C++ Software Design, 1996), with a top-level folder as the component.
`lib/tools/coupling.py` computes it on each run from the reads it finds, and nothing is stored: a PR that moves a dependency between folders states CCD and NCCD on `main` and on its branch.
Its reader takes one rule to every language: a read is a path the code anchors (a whole string or word, or a path after a variable, a separator or `..`), and a path in a sentence, a comment or a docstring is a mention.
It reads Python, shell, Lua, PowerShell, JavaScript and TypeScript, and the JSON, TOML, YAML and tmux files that name paths as data, so a path moved from code into a registry file still counts.

| On `main` at this change | Reads | Links | CCD | NCCD | Folders in a cycle |
|---|---|---|---|---|---|
| The reader behind `tests/seams.toml` | 130 | 56 | 226 | 2.32 | 10 |
| `coupling.py` | 294 | 82 | 357 | 3.67 | 14 |

Both rows count all 25 top-level folders; a balanced binary tree of 25 has CCD 97.
The 14 folders are one cycle, and the cheapest way out of it moves 27 reads behind 14 links, for CCD 171 and NCCD 1.76.
`utils` has 20 direct children and seven folders read it: it is both the installer that links the other folders and the helper library they load.

`tests/seams.toml` and its test are retired; under the new reader the list would have needed 77 more lines.
In their place a change is judged against the commit it starts from, so there is no list.
`lib/tools/coupling.py --staged`, the `coupling` pre-commit hook, fails a change that puts two folders on a loop they were not on: a new link where the folder read already reaches the reader. A reason on that line, `link-ok: <reason>`, lets it through.
A new link between two folders of one existing loop only warns, so a move that shortens a loop is not refused; the 14 folders of today's cycle can still gain links among themselves.
`lib/tools/edit_check.py` reports both after each edit when the root pyproject sets `coupling = true` under `[tool.edit_check]`, with two more warnings: a link that leaves a folder reading more than three others, and the first read of a file from outside its folder along a link that exists.
Cost accepted: a read along a link that exists is no longer held to a declared interface; the interface line is advice, and it shows at write time only.
The reader and the measure sit beside `lib/tools/edit_check.py`, the hook that runs on every edit in any repo; they read only what git tracks in the checkout they run in, and run nothing from it.
Not seen by the reader: a path built at run time, a file reached through the link `bootstrap.sh` installs (`~/.local/bin/...`), and a glob under a one-word dir (`wsl/*.py`).
A variable that holds a pack directory reads as the checkout (`utils/lib/packs.sh`, `$dir/git/gitconfig.local.example`).

Inside a folder (2026-11-15): the check took a folder as one node, so a loop between two files of one folder passed it. One import from `av/avlib/core.py` to `server.py` put seven modules on a loop, and the commit hook said nothing.
The loop rule now runs one level down as well, with a folder's source files as the components: a change that makes a file read one which already reaches it fails the commit hook and the push check, and the edit hook reports it.
A loop that has not grown is left alone: a link added inside it, or a file renamed on it.
Only loops are judged there. `coupling.py <folder>` prints the same measure for the files of one folder and lists each file that reads more than three others, with no warning for those.
For this the reader resolves a Python import to a file: the module beside the source, else the one file in the checkout of that name, alone or with its package (`from avlib import core`). The folder measure did not move (CCD 350, NCCD 3.42).
Replayed over the last 150 first-parent commits of `main`: 126 changed a source file and 3 would have been refused, each one building the only loop inside a folder there is today, seven files of `utils/`.
Not seen between files of one folder: a Lua `require`, and a shell file sourced by its bare name (`. "$here/lib.sh"`).

Test reads (2026-11-15): the reader left tests out as sources, on the grounds that no code depends on a test — but the measure's own definition is what a test of each folder brings along, so the exclusion under-counted it.
A test is a source like any other: its reads count toward CCD and NCCD, a staged or pushed change to a test file is judged like shipped code, and a loop a test closes fails the gates the same way.
On `main` the measure rose from CCD 350, NCCD 3.42 to CCD 387, NCCD 3.78: `tests` joined the cycle as a source (bringing `work_template` with it), and most folders gained links.
The `--against` baseline is measured with the pushed tree's reader, so the change of ruler is no rise on either side; only a branch's own new links are judged.

Rejected:
- A stored ratchet of wide links (`tests/radius.toml`, built for [DRY-025](#dry-025---the-full-run-is-on-request-pushes-gate-on-the-changed-scope-or-the-fast-tier-2026-11-15) and dropped): a third hand-kept list, and it measured the test map, not the code.
- A check command named in a repo's `[tool.edit_check]`: the hook runs in every repo an agent edits, so a cloned repo's config would run code there.
- Counting every path a string names, as the test map does: 15 of the 111 cross-folder paths spelled in Python strings sat in messages and generated text.

## DRY-027 - Tests are selected by what they read, recorded when they pass (2026-11-15)

`tests/run.sh --changed` picks tests from a hand-kept map (`tests/suites.toml`, `tests/suites.d/`).
Replayed over the 43 merges since 2026-11-10, the folder moves of [DRY-026](#dry-026---folder-coupling-is-measured-as-nccd-with-no-stored-baseline-2026-11-15) changed nothing it selects.
A static graph cannot replace the map: followed file by file, an edit to `zsh/paste-rejoin.zsh` reaches 136 of 425 test files, because the link table and `bootstrap.sh` name every file.
What a test reads when it runs is small: a median of 12 tracked files per pytest file, 40 at the 90th percentile.

**Decision:** `lib/tools/impact.py` (`test-impact`) runs each unit in a private clone of the checkout with every access time set back, and records the files and directories whose time moved, with their git blob ids.
A unit is skipped while a passing record's inputs are all unchanged.
A unit's inputs can only grow through a change to an input it has, and that change reruns it.
A unit may depend on a file it never opens, so a removed or renamed file reruns every unit; a unit that reads git's index depends on the list of file names.
`test-impact.toml` makes each pytest file a unit, with `dt lint` and the iterm2, wezterm, wsl and windows suites; the container suites trace inside the container (`tests/container/traced.sh`).
The push gate lets a commit through when no unit is stale for it (`test-impact stale --tree`), and keeps the log rule as the other way through.
A pre-push hook runs `coupling.py --against origin/main`: it prints CCD and NCCD on both sides and fails a new loop, or a rise in NCCD with a new link that gives no reason.
The tool reads no code and knows no language, so any repo with a `test-impact.toml` can use it; `utils/lib/links.sh` links it and `coupling` into `~/.local/bin`.
Porting it to another repo needs no `.gitignore` for the tool — every record lives under `.git/test-impact/` — but the workflow's `.agent-local/` (run logs) and `.worktrees/` (linked checkouts) do; here `.agent-local/` comes from the user's global gitignore, which CI and other machines do not share.

Measured on this machine (M4 Max), on the tree of this change:

| | |
|---|---|
| Units | 145: 140 pytest files, `dt lint`, 4 suites |
| First run, recording everything (pytest files and `dt lint`, 4 at a time) | 147 s |
| Run with nothing changed | 0.13 s |
| Units a one-file change reruns | 8.7 on average, median 7 |
| Replay of the 43 merges, pytest units: units rerun | median 23 of 141; 7 merges rerun all |
| Replay, estimated wall time | median 23 s; 24 merges under 30 s, 28 under 60 s |
| 24 source files emptied in two batches, every unit run | 87 units failed, none outside the stale set |

Cost accepted: the files that rerun more than half the units are `conftest.py`, `pyproject.toml`, `uv.lock`, `tests/caller_env.txt`, `tests/shared_tree.py` and `tests/conftest.py`.
The `wsl` suite is one unit that copies the checkout (`wsl/tests/test_layers.py`), so it is stale on every change, takes about 60 s and needs Docker.
Each unit pays 0.15 s or more for the access times to settle, and pytest starts once per file, so a run of everything is slower than `--fast` (35 s).
Not seen: tool versions, the network and the clock; the full `tests/run.sh --strict` on request stays for those.
Access times must move on the filesystem; the tool checks at the start and stops when they do not.

Not done: `tests/suites.toml`, `tests/suites.d/`, `tests/scope.py`, their tests and `tests/run.sh --changed` stay until the new rule has been in use; removing them is the next change.
The wsl suite is not split into per-file units.

Rejected:
- Selecting from the static reads of `coupling.py`: too wide, as above, and blind to paths built at run time.
- pytest-testmon: Python only, and blind to a script run as a subprocess ([DRY-025](#dry-025---the-full-run-is-on-request-pushes-gate-on-the-changed-scope-or-the-fast-tier-2026-11-15)).
- A file-system tracer (`fs_usage`, `dtruss`, `strace`): needs root on macOS.

## DRY-028 - A unit's record is proved by scrambling what it does not list (2026-11-15)

[DRY-027](#dry-027---tests-are-selected-by-what-they-read-recorded-when-they-pass-2026-11-15) takes a unit's inputs from the access times in its clone.
Nothing checked that a record was complete beyond 24 emptied files, and a record that lacks an input keeps its unit skipped when that input changes.
`test-impact prove` now checks every record, and its first run found three kinds of read that left no trace:

- A cache left in the clone. A test that starts Python with an environment of its own wrote `__pycache__` into the clone, and the next unit's import was answered from it: `tests/bootstrap/secrets_cli_test.py` had no record of `bin/secrets_advice.py`.
- A second container. The wezterm suite's bridge section runs in one, and only the wsl and windows units reported what a container read; no unit listed `tests/container/Dockerfile`.
- A skip. A suite that skips for a missing app or engine exits 0, so its unit was recorded as passed.

Two more made records wide, not short.
A test that copies the checkout read every file (`tests/bootstrap/conftest.py`, `wsl/tests/test_layers.py`), so three units were stale on any change.
On macOS a file that was written, renamed into place or mapped into memory has its access time moved again up to a second later, which gave units git's index and stray files as inputs.

**Decision:** `test-impact prove` runs each unit in a clone where every file its record does not list holds text no test can use, committed, so a copy or an archive taken from git holds it too; the unit must pass and read none of them.
The clone's HEAD holds every file, uncommitted ones included, and `$TEST_IMPACT_ROOT` names the clone to the unit.
A test that works in a copy takes it from git (`copy_checkout()`, which reads no file), marks it once it is set up, and tells what was read in it before it goes; a file the test wrote there counts as read.
`tests/container/run.sh` traces every run on the clone and tells what was read in the container and what the image is built from; `tests/container/traced.sh` is gone.
What a unit leaves in its clone is removed before the next unit, ignored files too, except what `keep` names (`.venv`).
A unit starts 1.25 s after a file in its clone was last written or git's index last read (macOS only), and the tool calls no git command between units.
Records are kept per way of tracing: the trace's version, `[env]` and `keep` are part of their key, so a record an older trace made is never read.
The suites run under `--strict`, and the slowest unit starts first.

Measured on this machine (M4 Max) under load from other sessions (load average 6 to 18 on 16 cores); the estimates use one table of seconds per unit, so they differ only in what is stale:

| | Before | After |
|---|---|---|
| `prove`, 146 units | 5 unproved once the check existed | 146 proved |
| Inputs of `tests/bootstrap/layers_test.py` | 1,247 | 52 |
| Inputs of the `windows` unit | 84, with the list of file names | 95, without it |
| One-file edit, estimated over every file: median | 23 s | 21 s |
| One-file edit: files that need no Docker | 0 of 1,034 | 229 of 1,033 |
| One-file edit: files under 5 s | 0 | 192 |
| Replay of the last 60 merges, estimated: median, mean | 89 s, 108 s | 62 s, 91 s |
| Replay: merges that need Docker | 60 | 56 |
| An edit to `docs/dt.md`, timed | 27 s or more (the `wsl` unit) | 4.6 s |
| An edit to `av/avlib/pages.py`, timed | 30 s | 23 s |

Cost accepted: each run waits 1.25 s once on macOS, and `prove` takes as long as a run of everything (285 s here).
The `wsl` unit still reads 687 of 1,033 files (`test_config.py` runs `bootstrap-wsl.sh` over `skills/`, `test_shell.py` copies nine folders, one test parses every Python file), so most changes rerun it; the wezterm suite is one 60 s unit that a new file anywhere reruns, because one section starts a shell whose prompt asks git for the status.
Splitting both into units per test file is the next change.
Not proved: a dependency on a file's existence alone, which is why a removed or renamed file still reruns every unit.

Rejected:
- Putting a file's access time back after copying it: with xdist in the wsl suite, that erases a read another worker made in between.
- A copy made of hard links, so a read in the copy shows on the file: a write in the copy would land in the checkout.
- Counting the two extra variables as caller state (`tests/caller_env.txt`): the sandbox fixture needs `TEST_IMPACT_ROOT` to tell the clone from a repository a test made, so `tests/repo/caller_env_test.py` lists it as no location of the caller's.

## DRY-029 - Each test file of the iterm2 and wezterm suites is a unit (2026-11-15)

The wezterm suite was one unit of about 60 s with 336 inputs, every directory among them, so 32 of the last 48 merges that remove no file reran it whole.
Its sections do not share inputs: the tmux frontend test is over half of its time and reads 41 files.
One section started tmux sessions in the checkout, where a shell's prompt asks git for the status; that alone made the unit depend on the name of every file.

**Decision:** `wezterm/tests/run.sh` and a new `iterm2/tests/run.sh` (the sections `tests/suites/iterm2.sh` held) take one test file and run that file's section alone.
`test-impact.toml` makes a unit of each file that matches the suites' test names, with the runner as its command, so the runner stays the one place that says how a file runs.
A file no section runs fails its unit, so a new test file cannot pass by not running; a section that skips for a missing app fails under `WEZTERM_TEST_STRICT=1`.
The tmux frontend test runs from a temp directory.
With no argument both runners run every section, in the same order as before.

Measured as in [DRY-028](#dry-028---a-units-record-is-proved-by-scrambling-what-it-does-not-list-2026-11-15), against the tree of that change:

| | Before | After |
|---|---|---|
| Units | 152 | 174 |
| Most inputs of one wezterm unit | 336, with every directory | 44 |
| One-file edit, estimated over every file: 90th percentile | 60 s | 25 s |
| One-file edit: mean | 23 s | 18.5 s |
| Replay of the last 60 merges, estimated: median, mean | 62 s, 91 s | 45 s, 79 s |
| Replay: merges under 30 s | 14 | 20 |

Cost accepted: each unit pays the runner's start (`reap.sh`, a temp directory), under 0.2 s.
The median one-file edit stays at 21 s, because the `wsl` unit reads two thirds of the files; it is the next change.

## DRY-030 - The wsl suite's checks are units inside the wsl unit (2026-11-15)

The `wsl` unit read 692 of 1,046 files, so an edit to two files in three reran the whole suite in the container: about 20 s, and the median cost of any one-file edit.
Its 48 checks do not share those inputs: three of them read 120 files or more (`test_config.py` 528, `test_shell.py` 213, `dt_platform_test.py` 181), and the median check reads 9.
A unit per check on the host would start one container each, one at a time through the container gate.

**Decision:** a unit can run units of its own where it runs.
A `[[unit]]` with `inside = "wsl"` is not run here; the `wsl` unit's command runs `test-impact run --inside wsl` in its clone, natively on Linux or in the container.
That run keeps its records in the store of the run that started it (`$TEST_IMPACT_STORE`, which `tests/container/run.sh` mounts), reruns only its stale units in clones of its own, and tells the outer run every input of all of them, so the `wsl` unit is stale exactly when a check is.
`prove` reaches them the same way (`$TEST_IMPACT_PROVE`).
`wsl/tests/run.sh` takes one test file, or `--syntax`, and runs that check alone; started in a unit's clone with neither, it hands over to that run.
`wsl/tests/run.sh --list` prints the suite's files, and `tests/repo/runner_test.py` fails when `test-impact.toml`'s globs miss one.
Run by hand, or by `tests/run.sh --wsl`, the suite runs whole with xdist as before.

Two tests were wrong in ways one unit hid.
`wsl/tests/test_quick_select.py` failed alone: it relied on a path another test file added.
`wsl/tests/test_helper_executables.py` takes helpers from git's index, so no file was read and `prove` failed it; it now reads what it takes.

Measured as in [DRY-029](#dry-029---each-test-file-of-the-iterm2-and-wezterm-suites-is-a-unit-2026-11-15), against the tree of that change; a stale `wsl` unit is counted as 4 s for the container and its clones plus its stale checks, 2 s when none is stale:

| | Before | After |
|---|---|---|
| The `wsl` unit with nothing stale inside, timed | 20 s | 2 s |
| An edit to `wsl/tests/test_shell.py`, timed | 20 s | 13 s |
| `prove` of the `wsl` unit: checks proved | 1, the suite | 48 |
| One-file edit, estimated over every file: median, mean | 21 s, 18.5 s | 14 s, 14.6 s |
| One-file edit: files under 15 s | 249 of 1,046 | 839 |
| Replay of the last 60 merges, estimated: median, mean | 45 s, 79 s | 43 s, 77 s |

Cost accepted: a whole run of the checks takes about 40 s this way, against 23 s for the suite with xdist, since each check starts pytest; `tests/run.sh --wsl` keeps the fast way.
The container still starts for 71% of files, because `test_config.py` runs `bootstrap-wsl.sh` over all of `skills/` and `test_program_clone_lease.py` parses every Python file; narrowing those two tests is a change to the tests, not to the tool.
The records directory is mounted writable into the container.
The windows suite is still one unit of 35 s, stale in 9 of the last 49 merges.

Rejected:
- A unit per check on the host: 48 container starts, one at a time.
- Tracing each check inside one pytest run: imports are cached per process, so the second file's reads would be missing.

## DRY-031 - The hand-written test map and `--changed` are gone (2026-11-15)

[DRY-027](#dry-027---tests-are-selected-by-what-they-read-recorded-when-they-pass-2026-11-15) left `tests/suites.toml`, `tests/suites.d/` and `tests/run.sh --changed` in place until selection by what a test reads had been in use, so the push gate had two ways through and every new test file needed a map entry.
With the suites split into units ([DRY-029](#dry-029---each-test-file-of-the-iterm2-and-wezterm-suites-is-a-unit-2026-11-15), [DRY-030](#dry-030---the-wsl-suites-checks-are-units-inside-the-wsl-unit-2026-11-15)), `test-impact run` was faster than `--changed` on each of seven one-line edits timed back to back, from 4.5 s against 18 s to 17 s against 66 s.

**Decision:** the map goes: `tests/suites.toml`, `tests/suites.d/`, `tests/repo/suites_map_test.py`, `tests/repo/reads.py` and `tests/container/windows_reads_test.py`.
`tests/run.sh` has no `--changed` and no `--e2e`; it runs every suite, with `--fast` or `--strict`.
The push gate passes a commit with no stale test-impact unit, or one with a `--fast` or `--strict` log for its tree; the `--changed` log rule is gone.
`tests/scope.py` stays as 40 lines, because `skills/todo/scripts/todo.py` asks it which tests a ticket's `Files` must name: it now answers from test-impact's records (`test-impact readers PATH...`), and leaves out a test that reads over 100 files, which is a check on the whole repo.
Superseded: `todo.py` no longer asks it; it reads the feature's `test-impact.toml` through `impact.readers` directly, with the same leave-out over 100 tracked files, and `tests/scope.py` stays as the human CLI (2026-12-05).

The change removes 1,921 lines and adds 193; 828 of the removed lines are the map itself.

Cost accepted: `scope.py` answers from the last passing run, so a test file that has never passed is not named.
A ticket's builder who ran `--changed=<Base>` now runs `test-impact run`, which judges the checkout against every record and not against one base commit.
The e2e tier runs only in `tests/run.sh` without `--fast`; `--changed --e2e` was the one narrow way to run it.

## DRY-032 - The windows suite's checks are units inside the windows unit (2026-11-15)

The `windows` unit ran the whole suite in the container for any input change: about 35 s, and stale in 9 of the last 49 merges when [DRY-030](#dry-030---the-wsl-suites-checks-are-units-inside-the-wsl-unit-2026-11-15) measured it.
Its 14 checks (the PowerShell syntax gate, eight files of `windows/tests`, five of `tests/terminal/unit`) do not share those inputs.

**Decision:** `windows/tests/run.ps1` takes one test file, or `-Syntax`, and runs that check alone; `-List` prints the suite's files, and `tests/repo/runner_test.py` fails when `test-impact.toml`'s globs miss one.
Started in a unit's clone with none, it hands over to `test-impact run --inside windows`, exactly as `wsl/tests/run.sh` does for `wsl`.
The checks that need native Windows (`dt_platform_test.py`, the `-AllFrontends` files, `obsidian_acceptance.ps1`) have no unit: the suite's container is Linux, and the wsl suite already covers `dt_platform_test.py` there.

Measured on this change's tree: the `windows` unit with every check stale ran in 18 s, and with none stale in 3.6 s; `test-impact prove` on the unit proved all 14 checks in 15 s.

Cost accepted: each check starts its own `python -m unittest`, so a whole run of the checks is slower than the suite's two discover runs; `tests/run.sh --windows` keeps the fast way.

## DRY-033 - A removed file reruns its readers and its directory's listers, not every unit (2026-11-15)

[DRY-027](#dry-027---tests-are-selected-by-what-they-read-recorded-when-they-pass-2026-11-15) reran every unit when a file was removed or renamed, because a unit may depend on a file it never opened and a stat moves no access time, so no record could rule the dependence out.
11 of the last 60 merges held a removal, and each paid for a run of everything.

**Decision:** a removal reruns the units that recorded the file and the ones that recorded a directory whose list of names it was in.
A `dir/` input already hashes the names in the directory, so those units are stale on their inputs alone; `changed()` looks up the names that are gone only to print `file (removed)` as the reason for a unit already stale.
A directory removed whole reaches the units that read it, a file under it, or the list of names it was in.
A unit that read neither cannot miss the file: a stat was its only invisible channel, and the full run stays the backstop for it.

Measured on this machine, with every unit recorded: deleting `utils/tools/dt.py` made 16 of 174 units stale, deleting `wezterm/tests/logic_test.lua` made 19; under the old rule each made all 174.

Cost accepted: a dependence on existence alone (`stat`, which moves no access time) is no longer chased and waits for `tests/run.sh`.
On macOS execve() of a file moves its directory's access time, so a directory that holds a script a unit runs (`wezterm/tests/`, `wsl/tests/`, `iterm2/tests/`, `wsl/`) is an input of it whether the unit listed it or only ran the script — the two cannot be told apart at the access-time level — and a removal under such a directory still reruns that unit, as the `logic_test.lua` row shows.

## DRY-034 - Biome and Oxlint are not adopted for the push syntax check (2026-11-20)

The question was whether Biome, or the narrower Oxlint, checks JavaScript, JSON and JSONC better or faster than `utils/tools/syntax_check.py`.
That checker starts Node once per `.js` and `.mjs` file, parsing each as an ES module, and strips comments and trailing commas from every `.json` file before `json.loads`.
It does not check `.ts`, `.cjs` or `.jsonc`, and it leaves out `skills/` and `obsidian/plugins/`.
The trial ran Biome 2.6.7 and Oxlint 1.93.0 read-only through `npx`, with their cache outside the tracked tree and nothing installed.

Measured on an M4 Max with Node 24.22.2 while other agents held the load average between 18 and 83.
Each cell is the median of 14 runs in two rounds, with the fastest and slowest run.
The changed set is 3 JavaScript and 2 JSON files; the full tree is the checker's own scope, 15 JavaScript and 58 JSON files.

| Run | Changed set | Full tree |
|---|---|---|
| Current checker | 176 ms (146 to 214) | 725 ms (556 to 1,028), 21 runs |
| Biome, native binary | 20 ms (13 to 106) | 30 ms (23 to 119) |
| Biome through `npx`, package cached | 859 ms (501 to 7,280) | 696 ms (578 to 1,040) |
| Current checker, JavaScript files only | 173 ms (143 to 247) | 635 ms (579 to 771) |
| Oxlint, JavaScript files only | 61 ms (41 to 100) | 54 ms (50 to 85) |
| Oxlint through `npx`, package cached | 670 ms (490 to 773) | 993 ms (610 to 3,271) |

Cold, five runs each: `npx` with an empty npm cache took 7.5 s (5.8 to 9.2) for Biome and 10.1 s (8.4 to 12.3) for Oxlint, download and unpack included.
The first run of a freshly copied Biome binary, which is what an install or upgrade leaves, took 1.2 s (0.9 to 1.5).
The current checker's first run of the session took 568 ms, inside its warm range; the file cache could not be emptied, so it has no true cold figure.
The checker over every language took 2.1 s (1.4 to 6.2) with PowerShell and YAML skipped, so JavaScript and JSON are about a third of a full-tree run, and a push hands the hook only the changed files.
In an Ubuntu 24.04 arm64 container on the same machine, with Node 24.22.3, `npx` installed both tools and the full tree took 627 ms (583 to 752) for the current checker, 79 ms (71 to 87) for Biome and 63 ms (59 to 68) for Oxlint on the JavaScript files, five runs each.

Verdicts on fixtures, each tool parsing only, one file per run:

| Fixture | Current | Biome | Oxlint |
|---|---|---|---|
| Malformed JavaScript (`const = 1;`, unclosed block) | fail | fail | fail |
| ES module in `.js` and `.mjs`, top-level `await`, shebang | pass | pass | pass |
| CommonJS with `require` and `module.exports`, in `.js` | pass | pass | pass |
| `let` declared twice | fail | pass | fail |
| Invalid regular expression | fail | pass | fail |
| CommonJS with a top-level `return`, in `.js` | fail | fail | pass |
| The same file as `.cjs` | not checked | fail | pass |
| `import` in a `.cjs` file | not checked | fail | fail |
| VS Code JSONC as `vscode/settings.json` | pass | fail | not checked |
| The same content under `.vscode/`, or as `.jsonc` | pass, `.jsonc` not checked | pass | not checked |
| Malformed JSON (missing comma, unclosed, single quotes) | fail | fail | not checked |
| Comment or trailing comma in a plain `.json` | pass | fail | not checked |
| TypeScript, valid and malformed | not checked | pass and fail | pass and fail |
| YAML, valid and malformed | pass and fail with PyYAML, skipped without | pass and fail | not checked |

The rest of this paragraph was read off the tools' output during the trial and not saved to a log.
On the tracked tree Biome rejected `vscode/settings.json` and `vscode/keybindings.json` until two command-line flags allowed comments and trailing commas in every JSON file, which is the current checker's leniency again, and it did not process `av/acp/package-lock.json`.
With its default lint rules on, Biome failed the redeclared `let` on a rule against redeclaring; the saved verdicts show that failure and the pass on the regular expression, not the rule.
Both tools parsed all 13 tracked `.ts` files and the 5 JavaScript files under `skills/`, and Biome parsed the 8 tracked YAML files.
The Biome binary for macOS arm64 was 85 MB.

**Decision:** keep the current checker; neither tool is installed.
The saving is 0.16 s on a changed-path push and 0.7 s on a full-tree run, and only for a native binary: through `npx` both tools are slower than the current checker on the changed set and no faster on the full tree.
Biome parsing alone is the weaker JavaScript check here (two misses that Node catches).
It accepts this repo's VS Code settings only with the two flags, which are lenient on every JSON file as today, or with a config file that is lenient under `vscode/` alone (not tried); the scoped form would make Biome stricter than today on plain `.json`.
On the JavaScript fixtures the checker checks, Oxlint gives the same verdict on all but one: a top-level `return` in a `.js` file, which it accepts and the checker fails.
It checks no JSON, so it would run beside the Python checker, not replace it, and its npm package is a Node wrapper.
Either tool is one more thing to install and keep at one version on three platforms: a Brewfile line on macOS, and on WSL and native Ubuntu a new upstream tool in `linux/lib/packages.sh` for x86_64 and arm64, or an npm install.
npm lists nine stable Biome versions and six of Oxlint in the 31 days before the trial, so an unpinned Homebrew copy and a pinned Linux copy drift apart.
The runtime tests also reach the shipped JavaScript: `test-impact readers` names, for each of the 15 checked files, at least one test unit beyond the seven that read the whole tree, and the ones spot-checked start Node.
That is a second net, not a gate: for `linux/wsl/claude-status/hooks/register.js` those units are all in the wsl suite, which `tests/run.sh --fast` leaves out.

Strongest case for: TypeScript.
Nothing parses the 13 `.ts` files today: `node --check` on Node 24.22.2 does not strip types and rejected 10 of them.
It loses for now because no TypeScript syntax error has been recorded reaching a machine.
Reopen if one does, with two candidates.
Oxlint, as an optional tool the checker skips when it is missing, like `luac` and `pwsh`, is the narrow new tool.
Node's own `module.stripTypeScriptTypes` needs no new tool: in a spot check on Node 24.22.2 it parsed all 13 tracked `.ts` files and rejected both malformed TypeScript fixtures, but it is experimental and its strip-only mode also rejected the valid `enum` fixture.
Reopen for Biome if the repo wants a JavaScript formatter or linter, since the config file then pays for more than parsing.
Reopen on latency only after the Node checks run in a thread pool, which needs no new tool.
That experiment took 324 ms (294 to 350) for the full tree against 888 ms for the loop measured in the same minutes.
It is not adopted in this change either: it was timed on the full tree alone, and a push hands the hook a handful of files, where the loop takes 176 ms and the gain was not measured.

Cost accepted: `.ts` stays unchecked, a comment or trailing comma in a plain `.json` file still passes, and the hook's own Python has no PyYAML, so YAML is skipped on a push.
`.cjs` and `.jsonc` stay unchecked too, which costs nothing today: the tree tracks no file of either kind.

Rejected: Biome with its lint rules on (a second linter with its own config, to win back one of the two parse verdicts); either tool through `npx` in the hook (slower than today, and a download on a cold cache).

## One browser driver: agent-browser (2026-11-24)

The repo drove a real browser two ways: the `browser` skill uses the `agent-browser` CLI (`BOM.md`), as do the av board, doc-editing and riddle browser tests in review, while `tests/av/browser_test.py` and `tests/av/controls_test.py` run on Playwright and its own Chromium headless shell.
Two drivers means two installs, two sets of quirks, and a choice to make each time a test is written.

**Decision:** `agent-browser` is the browser driver for this repo; no new test uses Playwright.
`tests/av/browser_test.py` and the controls test stay on Playwright until a change next touches them, and that change moves them over.

Cost accepted: Playwright and its headless shell stay in `pyproject.toml` and `BOM.md` until those two files move.
Rejected: migrating every Playwright test now (a large change with no defect behind it).

## The NCCD floor is accepted; no hub concept (2026-11-24)

[DRY-026](#dry-026---folder-coupling-is-measured-as-nccd-with-no-stored-baseline-2026-11-15) names a tree as the target shape, and folder NCCD has sat at about 3.5 to 3.9 since (3.42 to 3.78 in its records, 3.90 on `main` at this change).
A designated-hub concept in `lib/tools/coupling.py`, folders whose incoming reads the measure leaves out, would lower the number without changing a single dependency.

**Decision:** accept today's NCCD as the floor; `coupling.py` gets no hub concept.
The ratchet is unchanged: the push check still fails a new loop, and a rise in NCCD that comes with a new link carrying no `link-ok:` reason.
Lowering NCCD stays welcome when a change removes a real dependency; no change is made only to move the number.

Rejected: a list of hub folders left out of the measure (complexity for a number, not for a defect).

## DRY-035 - The suite has a ceiling enforced like a linter (2026-12-02)

6,413 pytest cases in 398 files became 398 cases in one change, and 3,475 test functions were commented out rather than deleted.
Nothing stopped the suite from growing back: a coding agent adds a test per edge case cheaply, and review, runtime and refactor cost all scale with the count.

**Decision:** `suite-budget.toml` holds the ceilings: collected cases (2,231 at adoption, the gate's own 15 cases included), cases in one file (50, with seven named exceptions at their current counts), commented-out tests (3,448, may only shrink), and `tests/run.sh --fast` wall time (90 s hard ceiling, 30 s target on a quiet M4 Max).
`skills/tdd/scripts/tdd.py` (`tdd`) enforces it: `tdd budget` collects the suites and checks the counts, `tdd fast` does that and then runs the fast tier under the time ceiling, and a `suite-budget` pre-push hook runs the count check.
A ceiling is raised in the change that says why, and lowered as cleanups land; the gate prints the values to lower.
The disabled count is the anti-cheat: a suite may not fit the budget by commenting a test out instead of deleting or fixing it.
The counts come from the same two pytest collection runs `tests/run.sh` makes, so a file's number is the number its suite runs.

Patterns taken from production practice: ArchUnit's fitness functions for AI-generated code (one executable rule, a ceiling near today's number, narrow documented exceptions), Shopify's test budget (a time bound CI enforces), test-ratchet (disabled tests may not grow), and Fowler's tests as data (add inputs to one table instead of copying a test).

https://www.archunit.net/blog/fitness-functions-for-ai-generated-code
http://shopify.engineering/test-budget-time-constrained-ci-feedback
https://github.com/marketplace/actions/test-ratchet
https://martinfowler.com/articles/tests-as-data.html

Rejected: a wall-clock check on the push path (DRY-005 showed it flakes under load; only `tdd fast` enforces seconds, and the push hook checks counts); a stored count for all 445 test files (a second list to drift, so only files over the per-file cap are named); a coverage ratchet (coverage rewards more tests, the pressure this reverses); mutation testing in the gate (it finds weak tests but is too slow to block a push here).

## The 500-case goal is retired; the ceiling ratchets instead (2026-12-03)

The suite cut began as an emergency measure with a target of 500 collected cases.
The ceiling from [DRY-035](#dry-035---the-suite-has-a-ceiling-enforced-like-a-linter-2026-12-02) has held since, so growth is already arrested; what remained was the number itself.

**Measured on 2026-12-03:** 1,976 cases in 446 files.
1,105 of them (56%) are single-case functions: one test per behaviour, with no table to flatten.
23 functions hold more than 10 cases and 347 between them; 7 files hold more than 50 cases and 796 between them.
`tests/` and `harness/` are already 462 cases across roughly 400 files, about one case per file.

**The arithmetic:** flattening the 23 tables to 10 rows saves 117 cases, bringing the 7 large files to 50 saves 446, and the two overlap, which lands near 1,400.
Reaching 500 would leave `skills/` with 38 of its 1,514 cases, so the number was never a cleanup target: it is a statement that skill unit tests are replaced by journeys, which contradicts the unit-per-push tier the same effort asked for.

**Decision:** retire the 500-case total as a goal.
A ceiling may only fall, so the suite cannot regrow; the per-file cap and the disabled-count anti-cheat stay as the rules that stop new sprawl.
A case is deleted when it reaches no branch another case reaches, when the behaviour it pins is gone, or when a journey test already covers it, and the deletion says which; no change deletes cases to reach a count.
The per-function cap is retired too: a table-driven test is one function with many cases, the shape DRY-035 rewards, so a cap per function would undo it.

**Installed:** `dt hooks` now runs this gate on a WSL push through its pre-push dispatcher, and leaves the branch guard with Git for Windows.
Before that install this checkout had the `suite-budget` hook declared in `.pre-commit-config.yaml` and not wired to a push, because a plain `pre-commit install --hook-type pre-push` keeps an earlier hook as `pre-push.legacy` and never runs it.

Rejected: a ratchet to 500 (about 750 behaviours retired for a number); a per-function cap (fights the table shape); judging the cut by lines removed (the same deletions in different files move that number).

## The case ceilings are retired; the fast tier keeps a time ceiling (2026-12-03)

The total and per-file case ceilings stayed after the 500-case goal was retired, and restoring parked coverage hit them: 15 pull requests needed `max_cases` 1,988 to 2,732 and three new per-file exceptions, in the same entry that says a ceiling may only fall.

**Decision:** `suite-budget.toml` keeps no case count.
The suite is bounded by time instead: `tests/run.sh --fast --all`, the whole fast tier, must finish in 60 s on every machine but the board, and in 300 s on the Pi 400's four Cortex-A72 cores.
`tdd fast` enforces the ceiling for the host it runs on (`on_board()` reads the board's model or CPU), and `tdd budget` only counts commented-out tests, which may still only fall.
The count is a grep over the tree, not two pytest collection runs, so the `suite-budget` pre-push hook no longer imports every test module.

Two repo tests that cost 20 s of the bootstrap run's 51 s move to the `slow` tier: the coupling scan over every tracked file, and the timing-marker collection in pytest children.
`--durations=30` names the next ones when a run drifts over the ceiling.

Cost accepted: a file may grow a large table without the gate objecting; the seconds it adds to the whole fast tier are what fails, and coverage is argued in review rather than by a count.

Rejected: raising `max_cases` per restore (argues with coverage that has caught real regressions, and the raised number then only ratchets down); deriving a case ceiling from the time budget (a second number to keep in step with each machine); keeping collection in `tdd budget` to report counts nobody gates on (about 25 s on every push).

## The fast gate is the change's units, and the only evidence a push takes (2026-12-03)

`tests/run.sh --fast` ran every suite's fast tier whatever had changed, while the push gate asked a different
question: whether every test-impact unit the commit touched had passed. Two answers to one question, and the
whole-tree log could pass a push the units never proved, or demand 43 s of suites a change could not reach.

**Decision:** `tests/run.sh --fast` runs the test-impact units this checkout's change reaches, and the push
gate accepts no log in their place. One set of records decides what runs and what a push needs, so the scoped
run and the gate cannot disagree. The boundaries are the units themselves: every test file is one, a unit's
inputs are the files its last passing run read, and a suite whose tests are `e2e` is no unit because no push
may run a browser journey.

`tests/run.sh --fast --all` keeps the whole fast tier, and `tdd fast` measures that against the time ceiling:
the worst case an edit can wait on is the whole tier, while a scoped run costs what its change reaches.

The board UI smoke log stays for a commit that changes `av/web/src/`: those journeys are `e2e`, so no unit
covers them, and the client is the one surface only a browser test proves.

Rejected: keeping the fast log as a second path (ambiguity about which evidence a push needed, and two
definitions of "the tests this change reaches"); scoping the suites by path (suites are coarser than units, so
a wsl change would still run the Mac suites); a static map from paths to tests (a second list to keep in step
with the units, which record their own inputs).

## The disabled count has no blind spot, and its ceiling may not rise (2026-12-04)

`tdd budget` counted `tests/**/*.py` and `skills/**/*.py`, and git's pathspec `**/` requires a directory, so a test file sitting directly in `tests/` was never read.
Ten parked cases hid there in `tests/terminal_bindings_test.py`: the gate read 3,015 while the tree held 3,025.
The same number could be raised by the change that raised the count, which is what #872 did when it commented out three superseded tests and set the ceiling to 3,015.

**Decision:** the gate counts `tests/*.py` and `skills/*.py` as well, and it compares the ceiling with the same count on `origin/main`: a ceiling above the base count fails, so a change may lower it as cases go live or away, never raise it.
`suite-budget.toml` moves to the true count, 3,025, in the same change, and the increase is a measurement correction rather than a policy rise.
A checkout with no `origin/main` counts no base and checks only the working tree, so an offline clone still runs the gate.

The parked-test program ends at `max_disabled_cases = 0`; this entry makes the number the gate reports the number the tree holds, and closes the two ways a change could hide a case.

Rejected: keeping the recursive glob and naming the direct files one by one (a second list to keep in step with the tree); comparing against the base ceiling rather than the base count (a raised ceiling then justifies the next one).

## DRY-036 - A listing reruns its unit only when the record depended on the listing (2026-12-07)

A `dir/` input was recorded for every directory a unit merely listed, imports included, and a `:names` input for any index read, so adding one file to `utils/tools/` reran 118 units and to `lib/` reran 456, almost all of them having opened none of what changed.
Simulated on held records at `7326266d` with the audit method, the coverage rule below drops those probes to 39 units for `utils/tools/` and 21 for `lib/`.

**Decision:** a listing input is sensitive only when the unit depended on its listing, judged per changed entry against the record's kept names snapshot.
Listing-shaped means the unit opened nothing under that listing, opened the changed entry itself, opened every entry in it, or opened every file of the changed entry's suffix group at record time.
A suffix group counts only at 2 or more files at record time, so a singleton suffix such as the one `.txt` file in `lib/` does not keep hundreds of units blanket-sensitive, and sensitivity scopes to additions or removals of that suffix.
Opened files map to their immediate entry first, so a subdir entry counts as covered when any file under it was opened, and a changed immediate file is judged by its immediate suffix group.
A changed subdir entry is also judged by the files changed beneath it, with suffix groups reckoned recursively under the directory over the subtrees the unit entered for that suffix, subtrees it never entered for that suffix excluded per suffix.
`:names` is the root case of the same rule, with whole paths as entries and repo-wide suffix groups.
A record whose snapshot is gone stays sensitive, so an old record is never read as independent of a listing it may have asserted over.
Hub counts now use each unit's newest record (`records[0]`, the basis `radius` already uses) as the canonical basis, replacing held-record vintage, which swung counts by -40 to +19 at an unchanged tree, while staleness itself still uses held records.
**Ruling (2026-12-10):** that newest-record basis is the one basis for every reader count, display and cap alike, and the proposed union-for-caps/newest-for-display split is rescinded.
A cap therefore never undercounts the newest evidence (every unit whose newest record reads the file is counted) and never resurrects a reader a newer record narrowed away, though an older kept record still reads it.
The counts report and the push gate's cap refusal judge the same `reader_counts` output, so the two cannot disagree on the same records.
A cap refusal now names the delta readers against the base instead of the alphabetical tail of the reader list.
Conftest-chain files (`lib/platform/*.sh`, `utils/tools/dt*.py`) are classified, not caps, because tests/repo units read them through the conftest/dt import chain, so each new tests/repo unit adds a reader by construction and no narrowing of that unit can remove it.
No cap entry is raised in this workstream: the only cap changes are the ten conversions (5 `lib/platform/*.sh` + 5 `utils/tools/dt*.py`) to classified at their canonical counts, each reasoned in-entry.
Classified recounts move only with dated in-entry reasons, and directory-reader (`dirs`) ceilings start classified at their canonical counts.

Rejected: whole-directory coverage only (a pattern-finder test that opens every `.lua` file but not every directory name would lose a new `.lua` file); counting a suffix group of one (the singleton refutation above); raising caps to absorb vintage swing (that bakes measurement noise in as policy); a union over kept records for caps only, with newest for display (a narrowed reader would count toward its cap until the wide record aged out of the kept window, so display and cap would disagree on the same records, and the cap would refuse on reads the newest evidence says are gone).

## DRY-037 - A merge batch is validated as one branch and merged by the owner (2026-12-07)

Merging a stack of pull requests one at a time made every later pull pay for the earlier one's push gate, and an agent that merged them itself acted where only the owner may.
The managed merge already checks one candidate under a lock, but it has no view of the batch a stack becomes.

**Decision:** `dt merge-queue plan` orders the open pulls bottom-up by stack, builds one integration branch in a scratch worktree, merges each with `--no-ff`, and validates the final tree once: coupling against the base, the scoped `test-impact` run, and `--strict` only on an owner-authorized run.
A mechanical conflict, where the two sides changed disjoint lines, is kept only when a plain line merge of both has no markers; a semantic one aborts that pull, records its files and reason, and the next pull is tried.
A pull stacked on one that was left out or aborted is aborted too, because its head carries the other pull's commits.
The batch's coupling measures are reconciled against the ceilings at its base: a lowered measure gets one commit dropping exactly those ceilings, and a measure above its ceiling fails the plan with the folder and pulls named; no ceiling is ever raised.
The plan prints the ordered `gh pr merge --merge <n>` commands and runs none: validating a batch is the agent's work, merging it is the owner's.
A pull left out of the batch (draft, or filtered by number) is recorded with its reason rather than silently dropped.

Rejected: letting the planner merge the batch (an agent merge needs the owner's "merge #N" in that turn); resolving every conflict by taking both (a conflict on the same lines would land two incompatible versions); validating each pull on its own branch (the batch's tree is what the base will hold).

## Line-level staleness, derived hubs, and counts over wall-clock (2026-12-09)

A unit that reads a hub file reran for any change to that file, including lines it never executed, and the hub budget stored reader counts every branch had to rewrite.
The record now also carries the executed lines of the tracked code files it read, as merged ranges beside the inputs it already held.
Pytest units collect them under coverage and vitest units from their coverage report; shell, PowerShell and container units keep the file-level rule, as does any file with no line set.

**Decision:** a change that touches only unexecuted lines of a file does not stale its readers, and one that touches an executed line does.
A pure insertion into a file with executed lines still stales, because it may sit between executed lines and change what they do.
A new, deleted, mode-changed, unparseable or non-code file keeps the whole-file rule, and a file absent from the coverage data gets no line set rather than an empty one.
Kept records are read as a union, since one run's lines are a lower bound on what a unit reaches.
Over-selection is the safe error throughout: a skipped line is the one mistake the rule cannot make, so ranges merge, ambiguous diffs stale, and only an empty affected set proves a change unreachable.
For JS, a statement contributes every line it spans, a taken branch its outcome's lines, and a called function its declaration line.
A `node --check` verdict that cannot be had - no node, a syntax error, or JSX/TSX syntax it does not accept - keeps the whole-file rule instead of guessing that the file parses.
The 740-case property test states the soundness invariant directly: a verdict that holds implies no executed line changed and no insertion reached a file with executed lines.
Replay over past merges is reported in counts, not seconds: whole-file selected a median 308.5 units per pull and line-level 273, with the method and its limits beside the numbers (`tests/tools/REPLAY.md`).

Coverage lines come from coverage's public route: the clone's own interpreter runs `coverage combine` and `coverage json`, which merges parallel data with coverage's own logic and includes branch runs.
If that route is unavailable, fails, or produces unreadable data, no line set is recorded and the conservative whole-file rule applies. The collector does not read coverage's private storage format.

Hub budget entries now carry policy only - path, kind, cap ceiling, reason and split plan - and counts and dispositions are derived from the records at gate time.
A classified entry documents a shared file and stores no count, so two branches adding a reader edit no line in the budget file.
An unlisted file past the limit is a derived hub, named by its measured category, and is refused only when it crossed the limit since the base.
Grandfathering takes either signal: the base counts, or listing in the base tree's budget.
Each alone is fragile - a record restart evicts base-vintage counts, while the base listing lives in git history and survives restarts - and after the deriving change merges, healthy base counts carry the grandfather again.

Gate evidence is deterministic counts - units selected, files read, process starts, reader counts - never a wall-clock baseline, because the host is never idle and those numbers measure the machine rather than the rule.
Wall-clock survives only where it belongs: a ceiling the fast tier must fit on its own host, a deadline that may only fail a run, and tests that depend on load marked `timing` and left out of a unit's verdict.

Rejected: a module-level staleness rule (import-time lines are executed by every importer, so coverage already covers them); storing counts in the budget file (every branch rewrites the same lines and loses merges to them); a single grandfather signal (either one alone breaks on a record restart); the sqlite reader as the primary route (it refuses the branch data the public route reports correctly); and reporting replay savings in seconds (not reproducible on the next machine).

**Superseded in part (2026-12-11):** the line-level decision above is retired.
Replay over the newest 20 merges including #1126's slices (#1183-#1189) measured the line arm avoiding 5 of 5753 whole-file selections (0.1%, median 0 per PR, largest single-PR saving 3 unit runs), with no demonstrated hotspot to narrow it to.
The judge, the executed-line records and the coverage capture behind them were deleted; staleness is whole-file plus listing sensitivity, and old records' line maps are ignored.
The hub-budget and counts-over-wall-clock decisions in this section stand.

## Records travel, work is budgeted, and preflight refuses early (2026-12-10)

The record store is per-machine state: a fresh checkout or a second host starts cold and pays full runs to repopulate it, staleness smearing made container launchers rerun everything for an unrelated listing change, and a down Docker or cold dependency cache surfaced mid-run as unit failures indistinguishable from real ones.

**Decision:** records archive and restore through the Store interface (`test-impact archive` / `restore`): only `records/` and `names/` move, under per-record locks, with an external fingerprint manifest (host, interpreter, image, stamp inputs, trace) verified before an atomic swap, so a foreign or stale store is refused rather than trusted.
Staleness verdicts carry a work budget beside the seconds ceilings: `test-impact work` reports units, covered, cold, stale, smeared and stale-by-input as one JSON line, and `suite-budget.toml` caps stale units, smeared units (zero - a stamp-smeared unit is a recorder defect, fixed with a fixture case, never accepted noise) and the covered fraction, judged by the suite-budget hook after the push gate's catch-up.
Container launchers ignore listing inputs in their own record (inside-unit staleness already propagates to them), which is what stopped the smearing.
A run refuses before executing any unit when its preconditions are down: preflight probes Docker only for launchers in a config that declares `[preflight] docker_image`, and the uv cache only when a wanted command runs uv with its lockfiles in the tree, each problem naming its remedy.
While Docker is measurably down the push gate may excuse a stale launcher through an exact, dated `missing_prereq` entry, disclosed on stderr; the launcher's own changed inputs still refuse by name, and a direct run still exits at preflight.
Batch jobs cap at eight files per process and the worker pool at `max_processes`, so one directory's stale files spread across slots instead of serializing in one long process.
`impact.py` and `coupling.py` are bundled packets generated from chapter fragments under `lib/tools/impact_src/` and `lib/tools/coupling_src/`, with record keys and schema frozen across the split (proven by differential runs), so the tools other repos copy stay single files while the chapters stay reviewable.

Rejected: trusting an archived store on fingerprint match alone (the per-file digests are verified at staging, and a store changed mid-restore refuses); a seconds-only budget (the work counts are the deterministic half of the same judgement); probing Docker for every launcher by derivation (a nested-suite launcher with no container image needs no engine, and probing refused its runs wherever the Docker context was hidden); and excusing a down Docker by skipping the launchers silently (the excusal is probe-bound, entry-bound, dated and disclosed).

## Benchmark: the gate against affected package suites (2026-12-14)

One benchmark session on macOS, 8 cores and 16 GB, sharing the host with other agent sessions, so the 1-minute load moved between 9.6 and 67 across samples and is recorded with each one.
The revision is `706c4f15`, the same tree for every sample.
This is measurement only: no gate, tool or test code changed.

**Method.**
Two workloads, each a change to one file.
A workload's affected units are the units whose last passing run read that file, minus the container launcher and the units inside it (no Docker engine was started).
Gate cold is `test-impact run --all` over those units: every unit executes, which is the shipped cache-disabled control (there is no environment switch for it).
Gate warm is `test-impact run` over the same units, where a hit executes nothing.
Plain is the same test files in one process, `pytest -n 4` or one Vitest start, matching the gate's four jobs.
Package is the whole owning test directory in one plain run.
Every sample records load before and after; the table gives the median and, at n=2 or 3, the range.

| Workload | Units | Gate cold | Gate warm | Plain, same files | Plain, whole package |
| --- | ---: | ---: | ---: | ---: | ---: |
| Change `lib/tools/longrun_retention.py` (pytest) | 22 runnable of 25 | 236.9 s (n=2, 233.3-240.6) | 2.5 s (n=3, 1.6-3.5) | 89.8 s (n=3, 82.8-92.3) | 127.0 s (n=2, 117.4-136.5) |
| Change `av/web/src/riddle/Menu.jsx` (Vitest subset) | 6 of 30 runnable | 9.9 s (n=2, 8.7-11.2) | 1.0 s (n=3, 0.97-1.08) | 1.9 s (n=3, 1.7-2.0) | 8.3 s (n=2, 7.3-9.2) |

A full `test-impact stale` scan over all 629 units took 1.72 s (n=3, 1.71-1.72).

- A cold gate run is slower than running the same files directly: 2.6x on the pytest workload and 5.2x on the Vitest one.
  This is the per-unit process start plus the clone and trace overhead, and it matches the earlier runner measurements.
- A warm gate run is cheap: 1.0 to 3.5 s, close to the 1.7 s scan (the run also probes `uv`).
  The gate only pays off across pushes that skip work; one push that runs everything costs more than a plain run.
- In both workloads the affected set is not smaller than the owning package suite:
  the pytest change selected 22 units (8 in `tests/tools`, 13 in `tests/repo`, 1 in `tests/av`, 3 container units excluded) against 25 files in `tests/tools`;
  the Vitest change selected 30 runnable units (6 Vitest, 11 `tests/av`, 12 `tests/repo`, 1 `linux/tests`) against 24 riddle component files.
  Shared wide readers (`tests/repo` whole-tree checks, `conftest.py`) dominate these selections, so package granularity would have been competitive here.
- For the component runtime, one Vitest start over all 24 riddle files (7.3 to 9.2 s) was cheaper than the gate running 6 of them cold (8.7 to 11.2 s).
- Residual disk: one checkout's slot cohort held 828 MB at `jobs = 4` (four clones, each with its own `.venv`).
  The shared store held 366 MB of records (2150 files), 12 MB of name lists and 99 MB of logs.

**Cache identity.**
After a warm run, appending a line to `tests/tools/longrun_retention_test.py` made exactly that unit stale and the next run executed it.
A deliberately failing test left the unit stale and the following run executed it again instead of trusting the older passing record.
Reverting the file restored the hit (`test-impact stale` printed nothing).

**Non-claims.**
Absolute seconds are not reproducible on a loaded shared host; only the same-session ratios are meaningful.
Peak RSS is not reported: xdist workers and unit children are separate processes that the timed parent does not account for.
Container launcher units were excluded, so the wsl and windows suites are unmeasured.
The Vitest workload measured its 6 component units, not the full 30-unit affected set.
One revision and two workloads: no end-to-end push was timed, and no missed-regression analysis was done.
An earlier plain sample used a pytest basetemp inside the checkout, which made `tests/tools/longrun_test.py::test_state_outside_a_repo_never_matches_another` fail because its temporary directory was a git directory; that sample is excluded and the three reruns with a basetemp outside the checkout passed.

### Close-out addendum (2026-12-14): keep the shipped gate, adopt no replacement

**Decision:** the shipped gate stays as it is, and no replacement by affected package suites is adopted.
This addendum is the close-out for issue #1196 under the owner decision of 2026-12-14.
That decision descoped the work to one benchmark session on one identical revision with representative packages, recording sample sizes, load, median and p95 and cache-disabled controls for the shipped gate against affected packages plus transitive dependents, to be expanded only if that session was inconclusive, with no replacement adopted on the paired replay alone.
The descoped session was run and reported in the section above (PR #1224, revision `706c4f15`, 2026-12-14).
The session recorded medians and ranges only (n=2 to 3), not p95, and it ran the whole owning directory packages rather than affected packages plus their transitive dependents, so those two required parts of the descoped session were not done and no waiver of them is recorded on issue #1196.
Closing on this record therefore needs an owner waiver or acceptance of the missing p95 and transitive-dependents parts, and it is not a claim that the full comparison matrix in the issue was measured.
This addendum changes no gate, tool, test or budget behaviour.
A future keep-versus-simplify decision is the repo owner's, and it is not revisited until a new identical-revision comparison including transitive dependents, p95 and missed-regression data is recorded as a superseding dated entry.

**Why no replacement is adopted.**
The numbers in the bullets below are from the PR #1224 session at revision `706c4f15` on 2026-12-14.
- A cold gate run was slower than a plain run of the same files, by 2.6x on the pytest workload and 5.2x on the Vitest workload in the #1224 session at `706c4f15`.
- A warm gate run was cheap (1.0 to 3.5 s across the two workloads on the loaded shared host, container units excluded), so the gate only pays off across pushes that skip work.
- In both workloads on the loaded shared host with container units excluded, the affected set was not smaller than the owning package suite, because shared wide readers dominated the selections.
- The cache identity controls passed: a changed file missed, a failing unit reran, and a revert restored the hit.
On that evidence a replacement by affected package suites has no demonstrated win to adopt, and the shipped gate has demonstrated cache identity.

**Blockers from #1224, rechecked at `4b1af736` on 2026-12-14.**
- `uv run pytest -q -p no:xdist tests/av/styles_test.py` reported 8 passed in 2.13 s.
  The failure named in #1224 (an undeclared `--rd-c` read in `av/web/src/riddle/page.jsx`) does not reproduce in that file on this run.
- `python3 -B lib/tools/coupling.py av` reported 289 files, 885 links, CCD 3117 and NCCD 1.50 for `av`.
  `suite-budget.toml` sets the `av` ceiling at 1.50, so the folder is at its ceiling and not over it.
  `python3 -B lib/tools/coupling.py --against origin/main --budget suite-budget.toml` exited 0 with CCD 185 -> 185 and NCCD 1.64 -> 1.64, unchanged at this revision.
  The over-ceiling state reported in #1224 (NCCD 1.54 against a 1.53 ceiling in that session) is not what these commands report now.

**Light confirmation at `4b1af736` on 2026-12-14 (no cold rerun).**
The host reported 8 cores and 16 GB, and `uptime` showed 6 users with 1-minute load between 9.54 and 10.45 across the confirmation samples.
`python3 -B lib/tools/impact.py stale` ran 3 times in 1.51 s, 1.66 s and 2.04 s (median 1.66 s, n=3).
`python3 -B lib/tools/impact.py stale --tree 4b1af736ef5fa83a0cd7e9b2cb474a9fe395f227` ran 3 times in 2.29 s, 1.69 s and 1.66 s (median 1.69 s, n=3).
Both scans reported the same verdict of 11 stale units at sample time in the shared record store, and `--full` named them as `tests/repo` checks.
`python3 -B lib/tools/impact.py work` reported 630 units, 630 covered, 0 cold, 11 stale and 0 smeared in one run.
A fresh worktree at this revision is therefore not a warm no-op, so no end-to-end push-gate run was made in this close-out because a gate run here would first have to clear those 11 stale units and would measure them rather than a no-op.
No cold benchmark was rerun in this close-out because the #1224 cold measurements at `706c4f15` already answer the cold question to the descoped extent.
Non-claim: these seconds are loaded-host samples from one session on 2026-12-14 and are not reproducible absolutes, and they are not evidence that scan time is unchanged since the scan reported for #1224 at `706c4f15` (line 670).

**Replay discrepancy, recorded unresolved.**
The paired replay recorded above in this file avoided 5 of 5753 whole-file selections, and the local replay recorded in issue #1196 avoided 213 of 6424 on the same 20-PR list.
Both replays map later records onto earlier changes by unit name, the record sets differ, line numbers can drift, unmatched units are excluded and several units can share a process, as recorded in issue #1196.
No original replay record set for either run was available to this close-out on 2026-12-14, so the discrepancy cannot be reconciled from the records present here.
Non-claim: historical equivalence of line-aware and whole-file selection is not claimed, in either direction.
Non-claim: neither replay measures elapsed time saved or regressions missed, so neither supports adopting or retiring a selector on savings grounds alone.
This close-out does not reopen the 2026-12-11 line-level retirement recorded above, and no replacement is adopted on the paired replay alone.

**Next-experiment items, dispositioned.**

| Item from issue #1196 | Disposition |
| --- | --- |
| Compare the current selector, whole-file plus listing selection and affected package suites on identical revisions, including narrow edits, shared dependencies, new and deleted files, and broad merges. | Done by the descoped session in part (PR #1224 at `706c4f15` compared the gate with a plain run of the same files and with the whole owning package on two single-file workloads, and the shipped selector is already whole-file plus listing since the 2026-12-11 retirement recorded above); affected packages plus transitive dependents were not run as that comparison, and the new/deleted-file, broad-merge and concurrent-worktree cases were not measured and are non-claims. |
| Record the exact input records, commit list, tool versions and machine conditions so the comparison can be repeated. | Done by the descoped session in part (PR #1224 at `706c4f15` records the revision, workloads, units, loads, sample sizes and method); tool versions and the original replay record sets are non-claims because they were not recorded there and were not available here on 2026-12-14. |
| Measure cold and warm runs, unchanged pushes and concurrent worktrees, reporting median and p95 time to first failure and completion including selection, slot preparation, queueing and gate checks. | Cold and warm done by the descoped session (PR #1224 at `706c4f15`, medians over n=2 to 3 with ranges) with scan timings re-taken in this close-out at `4b1af736`; p95 was required by the owner decision of 2026-12-14 but was not recorded, so it is required-but-not-done rather than descoped, and time to first failure, end-to-end push timing including gate checks and concurrent worktrees were not measured and are non-claims. |
| Check historical failures and controlled regressions against a broader reference suite, listing the failures each approach misses and separating flaky or environment-specific failures. | Descoped by the owner decision of 2026-12-14 and not done; the PR #1224 cache-identity controls at `706c4f15` (changed file misses, failing unit reruns, revert hits) are not a missed-regression analysis, and no claim is made about which regressions any approach would miss. |
| Measure peak disk use and space remaining after worktree cleanup, including slots and environments. | Residual disk done by the descoped session (per-checkout cohort at `jobs = 4`, PR #1224 at `706c4f15`, line 681); peak disk use, peak RSS and space reclaimed after cleanup were not measured and are non-claims. |
| Resolve the replay discrepancy and establish a reliable AV baseline before deciding what to retire, keeping the current gate in place during the comparison. | Keeping the gate done (no gate change in PR #1224 or in this close-out); the replay discrepancy is unresolved and recorded above as a non-claim; the two PR #1224 push blockers are verified fixed at `4b1af736` by the commands above, while a full reliable AV baseline run was not made in this close-out and remains a non-claim. |

Every item above is therefore done in part by the descoped session, recorded as a non-claim, or required-but-not-done, and none is silently dropped.
**Outcome:** the shipped gate stays and no replacement is adopted, but the Next-experiment list in issue #1196 is not exhausted until the repo owner waives or accepts the missing p95 and transitive-dependents parts recorded above.
