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
- Other harnesses: loop `longrun.sh wait <log> --max 300`, one status line between calls; keep the tool timeout above `--max` (Claude Code's foreground default is 120 s).
- Never end the turn while the command is still running; an interim report is not a result.
- Reuse the same name for the same command: it keys the ETA, the median of that name's last 5 runs.
- `wait` watches only its job's `.pid` and `.exit`, and `stop <log>` kills only its job's process group.
- Never find, wait on, or kill a process by name (`pgrep -f`, `pkill -f`, `ps | grep`): another session may be running the same command.
- Never write to a fixed `/tmp` path; two sessions would share it.
- Before blaming load or starting `strict`, read `longrun.sh status`: load several times the CPU count flakes unrelated units.
- `--serial strict:2` queues a full suite in one of two host-wide slots (`gate_lock.py`); the log names the holder. Use the command `lib/tools/push_gate.py` prints. Nothing types into an agent's pane.

## Logs

- Pass `--dir` the session scratchpad directory when the harness provides one; the default is `.agent-local/logs/` (globally gitignored).
- `longrun.sh` names the log `<suite>-<yyyymmdd-hhmmss>.log` and writes the exit code to `<log>.exit` when the command finishes.
- Keep logs out of tracked files, and out of `/tmp` other than the harness scratchpad unless the user asked.
- The log's first line is `state=<hash>`: the git tree id of the working tree, untracked files included, defined only in `longrun.sh` (`tree_state`).
  Committing the tested content keeps it fresh, and a clean tree matches `git rev-parse HEAD^{tree}`.
  `state=unknown-…` means the hash failed; it never matches, so the log proves nothing.
- A live process or a growing log is not completion; `<log>.exit` is.
- Logs can hold environment output: never print secrets or attach a log unredacted.
- Logs are scratch: not committed, not a progress store, not state.

## Reporting and evidence

- Report the command, the exit code, the absolute log path, and the last 20 lines or the first failing lines; `wait` prints all but the command.
- Never paste the whole log.
- Name a failure from the log (suite and test name), not from a summary count.
- Re-running a suite just to find the failing line is a smell; read the log.
- Reviewers and `verify` read the log and the exit code, not the agent's own summary.
- A log whose `state=` differs from `longrun.sh state` in the tree under review is stale: re-run.
