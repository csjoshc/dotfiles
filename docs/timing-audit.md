# Timing audit: sleeps, timeouts and waits in gate and test-support code

Base: `main` at `d2c07bad`.
Branch: `feat/observable-waits`.
This file is the inventory for item 1 of the observable-waits work.
No code is converted by this change.
The conversion candidates were read and left in place for the reasons in "Conversion decisions" below.

## Scope and method

In scope, and inventoried site by site below:

- every file in `lib/tools/`
- `conftest.py` at the checkout root (there is no `tests/conftest.py`; the root file is the one every pytest run loads)
- `tests/av/conftest.py`
- `tests/av/*support*.py`
- `tests/run.sh` and its helpers: `tests/suites/*.sh`, `tests/container/run.sh`, `tests/live.sh`, plus the two libraries `tests/run.sh` sources (`lib/host_env.sh`, `lib/failure_names.sh`, which contain no wait)

Method: grep for `sleep`, `timeout`, `TimeoutExpired`, `settimeout`, `wait`, `poll`, `monotonic`, `perf_counter`, `deadline`, `SETTLE`, `GRACE`, `--max`, `SECONDS` and `time.time`, then read every hit in context.
A "site" below is one logical wait, so a constant and its uses are grouped where the constant is the decision.

Scoped out, counted but not inventoried:

- the rest of `tests/` (product tests) holds 858 occurrences of `sleep|timeout|TimeoutExpired|settimeout` on 820 lines in 236 files, by the same grep
- that count is an upper bound, not a wait count: it includes comments, string literals and the `timeout` parameter plumbing of test doubles
- the hard sub-counts in the rest of `tests/` are 176 occurrences of the word `sleep` (114 of them `time.sleep`) in 60 files, 388 `timeout=` in 167 files, 4 `settimeout` and 27 `TimeoutExpired`
- finishing the direction therefore still means auditing those product-test sites, which is the remaining work estimated at the end

## How to read the classes

- **Poll** - the code loops on an observable (a file, a lock, a process, a port answering, a status field) and a deadline only fails the run.
  This already matches the decided direction: a deadline may only fail a run, never back a passing verdict.
  The sleep in a poll is a poll interval, not the verdict.
- **Settle** - the code waits a measured window for a late observable move that has no notification API, then checks the observable.
  The verdict still comes from the check after the window.
- **Negative** - the code passes only if something does *not* happen within a window.
  No observable can replace the window outright, because absence has no event.
  The honest conversion is a shorter, named window plus removing the process starts inside it, not deleting the window.
- **Simulated** - the sleep is the behaviour under test (a slow harness, a slow answer), not a wait for a condition.
- **Report** - wall time is recorded or printed (durations, ETAs, suite times).
  It never decides pass or fail.
- **Timeout** - a `subprocess` or socket deadline.
  In every `lib/tools` case below it either fails closed or is noted where it does not.

Risk is the risk of converting the site, not of leaving it.

## `lib/tools/`

