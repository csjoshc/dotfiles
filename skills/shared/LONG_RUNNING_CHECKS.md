# Long-running checks

Applies to any command expected to take over 30 seconds: test suites, builds, repo-wide linters, integration gates, installs.
Other skills link here; they do not restate it.

## Run and wait

Run it through [`longrun.sh`](scripts/longrun.sh); its header documents every subcommand and file.

```sh
lr=~/dotfiles/skills/shared/scripts/longrun.sh
"$lr" start changed --dir <scratchpad dir> -- tests/run.sh --changed   # prints the log path and an ETA
"$lr" wait <log> --max 0                                                # 0 pass, 1 fail, 75 still running
"$lr" start strict --serial strict:2 --notify -- tests/run.sh --strict  # queued host-wide, result typed into this pane
```

- Claude Code: run `longrun.sh wait <log> --max 0` with `run_in_background`; its completion notice wakes you.
- A harness without completion notices: loop `longrun.sh wait <log> --max 300`, posting one status line between calls.
  Set the tool timeout above `--max` (Claude Code's foreground default is 120 s), or pass a smaller `--max`.
- Never end the turn while the command is still running; an interim report is not a result.
  The one exception is a job started with `--notify` (below): hand it off.
- Reuse the same name for the same command: it keys the ETA, the median of that name's last 5 runs.
- `wait` watches only its job's `.pid` and `.exit`, and `stop <log>` kills only its job's process group.
- Never find, wait on, or kill a process by name (`pgrep -f`, `pkill -f`, `ps | grep`): another session may be running the same command.
- Never write to a fixed `/tmp` path; two sessions would share it.
- Before blaming load, read `longrun.sh status`: the load average against the CPU count, each queue's holder, then the jobs.

## Queue and hand-off

Several agents share this machine, and full suites overlapping is what makes timing tests flake and budgets overrun.

- A full-suite run goes through a class queue: `--serial strict:2` holds one of `/tmp/longrun-strict-<uid>.lock.{1,2}` (the container gate's `gate_lock.py`) for the run, so at most two jobs of the class run per host; `CLASS` alone means one.
  The log says whom it waits for (`waiting for the strict queue (held by <name> in <dir>, log <path>)`), and the ETA history counts the run, not the wait.
  `--fast` and the edit loop stay unqueued; `--changed` is unqueued unless it runs most suites.
- `--notify` types the job's result line into the pane you started it from, with Enter, so it arrives as your next message (`pane-notify.sh`; Herdr, tmux, WezTerm and iTerm2).
  It types only when that pane's input line is empty or shows the harness's placeholder; a draft in progress makes it wait (up to 10 min, then it gives up and the log says so), because an Enter into a half-typed message sends it.
  Hand the job off: end the turn with what runs, the log path and `longrun.sh status`'s queue line, and nothing else pending on it.
  When the line arrives, run `longrun.sh wait <log>`; it returns at once with the summary, and the log is the evidence as before.
  A job started without `--notify` is still waited on in the turn.
- Push-gated repos name the command (in `~/dotfiles`, `tools/push_gate.py` prints it); use it as printed so every agent's run lands in the same queue.

## Logs

- Pass `--dir` the session scratchpad directory when the harness provides one; the default is `.agent-local/logs/` (globally gitignored).
- `longrun.sh` names the log `<suite>-<yyyymmdd-hhmmss>.log` and writes the exit code to `<log>.exit` when the command finishes.
- Keep logs out of tracked files, and out of `/tmp` other than the harness scratchpad unless the user asked.
- The log's first line is `state=<hash>`: the git tree id of the working tree, untracked files included, defined only in `longrun.sh` (`tree_state`).
  Committing the tested content keeps it fresh, and a clean tree matches `git rev-parse HEAD^{tree}`.
  `state=unknown-…` means the hash failed; it never matches, so the log proves nothing.
- A live process or a growing log is not completion; `<log>.exit` is.
- Logs can contain environment output, so never print secrets and never attach a log to a PR or ticket unredacted.
- Logs are scratch: not committed, not a progress store, not state.

## Reporting and evidence

- Report the command, the exit code, the absolute log path, and the last 20 lines or the first failing lines; `wait` prints all but the command.
- Never paste the whole log.
- Name a failure from the log (suite and test name), not from a summary count.
- Re-running a suite just to find the failing line is a smell; read the log.
- Reviewers and `verify` read the log and the exit code, not the agent's own summary.
- A log whose `state=` differs from the tree under review is stale: treat it as missing and re-run.
  To compare, run `longrun.sh state` in that tree and diff it with the log's first line.
