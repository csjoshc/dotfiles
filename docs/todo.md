# Planned additions

Gaps found in the 2026-10-21 review, with what each one is and why it earns a place here.
Each is a setup step on a new Mac, so each is a line in `BOM.md` or the Brewfile; `bootstrap.sh` only when it is deterministic.
Order is by payoff per line of code.

## 1. macOS `defaults` block

Done for press-and-hold and the five smart substitutions (six lines in `bootstrap.sh`, listed in `BOM.md`). Left:
Candidates: `KeyRepeat 2` and `InitialKeyRepeat 15` (fast key repeat), Finder `AppleShowAllExtensions` and `ShowPathbar`, `com.apple.screencapture location`, Dock autohide.
Why: these are the only ergonomics still on factory settings.
Key repeat and press-and-hold affect every terminal, nvim and TUI agent session; nothing in the repo reaches them today.
It is also the part of a Mac setup that is lost first on a new machine, since none of it lives in a dotfile.
Caveat: some keys need a logout or `killall Finder`/`killall Dock` to apply; print that instead of killing apps.

## 2. SSH key and commit signing on a fresh machine (implemented)

`bootstrap.sh` creates `~/.ssh/id_ed25519` on the login home when it is missing, adds it to the agent with the keychain flag, writes `~/.ssh/allowed_signers` and prints the `gh ssh-key add` commands; the upload stays manual.

## 3. Homebrew on a fresh machine (implemented)

`bootstrap.sh` runs Homebrew's official installer when `brew` is missing, from a terminal only, and stops on failure.
The installer brings the Command Line Tools it needs, so bootstrap does not call `xcode-select --install` itself (`BOM.md` prefers bottles over developer tools).

## 4. Keyboard remap: Karabiner-Elements

What: `brew install --cask karabiner-elements` plus a tracked `karabiner/karabiner.json` linked into `~/.config/karabiner/`.
One rule: Caps Lock sends Escape when tapped and Ctrl when held (or Hyper, see below).
Why: Caps Lock is the best key on the board and does nothing useful.
Esc-on-tap and Ctrl-on-hold are the two most-pressed modifiers in nvim, tmux-style pane keys and every TUI agent, and today both need a pinky stretch.
This is the single highest-leverage ergonomic change left, and it is one JSON file.
Caveat: Karabiner needs a one-time Input Monitoring approval in System Settings, which cannot be scripted; print the reminder.

## 5. Window placement: AeroSpace (or Rectangle)

What: `brew install --cask nikitabobko/tap/aerospace` plus a tracked `aerospace.toml` linked to `~/.aerospace.toml`.
Why: the repo manages panes inside one terminal window well (fan-out, jump, split), and nothing outside it.
Placing iTerm2 next to VS Code and Obsidian is still a mouse drag.
AeroSpace gives i3-style tiling and keyboard workspaces (one per tool: terminal, editor, notes, browser) without disabling SIP, and its config is one TOML file.
If tiling is too much change, Rectangle is the smaller step: a cask and a handful of Cmd+Opt+arrow snap shortcuts, with no workspace model.
Pairs with the Hyper key from item 4, so `Hyper+T` means terminal everywhere.

## 6. `mise` in place of nvm (implemented)

The Brewfile installs mise; zsh activates it and removes inherited nvm paths.
Project `.nvmrc` files still select Node versions, and uv retains Python environment ownership.
Choose a machine default explicitly; migration must preserve any active global npm tools before switching.

## 7. Shell quality-of-life formulae

Candidates: `atuin` (searchable history, optional sync), `bat`, `eza`, `lazygit`, `direnv`.
`git-delta` is installed and configured for unified diffs; side-by-side is off for narrow panes.
Why: cheap, common in every current setup, and each covers something done by hand now (history search, readable diffs, per-repo env).
Caveat: `atuin` replaces Ctrl+R from fzf; pick one.
Add only what gets used; the Brewfile is deliberately small.

## 8. OMP tests out of `wezterm/`

Moot in part: `omp-defaults.sh` and the three `omp_*_test.sh` files are gone; the OMP config defaults are a `BOM.md` line.
What is left is `wezterm/omp/e2e_test.py` and its selectors in `run_dispatch.sh`, which could move to `omp/` since only the `--interaction` mode needs WezTerm.

## 9. Unified migration is not load-bearing yet

Do not call it load-bearing or show its PR for review until `~/bootstrap` and `~/.skills` are deleted, every config, app, shell, Brew, CLI, Obsidian, skills, agent and sync setup is reproducible from dotfiles guidance alone, and no stale elements remain.
