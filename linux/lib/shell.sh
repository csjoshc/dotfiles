# shellcheck shell=bash
# Portable Ubuntu login-shell and Git integration.
# Caller provides REPO, DRY and the run()/link helpers from utils/lib/common.sh.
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

