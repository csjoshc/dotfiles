# No `cleanup`/zap: this only adds things, it never removes what you already have.
brew "git"
brew "git-delta"
brew "gh"
brew "jq"
brew "ripgrep"
brew "fd"
brew "fzf"
brew "zoxide"
brew "zsh-autosuggestions"
brew "zsh-syntax-highlighting"
brew "treehouse"
# Mac WezTerm backends (wezterm/lib/frontend.lua): Herdr is the default, tmux the explicit backup.
# Chafa encodes Kitty graphics for inline images under Herdr.
brew "herdr"
# The Herdr inspector split (prefix+i, docs/agentglass.md); not in homebrew-core, so its author's tap.
tap "bjoernschotte/tap"
brew "bjoernschotte/tap/agentglass"
brew "chafa"
brew "tmux"
brew "git-lfs"
brew "yq"
# Homebrew is the only uv install; a copy from uv's own installer in ~/.local/bin would shadow it.
brew "uv"
brew "mise"
brew "pre-commit"
brew "gitleaks"
# Pre-commit static analysis (language: system hooks). mypy comes from uv (uv tool install mypy).
brew "ruff"
brew "shellcheck"
brew "lua"
brew "selene"
brew "starship"
# Terminal editor (binary `fresh`); config and themes are linked from fresh/.
brew "fresh-editor"
# Browser automation for agents, a CLI; replaces the chrome-devtools and playwright MCP servers.
brew "agent-browser"
# Links ~/dotfiles/skills into every agent's skill root (config/skillshare.yaml); utils/lib/skills.sh drives it.
brew "skillshare"

# WezTerm (wezterm@nightly) is opt-in on Mac: ./bootstrap.sh --wezterm. OMP is not a cask; bootstrap.sh installs it.
cask "font-jetbrains-mono-nerd-font"
cask "iterm2"
cask "obsidian"
cask "visual-studio-code"
cask "opencode-desktop"
# Codex CLI; an npm global under mise is tied to one Node version and vanishes on upgrade.
cask "codex"
