# shellcheck shell=bash
# gh-guard drift check dispatched by the dt check dispatcher (gh-guard).
# Needs REPO from the caller.

# Reports a shell where the linked gh guard is not the first gh on PATH: the real gh ahead of it
# skips the merge confirmation and the signature check. Each harness's shell sets PATH itself, so
# the answer belongs to the shell dt runs in, not to the machine.
gh_guard_status() {
  local guard=$HOME/.local/bin/gh found
  [[ $guard -ef $REPO/git/gh-guard.sh ]] || return 0
  found=$(command -v gh || true)
  [[ -z $found || $found -ef $guard ]] && return 0
  echo "SHADOW   gh resolves to $found, ahead of the guard $guard; put ~/.local/bin first on PATH (BOM.md, Git guards)"
  return 1
}
