# shellcheck shell=bash
# Sourced by every test runner: drops the caller variables tests/caller_env.txt lists (it says why).
while read -r _name _; do
  [[ -z $_name || $_name == '#'* ]] && continue
  if [[ $_name == *'*' ]]; then
    # shellcheck disable=SC2046  # compgen prints one bare name per line
    unset $(compgen -v -- "${_name%'*'}")
  else
    unset "$_name"
  fi
done <"$(dirname "${BASH_SOURCE[0]}")/caller_env.txt"
unset _name
