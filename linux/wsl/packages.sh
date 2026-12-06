#!/usr/bin/env bash
# WSL entry points remain stable while Ubuntu package logic is shared with native Linux.
# Retire this adapter only when all WSL callers use the common Linux names.
. "$(dirname "${BASH_SOURCE[0]}")/../../lib/platform/packages.sh"  # link-ok: base package owns the platform library

# shellcheck disable=SC2034  # WSL_ARCH and peers are read by sourced callers.
wsl_platform() {
  linux_platform "$@" || return
  WSL_ARCH=$LINUX_ARCH
  WSL_RUST=$LINUX_RUST
  WSL_GO=$LINUX_GO
  WSL_NODE=$LINUX_NODE
}
wsl_package_error() { linux_package_error "$@"; }
wsl_linux_command() { linux_command "$@"; }
wsl_runtime_path() { linux_runtime_path "$@"; }
wsl_probe() { linux_probe "$@"; }
wsl_base_ready() { linux_base_ready "$@"; }
wsl_apt_missing() { linux_apt_missing "$@"; }
wsl_download() { linux_download "$@"; }
wsl_release_install() { linux_release_install "$@"; }
wsl_package_preflight() { linux_package_preflight "$@"; }
wsl_install_packages() { linux_install_packages "$@"; }
wsl_status_packages() { linux_status_packages "$@"; }
