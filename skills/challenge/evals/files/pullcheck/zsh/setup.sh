#!/usr/bin/env bash
here="$(cd "$(dirname "$0")" && pwd)"
source "$here/../lib/paths.sh"
ln -sf "$here/zshrc" "$HOME/.zshrc"
