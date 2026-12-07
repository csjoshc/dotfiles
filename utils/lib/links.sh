# shellcheck shell=bash
# Link installation and repair helpers. The root links.sh owns the source/target tables.

# shellcheck disable=SC1090  # the tables are root-owned data beside this library's folder
. "${BASH_SOURCE[0]%/*}/../../links.sh"  # link-ok: the link tables are root-owned data

# Answers in REPLY, like the helpers in lib/shell/common.sh: a $(...) per link forked 33 times in base-links.
abs_src() { if [[ $1 == /* ]]; then REPLY=$1; else REPLY=$REPO/$1; fi; }

# Links every BASE_LINKS entry (a real file there is backed up) and gives Claude Code its @import line.
# Needs REPO, HOME, DRY and STAMP, and lib/shell/common.sh.
base_links_install() {
  local i
  for (( i = 0; i < ${#BASE_LINKS[@]}; i += 2 )); do
    abs_src "${BASE_LINKS[i]}"
    link_to "$REPLY" "${BASE_LINKS[i + 1]}" backup
  done
  # Claude Code gets an @import line instead of a link, and an existing CLAUDE.md is left alone.
  if [[ ! -e $HOME/.claude/CLAUDE.md && ! -L $HOME/.claude/CLAUDE.md ]]; then
    echo "create   $HOME/.claude/CLAUDE.md -> @$HOME/AGENTS.md"
    run mkdir -p "$HOME/.claude"
    (( DRY )) || printf '@%s/AGENTS.md\n' "$HOME" > "$HOME/.claude/CLAUDE.md"
  fi
}

# Repairs missing base links, and relinks one that points into this checkout or one of its worktrees (a
# moved source, or a run from a worktree; link_to's adopt). A real file or a link anywhere else, another
# clone included, is reported and left alone. Every base link ok counts toward success; a link link_to failed
# to make (its own error said why) is counted apart from one it left alone.
fix_links() {
  local i rc ok=0 skip=0 fail=0 failed=
  repo_roots || return 1
  for (( i = 0; i < ${#BASE_LINKS[@]}; i += 2 )); do
    abs_src "${BASE_LINKS[i]}"
    rc=0
    link_to "$REPLY" "${BASE_LINKS[i + 1]}" adopt || rc=$?
    case $rc in 0) ok=$((ok + 1)) ;; 3) skip=$((skip + 1)) ;; *) fail=$((fail + 1)) ;; esac
  done
  (( fail == 0 )) || failed=" fail=$fail"
  echo "base links ok=$ok skip=$skip$failed"
  (( skip + fail == 0 ))
}
