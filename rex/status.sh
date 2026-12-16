#!/usr/bin/env bash
# shellcheck shell=bash
# Rex drift checks dt runs for the rex component (rex/component.json); rex/setup.sh writes
# the same settings. Executed, REPO is forced from this file's folder so an inherited
# wrong REPO cannot redirect the audit; sourced, the caller's REPO stands.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  # Resolve a linked execution to the physical script first (the ~/.local/bin shape), with
  # plain readlink only: readlink -f is absent on macOS. Physical runs never reach the loop.
  _src=${BASH_SOURCE[0]}
  _n=0
  while [[ -L $_src && $_n -lt 40 ]]; do
    _dst=$(readlink "$_src") || break
    [[ $_dst == /* ]] || _dst="$(dirname "$_src")/$_dst"
    _src=$_dst
    _n=$((_n + 1))
  done
  REPO="$(cd "$(dirname "$_src")/.." && pwd -P)"
fi

# Rex is a la carte (dt setup --rex, BOM.md): the config link is the opt-in. The app reads
# these settings when it starts, except Remote Control, which a running app picks up.
REX_LINK=$HOME/.config/rex/init.lua
REX_DOMAIN=com.superlogical.rex
# Key, type and value of each setting bootstrap.sh writes and rex_status checks. The app is the Mac
# client's, so a Linux server keeps neither them nor the themes (BOM.md, Rex).
REX_SETTINGS=(
  Workspace.terminalCopyOnSelect bool true
  # The Brewfile's family; plain "JetBrains Mono" is only inside WezTerm, and Rex falls back without a word.
  Workspace.terminalFontName string "JetBrainsMono Nerd Font"
  Workspace.terminalFontPointSize float 14
  # Tabs in a column beside the panes, under their session; rex/init.lua's Cmd+Up/Down walk them.
  Workspace.tabStyle string vertical
  rex.client.remoteControl bool true
)
rex_installed() { [[ -L $REX_LINK ]]; }
# rex_setting_is <key> <type> <value>; defaults prints a true bool as 1.
rex_setting_is() {
  local got
  got=$(defaults read "$REX_DOMAIN" "$1" 2>/dev/null) || return 1
  if [[ $2 == bool ]]; then [[ $got == 1 ]]; else [[ $got == "$3" ]]; fi
}
# The app keeps imported themes as JSON inside one defaults key.
rex_themes_present() {
  local themes
  themes=$(defaults export "$REX_DOMAIN" - 2>/dev/null | plutil -extract 'Workspace\.customThemes' raw - 2>/dev/null |
    base64 -d 2>/dev/null) || return 1
  [[ $themes == *catppuccin-latte* && $themes == *catppuccin-mocha* ]]
}
rex_status() {
  local i out cli=0 rc=0
  rex_installed || return 0
  link_target_matches "$REX_LINK" "$REPO/rex/init.lua" && [[ -e $REX_LINK ]] \
    || { echo "WRONG    $REX_LINK does not link to $REPO/rex/init.lua"; rc=1; }
  if [[ $(uname -s) == Darwin ]]; then
    for (( i = 0; i < ${#REX_SETTINGS[@]}; i += 3 )); do
      rex_setting_is "${REX_SETTINGS[@]:i:3}" && continue
      echo "DRIFT    defaults $REX_DOMAIN ${REX_SETTINGS[i]} is not ${REX_SETTINGS[i + 2]} (run dt setup --rex)"
      rc=1
    done
  fi
  # 127: the app has not installed its server yet, so nothing can load the file.
  out=$("$REPO/rex/cli.sh" config check 2>&1) || cli=$?
  if (( cli != 0 && cli != 127 )); then echo "DRIFT    rex config check fails: ${out##*$'\n'} (see rex/cli.sh config check)"; rc=1; fi
  return "$rc"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  # shellcheck disable=SC2034  # read by the shared shell library
  STAMP=none DRY=0
  . "$REPO/lib/shell/common.sh"  # link-ok: base package owns the shared shell library
  case ${1:-} in
    rex) rex_status ;;
    rex-installed) rex_installed ;;
    *) echo "usage: rex/status.sh <rex|rex-installed>" >&2; exit 2 ;;
  esac
fi
