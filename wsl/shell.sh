# shellcheck shell=bash
# WSL owns the base link list (the shared rows plus WSL's declared rows), the
# ~/dotfiles alias and the configure/status loops over them, with the wsl_* delegates to
# lib/platform below. Pure delegates to the base stay in linux/wsl/ (packages and packs);
# logic owning WSL data or WSL-only state lives here in wsl/.
# Must not import from linux/: the caller sequences this layer, linux/ never reaches back.
# Caller provides REPO, DRY, INCOMPLETE, GITCONFIG_SRC and BOOTSTRAP_WSL_WINDOWS_HOST,
# plus run/link_to helpers from lib/shell/common.sh.
. "$REPO/lib/platform/shell.sh"  # link-ok: base package owns the platform library
. "$REPO/lib/shell/links.sh"  # link-ok: base package owns the shared shell library
wsl_default_shell_status() { linux_default_shell_status "$@"; }
wsl_default_shell() { linux_default_shell "$@"; }
wsl_git_setup() { linux_git_setup; }
# The WSL list: the shared rows and the WSL-only declared rows, sources made absolute.
wsl_base_links() {
  WSL_BASE_LINKS=()
  links_load shared wsl || return 1
  local i
  for ((i=0; i<${#LINKS_ROWS[@]}; i+=2)); do
    abs_src "${LINKS_ROWS[i]}"
    # shellcheck disable=SC2034  # read by the status and configure loops below
    WSL_BASE_LINKS+=("$REPLY" "${LINKS_ROWS[i+1]}")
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
  wsl_base_links || { INCOMPLETE=1; return 1; }
  wsl_dotfiles_alias_setup || { INCOMPLETE=1; return 1; }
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
  wsl_base_links || return 1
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
