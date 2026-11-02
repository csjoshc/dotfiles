#!/usr/bin/env bash
# The trial snapshot intercepts native Wave only; the installed owner keeps other frontends.
set -euo pipefail
case ${1-} in
  waiting|error|done|ready|processing|idle|clear) ;;
  *) echo 'usage: wave-notify waiting|error|done|ready|processing|idle|clear' >&2; exit 2 ;;
esac
here=$(dirname "$(realpath -- "${BASH_SOURCE[0]}")")
if [[ -n ${WAVETERM_BLOCKID-} && ${WAVETERM_CONN-} == wsl://* && -z ${TMUX-} ]]; then
  [[ -n ${BOOTSTRAP_WAVE_TARGET-} ]] || { echo 'notify: Wave shell is not registered' >&2; exit 1; }
  exec python3 "$here/cli.py" status "$1"
fi
fallback=$HOME/.local/state/dotfiles/wave/notify-fallback
[[ -x $fallback ]] || fallback=$HOME/.local/bin/bootstrap-notify
if [[ ! -x $fallback || $(realpath -- "$fallback") == "$here/notify.sh" ]]; then
  echo 'notify: original notification dispatcher is unavailable' >&2
  exit 1
fi
exec "$fallback" "$@"
