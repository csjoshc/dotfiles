#!/usr/bin/env bash
# Explicit argv contract: bootstrap-clone <program> [args...]. Never type commands
# into an existing shell or relaunch in the source checkout on a lease failure.
set -euo pipefail
fail() { echo "clone: $*" >&2; exit 1; }
if [[ -n ${HERDR_SOCKET_PATH:-} && -n ${HERDR_ACTIVE_PANE_ID:-${HERDR_PANE_ID:-}} ]]; then
  script_dir=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
  exec python3 "$script_dir/../herdr/herdr_commands.py" clone "${BOOTSTRAP_CLONE_DIRECTION:-down}" "$@"
fi
[[ -n ${TMUX-} && -n ${TMUX_PANE-} ]] || fail 'run inside tmux'
[[ $TMUX_PANE =~ ^%[0-9]+$ ]] || fail 'invalid TMUX_PANE'
# Internal layout controls let fan-out subdivide only the chosen pane subtree.
case ${BOOTSTRAP_CLONE_DIRECTION:-down} in
  right) split_direction=-h ;;
  down) split_direction=-v ;;
  *) fail 'split direction must be right or down' ;;
esac
split_percent=${BOOTSTRAP_CLONE_PERCENT:-50}
[[ $split_percent =~ ^([1-9]|[1-9][0-9])$ ]] || fail 'split percentage must be 1 through 99'
if (( $# == 0 )); then
  script_dir=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
  # A read loop, not mapfile: macOS ships bash 3.2.
  detected=()
  while IFS= read -r -d '' field; do detected+=("$field"); done < <(python3 "$script_dir/pane-command.py" "$TMUX_PANE")
  ((${#detected[@]})) || fail 'cannot identify the pane foreground program'
  cd -- "${detected[0]}" || fail 'source directory is unavailable'
  set -- "${detected[@]:1}"
  if (( $# == 0 )); then
    exec tmux split-window -d -P -F '#{pane_id}' "$split_direction" -l "$split_percent%" -t "$TMUX_PANE" -c "$PWD"
  fi
fi
# The same argv parser protects native WezTerm and tmux. Explicit local
# sessions use the existing ownership/fork transaction; fresh launches share leases.
script_dir=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
if [[ ${1##*/} == opencode ]]; then
  session=$(python3 "$script_dir/../herdr/opencode_session_owner.py" "$@") || exit 1
  if [[ -n $session ]]; then
    [[ ${BOOTSTRAP_CLONE_FANOUT-} != 1 ]] || fail 'OpenCode resumed fan-out needs session/lease rollback support'
    exec python3 "$script_dir/../herdr/opencode_session_clone.py" "$@"
  fi
fi

if [[ ${BOOTSTRAP_CLONE_FANOUT-} == 1 ]]; then
  script_dir=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
  exec python3 "$script_dir/../herdr/program_clone_lease.py" "$@"
fi
script_dir=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
exec python3 "$script_dir/../herdr/program_clone_lease.py" --single "$@"
