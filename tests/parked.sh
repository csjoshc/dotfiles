#!/usr/bin/env bash
# Runs the tests parked as comments, in parallel, in a throwaway worktree of HEAD.
# Opt-in only: tests/run.sh and the fast gate never call this, so the live suite keeps its time.
# A body that no longer matches the code fails here and is a report, not a gate.
# Usage: tests/parked.sh [--list] [--keep] [--serial] [--workers N] [--filter TEXT] [-- <pytest args>]
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
. "$here/host_env.sh"
cd "$repo" || exit 1
exec uv run python3 -B "$here/parked.py" "$@"
