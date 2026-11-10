# shellcheck shell=sh
# Sourced by the merge-gate entry points (merge-gate.sh, adapters/codex/merge-gate.sh); POSIX sh.
#
# merge-gate.py allows a shell call before any rule when the command, with quotes and backslashes
# dropped, holds neither "git" nor "gh" (GATED_WORD, SHELL_QUOTING). About half of all shell calls
# are such calls, and each would start an interpreter (~0.1 s) only to be allowed. gate_filter makes
# the same check on the raw JSON payload, so they start none. It may send the gate more than the
# gate's own check would (other fields, any \u escape, every mcp or write_to_process call), never
# less; test_merge_gate_filter.py pins that against the gate's corpus.
#
# JSON escapes are two characters except \uXXXX, so after the escaped backslashes go, each
# remaining backslash starts one escape: a quote or a slash the gate would see, or a control
# character. Dropping it whole only joins neighbours, which can add a match but never hide one.
GATE_FILTER='{
  print
  line = $0
  gsub(/\\\\/, "", line)
  if (index(line, "\\u")) hit = 1
  gsub(/\\./, "", line)
  gsub(/"/, "", line)
  gsub(/\047/, "", line)
  if (line ~ /git|gh|mcp|write_to_process/) hit = 1
}
END { exit hit ? 0 : 3 }'

# Reads the hook payload on stdin into gate_payload. Returns 0 when the gate must run, 1 when it
# would allow the call unread, 2 when awk failed partway and the payload is lost (callers block).
# With no awk on PATH, stdin stays unread and the gate reads it itself.
gate_filter() {
  unset gate_payload
  command -v awk >/dev/null 2>&1 || return 0
  gate_payload=$(LC_ALL=C awk "$GATE_FILTER")
  case $? in
    0) return 0 ;;
    3) return 1 ;;
    *) return 2 ;;
  esac
}

# Runs "$@" on the payload gate_filter read, or on stdin when it read none.
gate_run() {
  if [ -n "${gate_payload+set}" ]; then
    printf '%s\n' "$gate_payload" | "$@"
  else
    "$@"
  fi
}
