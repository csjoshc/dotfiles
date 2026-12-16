# shellcheck shell=bash
# bootstrap.sh --rex. Needs REPO, DRY, STAMP and INCOMPLETE, lib/shell/common.sh (link_to, run),
# rex/status.sh (the REX_ names, rex_setting_is, rex_themes_present) and login_home from the caller's status library.

# Rex, only with --rex: the config link, the app settings, a reload of a running server (it does not
# watch the file) and the two themes. Settings and themes are the macOS app's, in the login home only;
# a Linux server has no app to read them, since its client is on another machine. A machine without
# the app gets the link and settings, and a rerun does the rest.
rex_setup() {
  local i wrote=0 rc=0
  link_to "$REPO/rex/init.lua" "$REX_LINK" backup
  if login_home && [[ $(uname -s) == Darwin ]]; then
    for (( i = 0; i < ${#REX_SETTINGS[@]}; i += 3 )); do
      rex_setting_is "${REX_SETTINGS[@]:i:3}" && continue
      echo "set      $REX_DOMAIN ${REX_SETTINGS[i]} = ${REX_SETTINGS[i + 2]}"
      run defaults write "$REX_DOMAIN" "${REX_SETTINGS[i]}" "-${REX_SETTINGS[i + 1]}" "${REX_SETTINGS[i + 2]}"
      wrote=1
    done
    if (( wrote )); then echo "rex: the app reads its settings when it starts; quit and reopen it if it is running (sessions stay)"; fi
  fi
  if (( DRY )); then echo "[dry-run] rex/cli.sh config check, then config reload"; return 0; fi
  "$REPO/rex/cli.sh" config check >/dev/null || rc=$?
  if (( rc == 127 )); then
    if [[ $(uname -s) == Darwin ]]; then
      echo "rex: install the app and open it once, then run dt setup --rex for the themes (BOM.md, Rex)"
    else
      echo "rex: install the server with rex server install, then run dt setup --rex (BOM.md, Rex)"
    fi
    return 0
  fi
  # shellcheck disable=SC2034  # read by bootstrap.sh
  if (( rc )); then echo "rex: the server rejects rex/init.lua; see rex/cli.sh config check"; INCOMPLETE=1; return 0; fi
  if "$REPO/rex/cli.sh" config reload >/dev/null 2>&1; then echo "ok       rex config reloaded"
  else echo "rex: no server running; it reads the config when the app starts"; fi
  if login_home && [[ $(uname -s) == Darwin ]] && ! rex_themes_present; then
    if "$REPO/rex/cli.sh" "do" import_themes >/dev/null 2>&1; then echo "rex: imported Catppuccin Latte and Mocha"
    else echo "rex: themes not imported; open Rex and rerun, or run Import Catppuccin Themes from its palette"; fi
  fi
  echo "rex: the steps left to do by hand, and the acceptance run, are in BOM.md, Rex"
}