### `lib/tools/impact.py`

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `impact.py:146` | `SETTLE = 1.25` on darwin, `0.0` elsewhere | APFS moving a file's atime once more, up to about 1.03 s after a write, rename or mmap (measured, per the comment at lines 142-145), which would read as the next unit's read | None available without a filesystem notification for atime, which the stdlib does not offer on macOS. `set_back` below already re-checks `was_read` after each window | High to remove: a false read only over-records inputs (safe direction, more reruns), but the 1.25 s is the documented bound and `tests/tools/impact_support.py:63` keeps it deliberately under load |
| `impact.py:148`, `1113-1116` | `TIMEOUT` 600 s default, per-unit `timeout` override; `process.wait(timeout=seconds)` at line 1164 | A unit's process exiting | The process exit itself, which `wait` already blocks on. The timeout only stops a hung unit and returns 124 | Low. Already fail-only: a timeout is a failed unit, never a pass |
| `impact.py:913-922` | `time.sleep(max(0, min(1.1, newest + 1.1 - time.time())))` after syncing files into the clone | Git's index timestamp being in a later second than the newest synced file, so git does not treat the file as racy and re-read it while preparing the clone | The stat timestamps themselves: file mtime second versus index mtime second. Replacing the sleep would mean rewriting the index timestamp or re-running `update-index --refresh`, both of which change the stat cache git then trusts | High. The one-line comment is the whole documented reason, the interaction with late APFS atime moves is not separately documented, and existing tests cannot prove equivalence for a same-second race that only fires under load |
| `impact.py:978-989` (`set_back`) | Up to 20 rounds of `os.utime(path, (OLD, mtime))`, `time.sleep(still)` (0.15 s default), then drop paths whose atime moved (`was_read`) | Atimes staying put after being set back, i.e. no late APFS move is still coming | Already observable-driven: `was_read` at line 992 is the check, the sleep is the observation window. Note the loop also exits silently after 20 rounds with paths still moving; that biases towards recording extra reads, which is the safe direction | Medium to change the window or the round count. Removing the sleep makes the first check pass before any late move can land |
| `impact.py:1027-1033` (`mark_unread`) | `time.sleep(SETTLE)`, then `set_back(..., still=SETTLE / 2.5 or 0.15)` | Late atime moves from writing the whole copy finishing before the times are set back | Same settle mechanism as above, applied to test-written copies | High, for the same APFS reason |
| `impact.py:1159-1161` (`ended`/`stop`) | Poll `process.poll()` and `alive(pid)` for descendants every 0.05 s until `GRACE` (10 s) after SIGTERM, then SIGKILL and poll again | The process tree actually exiting after the signal | Already the observable: `poll()`/`alive()`. The grace deadline only escalates the signal | Low. Already fail-only in effect: a process that will not die is killed, and the unit has already timed out |
| `impact.py:1177-1187` (`removed`) | Retry `scratch.cleanup()` every 0.05 s until `GRACE` expires, only on `ENOTEMPTY` | A process the unit started finishing its writes in the scratch directory | Already the observable: cleanup succeeding. The deadline only abandons the rest to the system temp cleanup | Low |
| `impact.py:1247` | `subprocess.run(..., timeout=120)` for `coverage combine` and `coverage json` in the clone | The coverage subprocess exiting | The exit itself. On timeout the caller falls back to the sqlite reader, and a wrong decode there falls back to whole-file rules | Low. Fail direction is documented at lines 1226-1231 and is conservative |
| `impact.py:1333-1342`, `1986-2003` | `time.monotonic()` durations recorded per unit and printed | Nothing: reporting and scheduling. Recorded seconds order the next run slowest-first (`plan`, lines 1431-1436) | A deterministic proxy exists (process starts, files read), but ordering by past duration is a scheduling heuristic, not a verdict | Low to leave. Named here because recorded wall time is an input to ordering, never to staleness |
| `impact.py:1495-1510` (`quiet` in `run`) | `quiet = monotonic() + SETTLE` after each sync, scramble, or unit that wrote files; `time.sleep(max(0, quiet - monotonic()))` before `traced` | The same late APFS atime move, amortised: one settle per sync serves every unit reusing the slot, and `traced` then calls `set_back` itself | The stability check inside `set_back`. Folding `quiet` into `set_back` would either wait per unit instead of per sync (+1.1 s per job, not per slot) or keep the same window under another name | High. Amortisation is the point; existing tests passing once cannot prove the late-move race is covered, especially under load |

