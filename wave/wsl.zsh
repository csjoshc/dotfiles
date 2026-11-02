# Source from Wave's connection init after its native block context is available.
[[ -n ${WAVETERM_BLOCKID-} && ${WAVETERM_CONN-} == wsl://* && -z ${TMUX-} ]] || return 0
typeset -g _bootstrap_wave_directory="${${(%):-%x}:A:h}"
# A new shell must never inherit the previous shell's notification generation.
unset BOOTSTRAP_WAVE_TARGET
_bootstrap_wave_target=$(command python3 "$_bootstrap_wave_directory/runtime.py" register "$$")
if [[ $? == 0 && -n $_bootstrap_wave_target ]]; then
  export BOOTSTRAP_WAVE_TARGET=$_bootstrap_wave_target
fi
unset _bootstrap_wave_target
wave() { command python3 "$_bootstrap_wave_directory/cli.py" "$@"; }
