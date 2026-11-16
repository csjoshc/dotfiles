# A multi-line paste at an empty prompt goes through paste_rejoin.py beside this file, which rejoins the rows of a
# command an agent's TUI hard-wrapped. It guesses, so the copied text goes in first as its own undo
# step: one undo brings it back.
_paste_rejoin_script=${${(%):-%x}:A:h}/paste_rejoin.py
_paste_rejoin() {
  emulate -L zsh
  local raw fixed typed=$BUFFER$PREBUFFER
  zle .bracketed-paste raw
  # Hand the text back to the stock widget, so an untouched paste behaves as it always did.
  zle -U - "$raw"$'\e[201~'
  zle .bracketed-paste -- "$@"
  [[ -z $typed && $raw == *$'\n'* ]] || return 0
  # -I: no site or user paths, which takes a quarter off the interpreter's start-up.
  fixed=$(print -rn -- "$raw" | command python3 -I "$_paste_rejoin_script" 2>/dev/null) || return 0
  zle split-undo
  BUFFER=$fixed
  CURSOR=$#BUFFER
  zle -M 'paste unwrapped; undo restores the copied text'
}
zle -N bracketed-paste _paste_rejoin