### `lib/tools/longrun.sh`

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `longrun.sh:228-231` | Launcher subshell spins `sleep 0.02` while `[ ! -s "$log.pid" ]`, also checking the parent is alive | The parent publishing `<log>.pid` (written whole and renamed at lines 246-247) before the job may run, and the parent not dying first | The `.pid` file itself, which is already the gate. A blocking pipe read could replace the spin, but bash 3.2 on macOS has no portable equivalent, and `test_interrupted_start_does_not_run_the_unpublished_job` pins the interrupted-launcher behaviour | Medium to redesign the startup handshake for a spin that lasts until one `ps` returns |
| `longrun.sh:253-283` (`cmd_wait`) | `sleep 1` per loop; `--max S` default 300, `0` means wait for ever | `<log>.exit` appearing, or the leader and its process group being gone (`alive`/`group_running`, lines 136-154) | Already those observables, checked every iteration. Bash has no portable file-change or pidfd wait (no inotify on macOS, no pidfd in bash 3.2), so a poll interval is the mechanism. The `--max` deadline only exits 75 (still running) | Low to leave. Shortening the poll interval would multiply the `ps`/`grep` forks per second under exactly the load that causes flakes |
| `longrun.sh:331-333` (`cmd_stop`) | After SIGTERM, up to 50 x `sleep 0.1` while `kill -0 -- "-$pid"`, then SIGKILL | The job's process group exiting | Already the observable: `kill -0` on the group. The 5 s bound only decides when to escalate to SIGKILL | Low |
| `longrun.sh:90-123`, `234-241` | `date +%s` start/end times; median of the last 5 runs as the ETA; queue wait subtracted from history | Nothing deciding: ETA display and history keeping | None needed. This is the wall-clock baseline the direction wants replaced only where it backs a verdict or a budget; here it backs neither. Note `test_the_eta_history_counts_the_run_and_not_the_queue_wait` asserts on it with a relative margin because load stretches the run itself | Low |

### `lib/tools/gate_lock.py`

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `gate_lock.py:74-76` | Single slot: blocking `fcntl.flock(fd, LOCK_EX)` | The kernel granting the one slot | Already a blocking observable wait, served in arrival order on the tested kernels (header lines 7-8) | None |
| `gate_lock.py:77-79` | Wider gates: `try_lock` (non-blocking flock per slot) then `time.sleep(0.5)`, twice a second | Any of the N slot locks becoming free | There is no blockable fd to wait on: `flock` readiness is not pollable, and blocking flock would only ever try the first slot and lose the any-slot semantics | Medium to redesign (for example one lock per slot waited on with a signal-timer would change fairness and the documented no-order guarantee) |
| `gate_lock.py:68-72` | Up to 20 x `sleep(0.05)` while `holders(fds)` reads "an unknown run", then print the waiting line anyway | Holders writing their labels just after locking (line 86) | Already the observable: the label bytes in the lock file. The bound only decides whether the waiting message can name the holder | Low. It never gates the lock itself |

### `lib/tools/push_gate.py`

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `push_gate.py:55-57`, `426-449` (`refresh`) | `REPAIR_WAIT = 300`; runs `longrun.sh wait <log> --max 300` for the catch-up run it started | The queued `impact run` finishing and landing records for this tree | Already `<log>.exit` via `longrun wait`, and the pass still requires exit 0 plus `clear()` re-reading the stale units from the records. Exit 75 past the deadline refuses the push and names the log to retry against | Low to leave. This site already matches the direction: the deadline can only refuse, and the verdict is the records |
| `push_gate.py:54`, `731-738` (`fetch_main`) | `timeout=30` on `git fetch`; on timeout return False and the caller falls back to the local `origin/main` with a warning | The fetch process exiting | The exit itself. The fallback is the one place a deadline changes which base a verdict is computed against: a stale local main widens the board diff (safe direction), a newer local main than the remote could narrow it | Medium, and pre-existing. Removing the timeout trades a wrong-base risk for a gate that can hang on DNS; a conversion would need a fetch-staleness observable, not a shorter or longer number |

### `lib/tools/merge_queue.py` and `lib/tools/managed_merge.py`

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `merge_queue.py:71-73`, `97-115`, `202`, `209`, `237` | `GIT_TIMEOUT`/`GH_TIMEOUT` 120 s on every git/gh subprocess | Each subprocess exiting | The exit itself via `subprocess.run`. A timeout raises and is caught as a refusal or an error result at line 817 | Low. Fail-closed |
| `merge_queue.py:619`, `628` | `VALIDATE_TIMEOUT` 3600 s on the coupling and impact validation subprocesses | The validation command exiting | The exit itself. A timeout propagates as an error, never as `ok` | Low |
| `merge_queue.py:634-653` (`strict_check`) | `longrun start strict --serial strict:2`, then `longrun wait --max 0` under `VALIDATE_TIMEOUT` | The strict run's `<log>.exit` | Already `<log>.exit` through `longrun wait`, with `--max 0` meaning no internal deadline at all. The outer 3600 s timeout returns code 124 | Low. A deadline that only fails |
| `managed_merge.py:67-68`, `97-108`, `194`, `335-343` | `GIT_TIMEOUT` 120 s, `GH_TIMEOUT` 180 s on git/gh subprocesses, including the merge call | Each subprocess exiting, and for the merge call, gh answering | The exit itself. On a merge-call timeout the result is `merged=False` with "it is not known whether pull request merged. Check it before trying again", and the blocking marker stays (lines 341-343) | Low. This is the direction's pattern already: an unanswered call never reads as merged |

