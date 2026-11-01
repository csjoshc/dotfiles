#!/usr/bin/env bash
# Wire wezterm-notify into Claude Code's hooks so the tab colors, pane tint, badge and
# notifications work. Adds a "Notification" hook (waiting), a "StopFailure" hook (error) and a
# "Stop" hook (done) to ~/.claude/settings.json, keeping everything already there.
# Usage: agent-hooks.sh [--dry-run]    (bootstrap.sh runs it for: ./bootstrap.sh --agent-hooks)
# Idempotent. The original is saved as settings.json.pre-bootstrap.<timestamp> before any change.
# The merge itself is lib/claude_hooks.py, shared with the WSL setup.
set -euo pipefail

DRY=0
[[ ${1:-} == "--dry-run" ]] && DRY=1
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

exec python3 "$repo/lib/claude_hooks.py" "$HOME/.claude/settings.json" "$HOME/.local/bin/wezterm-notify" \
  "$(date +%Y%m%d-%H%M%S)" "$DRY" Notification=waiting StopFailure=error Stop=done
