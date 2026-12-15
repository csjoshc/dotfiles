#!/usr/bin/env bash
# git tidy's installed entry point: the installer links ~/.local/bin/git-tidy here, and the logic is
# the shared tidy module. Kept as the link source so a pull needs no relink on any machine.
target=$(readlink -f "$0")
exec "${target%/*}/../lib/tools/tidy.py" "$@"  # link-ok: installed git-tidy entry stays in git/ so existing links keep working; logic is shared from lib/tools