### Remaining `lib/tools` files

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `coupling.py:88-89`, `122-138`, `141-150` | `GIT_TIMEOUT` 5 s per edit (120 s at the pre-push gate, line 795); a timed-out `git` returns None, and `changes`/`blobs` turn None into `SystemExit` | Each git call exiting | The exit itself. The documented reason for 5 s is the harness killing the whole hook at 15 s, and for 120 s a WSL checkout on `/mnt/c` taking 21 s over a whole-repo diff | Low. Fail-closed at the gate; the 5 s tier can only drop an edit-loop finding, not pass a commit |
| `coupling.py:782` | `timeout=30` on `git rev-parse --show-toplevel` | The git call exiting | The exit itself; a failure prints "not inside a git checkout" and exits 2 | Low |
| `edit_check.py:64-65`, `137-143` | `PROBE_TIMEOUT` 2 s per git probe; on timeout the probe returns None and the file is skipped | Each git probe exiting | The exit itself, but the timeout path is a pass-by-deadline for that edit: under enough load a slow probe (the `/mnt/c` case above measured 21 s) skips the check silently | Medium as a finding, low to leave: the hook is advisory at edit time and bounded by the harness's own 15 s kill, so removing the probe timeout moves the kill, it does not remove it. Worth a named follow-up if edit-check ever gates a commit |
| `edit_check.py:201-211` | `TOOL_TIMEOUT` 5 s per linter; a timeout raises `ToolFailed` naming the tool | The linter exiting | The exit itself. Timeout here fails loudly, unlike the probe path | Low |
| `apply_prepush_guard.py:65`, `85`, `279` | `timeout=10` on `git rev-parse --git-path hooks` and on `bash -n`; the apply path catches `TimeoutExpired` and returns 3 | Each subprocess exiting | The exit itself. Both paths fail closed (return None / False / 3, which the caller treats as an error) | Low |
| `longrun_retention.py:13`, `92` | `cutoff = time.time() - 30 days` compared with each bundle's `.exit` mtime | Nothing waits: this is an age comparison against a file timestamp, the deterministic kind | Already a file-timestamp observable. No clock seam is needed because the comparison input is the file | Low |

No waits at all in `lib/tools/complexity_ratchet.py`, `contention.py`, `hub_budget.py`, `import_closure.py`, `js_complexity.py`, `merge_base.py` or `unified.py`.
The `--max-lines` in `complexity_ratchet.py` is a line count, not a time.

## Test support

### `conftest.py` (root)

No sleep, timeout or wait of any kind.
Its relevant mechanism is the `pure` marker guard (lines 78-101), which replaces every process-start path with a failure naming the marker.
That is a deterministic proxy in the direction's sense: a pure test is proven in-process by construction, not by a time budget.

