# Loaded from ~/.zshrc.d/ only in panes started by native Windows WezTerm.
[[ ${WEZTERM_PANE-} == <-> && -n ${WEZTERM_WSL_BRIDGE-} && -n ${WEZTERM_AGENT_STATUS_DIR-} ]] || return 0
bindkey -e
bindkey '\e[1;5D' backward-word
bindkey '\e[1;5C' forward-word
# Alt+C is the terminal's Cmd+C equivalent. Keep fzf's directory picker on
# Ctrl+Alt+C instead; plain Ctrl+C keeps interrupting the foreground program.
(( ${+widgets[fzf-cd-widget]} )) && bindkey '\e^C' fzf-cd-widget
[[ ${HERDR_ENV-} == 1 ]] && return 0
zmodload -F zsh/files b:zf_mkdir b:zf_mv b:zf_rm
autoload -Uz add-zsh-hook

# The GUI cannot see Linux processes, so each pane records its shell: wsl_bridge.py reads the
# tty for the foreground program, and pid + start time reject a record left by a dead shell.
# `busy` says whether a command is running, so idle_windows.lua can tell a bare shell from a
# running program without a wsl.exe call per pane. A shell started with -c (clone and fan-out run
# `zsh -lic '<program>; exec zsh -l'`) is busy from the start: no preexec fires for that program.
# Builtins only, since this runs on every cd and around every command.
zf_mkdir -p $WEZTERM_AGENT_STATUS_DIR
typeset -g _wezterm_wsl_file=$WEZTERM_AGENT_STATUS_DIR/pane-$WEZTERM_PANE.json
typeset -g _wezterm_wsl_start=${${=${"$(</proc/$$/stat)"##*\) }}[20]}
typeset -gi _wezterm_wsl_busy=$(( ${#ZSH_EXECUTION_STRING} > 0 ))
_wezterm_wsl_write() {
  local cwd=${PWD//\\/\\\\} busy=false
  cwd=${cwd//\"/\\\"}; cwd=${cwd//$'\n'/\\n}; cwd=${cwd//$'\t'/\\t}
  (( _wezterm_wsl_busy )) && busy=true
  print -r -- "{\"cwd\": \"$cwd\", \"tty\": \"$TTY\", \"pid\": $$, \"start\": \"$_wezterm_wsl_start\", \"busy\": $busy}" \
    >| $_wezterm_wsl_file.$$ && zf_mv -f $_wezterm_wsl_file.$$ $_wezterm_wsl_file
}
_wezterm_wsl_record() {
  local url= c hex
  _wezterm_wsl_write
  local LC_ALL=C
  for c in ${(s::)PWD}; do
    if [[ $c == [A-Za-z0-9/._~-] ]]; then url+=$c; else printf -v hex '%%%02X' "'$c"; url+=$hex; fi
  done
  printf '\e]7;file://%s%s\e\\' $HOST $url
}
_wezterm_wsl_preexec() { _wezterm_wsl_busy=1; _wezterm_wsl_write }
# Only on the busy-to-idle edge, so a bare Enter at the prompt writes nothing.
_wezterm_wsl_precmd() { (( _wezterm_wsl_busy )) || return 0; _wezterm_wsl_busy=0; _wezterm_wsl_write }
_wezterm_wsl_forget() { zf_rm -f $_wezterm_wsl_file }
add-zsh-hook chpwd _wezterm_wsl_record
add-zsh-hook preexec _wezterm_wsl_preexec
add-zsh-hook precmd _wezterm_wsl_precmd
add-zsh-hook zshexit _wezterm_wsl_forget
_wezterm_wsl_record
