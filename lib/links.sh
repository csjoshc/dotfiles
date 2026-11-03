# shellcheck shell=bash
# The base layer's link table and its path helper, shared by bootstrap.sh (install, --fix-links)
# and lib/status.sh. Needs REPO.

# Every link the base layer owns, as source then target. The install and --status both read this
# list, so a new link is checked the moment it is added.
BASE_LINKS=(
  zsh/zshrc                         "$HOME/.zshrc"
  zsh/starship.toml                 "$HOME/.config/starship.toml"
  git/ignore                        "$HOME/.config/git/ignore"
  git/guard/protect-branches.sh     "$HOME/.config/git/protect-branches"
  git/guard/protect-refs.sh         "$HOME/.config/git/protect-refs"
  git/guard/reject-agent-trailer.sh "$HOME/.config/git/reject-agent-trailer"
  git/guard/warn-leave-main.sh      "$HOME/.config/git/warn-leave-main"
  git/template                      "$HOME/.config/git/template"
  git/tidy.sh                       "$HOME/.local/bin/git-tidy"
  tools/dt.py                       "$HOME/.local/bin/dt"
  wezterm/wezterm.lua               "$HOME/.config/wezterm/wezterm.lua"
  wezterm/lib                       "$HOME/.config/wezterm/lib"
  wezterm/tmux                      "$HOME/.config/wezterm/tmux"
  nvim                              "$HOME/.config/nvim"
  wezterm/notify.sh                 "$HOME/.local/bin/wezterm-notify"
  wezterm/codex-notify.sh           "$HOME/.local/bin/wezterm-notify-codex"
  wezterm/opencode/wezterm-notify.js "$HOME/.config/opencode/plugins/wezterm-notify.js"
  # Warm Claude orange, so a Claude pane does not look like the Catppuccin WezTerm around it.
  claude/themes/claude-orange.json  "$HOME/.claude/themes/claude-orange.json"
  agents/memory-context.sh          "$HOME/.local/bin/agent-memory-context"
  agents/notes-store-check.sh     "$HOME/.local/bin/notes-store-check"
  # cc-safety-net's user policy: our secret stores on top of its built-in .env and SSH rules.
  agents/cc-safety-net/policy.json  "$HOME/.cc-safety-net/policy.json"
  # The one global agent memory file is versioned here so every machine gets the same rules;
  # the harness pointers below go through ~/AGENTS.md, so it is linked first.
  agents/AGENTS.md                  "$HOME/AGENTS.md"
  "$HOME/AGENTS.md"                 "$HOME/.codex/AGENTS.md"
  "$HOME/AGENTS.md"                 "$HOME/.config/opencode/AGENTS.md"
  # Freebuff reads only the home dot-file, so the same file needs a second name for it.
  "$HOME/AGENTS.md"                 "$HOME/.AGENTS.md"
)
abs_src() { if [[ $1 == /* ]]; then echo "$1"; else echo "$REPO/$1"; fi; }
