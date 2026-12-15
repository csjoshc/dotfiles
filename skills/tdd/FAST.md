# Fast suites by test type

[TEST_CRAFT.md](TEST_CRAFT.md#fast-suites) has the measurements and the tools that count processes.
This file says which lever fits which kind of test, and what each bought here.
Grow it: when a suite of a type is measured, add its numbers or correct its section.

## Contents

- Pattern menu: the pattern for each test shape, and the in-process frameworks
- The model, then the levers per test type
- Architecture that can be tested fast
- Reapplying this

## The model

- Wall is process starts plus the longest single test, not CPU work.
- Count starts first (`spawn_profile.py`), then wall: a test that spends 5 s inside two subprocesses and one that spends 5 s parsing need different fixes.
- Measure serial and parallel with `--durations=0`.
- Measure through the runner, not a bare `pytest` call. `TEST_IMPACT_ROOT` and `TEST_IMPACT_READS` switch a test's copy of the checkout from per-file copies to `git archive`: `linux/tests/test_layers.py` is 32.1 s bare and 5.3 s inside a unit (2026-12-02, 8 tests).
- Compare failing test ids, not counts: a suite that fails earlier looks faster.
- Report a speedup only from one machine, and name what else moved with it.

## Architecture that can be tested fast

A behavior's tier follows its module boundary, not the difficulty of asserting it.
The seam decides who can call the code, so it decides which suite can see the assertion before any fixture is written.
[INTERFACE_DESIGN.md](INTERFACE_DESIGN.md) is the design side; this section is the test-cost side.

- **A module that runs at import has one harness: its runtime.**
  `av/client/shell.js` reads `document`, opens an `EventSource` and wires every listener at module scope, and exports nothing, so only a page can execute it.
  Its 762 lines are pinned to Chrome although most of what they do is DOM state.
  `av/client/capture.js` is the same client with pure functions and a node driver (`tests/av/client_test.py`), and `av/web/src` exports its components for happy-dom to mount.
  Lifting the boot line out (read the config, construct the stream, call `mountShell(root, env)`) moves the state assertions down two tiers; the browser keeps paint, focus, real events and origin.
- **Split by subject, not by size.**
  `tests/av/browser_test.py` was 2,188 lines and 72 tests in one module: one import error or one shared fixture failure took the whole file, and a panel change and a frame change reran each other's cases.
  Seven subject files with a local `conftest.py` share one browser per worker, and the panel's cases can move to components without dragging the frame's.
  The filename then says which behavior failed, which a line number in a 2,000-line file does not.
- **Put the assertion on the narrowest boundary that still fails.**
  A route handler's decision is a value: assert it through the in-process handler, not through the HTML it renders or a click that reaches it.
  A validator gets a row table; a frame's `sandbox` attribute is a served string and belongs in a route test, while the referrer it withholds needs the browser.
  A test that can only fail in the slowest tier is a statement about the seam, not about the assertion.
- **Testability is measurable as which tier pays for a change.**
  Count the units that read the changed file and the tier they run in: a change to `shell.js` is read by tests that assert the served page and the contract's text, and none of them executes it outside the e2e tier.
  A module that no fast unit can drive is a slow module by construction, and no fixture or marker fixes that.
- **Fast and efficient are the same property at different widths.**
  A component test adds a worker to a 9.3 s vitest run of 821 tests; a browser test adds a Chrome start and a page command for every action.
  Moving an assertion down a tier changes who pays for it as well as what it costs: the edit loop runs it on every change, the strict run only when asked, and an assertion that lives only in e2e is unchecked while the change is being made.

When a restored block has a choice of seam, take the cheapest one that still fails and name its tier in the marker or the `# browser reason:` line.
The pattern menu is the list of seams; this section is how to move a behavior to a cheaper one.

## Pattern menu

Choose the pattern before writing a fixture, a helper or a new harness.
Each pattern already has a working instance in this repo, so copy the instance rather than the boilerplate.
[TEST_CRAFT.md](TEST_CRAFT.md#the-cost-standard-for-any-test) is the checklist that forces the choice at planning time; this table says which pattern fits which test.

| The test... | Pattern | What supplies it | Instance here |
|---|---|---|---|
| runs a CLI, a handler or a route | drive it in process | the entry function called with `argv`, env, cwd, stdin and stdio patched (`mock.patch.dict`, `monkeypatch`, `io.StringIO`, `redirect_stdout`); `click.testing.CliRunner` when the CLI is click | `DtCase.dt` (`tests/dt/dtcase.py`), `surfaces` (`tests/av/conftest.py`) |
| runs one operation over many inputs | a row table | `pytest.mark.parametrize`, or `unittest.subTest` inside one test; a failure names the row | `tests/bootstrap/commit_msg_guard_test.py`, `_FINDINGS` in `tests/av/sweep_test.py` |
| rebuilds an expensive tree per test | build once per run, clone per test | `build_once` and `clone_renamed` (`lib/testsupport/shared_tree.py`), APFS `clonefile`, `--reflink=auto` elsewhere, with absolute paths renamed in the copy | `tests/bootstrap/conftest.py`, `tests/dt/real_repo_test.py` |
| starts a server, listener or browser per test | one per module or worker, fresh state per test | a module- or session-scoped fixture, the xdist worker's own copy, and a per-test state directory or namespace | `module_listeners` (`tests/av/conftest.py`), the stub `bd`/`gh` on `PATH` |
| makes many calls to one boundary | batch them | one child invocation, `git cat-file --batch`, one `eval` returning an object, a `git grep` prefilter | `tests/repo/coupling_test.py`, `read` in `board_ui_support.py`, `repo_scan.candidates` |
| records a whole stack per unit | split the doubles from the fixture, de-batch by fixture class, lazy-import at the call site - then re-measure with `test-impact readers` | a support module per fixture class; `recorded reads` attributed per file, not per batch job | `tests/av/conftest.py` (lazy fixtures by design) |
| a runner crawls its cwd to find the named tests | narrow the cwd or the include to the named file | the runner names one file to the tool's include/cwd, so directory listings stop being every unit's input | `av/web/test-components.sh`, `skills/hooks/adapters/test.sh` |
| starts a Python double | run it without `site` | `python3 -I -S` when it needs only the stdlib | the fake `omp` in `tests/bootstrap/conftest.py` |
| sleeps or polls for something | fence on the channel the work writes | watch the file, socket or line the work produces, and bound only the hung case with a timeout; wait inside the page with one promise | `windows/tests/test_dt_windows_report.py`, `wezterm/tests/script_test.py`, `until` in `board_waits.py` |
| pays one expensive setup, then asserts several fields | several asserts over one spent state | name the state in each assertion so a red run still says which field broke | `RemoteAlias` in `windows/tests/test_dt_windows_report.py` |
| has a cheap setup and several cases | one test per case | xdist cannot split one test, so a long one sets the wall | `tests/skills_shared/side_pane_test.py` |
| needs a real tool, hook, server or clock | tier it | `pure` / unmarked / `slow` / `e2e`, `timing` for a wall-clock window, and `test-impact` selection | `suite-budget.toml`, every suite |
| asserts something only a browser can show | a browser test, annotated | `# browser reason: <assertion>` on the test; otherwise move it to a component (jsdom/vitest) or a route test | `tests/av/board_ui/`, `av/web/test-components.sh` |
| is restored from a parked block | one verdict per block | the cheapest seam that still fails, then fold rows into a table or delete it and name the covering test | `suite-budget.toml`, `max_disabled_cases` |

A change that touches a suite applies the menu in the same PR: the cost standard's tier, setup, mount, blast radius, shape, marks and budget are the verdict.
A new framework or a new shared helper needs the suite it unblocks and the numbers in the PR.

### In-process frameworks: what is installed, what to add

pytest and pytest-xdist are the framework, and they are already here: fixtures, `parametrize`, markers, `tmp_path`, `monkeypatch`, `capsys`, `caplog`.
`unittest` supplies `subTest`, `addCleanup` and `mock` from the stdlib.
In process is the default tier, not an alternative harness, so most of what a helper module would wrap is one call to `main()` away.

The repo's CLIs are argparse, not click, so `main(argv)` is the in-process seam and `CliRunner` would buy a dependency to call the same function.
Not installed, and each one needs the suite it unblocks named in the PR before it arrives: `pytest-subtests` (`subTest` already names the failing row, and a subtest cannot be selected or run alone), `pytest-timeout` (each call carries its own bound today, and a global one would override the test that needs a different one), `pytest-randomly`, `pytest-socket`, `responses`, `freezegun` (isolation is already the root conftest's empty HOME plus the `pure` guard, and each is a new global with its own failure mode), and `hypothesis` (generated cases fight the case ratchet and the `--fast` seconds budget).

What does save starts here is the repo's own harness, and it is where a new pattern instance belongs: `lib/testsupport/shared_tree.py` for build-once clones, `tests/dt/dtcase.py` for an in-process `dt`, `tests/av/browser_support.py` for one batched page read and one in-page wait, and vitest's single run for every component test.

## Every type

| Lever | Saves |
|---|---|
| Batch boundary calls into one | a process per call |
| One fixture build per module or run | a rebuild per test |
| One service per module, not per test | a start and a port bind per test |
| Shorter failure timeout | the timeout times failing tests |
| A small tier per edit | the full suite per edit |
| One test per case | the longest test's share of the wall, when setup is cheap |
| Several asserts over one spent setup | the setup each test pays again |
| Delete spec bodies that no longer run | reading time |

## Several assertions over one expensive state

- When tests build the same costly state (a checkout, a tracker, a seeded board) and assert different fields of it, one test that asserts them all pays the setup once; a dict of fields reads better than five tests that each rebuild the state.
- Name the state in the assertion, so a red run still says which field broke and on what.
- Do not merge a test whose time is inside its own long operation: it can fail alone, run in parallel, and read as one thing.

## Unit: in process, nothing spawned

- `-n auto`, with the pure guard that fails a marked test which starts a process.
- Share a read-only fixture at module scope, and parametrize rows instead of adding a test per row.
- An in-process `main()` still reads the developer's saved state: a module that resolves a path from `Path.home()` or the first `XDG_*` it sees passes on your machine and fails on a clean one, so the test's fixture owns those directories (`wsl_host` in `tests/llm`, 2026-12-04).
- Move logic out of a spawned script into a function the test calls directly.

## Contract: a route, a CLI argument, a serializer

- Drive the input matrix through the handler or `main()` in process.
- Keep one real-process test per distinct entry-point contract, covering the exits or streams that only a launch can observe.
  Name the distinct contract before adding another launch ([TEST_CRAFT.md](TEST_CRAFT.md#the-cost-standard-for-any-test)).
- One stub of each external command per session on `PATH`, and the app's listeners started once per module with only the state directory reset per test.
- Assert through the public interface, so a batched read is still one contract check.
- **Keep a driver process running.** A node driver started per case cost 29 ms a call: `tests/av/client_test.py` and the doc-edit client fixture now write one JSON line to a process kept for the file, 198 starts to 17 and 6.4 s to 1.3 s serial, 2.23 s to 0.98 s at `-n 4` (2026-12-04).
  A thread reads the answers; a text stream can hold a line Python has not read yet, so the pipe alone is not a readiness signal.
- **Tier a real interpreter start.** Two PowerShell installer tests cost 1.3 s each and left the `--fast` tier: the fast markers went 45.1 s to 38.9 s serial and 10.64 s to 9.50 s at `-n 8` with the same 1,128 tests (2026-12-04).

## Invariant: one rule over every file in the checkout

Measured on this repo (2026-12-02, 1,759 files, WSL over `/mnt/c`, where the filesystem sets the cost):

| Check | Before | After |
|---|---|---|
| Read every tracked file in Python (`wezterm_watcher_test`) | 17.0 s | 3.6 s |
| `pytest --collect-only` of the whole repo (`timing_marker_test`) | 16.2 s | 7.5 s |
| `xargs grep` over the file listing (`secrets_shape_test`) | 6.0 s | 2.7 s |
| Read every tracked source in Python (`caller_env_test`) | 4.2 s | 2.7 s |
| Read every tracked file in one `git cat-file --batch` (`coupling_test`) | 15-19 s | 8.1 s |
| The fast tier of `tests/` and `harness/tests`, `-n 8` | 66.0 s | 33.4 s |

1. **Let `git grep` find the files that can match**, then read only those: `repo_scan.candidates` in `tests/repo/`, about 1.4 s over the tree against 4 s for one Python pass. It sees tracked plus untracked files and no ignored ones, and never drops a file (binary matches are reported by name).
2. **Make the pattern a little wider than the check**, never narrower: a superset costs a file read, a subset loses the rule.
3. **Collect the files that name the marker**, not the whole repo, when a check needs pytest's view of marks.
4. **Keep the whole-tree read for the checks that parse every source** (`coupling`): narrowing those needs a prefilter that cannot drop a reference, and the parse is the work. The read need not be per file: one `git cat-file --batch` over the 1,777 index texts took it from 15-19 s to 8.1 s with the parse unchanged (2026-12-03, WSL over `/mnt/c`, where the filesystem sets the cost).
5. **A checkout on a Windows drive measures the mount, not the suite.** `tests/run.sh` refuses v9fs and drvfs for that reason (one tier took 62.7 s there against 20.2 s on ext4), and `tdd --budget suite-budget.toml --runner tests/run.sh fast` arrives through it. Time the tier from a checkout on the Linux filesystem: in WSL that is a `treehouse get --lease` slot, whose pool sits in `~/.treehouse`. Only where no such checkout exists does a change report its file's own pytest seconds and the impact run, which the push gate takes alone (2026-12-04).

## Integration: a database, the filesystem, git, a child process

- Build the repo or database template once per run and copy it per test (`build_once`, `lib/testsupport/shared_tree.py`), renaming the absolute paths in the copy.
- Batch requests or reads at the tool boundary and keep each result independently identifiable in assertion failures.
- Share a container, service or browser process per suite or worker when its state can be isolated.
  Give each case its own writable directory, database namespace or browser context.
  A long-lived driver also needs per-case cleanup for listeners, pending work and global state; keep a fresh process where isolation is itself under test.
- Time more than one worker width on the same native mount before increasing concurrency.
  Parallel workers can saturate process launches, I/O or service capacity before they saturate CPU.
- Start a double without `site` (`python3 -I -S`) when it needs only the stdlib.

## E2E: a real browser or terminal

Measured on `tests/av/board_ui` (46 tests, 2026-12-02, M-series Mac, agent-browser 0.42.0, headless Chrome):

| Cost | Value |
|---|---|
| One `eval` command | 91 ms |
| One `get url` | 88 ms |
| First `open` of a session, which launches Chrome | 824 ms |
| `close` | 153 ms |
| Whole suite, serial | 300.2 s, 264.9 s of it inside 2,087 agent-browser processes |
| After the levers below, same 9 failures | 119.8 s to 82.1 s at `-n 4` |

1. **Batch the reads.** Six `js` calls for one state become one `eval` returning an object (`read`, `tests/av/board_ui/board_ui_support.py`).
2. **Wait inside the page.** A Python poll pays a process per look; one `eval` of a promise pays one for the wait (`until`, `board_waits.py`). agent-browser awaits that promise.
3. **Measure one browser per module.** It measured 88.9 s against 82.1 s at `-n 4` here, within noise serially: each test's board is a new origin, so a shared Chrome is not automatically a win.
4. **Share a read-only seed** (`read_only_seeded`) so pure assertions build one board, not one each.
5. **Shorten the failure timeout.** A red run pays it per failing wait: 20 s to 10 s halved the six failing tests' cost here.
6. **Keep a smoke tier** (`-m board_smoke`, 7 tests, about 12 s at `-n 4`) and parallelize it in the gate.

Run the e2e tier in a pass of its own, not in the pool with the CPU-bound tests.
On the 2,675-test bootstrap suite (2026-12-04, 16-core ext4 checkout) one pool at eight workers took 136 s; a 2,419-test non-e2e pass (32 s) and a 256-test e2e pass (63 s) took 97 s.
E2e alone at four workers took 91 s and at two 150 s: each test's server and Chrome start sets the cost, so share those per worker before changing the width.

Driving the page still costs a process per press, hover and scroll, so a test that presses twenty times pays twenty round trips however it reads.

### A browser test names what only a browser can answer

A test that stays in a browser carries `# browser reason: <assertion>` on the test function (`//` in
JavaScript), naming the one assertion a component test or a route test cannot make: paint, focus order, a
real key press, a real navigation, a live event arriving while a dialog is open.
`grep -rn 'browser reason:' tests/` is the census of what still runs in Chrome and why.
A test whose assertion a component test (one view in a DOM node holds, `test-components.sh`) or a route
test (one handler through an in-process server) can make is moved there instead of annotated: the two
curves are cheaper and they fail where the browser test did.

Measured on `tests/av/doc_edit_ui` (17 tests, 2026-12-04, Linux over `/mnt/c`): moving every page poll into the page took 1,274 commands to 777 (-39%) and 90.6 s to 82.6 s serial, but 31.9 s to 30.8 s at four workers.
Four workers are bounded by the slowest test, so a per-look cut shows serially and as less host load, not as parallel wall.
Here a warm agent-browser command cost about 16 ms, not the 91 ms above: time the suite before promising a wall saving from a command count.

Riddle's page waits already answered on the first look: moving them in-page and batching its three page-load checks took 2,288 commands to 2,241 (-2%) and did not hold the suite's time (143-149 s to 170-197 s), so it was dropped.
Count the waits that take more than one look before converting them; the rest buy nothing.

A shared wait carries its own default: `wait_for` waits 30 s and the board's `until` waited 10 s, so a conversion that did not pass the bound tightened every failure timeout.

## Frontend components: jsdom or a test renderer

- The cost is module transform, not a browser: keep one environment per worker and share the module graph.
- Mount once per file and reset the store per case; use fake timers rather than a real interval.
- The fast tier counts them: `tests/run.sh`'s components suite is one vitest run over every
  `av/web/src/**/*.test.{js,jsx}` (60 files, 821 tests, 9.3 s here, 2026-12-03, Linux over `/mnt/c`). A file
  starts its own worker, so a run per file, which is how a push measures them, spends a minute on starts
  where one run spends nine seconds; a browser test split into a component test adds one worker, not a browser.

## Shell and script suites

- Every `$(...)`, `grep -q` and `ps` is a process: count them before trusting a time target.
- Drive the logic in process (`DtCase.dt`), keep one real-process test per distinct entry-point contract, and fence on a channel the work writes instead of sleeping.

## Container suites

- One container per suite, with each check its own state, run as a unit per check (`inside = "wsl"`) so a change reruns only the checks that read it.

## Reapplying this

1. Time the suite serial and parallel, and keep both numbers with the machine.
2. Count the spawns and sort the cost by what it says, not by file size.
3. Take the top lever for that test type and re-run.
4. Keep the change only if the failing ids are unchanged.
5. Write the number that changed into this file, with the date.