### `tests/av/conftest.py`

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `conftest.py:42-49` | `subprocess.run(..., timeout=150)` building the web client | The build process exiting | The exit itself; the assert on returncode 0 is the verdict | Low |
| `conftest.py:128-131` (`_ended`) | Join handler threads with the time left of a 1 s budget (`thread.join(timeout=max(0, until - monotonic()))`) | Handler threads ending after their sockets are shut down and their streams unsubscribed and woken | Already mostly that: shutdown and unsubscribe are the observables, the join budget is a backstop. The comment at lines 163-165 records why: a handler left reading would land its traceback in a later test | Low to leave. A thread still alive after 1 s is left as a daemon, which is a known residue, not a verdict |
| `conftest.py:154-156` | `serve_forever(poll_interval=0.002)` | `shutdown()` waiting for the loop's next poll | The shutdown flag; 2 ms is the loop's reaction time to it | Low |
| `conftest.py:227` | `conn.settimeout(5)` on the accepted inbox socket | A line being posted to the inbox socket, or the connection closing | Already the data/close itself; the timeout only bounds the read | Low |
| `conftest.py:276-280` | `proc.poll() is None` asserted, then `wait_for(answering, ...)` where `answering` is `av.healthy()` | The started server process being alive and its port answering | Already exactly the direction's pattern: port answering (see `browser_support.wait_for` below for the deadline) | Low |
| `conftest.py:282-286` | `proc.terminate()` then `proc.wait(timeout=10)` | The server process exiting | The exit itself; a timeout raises out of fixture teardown | Low |
| `conftest.py:325-328` | agent-browser subprocess with `timeout=90` | The browser command exiting | The exit itself | Low |

### `tests/av/browser_support.py`

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `browser_support.py:53-62` (`wait_for`) | Poll `read()` every 0.05 s until `seconds` (default 30) expires; raise, or return None with `fail=False` | Whatever `read()` observes: a port answering, a box opening, a status field | Already the observable, with a fail-only deadline when `fail=True`. The comment at lines 51-52 records why the budget is generous: every poll of a live page is an agent-browser process, so a loaded host reaches a page's own event later | Low for `fail=True` callers. The `fail=False` callers are the Negative sites below |
| `browser_support.py:227-228` (`passage_on`) | `wait_for(..., seconds=2, fail=False)`; no comment box within 2 s returns None | A selection message from the framed page reaching the shell and opening the box | The box opening is already the observable when it happens. The None verdict is a Negative: it asserts the bridge or message is not there | Medium. Under load a slow message past 2 s reads as "not there", which is the test's expected answer only when the bridge really is absent |
| `browser_support.py:248-250` (`stays_closed`) | `wait_for(..., seconds=1, fail=False) is None` decides the box "is still closed a second on" | A frame message arriving and opening the box, which must not happen | None that removes the window: absence has no event. The conversion available is a named window with the poll done inside one browser process (the `until` helper below), not a shorter guess | Medium. This is the clearest verdict-by-elapsed site in the scoped tree, and it exists because the assertion is negative |
| `browser_support.py:65-71` (`delayed`) | `time.sleep(seconds)` inside a fake before answering | Nothing observable: the sleep *is* the slow harness being simulated, so a second press can arrive during the call | The `Gate` class directly below (lines 74-91) is the event-controlled version: `hold(call)` blocks on `threading.Event` until the test opens it | Medium. Converting callers changes interleavings they were written against, and `delayed` is also how a test says "long enough for a second press to arrive" without a thread to open a gate |
| `browser_support.py:86-91` (`Gate.hold`) | `self._open.wait(60)` inside the held call | The test calling `open()` | Already the event. The 60 s bound only fails the test if the gate is never opened, so a deadlock becomes a named failure instead of a hung run | Low |
| `browser_support.py:94-112` (`until`) | In-page JS promise polling `ready` every 25 ms (`setTimeout(look, 25)`) until `Date.now()` passes the deadline | The page expression turning true | Already the observable, polled inside one agent-browser process instead of one process per look (comment at lines 95-96). The deadline only returns `found: null`, which raises unless `fail=False` | Low |
| `browser_support.py:312` | JS `setTimeout(resolve, 3000)` racing the form sink's `onload` | The sink iframe finishing loading | Already both: the `onload` event, with 3 s as the fallback for a load that never fires. The verdict is the settled text via `Promise.allSettled` | Low |
| `browser_support.py:132`, `383` | `urlopen(timeout=5)`, `socket.create_connection(timeout=5)` | The server or Chrome DevTools endpoint answering | The answer itself; the timeout bounds a hang | Low |

