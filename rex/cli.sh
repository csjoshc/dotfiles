#!/usr/bin/env bash
# The rex CLI the app installed. It is on PATH only inside a Rex pane, so bootstrap.sh, dt and a
# shell in any other terminal reach it here: rex/cli.sh config check, rex/cli.sh config reload.
# A Mac keeps the app's copy under ~/Library; a Linux server is the CLI `rex server install` put on
# PATH (BOM.md, Rex). Exit 127 when there is none yet: the app installs its server on first launch.
if [[ $(uname -s) == Darwin ]]; then
  cli="$HOME/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"
  [[ -x $cli ]] || { echo "rex: no CLI at $cli; open the Rex app once" >&2; exit 127; }
else
  cli=$(command -v rex) || { echo "rex: no CLI on PATH; install it with rex server install (BOM.md, Rex)" >&2; exit 127; }
fi
exec "$cli" "$@"
