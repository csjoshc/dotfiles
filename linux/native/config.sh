# shellcheck shell=bash
. "$REPO/linux/lib/config.sh"
. "$REPO/utils/lib/links.sh"
. "$REPO/utils/lib/status.sh"

LINUX_PACKAGE_DIR=$REPO/linux/native
# The Linux zshrc uses native commands. WSL's tmux config and GUI helpers stay WSL-only.
BASE_LINKS=("${SHARED_LINKS[@]}"
  git/gh-guard.sh "$HOME/.local/bin/gh"
  wsl/zshrc "$HOME/.zshrc"
)

native_linux_platform() {
  local release
  [[ $(uname -s) == Linux ]] || { linux_package_error 'native Linux is required'; return 1; }
  release=$(uname -r | tr '[:upper:]' '[:lower:]') || return
  case $release in
    *microsoft*|*wsl*) linux_package_error 'use bootstrap-wsl.sh inside WSL'; return 1 ;;
  esac
  linux_platform
}

native_linux_setup() {
  local i
  for ((i=0; i<${#BASE_LINKS[@]}; i+=2)); do
    abs_src "${BASE_LINKS[i]}"
    [[ $REPLY == "$HOME/AGENTS.md" || -e $REPLY ]] || {
      printf 'base: missing %s; restore the checkout before configuring\n' "$REPLY" >&2
      return 1
    }
  done
  linux_git_setup
  base_links_install
}

native_linux_status() {
  native_linux_platform || return
  local failed=0
  base_links_status || failed=1
  if [[ -L $HOME/.gitconfig ]] || ! git config --file "$HOME/.gitconfig" --get-all include.path 2>/dev/null |
    grep -Fxq -- "$REPO/git/gitconfig"; then
    echo 'DRIFT    ~/.gitconfig shared include missing or file is a symlink'
    failed=1
  fi
  linux_status_packages || failed=1
  return "$failed"
}