### `tests/av/act_support.py`

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `act_support.py:459-484` (`Agents.until`) | Poll the held condition every 0.005 s until `SOON = 10` s, then assert | A bead's status becoming `waiting` (lines 486-489) | Already the status observable, read from `acp.statuses`. The deadline is fail-only. The 5 ms poll interval is the load concern: it re-reads statuses constantly while waiting | Low to change the interval (backoff would do), medium only in that a 5 ms poll under eight workers is part of why loaded runs flake |
| `act_support.py:138-143`, `171-173`, `246`, `369-371`, `381` | Test doubles accepting a `timeout` parameter and simulating `subprocess.TimeoutExpired` (`merge_timeout`, outcomes that are exceptions) | Nothing waits: these record the timeout a caller passed and stand in for the gh/git deadline paths in `managed_merge` and `merge_queue` | The records themselves (`calls`, `ran`). Included so the `timeout=` grep count is not mistaken for waits | None |

### `tests/av/edit_support.py`

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `edit_support.py:167-181` (`at_once`) | `threading.Barrier.wait()` with no timeout, then unbounded `thread.join()` | All calls being started together, then all threads finishing | Already rendezvous observables. The risk is the opposite of a flake: a thread that dies before the barrier hangs the run instead of failing it | Low to leave; medium to add a barrier timeout, because a timed-out barrier raises `BrokenBarrierError` in threads whose tracebacks are easy to lose |
| `edit_support.py:232-234` | `go_on.wait(10)` in the save being swept | The sweep finishing its look, then letting the save go on | Already the event. The 10 s bound is documented: a save waiting here while holding what the sweep needs must not hang the run. On expiry the save proceeds, which can flip whether the sweep acted | Low. The bound is a hang-breaker on a path the test controls |
| `edit_support.py:239-247` | Busy loop: up to `LOOKS = 5000` stats of the copy's inode with no sleep, plus `saver.join(0.001)` spin-waiting for `at_its_moment` | The save replacing the copy (inode change), and the save reaching its moment | Already the inode observable, counted in looks rather than seconds: a deterministic proxy, and the better pattern of the two. The 1 ms join spin is the crude part | Low for the look count. The join spin could be the event itself (`at_its_moment.wait()`), which is an av-support conversion, out of scope here |
| `edit_support.py:252` | `saver.join()` unbounded after `go_on.set()` | The save thread finishing | Already the thread finishing | Low |

### `tests/av/routes_matrix_support.py`

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `routes_matrix_support.py:40`, `86-110` | `WAIT = 3.0` as the socket timeout in `exchange`; a `TimeoutError` becomes `why = "nothing more came within 3 s"` in the returned `Got` | A route answering to the end of its body | For routes that answer, already the answer bytes (the deadline only bounds the read). For specs that expect no answer, the `why` field *is* the asserted data, so the verdict is Negative: absence within 3 s | Medium. The comment at line 40 asserts every route answers in milliseconds, so 3 s is headroom, but under load a slow answer flips an expected-answer spec to "nothing came" and an expected-silence spec cannot be distinguished from a slow one. No event replaces silence |
| `routes_matrix_support.py:196`, `283` | `timeout` parameters in the fakes' `run` signatures | Nothing: contract plumbing matching `core.run` and the git double | The recorded calls | None |

### `tests/av/server_support.py` and `tests/av/server_doubles_support.py`

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `server_support.py:76` | `socket.create_connection(timeout=5)` in `send` | The listener accepting and answering | The answer itself; the timeout bounds the hang | Low |
| `server_support.py:164-165` | `HTTPConnection(timeout=5)` in `health` | `/health` answering | The answer itself | Low |
| `server_support.py:25`, `38` | `api()` and `call()` use `HTTPConnection` with **no** timeout | The listener answering (same as above) | The answer itself, once a timeout is added. This is the inconsistent one: a wedged listener hangs these helpers for ever, where `send` and `health` fail in 5 s | Low to add the same 5 s. Noted rather than fixed because test-support conversions are out of scope for this change |
| `server_doubles_support.py:81-126` | `timeout` parameters in the doubles' `run` signatures | Nothing: contract plumbing | The recorded calls | None |

### Other av support files

No waits in `tests/av/board_support.py`, `cli_support.py`, `controls_support.py`, `attach_support.py`, `git_support.py` or `pages_support.py`.
`tests/av/port_support.py:13-40` is worth naming as the pattern done right: `neighbours()` retries by *count* (`TRIES = 100`), each try asking the OS for ports by binding port 0 and checking the next two while holding all three, with no sleep anywhere.

