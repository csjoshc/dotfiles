# Test Craft Reference

## Contents

- FIRST principles and flaky tests
- Fast suites: process starts, long poles, timing, the order to fix a slow suite
- Suite gates and ratchets: count what the runner collects, tie a ceiling to a base, prove the refusal
- Gate map: deterministic hooks, hybrid measures, judgment homes for blast-radius and suite-gate rules
- Test smells, asserts per test
- Coverage and testability
- Mocks: test double taxonomy and drawbacks
- DAMP over DRY
- Integration and end-to-end tests
- Black-box test design techniques
- Test pyramid

## FIRST Principles

Unit tests should be:

- **Fast** — run in milliseconds; slow tests get skipped or run less often, defeating their purpose
- **Independent** — any test T1 followed by T2 must produce the same result as T2 then T1; tests must not share mutable global state
- **Repeatable** — same result every run; non-determinism (flaky tests) wastes time on false failures
- **Self-checking** — pass/fail without manual inspection of output files or logs
- **Timely** — written before or alongside the code, not deferred to end-of-sprint

### Flaky Tests

A test is flaky when it passes sometimes and fails other times without code changes. Common causes: thread races, `sleep`-based waits, real clocks, shared state between tests.
Under a parallel runner the filesystem and network are shared state too; the fix is isolation, not retries (see [What a good suite is](SKILL.md#what-a-good-suite-is)).

**Fix pattern**: if async behavior causes flakiness, extract the synchronous core into a separate function and test that instead.

```python
# FLAKY: sleeps waiting for async result
def test_pi_flaky():
    result = TaskResult()
    math.async_pi(10, result)
    time.sleep(1)  # may not be enough
    assert result.get() == 3.1415926535

# FIXED: test the sync core directly
def test_pi():
    assert math.sync_pi(10) == 3.1415926535
```

---

## Fast suites

For scripts and runners, wall time is process starts, not CPU work.
The old shell suite for `git tidy` ran 30 s wall for 17.6 s of CPU and started 1,200 processes; its replacement in `tests/git/` starts 44 and takes 2.8 s (https://github.com/csjoshc/dotfiles/pull/118).
At load 9-12 on 16 cores one start cost git 20-40 ms, python3 40-90 ms, ps 73 ms, lsof 100 ms, `bash -c` 22 ms and `sh -c` 30-47 ms.

- **Measure.** `/usr/bin/time -l` gives wall against user + sys; a wide gap means waiting on process starts or on one long test.
  A PATH shim per hot command counts its execs, but the counts are floors: they miss absolute paths, `sys.executable` and tests that set PATH themselves.
  Log one line per start: a shim that writes `$*` splits a multi-line `python3 -c` over many lines, which is how the installer tests read as about 100 Python starts each when they made 27 (iTerm2) and 38 (Warp), most inside the installers.
  An unset variable can fake a speed-up too: without `USER`, `iterm2/install.sh` died at once under `set -u`, and its test "ran" in 1.6 s instead of 7.4 s.
- **Count first.** `skills/tdd/scripts/spawn_profile.py` is a pytest plugin that prints the commands and tests that cost the most process time (usage in its docstring).
  The `dotfiles` suite ran about 1,370 starts at 54 ms each before it was fixed; the table named every fix below.
- **Know the machine's ceiling.** On an M4 Max a start cost about 7 ms, and spawns per second stopped growing at 4 workers (about 450 for `true`, 300 for `git`).
  Cap `-n auto` where more workers only slow each test: 8 here, since the skills suite took 5.1 s at 4 workers, 4.3 s at 8 and 4.7 s at 16.
- **Build a fixture once and copy it.** Six `git` starts per test built the same repo each time; one template per process, copied with `shutil.copytree` (ignore `*.lock`, which background `git maintenance` may hold), took `tests/dt` from 55 s to 33 s serial (`tests/dt/dtcase.py`).
  Session scope means once per xdist worker, so cases spread over 8 workers can build one costly fixture 8 times, and the wall then depends on which workers draw them.
  Build it under a file lock in the run's shared temp dir instead (`build_once` in `tests/shared_tree.py`, helpers there too): with the sandbox's repo copy built once per run, `tests/bootstrap` on 8 workers went from 48 s to 38 s.
  A tree a script ran in names itself in absolute links and config files, so a clone of it must rename those, or the clone points at the base.
  `tests/dt/real_repo_test.py` builds its checkout copy, `utils/lib/admin.sh fix-links` and `harness/apply.py` seed once per run the same way, and each worker clones it: at `-n 8` it went from 17.6-23.1 s to 10.7-12.3 s and sys CPU from 55 s to 16-19 s, at `-n 4` from 11.7-19.2 s to 10.9-11.5 s; serial it is unchanged (28 s, 63 processes), since one worker already built once.
  Six `--fix-links` cases now clone one bootstrapped home: the e2e bootstrap tier went from 55 `bootstrap.sh` runs and 114 s to 50 runs and 98 s serial.
- **Drive a CLI's `main()` in process.** A fresh interpreter per case was most of the time of 477 merge-gate tests: run `main()` with a cleared env, the cwd, stdin and stderr patched (`skills/hooks/test_merge_gate.py`, `DtCase.dt`): 50 s to 6 s.
  Keep a few real-process tests for the entry point, stdin and import cost, and run a mutant of the code under test to prove the in-process path still fails.
- **Start a Python test double without `site`.** A fake that needs only the stdlib runs as `python3 -I -S`: the fake `omp` went from 54 to 29 ms a call, and a first `bootstrap.sh` run makes 16 calls (`tests/bootstrap/conftest.py`).
- **Give slow tests a tier.** A test that needs real git hooks, a tmux or mux server, a wall-clock timeout or an installer, and takes over 1 s, is marked `slow` and runs when its group is selected or in a plain run; the scoped fast gate runs only the units a change reaches, and the `--fast --all` worst case skips `slow` and `e2e`.
- **Bound the loop by seconds, not case counts.** `tests/suite-budget.toml` holds the `--fast --all` time ceiling (60 s, 300 s on the Pi 400) and the commented-out count as the anti-cheat; `tdd --budget tests/suite-budget.toml --runner tests/run.sh fast` enforces both and the `suite-budget` push hook the count.
  A restore argues with the seconds it adds to the loop; total-case ceilings were retired in favour of this (2026-12-03).
  Tier what the loop cannot afford, and delete a case only when another covers it.
- **A parked count needs a verdict per block, not one mass restore.** A ceiling says how many cases are off, never whether they should be.
  Judge each block against the code as it is now: reinstate it at the cheapest seam that still fails, fold repeated cases into one table, move it to a contract or component test, or delete it and name the test that now covers the behaviour.
  Name the seam from the [pattern menu](FAST.md#pattern-menu).
  A block uncommented without being read is not judged: a parked test cannot fail, so nothing kept its assertions true; read each one against the function it calls before trusting it.
  A restore also spends tier seconds, so argue it against the slowest suite's time, not against the ceiling.
- **Restore against a seam the suite can reach.** A block whose live path needs an app, another OS or a network passes nowhere the suite runs: assert the artifact that path produces (a committed, fingerprinted reference is the cheapest), and leave the live run to the suite that has the tool.
  Branching on a capability inside the test is not a seam: where the check is false the block can never pass, which is how `build_matrix()` hid behind `headless_check()` on WSL (2026-12-04).
- **A test of a decision must not wait on the clock.** The merge gate fails closed when a git probe passes 3 s; under load that flipped allow cases to block.
  The decision tests raise the limit and the limit keeps its own test.
- **Overlap suites.** Independent suites run at the same time, so a run takes as long as its slowest.
  A test that asserts a wall-clock window is marked `timing` and listed in `tests/timing-tests.toml`; a test-impact unit leaves it out and `tests/run.sh` keeps it.
- **Select tests by what they read, and measure the folder seam.** The target is deep modules behind simple interfaces, with mocks only at a folder's interface, so a change inside a folder reruns only the tests that read it.
  `test-impact` records the files each test unit read when it last passed and reruns a unit only when one of them changes; the push gate passes a commit with no stale unit, and `test-impact prove` checks that a record misses no input.
  The links between folders are measured, not listed: `lib/tools/coupling.py` prints the folder graph's CCD and NCCD, each cycle and the cheapest way out of it, from every language and data file that names a path, though not from paths built at run time.
  A change is held to the commit it starts from: the post-edit hook reports a new loop, a link inside a loop that exists, a fourth folder read and a first outside read of a file, and the `coupling` pre-commit hook fails the new loop.
- **Skip what the test does not exercise.** A git call no assertion reads runs with `-c core.hooksPath=/dev/null`, and a test of one hook starts its repo from a template holding only that hook (`tests/bootstrap/main_guard_test.py`); one `git switch` runs the `reference-transaction` hook in `git/template` 14 times.
- **Merge cases one process can judge.** Run them as one call with a subtest per case, so a failure still names the case (`tests/bootstrap/commit_msg_guard_test.py`).
- **Batch the read, not the case table.** `tests/repo/coupling_test.py` opened 1,777 files one at a time; one `git cat-file --batch` call read the same index texts and the same full parse kept every assertion: 15-19 s to 8.1 s on WSL over `/mnt/c` (2026-12-03).
  A batch returns the whole corpus, so a check over every tracked file keeps one assertion per case; sampling the files is a coverage change wearing a speed-up.
- **Walk once for the loop.** `skill_audit` re-walked each skill's tree three times and each pool again while `main()` already held the list; passing it in took the repo audit from 51.3 s to 8.1 s, and the report matched byte for byte.
  A slow test can be reporting repeated work in the code it audits: fix the loop, keep the test's rules, and compare the output of both versions before trusting the time.
- **Some cost is the thing under test.** `test_red_first.py` spends its time in the gate's pytest runs and the beads suite in a real `bd` start, not in fixture setup: batching either would drop what it proves, so the fix is a tier or a scope decision, not setup ([FAST.md](FAST.md)).
- **A shared `conftest.py` is the suite's widest dependency.** Everything under it loads the file, so one fixture defined in `tests/conftest.py` made an edit rerun 397 of 489 test-impact units; moving it beside its helpers, with each suite declaring the two-line fixture, left only the suites that use it.
  Shared runtime state still pays (one `build_once` tree per run); keep it in a module only its users read, never in the file every test loads.
- **Copy a home instead of re-applying to it.** A tool that writes absolute paths into a home need not run per test: apply it to a seed once, copy the seed and rename the seed's path in its links and files (`clone_renamed` in `tests/shared_tree.py`).
  The renamed copy matched a per-home `harness/apply.py` byte for byte, and `tests/dt/real_repo_test.py` went from 12 `apply.py` runs and 37 s to 1 run and 25 s serial; without the rename its clean-home case fails.
- **Isolate the caller's config once, at the root.** The code under test starts its own git processes, so a `--template=` on the test's `git init` misses them; the root `conftest.py` gives every run an empty HOME instead.
  Before it, `skills/sync/test_skill_sources.py` took 26-28 s with the user's git config and 7-8 s without, and signed its test commits with the user's SSH key.
- **One test per case.** Wall is at least the longest single test, and xdist cannot split one: the status-class loop in `tests/dt/real_repo_test.py` ran 20 rows through `setUp()` in one test and took 324 s under load, longer than the rest of its group.
- **Make races deterministic.** A fixed short timeout fails under load; start the timer only once the process it bounds has written a file the test watches (`tests/dt/dt_platform_test.py`).
- **Fence on the channel instead of sleeping.** A fixed `sleep(0.4)` after each of 24 notify calls was most of the mux script test; the probe's colour query goes over the same tty the tint was written to, so its answer already follows the tint (`wezterm/tests/script_test.py`): 13.5 s to 4.8 s, and a stray tint on the other pane still fails 4 checks.
  An alarm that closes a window is the same cost: close it when the test is ready, and keep the alarm only as a bound for a hung client (`test_cold_start_close_and_reopen_keep_one_session`, 3.4 s to 0.4 s).
  Measure before sharing servers: the mux server was already one per run, and a tmux client call costs 19 ms.
- **Compare speed only against itself, in one window.** Other load swung the `tests/git` suite from 1.7 s to 6.3 s within half an hour; alternate old and new runs, print the load, and report the spread.
- **Run `main()` in process only when the test reads what Python writes.** `redirect_stdout` catches Python's writes, not a child's on fd 1 and 2, and an `exec` would replace the test runner.
  `skills/skillsmith/test_skill_audit.py` moved in process (49 processes to 2, which keep the exit code covered); `tests/repo/credential_exec_test.py` execs and checks what reaches the fds, and a test that reaches a child with inherited fds stays a real process too.

### The cost standard for any test

A test buys its place in the loop the same way whether it is new, moved between files, refactored or restored from a parked block. Settle these before writing it, and report the numbers in the PR that adds or moves it:

1. **Tier.** Pure and in process first; a component test (jsdom) for client state; a contract test at a script, route or CLI boundary; a real browser, terminal or container only when no combination of those three can see the behaviour, with that reason on the test. A restored block gets this verdict at triage, before it is uncommented, not after a PR has spent the time.
2. **Setup.** Batch calls into one process, build a fixture once per module or run, and assert several fields of one spent state instead of rebuilding it. Keep one test per case when the setup costs less than the assertion: in `tests/skills_shared/side_pane_test.py` the fixture is two file writes and the launch is the cost, so its cases stay separate.
   Batch at the expensive boundary: one child invocation, driver call or bulk read can return several results, each with its own assertion.
   Drive case matrices in process and keep one real-process contract test per distinct entry-point contract (such as argument decoding, exit status or stream routing); justify extra launches by naming the distinct behavior they prove.
   Share immutable setup per module or worker, and reset mutable state or give each case its own directory, browser context, or database namespace.
   Measure worker widths on the same host and mount before tuning parallelism: higher width can contend for process starts, I/O or ports, and a serial-only pass points to an isolation problem.
3. **Mount.** Fixtures, temp dirs and build output on the native filesystem; a tier timed on a network or Windows mount is the mount's time, and `tests/run.sh` refuses one.
4. **Blast radius.** The unit reads the module it tests and the artifacts it asserts, not a directory listing or a shared conftest: `test-impact inputs <file>` prints what it reads, and a file added to a directory it read reruns it.
   A file recorded by more than about fifty units (`test-impact readers <file>`) is a hub: name it in the PR, classify why it has so many readers (genuine runtime load, an aggregate support import, batch-union recording, a whole-tree scan, a runner's cwd crawl), and narrow it or record the disposition.
   Narrowing means splitting the support module by fixture class, de-batching units that share only a process, or narrowing a runner's cwd/include to the named file; a lazy import only counts when re-measured readers actually fall, because a runtime that loads the stack anyway records it either way.
   The same shape at package scale is folder coupling: NCCD (`lib/tools/coupling.py`, Lakos) is held to ≤1.0 - a tree - with today's measures as ceilings in `tests/suite-budget.toml` (repo-wide and per over-standard folder) that may only fall, enforced pre-push by `coupling.py --against`.
5. **Shape.** Rows go into a table, not one test per row; the file stays under the length ratchet and out of the god-file range (`cleanup tree` names hubs, leaves and complexity hotspots).
6. **Marks.** `pure` when it starts no process, `slow` over 1 s or when it needs hooks, a server, a clock or an installer, `timing` for a wall-clock window. An unmarked cheap test never joins the edit loop.
   Check what runs the file first: one a shell suite also runs under bare `python3 -I` (`tests/suites/wezterm.sh` runs `tests/terminal_bindings_test.py` so) may import nothing outside the stdlib and stays unmarked, and marking it breaks that run instead of costing nothing.
7. **Budget.** A folder PR times its slowest suite before and after, adds at most 2 s there, and stops at the 40 s working target (the gate stays 60 s) so tiering happens before more cases arrive. The merge-time run is capped separately: e2e restorations spend `max_strict_seconds` in `tests/suite-budget.toml`, enforced by `tdd --budget tests/suite-budget.toml --runner tests/run.sh strict`, and a folder PR reports that number too.

---

## Suite gates and ratchets

A gate is a test of the suite, so it gets the same treatment as any test: one source of truth, red before green, and a shown failure.

- **Count what the runner collects, not what a glob looks like.** `tests/**/*.py` reads as "every test file", but git's pathspec `**/` needs a directory, so a suite file directly in `tests/` was invisible: the gate read 3,015 while the tree held 3,025 (2026-12-03).
  Prove the file set with a canary in each directory shape the check claims to cover, or take the set from the runner's own collection.
- **Take a registry's coverage from the runner's own listing.** A suite that names its tests in a registry (a scoped-run map, a container unit's `files` globs) drifts the other way: a test is added and the registry misses it, so the scoped run silently skips it.
  Run the runner's `--list` and assert every printed path matches a registry glob, with a floor on the count so a shrunken listing fails too.
  The listing is the runner's own answer, so the check cannot disagree with what the suite runs.
- **A ratchet needs a base, not a literal.** A ceiling written in the file the change edits can be raised by the change that raises the count, which is what #872 did.
  Measure the number on the pushed base too (`git grep ... origin/main`) and fail a ceiling above it, so the number can only fall as cases go live or away.
- **A coupling ceiling needs a base like every other.** `max_nccd` and the `[nccd_folders]` caps in `tests/suite-budget.toml` bind `coupling.py --against` at push: a measure over its ceiling fails, and a ceiling above the base measure fails, so both only fall toward the 1.0 standard.
  Lower a ceiling in the change that lowers the measure, and state both NCCDs before and after in the PR.
- **Separate a measurement correction from a policy rise.** When a count jumps because the gate was blind, say so in the change and move the ceiling to the true number once; the base rule holds it there afterwards.
  A ceiling that rises without that sentence is a policy change hiding as bookkeeping.
- **Prove the failing direction.** Run the gate against a tree that must be refused and check the exit status and the message that names the overshoot.
  Tests of the pass case alone do not show the guard exists.
- **Test the entry point the gate runs on.** `uv run tdd` resolved to an installed copy from another checkout and printed a stale count, while the hook runs `python -B skills/tdd/scripts/tdd.py --budget tests/suite-budget.toml budget` in the tree.
  A test that shells out starts from the copy under test, or it grades the wrong code.
- **Keep the gate's own tests in the cheap tier.** Counts and messages over short in-memory texts, with no suite collection and no process start, so the gate's test never needs the tier it guards.

---

## Gate map

Exemplar hooks enforce decoupling deterministically, at commit or at push.
`lib/tools/coupling.py --staged` at commit fails a new loop, and `coupling.py --against origin/main --budget tests/suite-budget.toml` at push fails a new loop or a ceiling over its base.
`lib/tools/edit_check.py --staged` at commit runs the changed-line ratchet and refuses a bare whole-tree scan on a changed line.
It also refuses a repo-rooted enumeration (`iterdir`, `os.listdir`/`os.scandir`, single-level `glob`) in a test file on a changed line, unless a `scan-ok: <reason>` comment exempts it.
`skills/hooks/complexity_ratchet.py` at commit rejects a staged function over its prior complexity score and a watched file over its line ceiling growing past HEAD.
`lib/tools/push_gate.py` at push refuses stale test-impact units for the pushed tree.
Staleness still uses held records, but it judges a `dir/` or `:names` listing input by coverage: the listing reruns its unit only when the record depended on that listing.
The same push gate judges the hub budget over each unit's newest record for the pushed tree, for file entries and directory listings alike, and the managed merge shares that one evaluation.

Skills advise how to structure decoupled systems and modules for low NCCD and low cycles, where no hook can settle the shape.
This map, TEST_CRAFT, cleanup and the pr-review codes carry that advice.
The shapes they favour are a base package that reads nothing, thin adapters at the boundary, caller-named paths instead of spelled reads, generic config discovery, and generic naming over folder-specific spelling inside `lib/`.

Reusable learnings from this drive stay in this section, not only in the table:

- **Landing-tree verification for base-relative gates.** A gate tied to a base is judged on the landing tree and the base it names, with the landing tree's own budget and records, never on a working copy alone.
- **Stale-base acceptance-check traps.** A check written against an old base can pass or fail for the base's reason, so re-measure against the current base and landing tree before claiming the result.
- **Records-driven verification lists.** Derive what runs and what to verify from held records (`test-impact inputs`, `test-impact readers`, scope records), not from a hand-kept map of paths to tests.
- **Content-hash boundary decisions over mtime.** Held records judge a changed input by the hash of its content and, for a directory, by the hash of its names, so a touch that moves mtime without changing content is not a changed input.
- **Event-driven waits over sleeps.** Wait on the observable that settles the question - a written file, an answer on the same channel, a process exit - and keep any timeout only as a bound for a hung run.
- **Measured-not-simulated coupling claims.** Run `coupling.py` and quote its CCD, NCCD and folder count, because a graph simulated in prose is an estimate wearing a measure's clothes.

Every source rule appears exactly once in the table.
A rule stated in both the blast-radius standards and this file's Blast radius or Suite gates sections is one merged row citing both, never two rows.
Deterministic means one script seam passes or refuses the rule.
Hybrid means a script measures or partly enforces the rule and a named skill home dispositions the rest.
Judgment means a named skill home decides, with no script seam claimed for the decision itself.
Every hybrid row names its measuring script in the script column.
Every judgment row names a skill file that exists.

| Rule | Class | Script seam | Skill home | Follow-up candidate |
| --- | --- | --- | --- | --- |
| State CCD and NCCD before and after, measured, never estimated (blast-radius standards; Suite gates) | Hybrid | `lib/tools/coupling.py --against origin/main --budget tests/suite-budget.toml` | `skills/cleanup/TREE.md`; `skills/tdd/TEST_CRAFT.md` Suite gates | Candidate: a check that numbers stated in a PR match the measured output |
| Quote the folder count beside every NCCD, since a fall from fewer folders is a denominator change (blast-radius standards; Blast radius) | Hybrid | `lib/tools/coupling.py` folder graph and folder count | `skills/cleanup/TREE.md` coupling step | - |
| Hold folder coupling to NCCD ≤1.0, lower a ceiling in the change that lowers the measure, state both numbers in the PR, and measure a ratchet ceiling on the pushed base so it can only fall (blast-radius standards; Blast radius; Suite gates) | Hybrid | `coupling.py --against` for coupling ceilings; `skills/tdd/scripts/tdd.py --budget tests/suite-budget.toml budget` for the counted ceiling | `skills/tdd/TEST_CRAFT.md` Suite gates; `skills/cleanup/TREE.md` coupling step | - |
| Classify every file over about fifty readers, then narrow it or record the disposition (blast-radius standards; Blast radius) | Hybrid | `test-impact readers` | `skills/tdd/TEST_CRAFT.md` Blast radius; `skills/cleanup/TREE.md` coupling step; `skills/cleanup/SKILL.md` mechanical pass | - |
| A lazy import counts only when re-measured readers actually fall (blast-radius standards; Blast radius) | Hybrid | `test-impact readers` before and after | `skills/tdd/TEST_CRAFT.md` Blast radius; `skills/cleanup/TREE.md` coupling step | Candidate: record the reader delta in the change so the fall is re-checked, not asserted |
| Narrowing means splitting a support module, de-batching shared-process units, or narrowing a runner to the named file (blast-radius standards; Blast radius) | Judgment | - | `skills/tdd/TEST_CRAFT.md` Blast radius; `skills/cleanup/TREE.md` coupling step | - |
| No metric-only moves: the test is whether the knowledge moved or only the path string (blast-radius standards) | Judgment | - | `skills/cleanup/TREE.md` coupling step; `skills/pr-review/references/review-standards.md` | - |
| Preserve whole-tree scope where the check asserts a whole-tree invariant (blast-radius standards; Blast radius) | Judgment | - | `skills/tdd/TEST_CRAFT.md` Blast radius; `skills/cleanup/TREE.md` coupling step | - |
| Prove the failing direction for gate-adjacent changes and test the entry point the gate runs (blast-radius standards; Suite gates) | Hybrid | The gate under change at its own entry point, run on a tree that must be refused (`coupling.py --against`; `edit_check.py --staged`; `push_gate.py`) | `skills/tdd/TEST_CRAFT.md` Suite gates | - |
| Report honest non-claims when structure moves without readers or measure moving (blast-radius standards) | Judgment | - | `skills/pr-review/references/review-standards.md`; `skills/tdd/TEST_CRAFT.md` Suite gates | Candidate: a PR check that a claimed fall carries its before and after numbers |
| A unit reads the module it tests and the artifacts it asserts, not a directory listing or a shared conftest; a file added to a directory it read reruns it (Blast radius) | Hybrid | `test-impact inputs` records what the unit read when it last passed | `skills/tdd/TEST_CRAFT.md` Blast radius | - |
| Count what the runner collects, not what a glob looks like, and prove the file set in each directory shape or take it from the runner's collection (Suite gates) | Hybrid | The runner's own collection; `skills/tdd/scripts/tdd.py --budget tests/suite-budget.toml budget` for the counted set | `skills/tdd/TEST_CRAFT.md` Suite gates | Candidate: one canary per directory shape in the counted suite |
| Take a registry's coverage from the runner's own listing, assert every printed path matches a registry glob, and floor the count (Suite gates) | Hybrid | The runner's `--list` output for that registry | `skills/tdd/TEST_CRAFT.md` Suite gates | Candidate: a shared listing-versus-glob assertion, one per registry |
| Separate a measurement correction from a policy rise: say so in the change and move the ceiling to the true number once, then let the base rule hold it (Suite gates) | Hybrid | Base comparison in `coupling.py --against` and the tdd budget count | `skills/tdd/TEST_CRAFT.md` Suite gates; `skills/pr-review/references/review-standards.md` | - |
| Keep a gate's own tests in the cheap tier, over short in-memory texts with no suite collection and no process start (Suite gates) | Judgment | - | `skills/tdd/TEST_CRAFT.md` Suite gates; `skills/tdd/SKILL.md` suite-health rules | - |
| Changed-line signature ratchet at commit: PLR0913 caps new signatures at ruff's default five arguments on changed lines | Deterministic | `lib/tools/edit_check.py --staged` running the `[tool.edit_check]` ruff-select in `pyproject.toml` | - | - |
| Repo-rooted enumeration scan refusal at commit: a changed line with a bare whole-tree scan, or `iterdir`, `os.listdir`/`os.scandir` or single-level `glob` on a repo-rooted receiver in a test file, is refused unless a `scan-ok: <reason>` comment exempts it (enforced-at-commit on changed lines) | Deterministic | `lib/tools/edit_check.py --staged` scan check (`scan-ok`) | - | - |
| Coverage-based `dir/`/`:names` sensitivity at push, a mechanism and not a refusal: a listing input reruns its unit only when the record depended on that listing - it opened nothing under it, opened the changed entry itself, every entry, or every file of the changed entry's suffix group at record time, the group holding at least 2 files then, opened files mapping to immediate entries first, a changed subdir entry judged by the files beneath it with recursive suffix groups over the subtrees entered for that suffix and per-suffix exclusion of subtrees never entered for that suffix; a record with no kept snapshot stays sensitive (enforced-at-push via the stale check) | Deterministic | `lib/tools/push_gate.py` stale check over `lib/tools/impact.py` `changed()` calling `_listing_sensitive_sets` | - | - |
| Hub ceilings at push over canonical newest-record counts with delta naming: counts come from each unit's newest record (`records[0]`, the basis `radius` already uses), never held-record vintage, a cap refusal names the delta readers against the base, and a file over its `hub-budget.toml` cap or classified entry, or over the reader limit with no entry, is refused (enforced-at-push) | Deterministic | `lib/tools/push_gate.py` hub budget over `impact.reader_counts` newest records and `hub-budget.toml` entries in the pushed tree | - | - |
| Directory-reader ceilings at push, classified-first: per-folder `dirs` entries (depth-1/2 listings plus `:names` and `./` at the root) hold listing-reader counts at their canonical landing count, entered classified before any cap (enforced-at-push) | Deterministic | `lib/tools/push_gate.py` hub budget over `impact.dir_reader_counts` and per-folder `hub-budget.toml` `dirs` entries in the pushed tree | - | - |
| Git-steering env scrub in impact runners: impact's own git calls and every unit it traces run with git-steering variables dropped, and shell runners drop the same list (enforced-by-construction) | Deterministic | `lib/tools/impact.py` `cleaned_env()` for its git calls and traced subprocesses; `lib/caller_env.txt` drop list dropped by `lib/host_env.sh` and the root `conftest.py` | - | - |
| No renewal of known failures in the change that fixes them: remove the entry when the failure is fixed, and renew one only after re-checking it | Hybrid | `lib/tools/push_gate.py` over `lib/tools/known-failures.toml`, where an expired entry excuses nothing and an unused one only warns | `skills/tdd/TEST_CRAFT.md` Gate map | Candidate: refuse an unused known-failures entry instead of warning on it |

A judgment row with no script seam is not unenforced.
Its named skill home is where the disposition is recorded, and the hybrid rows beside it carry the measured numbers that disposition has to answer to.

---

## Test Smells

Patterns that make tests harder to maintain — treat as warnings, not absolute rules:

- **Obscure test** — long, complex test that checks multiple things; a test should ideally verify one behavior
- **Conditional logic** — `if`/`else` or loops in test code; test logic should be linear
- **Code duplication** - review under the [testing strategy](../standards/ARCHITECTURE.md#testing-strategy).

Like production code, tests should be refactored regularly.

---

## Asserts per Test

Prefer one assert per test — when a test fails, you know exactly why. But don't be dogmatic:

- **One behavior, one assert**: split `testEmptyStack` and `testNotEmptyStack` into separate tests
- **Object field checks**: asserting all fields of a returned object in one test is fine
- **Table-driven repetition**: multiple asserts of the same operation with different inputs is fine

---

## Test Coverage

Coverage = statements executed by tests / total statements. Useful as a floor, not a ceiling.

| Coverage | Signal |
|---|---|
| > 90% | Typical when using TDD |
| ~70–85% | Healthy for most production systems |
| < 50% | Raises concerns |
| 100% | Usually not the goal — getters/setters and UI code are hard to test |

**Branch coverage (C1)** is stricter than statement coverage (C0): an `if` with only one path tested gives 100% C0 but 50% C1. Use branch coverage when the code has meaningful conditional logic.

Don't set a rigid coverage target. Instead, monitor the trend over time and audit uncovered statements to confirm they're trivially untestable (not just forgotten).

---

## Testability

Testability is a design property: code that is easy to test tends to be well-structured. The same principles that produce good design (high cohesion, low coupling, single responsibility, dependency inversion) produce testable code.

**Common fix patterns:**

1. **Extract domain logic** — if a class depends on hard-to-instantiate types (HTTP request/response, servlet context), pull the pure logic into a separate class that takes only primitives. Test the inner class.

2. **Extract sync core from async** — if a function spawns a thread, extract the computation into a synchronous helper. Test the helper; leave the async wrapper untested or integration-tested.

3. **Split a script that branches** into gather, plan and act ([INTERFACE_DESIGN.md](INTERFACE_DESIGN.md#2-return-results-dont-produce-side-effects)), so the table of cases runs in-process.
   `tests/git/tidy_test.py` runs 42 `pure` tests of `git/tidy.py` in 0.1-0.2 s, while `uv run pytest -p no:xdist -m pure tests/git` takes 0.5-1.6 s wall at load 11-16: the edit loop's floor is interpreter and plugin start.
   Keep one end-to-end run through the entry point the user runs, plus parser tests on the tool's real output formats (`tests/git/tidy_git_test.py`).

```python
# Hard to test — depends on HTTP context
class BMIServlet:
    def do_get(self, req, res):
        w = req.get_param("weight")
        h = req.get_param("height")
        res.write(f"BMI: {float(w) / float(h)**2}")

# Easy to test — pure logic extracted
class BMIModel:
    def calculate(self, weight: str, height: str) -> float:
        return float(weight) / float(height) ** 2
```

---

## Mocks

Mocks replace real dependencies (external APIs, databases, file systems, clocks) so unit tests stay fast and isolated.

### Test Double Taxonomy

| Type | What it does |
|---|---|
| **Dummy** | Passed as argument but never used; satisfies type system |
| **Fake** | Simplified real implementation (e.g., in-memory database) |
| **Stub** | Returns canned responses; verifies state |
| **Mock** | Returns canned responses AND verifies interactions (e.g., "was `send()` called?") |

In practice these terms are used loosely. Most frameworks (Mockito, pytest-mock, unittest.mock) call everything a "mock."

### Mock Drawbacks

Mocks increase coupling between the test and the implementation:

- Tests can break when internals change even if observable behavior hasn't
- Mocks verify what you program them to verify — if the contract assumption is wrong, the test passes but the real integration fails

See [MOCK_CONTRACT.md](./MOCK_CONTRACT.md) for rules on when mocks require a real contract artifact.

## DAMP over DRY in tests

**DAMP** (Descriptive And Meaningful Phrases) keeps each test readable under the [testing strategy](../standards/ARCHITECTURE.md#testing-strategy).

```python
# DAMP — each test stands alone
def test_rejects_empty_titles():
    with pytest.raises(ValueError, match="Title is required"):
        create_task(title="", assignee="user-1")

def test_trims_whitespace_from_titles():
    task = create_task(title="  Buy groceries  ", assignee="user-1")
    assert task.title == "Buy groceries"
```

---

## Integration Tests

Integration tests verify a complete feature or service involving multiple classes and real external dependencies (databases, message queues, APIs). Unlike unit tests, they do **not** use mocks for infrastructure.

Key patterns:
- Reset state before each test (`@BeforeEach` truncates DB tables, clears queues)
- Clean up connections after each test (`@AfterEach`)
- Slower than unit tests — run less frequently, but at minimum in CI
- Build expensive state once per session (once per xdist worker) and give each test a copy-on-write clone (`cp -c` on APFS, `--reflink=auto` elsewhere), as `tests/git/tidy_git_test.py` does.
- Build it in one batch process where the tool has one: `git fast-import` writes that fixture in one process, where the old suite built commit by commit and started 647 git processes.
- A copy costs per file (about 0.5 ms each under load), so keep fixtures small (no reflogs, no hook templates, one pack) and share what no test writes.
- A tool that stores absolute paths (a git worktree's `.git` file and admin `gitdir`, remote URLs) needs them rewritten in the copy, or the copy points back at the original.
- Write stub executables once per session, from shell builtins only: a stub that runs `cat` doubles its cost.

```python
class ForumIntegrationTest:
    def setup_method(self):
        self.connection = DB.truncate_tables()
        self.forum = Forum(self.connection)

    def teardown_method(self):
        self.connection.close()

    def test_empty_database(self):
        assert self.forum.list_questions() == []

    def test_add_three_questions(self):
        self.forum.add_question("1 + 1 = ?")
        self.forum.add_question("2 + 2 = ?")
        questions = self.forum.list_questions()
        assert len(questions) == 2
        assert questions[0].text == "1 + 1 = ?"
```

---

## End-to-End Tests

E2E tests simulate real user interactions from the outside — browser sessions (Selenium, Playwright), CLI invocations, or full API call chains. They sit at the top of the test pyramid: fewest in number, most expensive to write and maintain.

Trade-offs:
- Most realistic — exercises all layers
- Most brittle — a UI label change can break multiple tests
- Hardest to diagnose — a failure in an e2e test doesn't point to a specific function

Run e2e tests last, after unit and integration tests pass. Use them to verify critical happy paths, not edge cases.

---

## Test Design Techniques (Black-box)

When selecting test inputs without looking at internal code:

**Equivalence classes** — partition the input domain into groups that should behave the same way. Test one value per group. Example: for a tax function with four salary brackets, test one salary in each bracket.

**Boundary value analysis** — bugs concentrate at edges. For each boundary, test: `boundary - 1`, `boundary`, `boundary + 1`.

```
Salary range: $1,903.99 – $2,826.65 at 7.5%
Test inputs: $1,903.98, $1,903.99, $2,826.65, $2,826.66
```

These complement coverage metrics: a test suite can have 100% statement coverage but miss boundary bugs.

## Test Pyramid Summary

| Level | Scope | Mocks? | Speed | Quantity |
|---|---|---|---|---|
| Unit | Single class / function | Yes (for dependencies) | Milliseconds | ~70% of suite |
| Integration | Feature / service + real DB | No | Seconds | ~20% |
| End-to-end | Full system, real UI/API | No | Minutes | ~10% |
