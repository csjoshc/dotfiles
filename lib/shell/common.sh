# shellcheck shell=bash
# Helpers shared by bootstrap.sh and lib/*.sh. Source it; it only defines functions.
# The caller sets DRY (0 or 1) and STAMP first.

run() {
  if (( DRY )); then echo "[dry-run] $*"; else "$@"; fi
}

# link_to <absolute source> <destination> <backup|skip|adopt>
# backup: this repo owns the destination, so a real file is moved aside.
# skip:   a pack never replaces what it did not create, so it reports and leaves it.
# adopt:  dt up's repair (fix_links). A link into this checkout or one of its worktrees (REPO_ROOTS, from
#         repo_roots) is one this repo made, left by a moved source or a run from a worktree: it is relinked
#         in place and its old target named. Anything else is reported and left, as skip, and returns 3.
# The link helpers below are os.path in bash; tests/bootstrap/link_helpers_test.py holds the Python.
# The _ helpers answer in REPLY, not on stdout: every $(...) forks, and the base-links check made
# eight per link, most of its time. Read REPLY before the next helper call. The public ones print.
# Python's abspath: lexical, against the physical cwd (getcwd), never $PWD.
_abspath() {
  local rest=$1/ part out=
  [[ $1 == /* ]] || rest=$(pwd -P)/$rest
  while [[ $rest ]]; do
    part=${rest%%/*} rest=${rest#*/}
    case $part in '' | .) ;; ..) out=${out%/*} ;; *) out=$out/$part ;; esac
  done
  REPLY=${out:-/}
}

# Python's realpath of a dir: the longest prefix cd -P enters, the rest lexically. It moves the shell
# there and back rather than forking a subshell; cd -P leaves the physical path in PWD.
_realdir() {
  local dir=$1 rest= here=$PWD old=${OLDPWD-}
  [[ $dir == /* ]] || dir=$(pwd -P)/$dir
  until cd -P -- "${dir:-/}" 2>/dev/null; do rest=${dir##*/}/$rest dir=${dir%/*}; done
  _abspath "$PWD/$rest"
  cd -- "$here" || return 1
  OLDPWD=$old
}

relative_link_target() {
  local src dir=. up=
  _abspath "$1" || return 1
  src=$REPLY
  [[ $2 != */* ]] || dir=${2%/*}/
  _realdir "$dir" || return 1
  src=${src%/}/ dir=${REPLY%/}/
  while [[ $src != "$dir"* ]]; do dir=${dir%/*/}/ up=../$up; done
  src=$up${src#"$dir"}
  src=${src%/}
  printf '%s\n' "${src:-.}"
}

