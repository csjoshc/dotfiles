# shellcheck shell=bash
# Caller provides REPO, DRY, STAMP, INCOMPLETE and lib/shell/common.sh.
. "$REPO/lib/platform/shell.sh"  # link-ok: base package owns the platform library
. "$REPO/utils/lib/links.sh"
. "$REPO/wsl/links_tables.sh"  # link-ok: wsl owns the install rows its shell layer links
wsl_default_shell_status() { linux_default_shell_status "$@"; }
wsl_default_shell() { linux_default_shell "$@"; }
wsl_git_setup() { linux_git_setup; }
# The WSL list: the shared rows and the WSL-only ones from the WSL tables (wsl/links_tables.sh) and the shared ones (utils/lib/links.sh), sources made absolute.
wsl_base_links() {
  local i rows=("${SHARED_LINKS[@]}" "${WSL_LINKS[@]}")
  WSL_BASE_LINKS=()
  for ((i=0; i<${#rows[@]}; i+=2)); do
    abs_src "${rows[i]}"
    WSL_BASE_LINKS+=("$REPLY" "${rows[i+1]}")
  done
}

wsl_dotfiles_alias_setup() {
  local alias=$HOME/dotfiles
  [[ ${BOOTSTRAP_WSL_WINDOWS_HOST:-0} == 1 || $REPO == /mnt/* ]] || return 0
  [[ -e $alias && $REPO -ef $alias ]] && return 0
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
  [[ -e $alias && $REPO -ef $alias ]] && return 0
  if [[ -L $alias ]] && link_target_matches "$alias" "$REPO" && [[ -e $alias ]]; then return 0; fi
  echo "DRIFT    $alias (expected a link to the Windows checkout $REPO)"
  return 1
}

wsl_configure_base() {
  local i src dst
  wsl_dotfiles_alias_setup || { INCOMPLETE=1; return 1; }
  wsl_base_links
  # Validate the checkout before replacing any local configuration.
  linux_link_sources_check "${WSL_BASE_LINKS[@]}" || { INCOMPLETE=1; return 1; }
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
  linux_git_include_status || bad=1
  return "$bad"
}
