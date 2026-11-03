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

# Agent signatures in PR text go through the same guard commit messages use (one pattern).
# Only body flags are read: a body written through `gh api` is not covered.
stdin_copy=""
if [[ $cmd == pr && $sub =~ ^(create|edit|comment|review)$ ]]; then
  guard=$HOME/.config/git/reject-agent-trailer
  text=$(mktemp)
  for ((j = i + 2; j < ${#args[@]}; j++)); do
    a=${args[j]}
    file=""
    case $a in
      -b|--body) printf '%s\n' "${args[j + 1]:-}" >>"$text"; j=$((j + 1)) ;;
      --body=*) printf '%s\n' "${a#--body=}" >>"$text" ;;
      -b?*) printf '%s\n' "${a#-b}" >>"$text" ;;
      -F|--body-file) file=${args[j + 1]:-}; j=$((j + 1)) ;;
      --body-file=*) file=${a#--body-file=} ;;
    esac
    if [[ $file == - ]]; then
      stdin_copy=$(mktemp)
      cat >"$stdin_copy"
      cat "$stdin_copy" >>"$text"
    elif [[ -n $file && -r $file ]]; then
      cat "$file" >>"$text"
    fi
  done
  if [[ ! -x $guard ]]; then
    # Same fail-open as the commit-msg stub; --status reports the missing link.
    echo "WARNING [gh-guard]: shared guard is missing; run bootstrap.sh for ~/.config/git/reject-agent-trailer." >&2
  elif ! "$guard" "$text" pr-body; then
    rm -f "$text" "$stdin_copy"
    exit 1
  fi
  rm -f "$text"
fi
if [[ -n $stdin_copy ]]; then
  # exec would leak the copy; the body was already consumed from stdin.
  "$real" "$@" <"$stdin_copy"; rc=$?
  rm -f "$stdin_copy"
  exit $rc
fi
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
