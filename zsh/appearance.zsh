# Light mode (Cmd+Shift+T) writes this word. Starship cannot pick a palette at runtime, so light
# mode points it at a cached copy naming "latte"; checked per prompt so a toggle shows on the next.
_appearance_file=${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/appearance
_starship_light=${XDG_CACHE_HOME:-$HOME/.cache}/dotfiles/starship-light.toml
_starship_appearance() {
  [[ -n $STARSHIP_CONFIG && $STARSHIP_CONFIG != "$_starship_light" ]] && return
  local src=$HOME/.config/starship.toml
  if [[ -r $_appearance_file && $(<"$_appearance_file") == light && -r $src ]]; then
    if [[ ! -f $_starship_light || $src -nt $_starship_light ]]; then
      mkdir -p "${_starship_light:h}"
      sed 's/^palette = "mocha"$/palette = "latte"/' "$src" >| "$_starship_light.$$" \
        && mv -f "$_starship_light.$$" "$_starship_light"
    fi
    export STARSHIP_CONFIG=$_starship_light
  else
    unset STARSHIP_CONFIG
  fi
}
if (( $+commands[starship] )); then
  autoload -Uz add-zsh-hook
  add-zsh-hook precmd _starship_appearance
fi
