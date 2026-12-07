# shellcheck shell=bash
# Portable Ubuntu login-shell and Git integration.
# Caller provides REPO, DRY and the run()/link helpers from lib/shell/common.sh.
linux_default_shell_status() {
  local user entry
  user=$(id -un) || return
  entry=$(getent passwd "$user") || return
  [[ ${entry##*:} == /usr/bin/zsh ]] || {
    echo "DRIFT    $user login shell is ${entry##*:}; expected /usr/bin/zsh"
    return 1
  }
}

linux_default_shell() {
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
  ((DRY)) || linux_default_shell_status
}

linux_git_setup() {
  if [[ -z ${GITCONFIG_SRC-} ]]; then echo "linux_git_setup: GITCONFIG_SRC is not set (the caller names the tracked gitconfig)" >&2; return 1; fi
  local dst=$HOME/.gitconfig src=$GITCONFIG_SRC existing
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
  [[ -e $HOME/.gitconfig.local ]] || echo 'git: set your name/email in ~/.gitconfig.local (see the example in the git folder)'
}

# Fails before any local file is replaced when a link source is missing: the checkout
# is restored first, never worked around. Takes the link table as source/target pairs;
# needs abs_src from utils/lib/links.sh.
linux_link_sources_check() {
  local src
  while (($#)); do
    abs_src "$1"; src=$REPLY
    [[ $src == "$HOME/AGENTS.md" || -e $src ]] || {
      printf 'base: missing %s; restore the checkout before configuring\n' "$src" >&2
      return 1
    }
    shift 2
  done
}

# A physical ~/.gitconfig carries the shared include (linux_git_setup writes it); a symlink is drift.
linux_git_include_status() {
  if [[ -z ${GITCONFIG_SRC-} ]]; then echo "linux_git_include_status: GITCONFIG_SRC is not set (the caller names the tracked gitconfig)" >&2; return 1; fi
  if [[ -L $HOME/.gitconfig ]] || ! git config --file "$HOME/.gitconfig" --get-all include.path 2>/dev/null |
    grep -Fxq -- "$GITCONFIG_SRC"; then
    echo 'DRIFT    ~/.gitconfig shared include missing or file is a symlink'
    return 1
  fi
}

