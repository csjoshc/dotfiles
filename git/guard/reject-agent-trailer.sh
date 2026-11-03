#!/bin/sh
# Agent-signature guard: every agent here is told never to sign a commit or PR, and this enforces
# it so the rule survives a session that never loads it. Human co-authors pass; only agent names match.
# The one definition of the pattern: git's commit-msg stub and gh-guard.sh (PR text) both call it.
# Usage: reject-agent-trailer <file|-> [context]; context names the caller in the BLOCKED line.
msg=${1:?agent-signature guard needs the text file path (or - for stdin)}
context=${2:-commit-msg}
agents='codebuff|freebuff|claude|copilot|cursor|gemini|chatgpt|openai|codex|devin|opencode|omp|aider|windsurf|cline'
# git leaves the message's own comment lines in the file; a quoted example must not trip this.
# PR text is markdown, where a leading # is a heading, so only commit messages are stripped.
body=$(cat "$msg")
[ "$context" = commit-msg ] && body=$(printf '%s\n' "$body" | sed '/^#/d')
if printf '%s\n' "$body" | awk -v agents="$agents" '
  BEGIN { token = "(^|[^[:alnum:]])(" agents ")([^[:alnum:]]|$)" }
  {
    name = tolower($0)
    if (name !~ /^co-authored-by:/) next
    sub(/^co-authored-by:[[:space:]]*/, "", name)
    email = name
    if (sub(/^.*</, "", email)) {
      sub(/>.*/, "", email)
      sub(/@.*/, "", email)
      sub(/[[:space:]]*<.*/, "", name)
      # A company domain identifies an employer, not the co-author.
      if (email ~ token) found = 1
    }
    if (name ~ token) found = 1
  }
  END { exit !found }
' ||
   # Leading symbols are allowed: the usual PR signature starts with a robot emoji.
   printf '%s\n' "$body" | grep -Eiq "^[^[:alnum:]]*(generated|made|created|written) (with|by) .*($agents)"; then
  echo "BLOCKED [$context]: agent co-author or signature line in this text; drop it and retry." >&2
  exit 1
fi
exit 0
