#!/usr/bin/env bash
# Fan out the current tmux pane; every new program gets a separate worktree lease.
# Optional argv, like bootstrap-clone; otherwise inspect the foreground program.
set -euo pipefail
fail() { echo "fanout: $*" >&2; exit 1; }
if [[ -n ${HERDR_SOCKET_PATH:-} && -n ${HERDR_ACTIVE_PANE_ID:-${HERDR_PANE_ID:-}} ]]; then
  script_dir=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
  exec python3 "$script_dir/../herdr/herdr_commands.py" fanout "$@"
fi
[[ -n ${TMUX-} && ${TMUX_PANE-} =~ ^%[0-9]+$ ]] || fail 'run inside tmux'
script_dir=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
if (( $# == 0 )); then
  # A read loop, not mapfile: macOS ships bash 3.2.
  detected=()
  while IFS= read -r -d '' field; do detected+=("$field"); done < <(python3 "$script_dir/pane-command.py" "$TMUX_PANE")
  ((${#detected[@]})) || fail 'cannot identify the pane foreground program'
  cd -- "${detected[0]}" || fail 'source directory is unavailable'
  set -- "${detected[@]:1}"
fi
if [[ ${1-} == opencode || ${1-} == */opencode ]] &&
    python3 "$script_dir/../herdr/opencode_session_fanout.py" --has-explicit-session "$@"; then
  exec python3 "$script_dir/../herdr/opencode_session_fanout.py" "$@"
fi
read -r width height < <(tmux display-message -p -t "$TMUX_PANE" '#{pane_width} #{pane_height}')
[[ $width =~ ^[0-9]+$ && $height =~ ^[0-9]+$ ]] || fail 'cannot read pane dimensions'
rows=$((height / 22)); ((rows >= 1)) || rows=1; ((rows <= 2)) || rows=2
cols=$((width / 75)); ((cols >= 1)) || cols=1
((cols * rows <= 8)) || cols=$((8 / rows))
((cols * rows > 1)) || { echo 'fanout: pane is already at the minimum readable size'; exit 0; }

created=()
receipts=()
origin=$TMUX_PANE
rollback() {
  local result=$? pane index
  # A failed lease/launch leaves the original pane and all unrelated panes intact.
  if ((result != 0 && BASH_SUBSHELL == 0)); then
    # The +alternate form: bash 3.2 under set -u rejects an empty array.
    for pane in ${created[@]+"${created[@]}"}; do tmux kill-pane -t "$pane" 2>/dev/null || true; done
    for ((index=${#receipts[@]}-1; index>=0; index--)); do
      printf '%s' "${receipts[index]}" | python3 "$script_dir/../herdr/program_clone_lease.py" --rollback || true
    done
    echo 'fanout: failed; new-resource cleanup attempted; retained allocations are reported above' >&2
  fi
}
# Once per grid, not per cell: a sweep during the grid's own leases would contend for the pool.
sweep() { python3 "$script_dir/../herdr/program_clone_lease.py" --sweep-later "$PWD" || true; }
trap 'rollback; sweep' EXIT
clone_to() {
  local target=$1 direction=$2 percent=$3
  shift 3
  local receipt
  receipt=$(TMUX_PANE="$target" BOOTSTRAP_FANOUT_SOURCE_PANE="$origin" BOOTSTRAP_CLONE_FANOUT=1 \
    BOOTSTRAP_CLONE_DIRECTION="$direction" BOOTSTRAP_CLONE_PERCENT="$percent" \
    bash "$script_dir/clone.sh" "$@") || return 1
  if (( $# == 0 )); then
    last_pane=$receipt  # Bare shells do not acquire a worktree lease.
    created+=("$last_pane")
  else
    receipts+=("$receipt")
    last_pane=$(printf '%s' "$receipt" | python3 "$script_dir/../herdr/program_clone_lease.py" --pane) || return 1
  fi
  [[ $last_pane =~ ^%[0-9]+$ ]] || fail 'clone did not return a pane id'
}

# Subdivide only the source subtree. Global select-layout would move neighbors.
columns=("$TMUX_PANE")
rest=$TMUX_PANE
for ((remaining=cols; remaining>1; remaining--)); do
  clone_to "$rest" right "$(((remaining - 1) * 100 / remaining))" "$@"
  columns+=("$last_pane")
  rest=$last_pane
done
if ((rows == 2)); then
  for column in "${columns[@]}"; do clone_to "$column" down 50 "$@"; done
fi
echo "fanout: created $((${#created[@]} + ${#receipts[@]})) panes in a ${cols}x${rows} grid"