_link_target_path() {
  [[ -L $1 ]] || return 1
  local path target
  _abspath "$1" || return 1
  path=$REPLY
  target=$(readlink "$path") || return 1
  if [[ $target != /* ]]; then
    _realdir "${path%/*}/" || return 1
    target=$REPLY/$target
  fi
  _abspath "$target"
}

link_target_path() { _link_target_path "$1" && printf '%s\n' "$REPLY"; }

link_target_matches() {
  local target
  _link_target_path "$1" || return 1
  target=$REPLY
  _abspath "$2" || return 1
  [[ $target == "$REPLY" ]]
}

# Sets REPO_ROOTS to the physical paths of REPO and of every worktree git lists for it (a linked
# worktree can live outside REPO). A different clone of the repo is none of them, so its links stay foreign.
# Once per run: link_to's adopt calls it when no caller has.
repo_roots() {
  local line
  _realdir "$REPO" || return 1
  REPO_ROOTS=("$REPLY")
  # REPO's own .git only: a copy of the repo inside some other checkout must not list that one's worktrees.
  [[ -e $REPO/.git ]] || return 0
  # A git that cannot list them leaves REPO alone, so a link into a worktree elsewhere is skipped, not adopted.
  git -C "$REPO" worktree list >/dev/null 2>&1 || {
    echo "WARN     git cannot list the worktrees of $REPO; links into them are left alone"
    return 0
  }
  # -z: NUL-separated and unquoted, so a path with a quote or a newline still reads as itself.
  while IFS= read -r -d '' line; do
    [[ $line == "worktree "* ]] || continue
    _realdir "${line#worktree }" && REPO_ROOTS+=("$REPLY")
  done < <(git -C "$REPO" worktree list --porcelain -z 2>/dev/null)
}

# Whether link $1 is this repo's own: where it leads, physically and whether or not that path still exists, is in
# a checkout that is one of REPO_ROOTS. That checkout is the nearest directory around the target holding a .git,
# so a clone nested in a root, or a worktree registered above other clones, owns nothing of theirs; with no .git
# around it (a copy of the repo) it is the root the path lies under. A link through a directory link of the
# user's own into the checkout counts too: where it ends is what is owned.
_repo_owned() {
  local root target dir
  [[ ${REPO_ROOTS+set} ]] || repo_roots || return 1
  _link_target_path "$1" || return 1
  _realdir "$REPLY" || return 1
  target=$REPLY dir=$REPLY
  while [[ $dir && ! -e $dir/.git ]]; do dir=${dir%/*}; done
  for root in "${REPO_ROOTS[@]}"; do
    if [[ $dir ]]; then
      [[ $dir != "$root" ]] || return 0
    else
      [[ $target/ != "$root"/* ]] || return 0
    fi
  done
  return 1
}

link_to() {
  local src=$1 dst=$2 policy=$3 target tmp old was= managed=0
  target=$(relative_link_target "$src" "$dst") || return 1
  if [[ -L $dst ]] && link_target_matches "$dst" "$src"; then
    managed=1
  elif [[ $policy == adopt && -L $dst ]] && _repo_owned "$dst"; then
    managed=1 was=$(readlink "$dst")
  fi
  if (( managed )); then
    if [[ $(readlink "$dst") == "$target" ]]; then
      echo "ok       $dst"
      return
    fi
    echo "relink   $dst -> $target${was:+ (was $was)}"
    tmp="$dst.tmp-link.$$"
    run ln -s "$target" "$tmp" || return 1
    old="$dst.old-link.$$"
    if ! run mv "$dst" "$old"; then
      run unlink "$tmp"
      return 1
    fi
    if ! run mv "$tmp" "$dst"; then
      run mv "$old" "$dst" || echo "FAIL     could not restore $dst from $old" >&2
      return 1
    fi
    run unlink "$old"
    return
  fi
  if [[ -e $dst || -L $dst ]]; then
    if [[ $policy != backup ]]; then
      echo "SKIP     $dst exists and is not a link to $src; fix it by hand"
      [[ $policy == skip ]] || return 3
      return
    fi
    run mkdir -p "$(dirname "$dst")"
    echo "backup   $dst -> $dst.pre-bootstrap.$STAMP"
    run mv "$dst" "$dst.pre-bootstrap.$STAMP"
  else
    run mkdir -p "$(dirname "$dst")"
  fi
  echo "link     $dst -> $target"
  run ln -s "$target" "$dst"
}

# The last step of a full bootstrap: stamp in dt's ledger what this run set up, so the next dt is clean.
# Under dt up (DT_PARENT, an apply step), dt itself writes the ledger. Never fails the run on its own.
# Installed name: the base links land before this runs, so ~/.local/bin/dt is this checkout's dt.
dt_record() {
  [[ -z ${DT_PARENT:-} ]] || return 0
  if (( DRY )); then echo "[dry-run] dt up --record"; return 0; fi
  PATH="$HOME/.local/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 dt up --record \
    || echo "WARN     dt up --record failed; run dt to see what is not recorded"
}

# cc-safety-net, the command guard every agent hook points at (harness/ writes the hooks). One
# npm install under ~/.local, so a Node switch does not lose it. Pinning nothing means npm's
# `latest` is the target, so this call installs it when missing and moves it on when present.
guard_npm_install() {
  (( DRY )) || command -v npm >/dev/null || {
    echo "cc-safety-net: npm not found; install Node, then rerun"; return 1;
  }
  run npm install -g --prefix "$HOME/.local" --no-fund --no-audit --loglevel=error cc-safety-net
}

guard_install() {
  PATH="$HOME/.local/bin:$PATH" command -v cc-safety-net >/dev/null && return 0
  echo "install  cc-safety-net into $HOME/.local"
  guard_npm_install
}

# A guard release decides which commands agents may run, and it follows npm's `latest`, so it moves
# only when asked: `dt guard update`. That also copies the rulebooks in again, which a release may
# read differently, and proves the guard still blocks, so an update that breaks it fails here.
guard_update() {
  local before after
  before=$(PATH="$HOME/.local/bin:$PATH" cc-safety-net --version 2>/dev/null) || before=missing
  echo "update   cc-safety-net in $HOME/.local (was $before)"
  guard_npm_install || return 1
  (( DRY )) && return 0
  guard_rules_sync || return 1
  guard_status || return 1
  after=$(PATH="$HOME/.local/bin:$PATH" cc-safety-net --version 2>/dev/null) || after="not runnable"
  echo "updated  cc-safety-net $after in $HOME/.local"
}

# modern-web-guidance, the web platform guide CLI the ui skill names (BOM.md). Pinned because
# upstream's own skill runs `npx ...@latest`: a bump is an edit here, in a PR, to a release at
# least 7 days old. Under ~/.local like cc-safety-net, so a Node switch does not lose it.
MWG_VERSION=1.0.0
mwg_status() {
  local have
  # || true: under check.sh's set -e a missing command would end the script before the DRIFT line.
  have=$(PATH="$HOME/.local/bin:$PATH" modern-web-guidance --version 2>/dev/null) || true
  [[ $have == "$MWG_VERSION" ]] && return 0
  echo "DRIFT    modern-web-guidance is ${have:-missing or will not run}, pinned $MWG_VERSION (run dt setup)"
  return 1
}
mwg_install() {
  mwg_status >/dev/null && return 0
  (( DRY )) || command -v npm >/dev/null || {
    echo "modern-web-guidance: npm not found; install Node, then rerun"; return 1;
  }
  echo "install  modern-web-guidance@$MWG_VERSION into $HOME/.local"
  run npm install -g --prefix "$HOME/.local" --no-fund --no-audit --ignore-scripts --loglevel=error \
    "modern-web-guidance@$MWG_VERSION"
}

# cc-safety-net reads rule files only as real files: it treats a symlink as an unsafe path and then
# applies no custom rules, without a word. So the rules directory the caller names in CC_RULES_SRC is copied, never linked.
# Each <book>/rulebook.json is this repo's and is refreshed. rule.json also lists the user's own
# rulebooks, so an existing one keeps its entries and gains the repo's books it does not list yet:
# kept as it was, a book added after a pull would never go live.
guard_rules_sync() {
  if [[ -z ${CC_RULES_SRC-} ]]; then echo "guard_rules_sync: CC_RULES_SRC is not set (the caller names the rules directory)" >&2; return 1; fi
  local src=$CC_RULES_SRC dst=${CC_SAFETY_NET_HOME:-$HOME/.cc-safety-net}/rules file books=()
  for file in "$src"/*/rulebook.json; do
    file=${file%/rulebook.json}
    books+=("${file##*/}")
  done
  for file in "${books[@]/%//rulebook.json}" rule.json; do
    # A link would also make cp write through it into its target, so make it a file first.
    if [[ -L $dst/$file ]]; then
      echo "unlink   $dst/$file"
      if [[ -e $dst/$file ]]; then
        run cp "$dst/$file" "$dst/$file.tmp" && run mv -f "$dst/$file.tmp" "$dst/$file" || return 1
      else
        run rm "$dst/$file" || return 1
      fi
    fi
    if [[ $file == rule.json && -e $dst/$file ]]; then
      guard_rules_list "$dst/$file" "${books[@]}" || return 1
      continue
    fi
    if cmp -s "$src/$file" "$dst/$file" 2>/dev/null; then
      echo "ok       $dst/$file"
      continue
    fi
    echo "copy     $dst/$file"
    run mkdir -p "$(dirname "$dst/$file")" && run cp "$src/$file" "$dst/$file" || return 1
  done
}

# guard_rules_list <rule.json> <book>...: lists the books the file lacks, behind the user's own.
guard_rules_list() {
  local listing=$1 added
  shift
  if ! added=$(python3 -B - "$listing" "${DRY:-0}" "$@" <<'PY'
import json
import os
import sys

path, dry, books = sys.argv[1], sys.argv[2] == "1", sys.argv[3:]
try:
    with open(path, encoding="utf-8") as source:
        data = json.load(source)
    rules = data["rules"]
    if not isinstance(rules, list):
        raise TypeError("rules is not a list")
except (OSError, ValueError, KeyError, TypeError):
    sys.exit(3)
missing = [book for book in books if book not in rules]
if missing and not dry:
    rules += missing
    # Whole file or nothing: a half-written rule.json turns every custom rule off.
    with open(path + ".tmp", "w", encoding="utf-8") as out:
        json.dump(data, out, indent=2)
        out.write("\n")
    os.replace(path + ".tmp", path)
print(" ".join(missing))
PY
  ); then
    echo "WARN     $listing is not a rule list cc-safety-net can read; fix or delete it, then rerun"
    return 1
  fi
  if [[ -z $added ]]; then
    echo "ok       $listing"
  elif (( DRY )); then
    echo "[dry-run] list $added in $listing"
  else
    echo "update   $listing (lists $added)"
  fi
}

# True when the guard denies this Bash command.
guard_denies() {
  local probe
  probe=$(printf '{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"%s"}}' "$1")
  [[ $(PATH="$HOME/.local/bin:$PATH" cc-safety-net hook --coding-cli <<<"$probe" 2>/dev/null) == *'"deny"'* ]]
}

# One command each rulebook blocks, as <book>:<command>. tests/bootstrap/gh_gate_rulebook_test.py
# fails when a book in the rules directory has no line here.
GUARD_PROBES=(
  "gh-gate:gh pr merge 1"
  "misc:security dump-keychain"
)

# A missing or broken guard lets every command through without a word, so check that it blocks.
# A rulebook's probe catches a book that is missing, invalid, unlisted or a symlink: cc-safety-net
# drops its rules silently then. dt calls this through utils/lib/check.sh; the installer hint names setup commands.
guard_status() {
  if [[ -z ${CC_RULES_SRC-} ]]; then echo "guard_status: CC_RULES_SRC is not set (the caller names the rules directory)" >&2; return 1; fi
  local entry book installed
  if ! guard_denies "git reset --hard"; then
    echo "DRIFT    cc-safety-net is missing or does not block (run dt setup)"
    return 1
  fi
  for entry in "${GUARD_PROBES[@]}"; do
    book=${entry%%:*}
    if ! guard_denies "${entry#*:}"; then
      echo "DRIFT    cc-safety-net does not block ${entry#*:} (run dt setup; ~/.cc-safety-net/rules/rule.json must list $book, and the rules must be real files, not links)"
      return 1
    fi
    # The probe passes on an old copy too, so a rule added after a pull would never go live.
    installed=${CC_SAFETY_NET_HOME:-$HOME/.cc-safety-net}/rules/$book/rulebook.json
    if ! cmp -s "$CC_RULES_SRC/$book/rulebook.json" "$installed"; then
      echo "DRIFT    $installed is stale (run dt setup)"
      return 1
    fi
  done
}
