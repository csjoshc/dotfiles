#!/bin/sh
protected_branches='dev
main
master'

protected_branch_list() {
  printf '%s\n' "$protected_branches"
}

is_protected_branch() {
  case "
$protected_branches
" in
    *"
$1
"*) return 0 ;;
    *) return 1 ;;
  esac
}
