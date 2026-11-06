#!/bin/sh
policy="$HOME/.config/git/branch-policy"
if [ ! -r "$policy" ]; then
  echo "BLOCKED [pre-push]: shared branch policy is missing or unreadable. Reconcile bootstrap's Git guards." >&2
  exit 1
fi
. "$policy" && command -v is_protected_branch >/dev/null || exit 1
status=0
while read -r local_ref local_sha remote_ref remote_sha; do
  case "$remote_ref" in
    refs/heads/*) is_protected_branch "${remote_ref#refs/heads/}" || continue ;;
    *) continue ;;
  esac
  echo "BLOCKED [pre-push]: direct push to ${remote_ref#refs/heads/} (${1:-remote}). Open a PR instead." >&2
  status=1
done
exit "$status"
