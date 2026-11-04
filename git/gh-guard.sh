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

# Agent signatures in posted text go through the same guard commit messages use (one pattern).
# Read: the body, notes, comment and merge-subject flags of pr, issue and release commands, and
# every non-GET `gh api` field and --input (a commit `message=`, a GraphQL mutation). Not read: text that never appears in the
# arguments (base64 `content=`, \u escapes) or a script that calls the API itself.
# This wrapper only runs where `gh` resolves to it first on PATH. The real gh by absolute path, or
# from a harness whose PATH lacks ~/.local/bin, skips it, and so does the merge confirmation below.
scan=0 stdin_copy="" text="" comment_value=0 method=""
trap 'rm -f "$text" "$stdin_copy"' EXIT
if [[ $cmd == api ]]; then
  # gh uses the last -X; skip the values of flags that take one, so a field's text is never a method.
  for ((j = i + 1; j < ${#args[@]}; j++)); do
    case ${args[j]} in
      -X|--method) method=${args[j + 1]:-}; j=$((j + 1)) ;;
      --method=*) method=${args[j]#--method=} ;;
      -X?*) method=${args[j]#-X} ;;
      -f|-F|--field|--raw-field|-H|--header|--input|-q|--jq|-t|--template|-p|--preview|--hostname|--cache)
        j=$((j + 1)) ;;
    esac
  done
fi
case "$cmd $sub" in
  # On pr review, --comment is the event and takes no value; on close it carries the comment.
  "pr close"|"issue close") scan=1 comment_value=1 ;;
  "pr create"|"pr edit"|"pr comment"|"pr review"|"pr merge"|"issue create"|"issue edit"|\
  "issue comment"|"release create"|"release edit") scan=1 ;;
  # A GET only reads, so a search may quote a signature; with fields and no -X, gh posts.
  "api "*) [[ $method == GET ]] || scan=1 ;;
esac

# add <text>; JSON and GraphQL write newlines as \n and wrap strings in quotes, so API text is
# also checked split at both, putting each string at the start of a line.
add() {
  local s=$1
  printf '%s\n' "$s" >>"$text"
  if [[ $cmd == api ]]; then s=${s//\\n/$'\n'}; printf '%s\n' "${s//\"/$'\n'}" >>"$text"; fi
}
add_file() { # add_file <path|->; stdin is copied once so the real gh still receives it
  local f=$1
  [[ -n $f ]] || return 0
  if [[ $f == - ]]; then
    [[ -n $stdin_copy ]] || { stdin_copy=$(mktemp); cat >"$stdin_copy"; }
    f=$stdin_copy
  elif [[ ! -r $f ]]; then
    # Fail closed: text we cannot read is text we cannot check.
    echo "BLOCKED [gh-guard]: cannot read $f to check it for an agent signature; fix the path or pass the text inline." >&2
    exit 1
  fi
  add "$(cat "$f")"
}
add_field() { # add_field <key=value> <1 when @file is read, as -F does>
  local v=${1#*=}
  if [[ $2 == 1 && $v == @* ]]; then add_file "${v#@}"; else add "$v"; fi
}

if (( scan )); then
  guard=$HOME/.config/git/reject-agent-trailer
  if [[ ! -x $guard ]]; then
    # Same fail-open as the commit-msg stub; --status reports the missing link.
    echo "WARNING [gh-guard]: shared guard is missing; run bootstrap.sh for ~/.config/git/reject-agent-trailer." >&2
  else
    text=$(mktemp)
    first=$((i + 2))
    [[ $cmd == api ]] && first=$((i + 1)) # the endpoint is not a flag, but flags may precede it
    for ((j = first; j < ${#args[@]}; j++)); do
      a=${args[j]} next=${args[j + 1]:-} short=${args[j]:2}
      short=${short#=}
      if [[ $cmd == api ]]; then
        case $a in
          -f|--raw-field) add_field "$next" 0; j=$((j + 1)) ;;
          -F|--field) add_field "$next" 1; j=$((j + 1)) ;;
          --raw-field=*) add_field "${a#--raw-field=}" 0 ;;
          --field=*) add_field "${a#--field=}" 1 ;;
          -f?*) add_field "$short" 0 ;;
          -F?*) add_field "$short" 1 ;;
          --input) add_file "$next"; j=$((j + 1)) ;;
          --input=*) add_file "${a#--input=}" ;;
        esac
      else
        case $a in
          -b|--body|-n|--notes|-t|--subject) add "$next"; j=$((j + 1)) ;;
          -c|--comment) if ((comment_value)); then add "$next"; j=$((j + 1)); fi ;;
          --body=*) add "${a#--body=}" ;;
          --notes=*) add "${a#--notes=}" ;;
          --comment=*) add "${a#--comment=}" ;;
          --subject=*) add "${a#--subject=}" ;;
          -b?*|-n?*|-t?*) add "$short" ;;
          -c?*) if ((comment_value)); then add "$short"; fi ;;
          -F|--body-file|--notes-file) add_file "$next"; j=$((j + 1)) ;;
          --body-file=*) add_file "${a#--body-file=}" ;;
          --notes-file=*) add_file "${a#--notes-file=}" ;;
          -F?*) add_file "$short" ;;
        esac
      fi
    done
    "$guard" "$text" gh-text || exit 1
    rm -f "$text"
  fi
fi

launch() {
  [[ -n $stdin_copy ]] || exec "$real" "$@"
  # exec would leak the copy; the text was already consumed from stdin.
  "$real" "$@" <"$stdin_copy"
  exit $?
}
[[ -z $action ]] && launch "$@"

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
launch "$@"
