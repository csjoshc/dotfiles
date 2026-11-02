# Sourced from zsh/zshrc inside a native macOS Wave block. Local shells ignore connection init
# scripts (shellexec.go StartLocalShellProc), so the shell rc is the only hook point.
[[ -n ${WAVETERM_BLOCKID-} && ( -z ${WAVETERM_CONN-} || ${WAVETERM_CONN-} == local ) && -z ${TMUX-} ]] || return 0
typeset -g _bootstrap_wave_directory="${${(%):-%x}:A:h}"
export BOOTSTRAP_WAVE_DIR="$_bootstrap_wave_directory"
# A new shell must never inherit the previous shell's notification generation.
unset BOOTSTRAP_WAVE_TARGET
# Local shells honor the block's cmd:cwd, so unlike WSL no cd is needed before registering.
_bootstrap_wave_target=$(command python3 "$_bootstrap_wave_directory/runtime.py" register "$$" 2>/dev/null)
if [[ $? == 0 && -n $_bootstrap_wave_target ]]; then
  export BOOTSTRAP_WAVE_TARGET=$_bootstrap_wave_target
fi
unset _bootstrap_wave_target
# Wave sends xterm CSI for Option+arrows (macoptionismeta only changes letter keys); iTerm2/WezTerm
# remap them to ESC b/f in their own key maps, which Wave cannot do.
bindkey '\e[1;3D' backward-word
bindkey '\e[1;3C' forward-word
wave() { command python3 "$_bootstrap_wave_directory/cli.py" "$@"; }
