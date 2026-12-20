# shellcheck shell=bash
# Generic link rows: install, repair and status for [source, target] pairs a caller passes in.
# Rows are declared per package in its component.json under "links", partitioned as shared, mac,
# wsl or native (native is the extra rows a headless Linux caller installs beside shared).
# links_load is the one reader: it scans the depth-1 package manifests in $REPO
# ("$REPO"/*/component.json), the same discovery glob dt.py merges, so this file names no
# folder and a package declares its own rows beside its code. Depth-1 only, in loader, dt and
# the tests alike: a package nested under a parent folder is invisible to all three until a
# future slice widens the glob everywhere at once.
# A declaration this reader cannot parse fails the load loudly (file and line on stderr,
# nonzero return): a row must never vanish silently into a vacuous base-links ok. Exact
# duplicate rows load once. Two rows with one target but different sources both load; install
# order is sorted, so the later row wins by link_to's backup policy and status then reports
# the loser WRONG (the registry test asserts target uniqueness per loaded combination).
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
# is the order the old central tables kept, exact duplicates loaded once. The row format is one
# JSON row per line; the registry test enforces it for committed manifests and this reader
# refuses anything else at run time. No JSON parser and no external program: builtins only.
links_load() {
  LINKS_ROWS=()
  local part file line cur= src dst rows=() kept=() dup=0 i=0 j=0 k=0 key= lineno=0 in_links=0 seen_links=0 seen_parts=
  for part in "$@"; do
    case $part in
      shared|mac|wsl|native) ;;
      *) echo "links_load: unknown partition '$part' (want shared, mac, wsl or native)" >&2; return 1 ;;
    esac
  done
  for part in "$@"; do
    rows=()
    for file in "$REPO"/*/component.json; do
      [[ -e $file ]] || continue
      cur= in_links=0 lineno=0 seen_links=0 seen_parts=
      while IFS= read -r line || [[ -n $line ]]; do
        lineno=$((lineno + 1))
        if [[ $line =~ ^[[:space:]]*\"links\":[[:space:]]*\{[[:space:]]*$ ]]; then
          # JSON keeps only the last duplicate key; this reader refuses to union two blocks.
          if (( seen_links )); then
            echo "links_load: $file:$lineno: duplicate links declaration: $line" >&2; return 1
          fi
          seen_links=1 in_links=1
          continue
        fi
        if (( in_links == 0 )); then
          # A links key spelled any other way would open a block this reader cannot see: the
          # literal word misspelled, or any key at key position (the first quoted token on the
          # line) carrying a backslash escape, colon on this line or the next. Manifests are
          # machine-written in one fixed format and this reader keys on literal spellings only,
          # so an escaped key anywhere at key position fails loud even when it is not links:
          # python would read a different key than the loader sees. An escape inside a string
          # value later on the line is not a key and loads fine.
          if [[ $line =~ ^[[:space:]]*\"links\" ]] || [[ $line =~ ^[[:space:]]*\"[^\"]*\\[^\"]*\" ]]; then
            echo "links_load: $file:$lineno: malformed links declaration: $line" >&2; return 1
          fi
          continue
        fi
        if [[ -n $cur ]]; then
          if [[ $line =~ ^[[:space:]]*$ ]]; then continue; fi
          if [[ $line =~ ^[[:space:]]*\][[:space:]]*,?[[:space:]]*$ ]]; then cur=; continue; fi
          if [[ $line =~ ^[[:space:]]*\[\"([^\"]+)\",[[:space:]]*\"([^\"]+)\"\][[:space:]]*,?[[:space:]]*$ ]]; then
            src=${BASH_REMATCH[1]} dst=${BASH_REMATCH[2]}
            # A tab would split the stored row at the separator and shift the fields.
            if [[ $src == *\\* || $dst == *\\* || $src == *$'\t'* || $dst == *$'\t'* ]]; then
              echo "links_load: $file:$lineno: backslash escape or tab in links row: $line" >&2; return 1
            fi
            if [[ $cur == "$part" ]]; then
              # shellcheck disable=SC2088,SC2016  # literal ~/ prefixes in declared rows, expanded by hand
              case $src in '~/'*) src=$HOME/${src#'~/'} ;; '$HOME/'*) src=$HOME/${src#'$HOME/'} ;; esac
              # shellcheck disable=SC2088,SC2016  # literal ~/ prefixes in declared rows, expanded by hand
              case $dst in '~/'*) dst=$HOME/${dst#'~/'} ;; '$HOME/'*) dst=$HOME/${dst#'$HOME/'} ;; esac
              rows+=("$src"$'\t'"$dst")
            fi
            continue
          fi
          echo "links_load: $file:$lineno: malformed links row in partition '$cur': $line" >&2; return 1
        fi
        if [[ $line =~ ^[[:space:]]*$ ]]; then continue; fi
        if [[ $line =~ ^[[:space:]]*\"(shared|mac|wsl|native)\":[[:space:]]*\[[[:space:]]*$ ]]; then
          cur=${BASH_REMATCH[1]}
          case " $seen_parts " in
            *" $cur "*) echo "links_load: $file:$lineno: duplicate links partition '$cur': $line" >&2; return 1 ;;
          esac
          seen_parts="$seen_parts $cur"
          continue
        fi
        if [[ $line =~ ^[[:space:]]*\}[[:space:]]*,?[[:space:]]*$ ]]; then in_links=0; continue; fi
        echo "links_load: $file:$lineno: malformed links declaration: $line" >&2; return 1
      done < "$file"
      if [[ -n $cur ]]; then
        echo "links_load: $file:$lineno: unterminated links partition '$cur'" >&2; return 1
      fi
      if (( in_links )); then
        echo "links_load: $file:$lineno: unterminated links object" >&2; return 1
      fi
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
  # Exact duplicates (declared by two packages, or in two partitions of one load) keep only
  # their first occurrence, in load order.
  if ((${#LINKS_ROWS[@]})); then
    kept=()
    for (( i = 0; i < ${#LINKS_ROWS[@]}; i += 2 )); do
      dup=0
      for (( k = 0; k < ${#kept[@]}; k += 2 )); do
        if [[ ${LINKS_ROWS[i]} == "${kept[k]}" && ${LINKS_ROWS[i + 1]} == "${kept[k + 1]}" ]]; then dup=1; break; fi
      done
      (( dup )) || kept+=("${LINKS_ROWS[i]}" "${LINKS_ROWS[i + 1]}")
    done
    LINKS_ROWS=("${kept[@]}")
  fi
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
  local records=0
  if [[ ${1:-} == --by-source ]]; then records=1; shift; fi
  local i src dst bad=0 links=("$@")
  for (( i = 0; i < ${#links[@]}; i += 2 )); do
    abs_src "${links[i]}"
    src=$REPLY dst=${links[i + 1]}
    if [[ -L $dst ]] && link_target_matches "$dst" "$src" && [[ -e $dst ]]; then continue; fi
    bad=$((bad + 1))
    # dt splits the shared probe by source. A symlink target can contain tabs or newlines.
    if (( records )); then printf '\0%s\0' "${links[i]}"; fi
    if [[ -L $dst ]] && link_target_matches "$dst" "$src"; then echo "BROKEN   $dst -> $src (source missing)"
    elif [[ -L $dst ]]; then echo "WRONG    $dst -> $(readlink "$dst") (want $src)"
    elif [[ -e $dst ]]; then echo "REPLACED $dst is a real file, not a link to $src"
    else echo "MISSING  $dst (want a link to $src)"; fi
    if (( records )); then printf '\0'; fi
  done
  (( bad == 0 ))
}