### `tests/run.sh` helpers

| Site | Current wait | Actually waits for | Observable that replaces it | Risk |
|---|---|---|---|---|
| `tests/run.sh:158-163`, `202`, `252` | `$SECONDS` differences printed as `pass <suite> 312s` | Nothing deciding: the verdict is each suite's counts file and exit status (`report`, lines 201-210) | None needed. Wall time here is the reporting the direction already accepts outside verdicts | Low |
| `tests/run.sh:266-273` | Shell `wait` for the suite subshells (in turn on a small host, all at once otherwise) | The suite processes exiting | Already the observable: `wait` blocks on child exit with no deadline of its own. A hung suite hangs the run and is bounded by whoever launched it (for example `longrun wait --max`) | Low |
| `tests/container/run.sh:99-108` | Background watchdog `{ sleep "$limit" && docker rm -f "$name" }` with `limit` default 600 (`CONTAINER_TEST_TIMEOUT`), while the main flow does `wait $running` | The container command exiting (`wait $running`); the watchdog only fires if it never does | Already the exit, via `wait`. The sleep is the only way in bash 3.2 to schedule the `docker rm -f` without a `timeout` command (the header of `longrun.sh:24` notes macOS has none). Expiry sets status 124 through the `kill -0 $watch` check at line 107, so the deadline only fails | Low. The comment at lines 36 and 101 covers the pipe left open by a surviving sleep |
| `tests/container/run.sh:29-30` | `exec` into `gate_lock.py` for the one-container-per-host gate | The gate slot freeing | Already `gate_lock` above. Blocking single-slot flock in this use | Low |
| `tests/suites/*.sh`, `tests/live.sh`, `lib/host_env.sh`, `lib/failure_names.sh` | No sleep, timeout, wait or clock use found | - | - | - |

## Conversion decisions

No site was converted.
Each candidate named for this slice was read first, and each is either already polling its observable with a fail-only deadline, or a settle whose documented mechanism cannot be proven equivalent with the existing tests.

| Candidate | Decision | Reason |
|---|---|---|
| `push_gate` repair wait (`push_gate.py:442-449`, `REPAIR_WAIT`) | Leave. Already compliant | It waits on `<log>.exit` through `longrun wait`, the deadline only returns 75 and refuses the push, and a pass still needs exit 0 plus the records re-read by `clear()`. There is no elapsed-time verdict to remove, and no clock seam to add: `check()` already takes `repair` as a callable and `main()` already takes `fetch` and `refresh_tree` as seams |
| `longrun` waits (`longrun.sh:230`, `283`, `332`) | Leave. Polls on observables, no portable blocking primitive | The verdicts come from `<log>.exit`, `<log>.pid` and process-group liveness, all checked each iteration. Bash 3.2 on macOS offers no inotify, pidfd or kqueue wait, and the script already invokes python3 only for the flock probe. Replacing the 1 s poll with a python loop would keep the polling and add a process, not remove a verdict-by-elapsed |
| `gate_lock` multi-slot poll (`gate_lock.py:79`) | Leave. Nothing blockable exists | `flock` readiness is not pollable, and blocking flock on one slot would change the any-of-N semantics and the documented no-order guarantee for wider gates. The single-slot path already blocks |
| `impact` SETTLE and `quiet` (`impact.py:146`, `1495-1510`) | Leave. Documented APFS reason, no evidence to remove it | The comment at lines 142-145 records a measurement (1.03 s at most) and `tests/tools/impact_support.py:63-64` records the failure mode under load. `quiet` is amortised per sync; folding it into `set_back` moves the wait from per-slot to per-unit. A test run passing once cannot prove a late-atime race covered, because the race is load-dependent by construction |
| `impact` sync sleep (`impact.py:922`) | Leave. Racy-index second, mechanism underdocumented | See the settle row above. The deterministic alternative (rewriting the index timestamp) changes the stat cache git trusts, which is the opposite of a trivial observable swap |
| Injectable clock seam | Not added anywhere | No site in `lib/tools` computes a verdict from a clock reading that a test would need to fake. The clocks that exist are deadlines (fail-only), settle windows (documented, and already overridable as module constants in tests), and duration reporting. Inventing a clock object for those would be a framework with no verdict behind it |

