#!/bin/sh
# The owner-token brake for a full-suite run.
#
#   cost-guard [command...]
#
# Refuses with exit 2 unless DT_FULL_SUITE_OK=1 is in the environment; with the token it runs the
# command (or just exits 0 when none was given). The token is read from the environment only, never
# from a repo file, so a branch cannot self-authorize. Every attempt is appended to
# .agent-local/logs/cost-guard.log; logging never blocks the run.
#
# A consuming repo may keep its own guard at this path; the pre-push hook and the cost-guard hook
# only need this contract: exit 2 to refuse, exit 0 to allow, and the command runs only on allow.
repo=$(git rev-parse --show-toplevel 2>/dev/null) || repo=.
case ${DT_FULL_SUITE_OK:-} in
  1) result=accepted reason='' ;;
  '') result=refused reason='is not set' ;;
  *) result=refused reason="is '${DT_FULL_SUITE_OK}', not 1" ;;
esac
log=$repo/.agent-local/logs/cost-guard.log
if mkdir -p "${log%/*}" 2>/dev/null; then
  printf '%s pid=%s result=%s argv=%s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$$" "$result" "$*" \
    >>"$log" 2>/dev/null || true
fi
if [ "$result" = refused ]; then
  echo "refused: a full suite run needs the owner's token DT_FULL_SUITE_OK=1 in the environment (it $reason)." >&2
  echo "The rule: a change runs only its blast-radius units; the owner sets the token for a full run." >&2
  exit 2
fi
[ $# -gt 0 ] || exit 0
exec "$@"
