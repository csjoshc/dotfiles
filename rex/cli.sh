#!/usr/bin/env bash
# The rex CLI the app installed. It is on PATH only inside a Rex pane, so bootstrap.sh, dt and a
# shell in any other terminal reach it here: rex/cli.sh config check, rex/cli.sh config reload.
# Exit 127 when there is none yet: the app installs its server the first time it opens.
cli="$HOME/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"
[[ -x $cli ]] || { echo "rex: no CLI at $cli; open the Rex app once" >&2; exit 127; }
exec "$cli" "$@"
