# Long-running checks

Applies to any command expected to take over 30 seconds: test suites, builds, repo-wide linters, integration gates, installs.
Other skills link here; they do not restate it.

## Run and wait

Run it through [`longrun.sh`](../../lib/tools/longrun.sh); its header documents every subcommand and file.

```sh
lr=~/dotfiles/lib/tools/longrun.sh
"$lr" start impact --dir <scratchpad dir> -- test-impact run           # prints the log path and an ETA
"$lr" wait <log> --max 0                                                # 0 pass, 1 fail, 75 still running
DT_FULL_SUITE_OK=1 "$lr" start strict --serial strict:2 -- tests/run.sh --strict  # one of two host-wide slots
```

- Claude Code: run `longrun.sh wait <log> --max 0` with `run_in_background`; its completion notice wakes you.
- Other harnesses: loop `longrun.sh wait <log> --max 300`, one status line between calls; keep the tool timeout above `--max`.
- Never end the turn while the command is still running; an interim report is not a result.
- Reuse the same name for the same command: it keys the ETA, the median of that name's last 5 runs.
- `wait` watches only its job's `.pid` and `.exit`, and `stop <log>` kills only its job's process group.
- Never find, wait on, or kill a process by name (`pgrep -f`, `pkill -f`, `ps | grep`): another session may be running the same command.
- Never write to a fixed `/tmp` path; two sessions would share it.
- Before blaming load or starting `strict`, read `longrun.sh status`: load several times the CPU count flakes unrelated units.
- Load gate (`strict_load_gate` in `longrun.sh`): a `strict` start refuses over 2x CPU 1-minute load or during a catch-up.
Override with `LONG_RUNNING_STRICT_LOAD_OK=1` (tests rig load via `LONG_RUNNING_LOADAVG`).
- `--serial strict:2` queues a full suite in one of two slots; the log names the holder.

## Logs

- Pass `--dir` the scratchpad dir if the harness provides one; default `.agent-local/logs/` (gitignored).
- `longrun.sh` names the log `<suite>-<yyyymmdd-hhmmss>.log` and writes `<log>.exit` when it finishes.
- Keep logs out of tracked files and out of `/tmp` unless asked.
- The log's first line is `state=<hash>`: the git tree id of the working tree, untracked files included, defined only in `longrun.sh` (`tree_state`).
  Committing the tested content keeps it fresh, and a clean tree matches `git rev-parse HEAD^{tree}`.
  `state=unknown-…` never matches, so the log proves nothing.
- A live process or a growing log is not completion; `<log>.exit` is.
- Logs can hold environment output: never print secrets or attach a log unredacted.
- Logs are scratch: not committed, not a progress store, not state.

## Reporting and evidence

- Report command, exit code, absolute log path, and last 20 lines or first failing lines; `wait` prints all but the command.
- Never paste the whole log.
- Name a failure from the log (suite and test name), not from a summary count.
- Re-running a suite just to find the failing line is a smell; read the log.
- Reviewers and `verify` read the log and the exit code, not the agent's own summary.
- A log whose `state=` differs from `longrun.sh state` in the tree under review is stale: re-run.
