#!/bin/sh
status=0
while read -r _local_ref _local_sha remote_ref _remote_sha; do
  case "$remote_ref" in
    refs/heads/main|refs/heads/master|refs/heads/dev) ;;
    *) continue ;;
  esac
  echo "BLOCKED [pre-push]: direct push to ${remote_ref#refs/heads/} (${1:-remote}). Open a PR instead." >&2
  status=1
done
exit "$status"
