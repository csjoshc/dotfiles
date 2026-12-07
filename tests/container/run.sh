#!/usr/bin/env bash
# Runs <command...> in a throwaway Ubuntu container on this checkout's tracked tree, tracked edits
# included. Untracked and ignored files never go in, and nothing of the checkout is mounted.
# Usage: tests/container/run.sh <command...>. Exit 3: no docker engine, and only that; suites report
# it as a skip. Otherwise the command's status, with its own 3 mapped to 1. A command still running after
# $CONTAINER_TEST_TIMEOUT seconds (600) is stopped with its container, and fails.
# On the clone a test-impact unit runs in ($TEST_IMPACT_ROOT, lib/tools/impact.py) the run also
# tells which files it read: test-impact takes reads from access times and sees none of the container's.
# A command that passed there fails with 1 when that list cannot be copied out of the container.
# The directory test-impact keeps its records in is mounted then, for a command that runs units of its own
# there (wsl/tests/run.sh, windows/tests/run.ps1): the container does not last, and the records have to.
set -uo pipefail
(($#)) || { echo "usage: tests/container/run.sh <command...>" >&2; exit 2; }
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$here/../.." && pwd)
. "$repo/lib/host_env.sh"
# Not for a repository one of the unit's tests made: that one is no clone of test-impact's.
traced=""
[[ -n ${TEST_IMPACT_READS-} && $repo -ef ${TEST_IMPACT_ROOT-} ]] && traced=1

if [[ -z ${_DOTFILES_CONTAINER_GATE-} ]]; then
  if ! command -v docker >/dev/null || ! docker info >/dev/null 2>&1; then
    echo "missing: docker (start Docker Desktop or colima start)" >&2
    exit 3
  fi
  # One run per host across worktrees and agents: concurrent runs slow every test.
  # gate_lock.py execs this script again with the lock held; exec keeps $$, so the label stays true.  link-ok: base package owns the repository tooling
  # A fixed path, not $TMPDIR: harness sandboxes set their own, which would make a second gate.
  _DOTFILES_CONTAINER_GATE=1 exec python3 -B -I "$repo/lib/tools/gate_lock.py" \
    "/tmp/dotfiles-container-gate-$(id -u).lock" "container gate" "$repo pid $$" "$here/run.sh" "$@"
fi
unset _DOTFILES_CONTAINER_GATE

name=dotfiles-test-$$
watch=
# The sleep first: left behind, it would keep the caller's pipe open until it ends.
unwatch() { [[ -z $watch ]] || { pkill -P "$watch"; kill "$watch"; } 2>/dev/null; }
trap 'unwatch; docker rm -f "$name" >/dev/null 2>&1' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# A SIGKILLed run leaves its --rm container running. An orphan is a container whose owner, the pid in its
# name, is gone; one with a live owner belongs to a run that does not take this gate (a worktree on an
# older helper) and is left alone. A reused pid only defers that sweep to the next run.
orphans=""
for other in $(docker ps -a --filter name=^dotfiles-test- --format '{{.Names}}'); do
  kill -0 "${other#dotfiles-test-}" 2>/dev/null || orphans+=" $other"
done
# shellcheck disable=SC2086 # names, one per word; macOS bash 3.2 has no mapfile
[[ -z $orphans ]] || docker rm -f $orphans >/dev/null 2>&1

# A throwaway identity: stash create makes a commit even where the caller has none configured.
# A sha, not HEAD, so the build and the run read one commit even if HEAD moves in between.
# test-impact's clone has every file committed, and stash create would read its index: every file name, to it.
# The refresh first: stash create exits 1 with no output when a file's stat changed but its content did not.
tree=""
if [[ -z $traced ]]; then
  git -C "$repo" update-index -q --refresh >/dev/null
  tree=$(git -C "$repo" -c user.name=container-gate -c user.email=container-gate@localhost stash create) || exit
fi
[[ -n $tree ]] || tree=$(git -C "$repo" rev-parse --verify HEAD) || exit

# The build context is only what the Dockerfile copies, not the repo.
context=(tests/container/Dockerfile pyproject.toml uv.lock lib/platform/packages.sh wsl/packages.tsv)  # link-ok: base package owns the platform library
# Held, not -q: -q drops the failing step's output, which is what names the cause.
if ! build_log=$(git -C "$repo" archive "$tree" -- "${context[@]}" |
    docker build -t dotfiles-test -f tests/container/Dockerfile - 2>&1); then
  printf '%s\n' "$build_log" >&2
  echo "container image build failed" >&2
  exit 1
fi

# -f: a tracked file that matches .gitignore is still part of the tree.
inner='mkdir ~/work && tar -x -C ~/work && cd ~/work && git init -q && git add -Af &&
  git -c user.name=t -c user.email=t@localhost commit -qm tree && exec "$@"'
flags=(--rm)
if [[ -n $traced ]]; then
  # Every file and directory gets an old access time before the command, and the ones whose time moved are
  # listed after it, in the file the command may add paths to itself. relatime moves an access time only when
  # it is not after the modification time, hence two old years. The files are older than git's index, or git
  # would reread each to see whether it changed; so would a change time it trusted, and its own upkeep.
  inner='mkdir ~/work && tar -x -C ~/work && cd ~/work && find . -exec touch -h -d "2001-01-01" {} + &&
    git init -q && git config core.trustctime false && git config gc.auto 0 && git add -Af &&
    git -c user.name=t -c user.email=t@localhost commit -qm tree &&
    find . -path ./.git -prune -o -exec touch -a -h -d "2000-01-01" {} + && touch -a -d "2000-01-01" .git/index || exit
    "$@"; status=$?
    { find . -path ./.git -prune -o \( -type f -o -type l \) -newerat "2000-01-02" -printf "%P\n" -o \
        -type d -newerat "2000-01-02" -printf "%p/\n"
      find .git/index -newerat "2000-01-02" -printf ":names\n"; } >>"$TEST_IMPACT_READS"
    exit $status'
  # Kept after it exits, for its list of reads; the EXIT trap removes it.
  flags=(-e TEST_IMPACT_READS=/tmp/test-impact-reads -e TEST_IMPACT_ROOT=/home/tester/work -e TEST_IMPACT_PROVE)
  [[ -z ${TEST_IMPACT_STORE-} ]] || flags+=(-v "$TEST_IMPACT_STORE:/test-impact-store" -e TEST_IMPACT_STORE=/test-impact-store)
fi
# In the background so an INT or TERM runs its trap now, not when docker run returns.
git -C "$repo" archive "$tree" |
  docker run "${flags[@]}" -i --init --name "$name" -e TESTS_FAST dotfiles-test bash -c "$inner" bash "$@" &
running=$!
# A command that never ends would hold the host-wide lock, and every later container run with it.
limit=${CONTAINER_TEST_TIMEOUT:-600}
# Its own stderr is dropped: bash reports there the sleep that is ended below.
{ sleep "$limit" && echo "container: no end in $limit s; stopping $name" >&3 && docker rm -f "$name" >/dev/null; } 3>&2 2>/dev/null &
watch=$!
wait $running
status=$?
# Stopped: whatever docker run made of its container going away is not the command's status.
kill -0 $watch 2>/dev/null || status=124
unwatch
if [[ -n $traced ]]; then
  # A command that got to run leaves the file, if only an empty one, so a copy that fails has lost the list.
  lost=$({ docker cp "$name:/tmp/test-impact-reads" - | tar -xO >>"$TEST_IMPACT_READS"; } 2>&1) || {
    # Only a pass is recorded, with these reads as its inputs: short of some, a later change would rerun nothing.
    if ((status == 0)); then
      # The first failure names the cause; a second tool on the empty stream would hide it.
      echo "container: the files read in $name could not be copied out, so this run does not pass: $(head -1 <<<"$lost")" >&2
      status=1
    fi
  }
  # The image is built from these as git holds them, which reads no file either.
  printf '%s\n' "${context[@]}" >>"$TEST_IMPACT_READS"
fi
# 3 means no engine to the suites; pytest exits 3 on an internal error, so it reads as a failure.
((status == 3)) && status=1
exit "$status"
