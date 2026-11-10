#!/bin/sh
# Agent-signature guard: every agent here is told never to sign a commit or PR, and this enforces
# it so the rule survives a session that never loads it. Human co-authors pass; only agent names match.
# The one definition of the pattern: git's commit-msg stub and gh-guard.sh (PR, issue, release and
# API text) both call it.
# Usage: reject-agent-trailer <file|-> [context]; context names the caller in the BLOCKED line.
msg=${1:?agent-signature guard needs the text file path (or - for stdin)}
context=${2:-commit-msg}
agents='codebuff|freebuff|claude|copilot|cursor|gemini|chatgpt|openai|codex|devin|opencode|omp|aider|windsurf|cline'
# Whole words only: "omp" must not match "compiler", nor "cline" "decline".
token="(^|[^[:alnum:]])($agents)([^[:alnum:]]|\$)"
# git leaves the message's own comment lines in the file; a quoted example must not trip this.
# PR text is markdown, where a leading # is a heading, so only commit messages are stripped.
body=$(cat "$msg")
[ "$context" = commit-msg ] && body=$(printf '%s\n' "$body" | sed '/^#/d')
# Two line forms, both allowed a leading bullet, quote mark or robot emoji:
# - an agent as co-author: "Co-Authored-By: Claude <...>", "Co-authored with Claude"
# - a signature: "Generated with Claude Code", "Written by Codex", "Assisted-by: Claude"
if printf '%s\n' "$body" | awk -v token="$token" '
  {
    name = tolower($0)
    if (match(name, /^[^[:alnum:]]*co-?(authored|written|created|developed|generated)[- ](by|with)[[:space:]]*(:|[[:space:]]|$)[[:space:]]*/) ||
        match(name, /^[^[:alnum:]]*co-?author[[:space:]]*:[[:space:]]*/)) {
      name = substr(name, RLENGTH + 1)
      email = name
      if (sub(/^.*</, "", email)) {
        sub(/>.*/, "", email)
        sub(/@.*/, "", email)
        sub(/[[:space:]]*<.*/, "", name)
        # A company domain identifies an employer, not the co-author.
        if (email ~ token) found = 1
      }
      if (name ~ token) found = 1
    } else if (match(name, /^[^[:alnum:]]*(generated|made|created|written|authored|drafted|produced|assisted)[- ](with|by|using|via)/)) {
      rest = substr(name, RLENGTH + 1)
      # "by" must end the word ("bylaws" is not a signature), then any agent name later on the line.
      if (rest ~ /^([^[:alnum:]]|$)/ && rest ~ token) found = 1
    }
  }
  END { exit !found }
'; then
  echo "BLOCKED [$context]: agent co-author or signature line in this text; drop it and retry." >&2
  exit 1
fi
exit 0
