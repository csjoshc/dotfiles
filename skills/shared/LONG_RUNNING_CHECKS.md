# Long-running checks

Applies to any command expected to take over 30 seconds: test suites, builds, repo-wide linters, integration gates, installs.
Other skills link here; they do not restate it.

## Rules

- Redirect full output to a log file in the session scratchpad directory when the harness provides one, else `.agent-local/logs/` (globally gitignored).
- Name it `<suite>-<yyyymmdd-hhmmss>.log`.
- Keep logs out of the repo tree and out of `/tmp` unless the user asked.
- Run the command in the background when the harness supports it, and wait with an until-loop or the harness's monitor.
- Never end the turn while the command is still running; an interim report is not a result.
- Report the command, the exit code, the absolute log path, and the last 20 lines or the first failing lines.
- Never paste the whole log.
- Name a failure from the log (suite and test name), not from a summary count.
- Re-running a suite just to find the failing line is a smell; read the log.
- Reviewers and `verify` read the log and the exit code, not the agent's own summary.
- Logs can contain environment output, so never print secrets and never attach a log to a PR or ticket unredacted.
- Logs are scratch: not committed, not a progress store, not state.

## Example

```bash
log="${LOG_DIR:-.agent-local/logs}/suite-$(date +%Y%m%d-%H%M%S).log"
mkdir -p "$(dirname "$log")"
set -o pipefail
<command> 2>&1 | tee "$log"
echo "exit=${PIPESTATUS[0]} log=$(cd "$(dirname "$log")" && pwd)/$(basename "$log")"
tail -n 20 "$log"
```
