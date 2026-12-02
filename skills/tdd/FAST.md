# Fast suites by test type

[TEST_CRAFT.md](TEST_CRAFT.md#fast-suites) has the measurements and the tools that count processes.
This file says which lever fits which kind of test, and what each bought here.
Grow it: when a suite of a type is measured, add its numbers or correct its section.

## The model

- Wall is process starts plus the longest single test, not CPU work.
- Measure serial and parallel with `--durations=0`, and `skills/tdd/scripts/spawn_profile.py` for the spawn table.
- Compare failing test ids, not counts: a suite that fails earlier looks faster.
- Report a speedup only from one machine, and name what else moved with it.

## Every type

| Lever | Saves |
|---|---|
| Batch boundary calls into one | a process per call |
| One fixture build per module or run | a rebuild per test |
| One service per module, not per test | a start and a port bind per test |
| Shorter failure timeout | the timeout times failing tests |
| A small tier per edit | the full suite per edit |
| One test per case | the longest test's share of the wall |
| Delete spec bodies that no longer run | reading time |

## Unit: in process, nothing spawned

- `-n auto`, with the pure guard that fails a marked test which starts a process.
- Share a read-only fixture at module scope, and parametrize rows instead of adding a test per row.
- Move logic out of a spawned script into a function the test calls directly.

## Contract: a route, a CLI argument, a serializer

- Call the handler or `main()` in process, keeping a few real-process tests for the entry point ([TEST_CRAFT.md](TEST_CRAFT.md#fast-suites)).
- One stub of each external command per session on `PATH`, and the app's listeners started once per module with only the state directory reset per test.
- Assert through the public interface, so a batched read is still one contract check.

## Integration: a database, the filesystem, git, a child process

- Build the repo or database template once per run and copy it per test (`build_once`, `tests/shared_tree.py`), renaming the absolute paths in the copy.
- One container or server per suite, with each test its own state and no teardown racing its shutdown.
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

Driving the page still costs a process per press, hover and scroll, so a test that presses twenty times pays twenty round trips however it reads.

## Frontend components: jsdom or a test renderer

- The cost is module transform, not a browser: keep one environment per worker and share the module graph.
- Mount once per file and reset the store per case; use fake timers rather than a real interval.

## Shell and script suites

- Every `$(...)`, `grep -q` and `ps` is a process: count them before trusting a time target.
- Drive the logic in process (`DtCase.dt`), keep a few real-process tests, and fence on a channel the work writes instead of sleeping.

## Container suites

- One container per suite, with each check its own state, run as a unit per check (`inside = "wsl"`) so a change reruns only the checks that read it.

## Reapplying this

1. Time the suite serial and parallel, and keep both numbers with the machine.
2. Count the spawns and sort the cost by what it says, not by file size.
3. Take the top lever for that test type and re-run.
4. Keep the change only if the failing ids are unchanged.
5. Write the number that changed into this file, with the date.
