# shellcheck shell=bash
. "$REPO/lib/platform/config.sh"  # link-ok: base package owns the platform library
. "$REPO/lib/shell/links.sh"  # link-ok: base package owns the shared shell library
. "$REPO/utils/lib/status.sh"
. "$REPO/linux/native/host.sh"

LINUX_PACKAGE_DIR=$REPO/linux/native
# The Linux zshrc uses native commands. WSL's tmux config and GUI helpers stay WSL-only.
# The native list is the shared rows plus this platform's own declared rows (gh guard, zshrc).
links_load shared native
# shellcheck disable=SC2034  # read by the native setup and status below, and by tests
NATIVE_BASE_LINKS=("${LINKS_ROWS[@]}")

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
  linux_link_sources_check "${NATIVE_BASE_LINKS[@]}" || return
  linux_git_setup
  base_links_install "${NATIVE_BASE_LINKS[@]}"
}

native_paseo_startup() {
  local unit="$NATIVE_USER_UNIT_DIR/$NATIVE_PASEO_UNIT" text
  native_paseo_installed || return 0
  if ((DRY)); then
    printf 'would enable and start Paseo through systemd --user\n'
    return 0
  fi
  if [[ -L $unit || ( -e $unit && $(head -n 1 "$unit") != "$NATIVE_PASEO_MARKER" ) ]]; then
    printf 'paseo: existing unit is managed separately: %s\n' "$unit" >&2
    return 1
  fi
  linux_runtime_path || return
  text=$(native_paseo_unit_text) || return
  loginctl enable-linger "$(id -un)" || return
  mkdir -p -- "$NATIVE_USER_UNIT_DIR" || return
  printf '%s\n' "$text" > "$unit" || return
  systemctl --user daemon-reload && systemctl --user enable --now "$NATIVE_PASEO_UNIT"
}

# npm tools go under ~/.local here (lib/platform/packages.sh), and so must Freebuff's launcher: npm's own
# prefix is the Node tree, whose bin is not on PATH.
native_freebuff_build() { NPM_CONFIG_PREFIX="$HOME/.local" linux_freebuff_build; }

native_linux_status() {
  native_linux_platform || return
  local failed=0
  base_links_status "${NATIVE_BASE_LINKS[@]}" || failed=1
  linux_git_include_status || failed=1
  linux_status_packages || failed=1
  return "$failed"
}
