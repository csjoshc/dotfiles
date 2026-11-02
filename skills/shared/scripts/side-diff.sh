#!/usr/bin/env bash
# Open a git diff beside the agent's pane so the user can read it while the agent talks.
# Usage: side-diff.sh <rev-range>   (run from inside the repo, e.g. side-diff.sh main...)
# Uses delta for navigable unified diffs. Output and exit codes are side-pane.sh's.
set -euo pipefail

range=${1:?usage: side-diff.sh <rev-range>}
cd "$(git rev-parse --show-toplevel)"
git rev-parse "$range" >/dev/null 2>&1 || { echo "side-diff: unknown revision in '$range'" >&2; exit 1; }
command -v delta >/dev/null || { echo "side-diff: delta is required (git-delta)" >&2; exit 1; }

view="GIT_PAGER='delta --navigate' git diff --no-ext-diff $(printf %q "$range")"
exec "$(cd -P "$(dirname "$0")" && pwd)/side-pane.sh" run "$view"
