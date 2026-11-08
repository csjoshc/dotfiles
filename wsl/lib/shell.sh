# shellcheck shell=bash
# Caller provides REPO, DRY, STAMP, INCOMPLETE and lib/common.sh.
wsl_default_shell_status() {
  local user entry
  user=$(id -un) || return
  entry=$(getent passwd "$user") || return
  [[ ${entry##*:} == /usr/bin/zsh ]] || {
    echo "DRIFT    $user login shell is ${entry##*:}; expected /usr/bin/zsh"
    return 1
  }
}

wsl_default_shell() {
  local user entry account_home elevate=()
  user=$(id -un) || return
  entry=$(getent passwd "$user") || return
  account_home=${entry%:*}; account_home=${account_home##*:}
  [[ $account_home == "$HOME" ]] || {
    echo 'shell: HOME does not match the login account; refusing to change another account' >&2
    return 1
  }
  [[ ${entry##*:} != /usr/bin/zsh ]] || return 0
  ((DRY)) || [[ -x /usr/bin/zsh ]] || { echo 'shell: install Linux zsh before configuring the default' >&2; return 1; }
  ((EUID == 0)) || elevate=(sudo)
  run "${elevate[@]}" chsh -s /usr/bin/zsh "$user" || return
  ((DRY)) || wsl_default_shell_status
}

wsl_base_links() {
  WSL_BASE_LINKS=()
  WSL_BASE_LINKS+=(
    "$REPO/wsl/zshrc" "$HOME/.zshrc"
    "$REPO/zsh/starship.toml" "$HOME/.config/starship.toml"
    "$REPO/fresh/config.json" "$HOME/.config/fresh/config.json"
    "$REPO/fresh/init.ts" "$HOME/.config/fresh/init.ts"
    "$REPO/fresh/themes" "$HOME/.config/fresh/themes"
    "$REPO/git/ignore" "$HOME/.config/git/ignore"
    # Every guard the template's hooks exec by name; a missing pre-push guard blocks every push.
    "$REPO/git/guard/protect-branches.sh" "$HOME/.config/git/protect-branches"
    "$REPO/git/guard/protect-refs.sh" "$HOME/.config/git/protect-refs"
    "$REPO/git/guard/reject-agent-trailer.sh" "$HOME/.config/git/reject-agent-trailer"
    "$REPO/git/guard/warn-leave-main.sh" "$HOME/.config/git/warn-leave-main"
    "$REPO/git/template" "$HOME/.config/git/template"
    # The global AGENTS.md tells agents to run `git tidy` after a merge, on every machine.
    "$REPO/git/tidy.sh" "$HOME/.local/bin/git-tidy"
    "$REPO/tools/dt.py" "$HOME/.local/bin/dt"
    "$REPO/wsl/tmux.conf" "$HOME/.tmux.conf"
    "$REPO/wsl/notify.sh" "$HOME/.local/bin/bootstrap-notify"
    "$REPO/wsl/clone.sh" "$HOME/.local/bin/bootstrap-clone"
    "$REPO/wsl/fanout.sh" "$HOME/.local/bin/bootstrap-fanout"
    "$REPO/wsl/scrollback.py" "$HOME/.local/bin/bootstrap-save-scrollback"
    "$REPO/wsl/jump-agent.py" "$HOME/.local/bin/bootstrap-jump-agent"
    "$REPO/wsl/select-pane.py" "$HOME/.local/bin/bootstrap-select-pane"
    "$REPO/wsl/quick-select.py" "$HOME/.local/bin/bootstrap-quick-select"
    "$REPO/wsl/open-file.py" "$HOME/.local/bin/bootstrap-open-file"
    "$REPO/wsl/open-image.py" "$HOME/.local/bin/bootstrap-open-image"
    "$REPO/wsl/inline-image.py" "$HOME/.local/bin/bootstrap-inline-image"
    "$REPO/wsl/workspace.py" "$HOME/.local/bin/bootstrap-workspace"
    "$REPO/wsl/herdr_worktree.py" "$HOME/.local/bin/herdr-worktree"
    "$REPO/wsl/opencode/bootstrap-notify.js" "$HOME/.config/opencode/plugins/bootstrap-notify.js"
    "$REPO/wsl/omp/bootstrap-notify.js" "$HOME/.omp/agent/extensions/bootstrap-notify.js"
    "$REPO/agents/memory-context.sh" "$HOME/.local/bin/agent-memory-context"
    # Agents check the notes-store link before touching the vault (BOM.md#obsidian).
    "$REPO/agents/notes-store-check.sh" "$HOME/.local/bin/notes-store-check"
    # cc-safety-net's user policy: our secret stores on top of its built-in .env and SSH rules.
    "$REPO/agents/cc-safety-net/policy.json" "$HOME/.cc-safety-net/policy.json"
    # The global agent memory file is versioned in the repo; the harness pointers go through ~/AGENTS.md.
    "$REPO/agents/AGENTS.md" "$HOME/AGENTS.md"
    "$HOME/AGENTS.md" "$HOME/.codex/AGENTS.md"
    "$HOME/AGENTS.md" "$HOME/.config/opencode/AGENTS.md"
    # Freebuff reads only the home dot-file, so the same file needs a second name for it.
    "$HOME/AGENTS.md" "$HOME/.AGENTS.md"
  )
}

wsl_dotfiles_alias_setup() {
  local alias=$HOME/dotfiles
  [[ ${BOOTSTRAP_WSL_WINDOWS_HOST:-0} == 1 || $REPO == /mnt/* ]] || return 0
  if [[ -L $alias ]] && link_target_matches "$alias" "$REPO"; then return 0; fi
  if [[ -e $alias || -L $alias ]]; then
    echo "dotfiles: $alias exists and is not the Windows checkout; reconcile it by hand" >&2
    return 1
  else
    link_to "$REPO" "$alias" skip || return 1
  fi
}

wsl_dotfiles_alias_status() {
  local alias=$HOME/dotfiles
  [[ ${BOOTSTRAP_WSL_WINDOWS_HOST:-0} == 1 || $REPO == /mnt/* ]] || return 0
  if [[ -L $alias ]] && link_target_matches "$alias" "$REPO" && [[ -e $alias ]]; then return 0; fi
  echo "DRIFT    $alias (expected a link to the Windows checkout $REPO)"
  return 1
}

wsl_git_setup() {
  local dst=$HOME/.gitconfig src=$REPO/git/gitconfig existing
  if [[ -L $dst ]]; then
    if link_target_matches "$dst" "$src"; then
      run unlink "$dst" || return
    else
      echo "git: $dst is a foreign symlink; restore a physical local file first" >&2
      return 1
    fi
  fi
  [[ -f $src ]] || { echo "git: missing $src; restore the checkout" >&2; return 1; }
  # Include only once. Existing local credentials, identity and signing are untouched.
  existing=$(git config --file "$dst" --get-all include.path 2>/dev/null) || {
    [[ ! -e $dst ]] || git config --file "$dst" --list >/dev/null || return
  }
  if ! printf '%s\n' "$existing" | grep -Fxq -- "$src"; then
    run git config --file "$dst" --add include.path "$src" || return
  fi
  [[ -e $HOME/.gitconfig.local ]] || echo 'git: set your name/email in ~/.gitconfig.local (see git/gitconfig.local.example)'
}

wsl_configure_base() {
  local i src dst
  wsl_dotfiles_alias_setup || { INCOMPLETE=1; return 1; }
  wsl_base_links
  # Validate the checkout before replacing any local configuration.
  for ((i=0; i<${#WSL_BASE_LINKS[@]}; i+=2)); do
    src=${WSL_BASE_LINKS[i]}
    [[ $src == "$HOME/AGENTS.md" || -e $src ]] || {
      echo "base: missing $src; restore the checkout before configuring" >&2
      INCOMPLETE=1
      return 1
    }
  done
  wsl_git_setup || { INCOMPLETE=1; return 1; }
  for ((i=0; i<${#WSL_BASE_LINKS[@]}; i+=2)); do
    src=${WSL_BASE_LINKS[i]} dst=${WSL_BASE_LINKS[i+1]}
    # shellcheck disable=SC2034  # read by bootstrap-wsl.sh
    link_to "$src" "$dst" backup || { INCOMPLETE=1; return 1; }
  done
  if [[ ! -e $HOME/.claude/CLAUDE.md && ! -L $HOME/.claude/CLAUDE.md ]]; then
    run mkdir -p "$HOME/.claude" || return
    if (( DRY )); then echo '[dry-run] create ~/.claude/CLAUDE.md memory import';
    else printf '@%s/AGENTS.md\n' "$HOME" > "$HOME/.claude/CLAUDE.md" || return; fi
  fi
}

wsl_shell_status() {
  local i src dst bad=0
  wsl_dotfiles_alias_status || bad=1
  wsl_base_links
  for ((i=0; i<${#WSL_BASE_LINKS[@]}; i+=2)); do
    src=${WSL_BASE_LINKS[i]} dst=${WSL_BASE_LINKS[i+1]}
    if [[ ! -e $src || ! -L $dst ]] || ! link_target_matches "$dst" "$src" || [[ ! -e $dst ]]; then
      echo "DRIFT    $dst (expected link to $src)"
      bad=1
    fi
  done
  if [[ -L $HOME/.gitconfig ]] || ! git config --file "$HOME/.gitconfig" --get-all include.path 2>/dev/null | grep -Fxq -- "$REPO/git/gitconfig"; then
    echo 'DRIFT    ~/.gitconfig shared include missing or file is a symlink'; bad=1
  fi
  return "$bad"
}
