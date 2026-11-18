# shellcheck shell=bash
. "$REPO/linux/lib/config.sh"
. "$REPO/utils/lib/links.sh"
. "$REPO/utils/lib/status.sh"

LINUX_PACKAGE_DIR=$REPO/linux/native
# The Linux zshrc uses native commands. WSL's tmux config and GUI helpers stay WSL-only.
# utils/lib/links.sh keeps the name BASE_LINKS for the Mac list; this one stays NATIVE_BASE_LINKS.
NATIVE_BASE_LINKS=("${SHARED_LINKS[@]}"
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
  # base_links_install reads the name BASE_LINKS; hand it the native list for this call only.
  local BASE_LINKS=("${NATIVE_BASE_LINKS[@]}")
  linux_link_sources_check "${BASE_LINKS[@]}" || return
  linux_git_setup
  base_links_install
}

native_paseo_startup() {
  local dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  local unit="$dir/paseo.service" marker='# Managed by dotfiles native Linux bootstrap'
  local node_dir
  # A saved daemon configuration opts this account into starting Paseo.
  [[ -f $HOME/.paseo/config.json && -x $HOME/.local/bin/paseo ]] || return 0
  if ((DRY)); then
    printf 'would enable and start Paseo through systemd --user\n'
    return 0
  fi
  if [[ -L $unit || ( -e $unit && $(head -n 1 "$unit") != "$marker" ) ]]; then
    printf 'paseo: existing unit is managed separately: %s\n' "$unit" >&2
    return 1
  fi
  linux_runtime_path || return
  node_dir=$(command -v node) || return
  node_dir=${node_dir%/*}
  node_dir=${node_dir//%/%%}
  node_dir=${node_dir//\\/\\\\}
  node_dir=${node_dir//\"/\\\"}
  loginctl enable-linger "$(id -un)" || return
  mkdir -p -- "$dir" || return
  cat > "$unit" <<EOF || return
$marker
[Unit]
Description=Paseo daemon
StartLimitIntervalSec=0

[Service]
Environment="PATH=%h/.local/bin:$node_dir:/usr/local/bin:/usr/bin:/bin"
ExecStart=%h/.local/bin/paseo daemon run
Restart=on-failure
RestartSec=10s

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload && systemctl --user enable --now paseo.service
}

# npm tools go under ~/.local here (linux/lib/packages.sh), and so must Freebuff's launcher: npm's own
# prefix is the Node tree, whose bin is not on PATH.
native_freebuff_build() { NPM_CONFIG_PREFIX="$HOME/.local" linux_freebuff_build; }

native_linux_status() {
  native_linux_platform || return
  # base_links_status reads the name BASE_LINKS; hand it the native list for this call only.
  local BASE_LINKS=("${NATIVE_BASE_LINKS[@]}")
  local failed=0
  base_links_status || failed=1
  linux_git_include_status || failed=1
  linux_status_packages || failed=1
  return "$failed"
}
