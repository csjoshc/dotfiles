#!/usr/bin/env bash
# Runs <command...> in a throwaway Ubuntu container on this checkout's tracked tree, tracked edits
# included. Untracked and ignored files never go in, and nothing is mounted.
# Usage: tests/container/run.sh <command...>. Exit 3: no docker engine; suites report it as a skip.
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
  _DOTFILES_CONTAINER_GATE=1 exec python3 -B -I "$here/gate_lock.py" \
    "${TMPDIR:-/tmp}/dotfiles-container-gate.lock" "$repo pid $$" "$here/run.sh" "$@"
fi
unset _DOTFILES_CONTAINER_GATE

name=dotfiles-test-$$
trap 'docker rm -f "$name" >/dev/null 2>&1' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# A throwaway identity: stash create makes a commit even where the caller has none configured.
tree=$(git -C "$repo" -c user.name=container-gate -c user.email=container-gate@localhost stash create) || exit
tree=${tree:-HEAD}

# The build context is only what the Dockerfile copies, not the repo.
git -C "$repo" archive "$tree" -- tests/container/Dockerfile pyproject.toml uv.lock wsl/lib/packages.sh wsl/packages.tsv |
  docker build -q -t dotfiles-test -f tests/container/Dockerfile - >/dev/null ||
  { echo "container image build failed" >&2; exit 1; }

# -f: a tracked file that matches .gitignore is still part of the tree.
inner='mkdir ~/work && tar -x -C ~/work && cd ~/work && git init -q && git add -Af &&
  git -c user.name=t -c user.email=t@localhost commit -qm tree && exec "$@"'
# In the background so an INT or TERM runs its trap now, not when docker run returns.
git -C "$repo" archive "$tree" |
  docker run --rm -i --init --name "$name" -e TEST_BUDGETS -e TESTS_FAST dotfiles-test bash -c "$inner" bash "$@" &
wait $!
