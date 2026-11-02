# Source from Wave's connection init after its native block context is available.
[[ -n ${WAVETERM_BLOCKID-} && ${WAVETERM_CONN-} == wsl://* && -z ${TMUX-} ]] || return 0
typeset -g _bootstrap_wave_directory="${${(%):-%x}:A:h}"
export BOOTSTRAP_NOTIFY_BIN="$_bootstrap_wave_directory/notify.sh"
export WEZTERM_NOTIFY_BIN="$BOOTSTRAP_NOTIFY_BIN"
# A new shell must never inherit the previous shell's notification generation.
unset BOOTSTRAP_WAVE_TARGET
# Wave 0.14.5 StartWslShellProc ignores cmd:cwd; change the actual shell before registration.
_bootstrap_wave_cwd=$(command wsh -b "block:$WAVETERM_BLOCKID" getmeta --raw cmd:cwd) || return 1
if [[ -n $_bootstrap_wave_cwd && $_bootstrap_wave_cwd != null ]]; then
  if [[ $_bootstrap_wave_cwd != /* || $_bootstrap_wave_cwd == *[$'\x01-\x1f\x7f']* ]]; then
    print -u2 'wave: invalid native block working directory'
    unset _bootstrap_wave_cwd
    return 1
  fi
  builtin cd -- "$_bootstrap_wave_cwd" || { unset _bootstrap_wave_cwd; return 1; }
fi
unset _bootstrap_wave_cwd
_bootstrap_wave_target=$(command python3 "$_bootstrap_wave_directory/runtime.py" register "$$")
if [[ $? == 0 && -n $_bootstrap_wave_target ]]; then
  export BOOTSTRAP_WAVE_TARGET=$_bootstrap_wave_target
fi
unset _bootstrap_wave_target
wave() { command python3 "$_bootstrap_wave_directory/cli.py" "$@"; }
