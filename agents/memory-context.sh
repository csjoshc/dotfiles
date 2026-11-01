#!/usr/bin/env bash
# SessionStart hook: print the cwd's .agent-local/memory.md so the agent starts with it loaded and needs no
# shell calls or read prompts. Cwd only: walking up cost agents many calls outside the project.
set -u
mem=$PWD/.agent-local/memory.md
[[ -f $mem ]] || exit 0
echo "Memory file already loaded by the SessionStart hook; do not re-read it:"
printf '\n== %s ==\n' "$mem"
cat "$mem"
