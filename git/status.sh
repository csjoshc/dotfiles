#!/usr/bin/env bash
# shellcheck shell=bash
# The gh-guard drift check dt runs for the gh-guard component (git/component.json).
# Executed, REPO is forced from this file's folder so an inherited wrong REPO cannot
# redirect the audit; sourced, the caller's REPO stands.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  # Resolve a linked execution to the physical script first (the ~/.local/bin shape), with
  # plain readlink only: readlink -f is absent on macOS. Physical runs never reach the loop.
  _src=${BASH_SOURCE[0]}
  _n=0
  while [[ -L $_src && $_n -lt 40 ]]; do
    _dst=$(readlink "$_src") || break
    [[ $_dst == /* ]] || _dst="$(dirname "$_src")/$_dst"
    _src=$_dst
    _n=$((_n + 1))
  done
  REPO="$(cd "$(dirname "$_src")/.." && pwd -P)"
fi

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

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  case ${1:-} in
    gh-guard) gh_guard_status ;;
    *) echo "usage: git/status.sh <gh-guard>" >&2; exit 2 ;;
  esac
fi
