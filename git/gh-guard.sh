#!/usr/bin/env bash
set -u

real=""
while IFS= read -r candidate; do
  [[ -x $candidate && ! $candidate -ef "$0" ]] || continue
  real=$candidate
  break
done < <(type -ap gh; printf '%s\n' /opt/homebrew/bin/gh /usr/local/bin/gh)
[[ -n $real ]] || { echo "gh-guard: no real gh found" >&2; exit 127; }

args=("$@")
i=0
while (( i < ${#args[@]} )) && [[ ${args[i]} == -* ]]; do
  case ${args[i]} in
    -R|--repo|--hostname) i=$((i + 2)) ;;
    *) i=$((i + 1)) ;;
  esac
done
cmd=${args[i]:-} sub=${args[i + 1]:-}
all=" $* "
action=""
case $cmd in
  pr)
    case $sub in
      merge) action="merge a pull request" ;;
      review) [[ $all == *" --approve "* || $all == *" -a "* ]] && action="approve a pull request" ;;
    esac ;;
  api)
    if [[ $all =~ /pulls/[0-9]+/merge ]]; then
      action="merge a pull request through the API"
    elif [[ $all =~ mergePullRequest|enablePullRequestAutoMerge ]]; then
      action="merge a pull request through GraphQL"
    elif [[ $all =~ (addPullRequestReview|/pulls/[0-9]+/reviews) && $all =~ APPROVE ]]; then
      action="approve a pull request through the API"
    fi ;;
esac
[[ -z $action ]] && exec "$real" "$@"

if [[ ! -t 0 || ! -t 1 ]]; then
  echo "BLOCKED [gh-guard]: cannot $action non-interactively. Use your own terminal or GitHub UI." >&2
  exit 1
fi
want=merge
for a in "$@"; do
  if [[ $a =~ ^[0-9]+$ ]]; then want=$a; break; fi
  if [[ $a =~ /pulls?/([0-9]+) ]]; then want=${BASH_REMATCH[1]}; break; fi
done
if ! { exec 3<>/dev/tty; } 2>/dev/null; then
  echo "BLOCKED [gh-guard]: no controlling terminal to confirm $action." >&2
  exit 1
fi
printf 'gh-guard: about to %s. Type %s to continue: ' "$action" "$want" >&3
IFS= read -r answer <&3 || answer=""
exec 3>&-
[[ $answer == "$want" ]] || { echo "gh-guard: not confirmed; nothing changed." >&2; exit 1; }
exec "$real" "$@"
