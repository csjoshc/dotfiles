#!/usr/bin/env bash
# Runs <command...> in a throwaway Ubuntu container on this checkout's tracked tree, tracked edits
# included. Untracked and ignored files never go in, and nothing is mounted.
# Usage: tests/container/run.sh <command...>. Exit 3: no docker engine, and only that; suites report
# it as a skip. Otherwise the command's status, with its own 3 mapped to 1.
set -uo pipefail
(($#)) || { echo "usage: tests/container/run.sh <command...>" >&2; exit 2; }
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$here/../.." && pwd)
. "$repo/tests/host_env.sh"

if [[ -z ${_DOTFILES_CONTAINER_GATE-} ]]; then
  if ! command -v docker >/dev/null || ! docker info >/dev/null 2>&1; then
    echo "missing: docker (start Docker Desktop or colima start)" >&2
    exit 3
  fi
  # One run per host across worktrees and agents: concurrent runs slow every test past its budget.
  # gate_lock.py execs this script again with the lock held; exec keeps $$, so the label stays true.
  # A fixed path, not $TMPDIR: harness sandboxes set their own, which would make a second gate.
  _DOTFILES_CONTAINER_GATE=1 exec python3 -B -I "$repo/skills/shared/scripts/gate_lock.py" \
    "/tmp/dotfiles-container-gate-$(id -u).lock" "container gate" "$repo pid $$" "$here/run.sh" "$@"
fi
unset _DOTFILES_CONTAINER_GATE

name=dotfiles-test-$$
trap 'docker rm -f "$name" >/dev/null 2>&1' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# A SIGKILLed run leaves its --rm container running. An orphan is a container whose owner, the pid in its
# name, is gone; one with a live owner belongs to a run that does not take this gate (a worktree on an
# older helper) and is left alone. A reused pid only defers that sweep to the next run.
orphans=""
for name in $(docker ps -a --filter name=^dotfiles-test- --format '{{.Names}}'); do
  kill -0 "${name#dotfiles-test-}" 2>/dev/null || orphans+=" $name"
done
# shellcheck disable=SC2086 # names, one per word; macOS bash 3.2 has no mapfile
[[ -z $orphans ]] || docker rm -f $orphans >/dev/null 2>&1

# A throwaway identity: stash create makes a commit even where the caller has none configured.
# A sha, not HEAD, so the build and the run read one commit even if HEAD moves in between.
tree=$(git -C "$repo" -c user.name=container-gate -c user.email=container-gate@localhost stash create) || exit
[[ -n $tree ]] || tree=$(git -C "$repo" rev-parse --verify HEAD) || exit

# The build context is only what the Dockerfile copies, not the repo.
# Held, not -q: -q drops the failing step's output, which is what names the cause.
if ! build_log=$(git -C "$repo" archive "$tree" -- tests/container/Dockerfile pyproject.toml uv.lock \
    linux/lib/packages.sh wsl/packages.tsv | docker build -t dotfiles-test -f tests/container/Dockerfile - 2>&1); then
  printf '%s\n' "$build_log" >&2
  echo "container image build failed" >&2
  exit 1
fi

# -f: a tracked file that matches .gitignore is still part of the tree.
inner='mkdir ~/work && tar -x -C ~/work && cd ~/work && git init -q && git add -Af &&
  git -c user.name=t -c user.email=t@localhost commit -qm tree && exec "$@"'
# In the background so an INT or TERM runs its trap now, not when docker run returns.
git -C "$repo" archive "$tree" |
  docker run --rm -i --init --name "$name" -e TEST_BUDGETS -e TESTS_FAST dotfiles-test bash -c "$inner" bash "$@" &
wait $!
status=$?
# 3 means no engine to the suites; pytest exits 3 on an internal error, so it reads as a failure.
((status == 3)) && status=1
exit "$status"