The sites that *do* back a verdict with elapsed time under the current code are all in test support, and all are Negative assertions: `browser_support.stays_closed` (1 s), `browser_support.passage_on` (2 s), and the no-answer specs in `routes_matrix_support` (3 s).
Item 2 of this slice allows conversions only in `lib/tools`, so they are inventoried with their replacement shapes above rather than changed here.

## Test evidence

No code file was touched, so there is no conversion to prove equivalent.
The only added file is this audit.

- `python3 -B lib/tools/coupling.py --staged` passes on the staged audit.
  Markdown is explicitly not seen by coupling (`coupling.py:14`, prose is left out), so the path spellings in this file create no links.
- `uv run pytest -q -p no:xdist tests/repo/line_endings_test.py tests/repo/links_bom_test.py` passes (4 passed, 2 subtests passed), covering the root-listing and link rules a new root markdown file could break.
- `impact.py stale` lists the units that read the root listing (`./`) as stale, which is the expected effect of adding any root file: their records no longer match the tree, and the push gate would rerun them.
- The tests covering the files inventoried but not changed were not re-run, because nothing they cover changed.
  Re-running `tests/tools/longrun_test.py` or the impact suites to prove a no-op identical would only have measured the load they ran under.

## Remaining work to finish the direction

This slice inventoried 44 files: 18 in `lib/tools/`, the root `conftest.py`, 14 under `tests/av/` (`conftest.py` plus 13 support files), `tests/run.sh`, its 8 suite files under `tests/suites/`, `tests/container/run.sh` and `tests/live.sh`.
Within that scope the finding is reassuring: no `lib/tools` verdict is backed by elapsed time, and the `lib/tools` sleeps that remain are poll intervals or the two documented settles.

What is left, in order of leverage:

1. The Negative assertions in av support (`stays_closed`, `passage_on`, the routes-matrix no-answer specs).
   These cannot be converted to events, only made cheaper and more honest: one in-page or in-process wait instead of a process per poll, and windows sized from a measured answer-time distribution under load rather than asserted milliseconds.
   Estimate: under a day for the three sites, plus re-running the av units that use them under load.
2. The av support inconsistencies found above: the missing timeouts in `server_support.api`/`call`, the 1 ms join spin and unbounded barrier/join in `edit_support`, the 5 ms status poll in `act_support.Agents.until`, and the `delayed` sleeps that could be `Gate` events at their call sites.
   Estimate: half a day to a day, mostly call-site churn in product tests rather than in the helpers.
3. The `edit_check` probe pass-by-deadline (`edit_check.py:141`).
   It needs a decision, not a conversion: either probes fail loudly on timeout (and the 15 s harness kill becomes the visible failure), or the skip is printed so a skipped check is at least observable.
   Estimate: an hour once decided.
4. The product tests, scoped out here: 176 `sleep` occurrences in 60 files and 388 `timeout=` in 167 files under the rest of `tests/`.
   By this slice's rate (44 files inventoried, every site read in context, in one session), a full pass is days, not hours, and the sleep sites need the same per-site observable question answered before any of them is touched.
   Expect the same shape as here: most timeouts already fail-only, most sleeps poll intervals, and a minority of true verdict-by-elapsed waits concentrated in negative assertions and in retries that add load.
   Estimate: 2 to 4 days for the audit alone across `tests/av/` product files, `tests/terminal/`, `tests/tools/`, `tests/bootstrap/` and `tests/dt/`; conversions extra, and only where an observable is already in reach.
5. The two `impact` settles and the `longrun`/`gate_lock` polls would need new evidence, not new code: a measured bound on APFS late atime moves under load (several runs, not one), and either a portable blocking wait for `longrun wait` or an accepted poll interval with its process-start cost measured.
   Until that evidence exists, leaving them is the correct outcome, and any future attempt should be judged on flake rate under load rather than on a single green run.

Total estimate to finish the direction beyond this slice: roughly a week of focused work, dominated by item 4, with items 1 to 3 inside the first two days.
