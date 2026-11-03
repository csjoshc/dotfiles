# Long-running checks

Applies to any command expected to take over 30 seconds: test suites, builds, repo-wide linters, integration gates, installs.
Other skills link here; they do not restate it.

## Rules

- Redirect full output to a log file in the session scratchpad directory when the harness provides one, else `.agent-local/logs/` (globally gitignored).
- Name it `<suite>-<yyyymmdd-hhmmss>.log`, and write the exit code to `<log>.exit` when the command finishes.
- Keep logs out of tracked files and out of `/tmp` unless the user asked.
- Start the log with a `state=` line that hashes `HEAD`, the tracked diff and untracked files, as in the example.
- Run the command in the background when the harness supports it.
  Wait for the harness's completion notice or until `<log>.exit` exists, with a deadline; a live process or a growing log is not completion.
- Never end the turn while the command is still running; an interim report is not a result.
- Report the command, the exit code, the absolute log path, and the last 20 lines or the first failing lines.
- Never paste the whole log.
- Name a failure from the log (suite and test name), not from a summary count.
- Re-running a suite just to find the failing line is a smell; read the log.
- Reviewers and `verify` read the log and the exit code, not the agent's own summary.
- A log whose `state=` differs from the tree under review is stale: treat it as missing and re-run.
- Logs can contain environment output, so never print secrets and never attach a log to a PR or ticket unredacted.
- Logs are scratch: not committed, not a progress store, not state.

## Example

Plain redirection keeps `$?` right in sh, bash and zsh; `PIPESTATUS` is bash-only and reads empty in zsh.

```sh
dir=<scratchpad dir>   # no scratchpad: dir=$PWD/.agent-local/logs
log="$dir/suite-$(date +%Y%m%d-%H%M%S).log"
mkdir -p "$dir"
tree_state() { (cd "$(git rev-parse --show-toplevel)" && { git rev-parse HEAD; git diff HEAD --binary;
  git ls-files -oz --exclude-standard | xargs -0 cat; } | git hash-object --stdin); }
echo "state=$(tree_state)" >"$log"
<command> >>"$log" 2>&1
echo $? >"$log.exit"
echo "exit=$(cat "$log.exit") log=$log"
tail -n 20 "$log"
```

Wait on a background run, bounded to 10 minutes:

```sh
i=0; until [ -s "$log.exit" ] || [ "$i" -ge 120 ]; do sleep 5; i=$((i + 1)); done
```

A reader runs `tree_state` in the tree under review and compares it with the log's first line.
