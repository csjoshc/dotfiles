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
# Argument completer; zsh/zshrc sources it after compinit so its compdefs shadow stock ones.
brew "carapace"
brew "treehouse"
# Mac WezTerm backends (wezterm/lib/frontend.lua): Herdr is the default, tmux the explicit backup.
# Chafa encodes Kitty graphics for inline images under Herdr.
brew "herdr"
brew "chafa"
brew "tmux"
brew "git-lfs"
brew "yq"
# Homebrew is the only uv install; a copy from uv's own installer in ~/.local/bin would shadow it.
brew "uv"
brew "mise"
brew "pre-commit"
brew "gitleaks"
# Credential stores are sops dotenv files unlocked by an age key on this machine (bin/secrets.py).
brew "sops"
brew "age"
# Pre-commit static analysis (language: system hooks). mypy comes from uv (uv tool install mypy).
brew "ruff"
brew "shellcheck"
brew "lua"
brew "selene"
brew "starship"
# Terminal editor (binary `fresh`); config and themes are linked from fresh/.
brew "fresh-editor"

# av: rendered markdown pages (cmark-gfm).
brew "cmark-gfm"
# Browser automation for agents, a CLI; replaces the chrome-devtools and playwright MCP servers.
brew "agent-browser"
# Agent ticket tracker (`bd`); the database lives under .agent-local/beads (BOM.md).
brew "beads"
# One-shot model calls an agent makes itself (local llama.cpp or a keyed provider), and repo-to-prompt packing.
brew "llm"
brew "repomix"
# Links ~/dotfiles/skills into every agent's skill root (config/skillshare.yaml); utils/lib/skills.sh drives it.
brew "skillshare"
# Builds Freebuff with the Herdr reporter (freebuff/build-herdr.sh); WSL downloads its own.
brew "bun"
# OpenCode CLI (binary `opencode`). A third-party tap: a new Mac runs `brew trust anomalyco/tap` first (BOM.md).
tap "anomalyco/tap"
brew "anomalyco/tap/opencode-v2"

# WezTerm (wezterm@nightly) is opt-in on Mac: ./bootstrap.sh --wezterm. OMP is not a cask; bootstrap.sh installs it.
cask "font-jetbrains-mono-nerd-font"
cask "iterm2"
cask "obsidian"
cask "visual-studio-code"
cask "opencode-desktop"
# Codex CLI; an npm global under mise is tied to one Node version and vanishes on upgrade.
cask "codex"
