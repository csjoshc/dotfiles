#!/usr/bin/env bash
# git tidy's installed entry point: utils/lib/links.sh links ~/.local/bin/git-tidy here, and the logic is
# tidy.py. Kept as the link source so a pull needs no relink on any machine.
target=$(readlink -f "$0")
exec "${target%/*}/tidy.py" "$@"
