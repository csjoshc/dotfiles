#!/bin/sh
# commit-msg guard: every agent here is told never to sign a commit, and this enforces it so the
# rule survives a session that never loaded it. Human co-authors pass; only agent names match.
msg=${1:?commit-msg guard needs the message file path}
agents='codebuff|freebuff|claude|copilot|cursor|gemini|chatgpt|openai|codex|devin|opencode|omp|aider|windsurf|cline'
# git leaves the message's own comment lines in the file; a quoted example must not trip this.
body=$(sed '/^#/d' "$msg")
if printf '%s\n' "$body" | grep -Eiq "^co-authored-by:.*($agents)" ||
   printf '%s\n' "$body" | grep -Eiq "^[[:space:]]*(generated|made|created|written) (with|by) .*($agents)"; then
  echo "BLOCKED [commit-msg]: agent co-author or signature line in this message; drop it and amend." >&2
  exit 1
fi
exit 0
