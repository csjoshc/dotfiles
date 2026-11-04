#!/usr/bin/env bash
here="$(cd "$(dirname "$0")" && pwd)"
source "$here/../lib/paths.sh"
ln -sfn "$here" "$CONFIG_HOME/nvim"
