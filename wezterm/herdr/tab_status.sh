#!/bin/sh
# Right-side tab bar entry: "<cwd> · <branch>". Runs on the Herdr server, which sets
# HERDR_ACTIVE_PANE_CWD and starts the command in the focused pane's cwd; the last
# output line is what the bar shows, so keep this to one line.
dir=${HERDR_ACTIVE_PANE_CWD:-$PWD}
branch=$(git -C "$dir" branch --show-current 2>/dev/null)
if [ -z "$branch" ]; then
    branch=$(git -C "$dir" rev-parse --short HEAD 2>/dev/null)
fi
if [ -n "$branch" ]; then
    printf '%s · %s\n' "$dir" "$branch"
else
    printf '%s\n' "$dir"
fi
