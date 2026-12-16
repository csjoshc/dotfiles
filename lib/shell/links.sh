# shellcheck shell=bash
# Generic link rows: install, repair and status for [source, target] pairs a caller passes in.
# Rows are declared per package in its component.json under "links", partitioned as shared, mac,
# wsl or native (native is the extra rows a headless Linux caller installs beside shared).
# links_load is the one reader: it scans every package manifest in $REPO, the same discovery glob
# dt merges, so this file names no folder and a package declares its own rows beside its code.
# A source is repo-relative, or ~/... for the home file another row of the same package creates
# first (config/global-agent-rules.md is linked to ~/AGENTS.md, and the harness pointers read it
# from there); targets are ~/... . Both expand at load. Needs REPO, HOME, DRY and STAMP, and
# lib/shell/common.sh (link_to, link_target_matches, repo_roots).

# Answers in REPLY: an absolute or home source as-is (expanded), else under $REPO.
abs_src() {
  # shellcheck disable=SC2088,SC2016  # a literal ~/ prefix in a declared row, expanded by hand
  case $1 in
    /*) REPLY=$1 ;;
    '~/'*) REPLY=$HOME/${1#'~/'} ;;
    '$HOME/'*) REPLY=$HOME/${1#'$HOME/'} ;;
    *) REPLY=$REPO/$1 ;;
  esac
}

# True when $1 sorts before $2 in byte order (LC_ALL=C), using only builtins: locale
# collation of [[ < ]] is not byte order, and a caller's PATH may hold no sort at all.
# LC_ALL=C makes substring and length count bytes; printf reports bytes >= 128 signed.
_links_lt() {
  local LC_ALL=C
  local a=$1 b=$2 i=0 ca cb va vb
  while (( i < ${#a} && i < ${#b} )); do
    ca=${a:i:1}; cb=${b:i:1}
    if [[ $ca != "$cb" ]]; then
      printf -v va '%d' "'$ca"
      printf -v vb '%d' "'$cb"
      (( va < 0 )) && va=$((va + 256))
      (( vb < 0 )) && vb=$((vb + 256))
      (( va < vb )); return
    fi
    i=$((i + 1))
  done
  (( ${#a} < ${#b} ))
}

# links_load <partition>... fills LINKS_ROWS with expanded [source, target] pairs: the named
# partitions in the order given, rows sorted by source then target inside each partition, which
# is the order the old central tables kept. The row format is one JSON row per line (the
# registry test enforces it), so this reader needs no JSON parser and starts no other program.
links_load() {
  LINKS_ROWS=()
  local part file line cur= src dst rows=() i j key=
  for part in "$@"; do
    rows=()
    for file in "$REPO"/*/component.json; do
      [[ -e $file ]] || continue
      cur=
      while IFS= read -r line; do
        if [[ $line =~ ^[[:space:]]*\"(shared|mac|wsl|native)\":[[:space:]]*\[ ]]; then
          cur=${BASH_REMATCH[1]}
          continue
        fi
        if [[ -n $cur && $line =~ ^[[:space:]]*\] ]]; then cur=; continue; fi
        [[ $cur == "$part" ]] || continue
        [[ $line =~ ^[[:space:]]*\[\"([^\"]+)\",[[:space:]]*\"([^\"]+)\"\] ]] || continue
        src=${BASH_REMATCH[1]} dst=${BASH_REMATCH[2]}
        # shellcheck disable=SC2088,SC2016  # literal ~/ prefixes in declared rows, expanded by hand
        case $src in '~/'*) src=$HOME/${src#'~/'} ;; '$HOME/'*) src=$HOME/${src#'$HOME/'} ;; esac
        # shellcheck disable=SC2088,SC2016  # literal ~/ prefixes in declared rows, expanded by hand
        case $dst in '~/'*) dst=$HOME/${dst#'~/'} ;; '$HOME/'*) dst=$HOME/${dst#'$HOME/'} ;; esac
        rows+=("$src"$'\t'"$dst")
      done < "$file"
    done
    if ((${#rows[@]})); then
      # Insertion sort in byte order via _links_lt (rows are few); stable for equal rows.
      for (( i = 1; i < ${#rows[@]}; i++ )); do
        key=${rows[i]}
        j=$((i - 1))
        while (( j >= 0 )) && _links_lt "$key" "${rows[j]}"; do
          rows[j+1]=${rows[j]}
          j=$((j - 1))
        done
        rows[j+1]=$key
      done
      for (( i = 0; i < ${#rows[@]}; i++ )); do
        src=${rows[i]%%$'\t'*}
        dst=${rows[i]#*$'\t'}
        LINKS_ROWS+=("$src" "$dst")
      done
    fi
  done
}

# Links every row passed in (a real file there is backed up) and gives Claude Code its @import
# line, as the Mac and WSL installs both do. Rows first, so ~/AGENTS.md exists for its pointers.
base_links_install() {
  local i links=("$@")
  for (( i = 0; i < ${#links[@]}; i += 2 )); do
    abs_src "${links[i]}"
    link_to "$REPLY" "${links[i + 1]}" backup
  done
  # Claude Code gets an @import line instead of a link, and an existing CLAUDE.md is left alone.
  if [[ ! -e $HOME/.claude/CLAUDE.md && ! -L $HOME/.claude/CLAUDE.md ]]; then
    echo "create   $HOME/.claude/CLAUDE.md -> @$HOME/AGENTS.md"
    run mkdir -p "$HOME/.claude"
    (( DRY )) || printf '@%s/AGENTS.md\n' "$HOME" > "$HOME/.claude/CLAUDE.md"
  fi
}

# Repairs missing links among the rows passed in, and relinks one that points into this checkout
# or one of its worktrees (a moved source, or a run from a worktree; link_to's adopt). A real
# file or a link anywhere else, another clone included, is reported and left alone. Every link
# ok counts toward success; a link link_to failed to make (its own error said why) is counted
# apart from one it left alone.
fix_links() {
  local i rc ok=0 skip=0 fail=0 failed= links=("$@")
  repo_roots || return 1
  for (( i = 0; i < ${#links[@]}; i += 2 )); do
    abs_src "${links[i]}"
    rc=0
    link_to "$REPLY" "${links[i + 1]}" adopt || rc=$?
    case $rc in 0) ok=$((ok + 1)) ;; 3) skip=$((skip + 1)) ;; *) fail=$((fail + 1)) ;; esac
  done
  (( fail == 0 )) || failed=" fail=$fail"
  echo "base links ok=$ok skip=$skip$failed"
  (( skip + fail == 0 ))
}

# Reports each row passed in that is not a live link to its source: one problem line per link,
# nothing when all is well. Returns 1 if any problem was found. The caller passes only its own
# platform's rows, so no partition filtering happens here.
base_links_status() {
  local i src dst bad=0 links=("$@")
  for (( i = 0; i < ${#links[@]}; i += 2 )); do
    abs_src "${links[i]}"
    src=$REPLY dst=${links[i + 1]}
    if [[ -L $dst ]] && link_target_matches "$dst" "$src" && [[ -e $dst ]]; then continue; fi
    bad=$((bad + 1))
    if [[ -L $dst ]] && link_target_matches "$dst" "$src"; then echo "BROKEN   $dst -> $src (source missing)"
    elif [[ -L $dst ]]; then echo "WRONG    $dst -> $(readlink "$dst") (want $src)"
    elif [[ -e $dst ]]; then echo "REPLACED $dst is a real file, not a link to $src"
    else echo "MISSING  $dst (want a link to $src)"; fi
  done
  (( bad == 0 ))
}
