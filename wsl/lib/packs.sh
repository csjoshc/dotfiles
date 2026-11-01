# shellcheck shell=bash
# Linux pack adapter. Registry and all generated links belong in the Linux HOME.
PACKS_DIR="${BOOTSTRAP_PACKS_DIR:-$HOME/.config/bootstrap/packs.d}"
PACK_DEFAULT_ORDER=50
PACKS_PENDING=()
PACK_WANTED=()

pack_dropins() {
  printf '%s\n' "$HOME/.zshrc.d" "$SECRETS_OVERLAYS" "$HOME/.secrets/mcp.d" "$REPO/skills"
}

packs_list() {
  local e base
  for e in "$PACKS_DIR"/[0-9][0-9]-*; do
    [[ -L $e ]] || continue
    base=${e##*/}
    printf '%s %s %s\n' "${base%%-*}" "${base#*-}" "$(link_target_path "$e")"
  done
  if ((${#PACKS_PENDING[@]})); then printf '%s\n' "${PACKS_PENDING[@]}"; fi
  return 0
}

pack_add() {
  local dir name order=$2 e
  [[ -d $1 ]] || { echo "pack: not a directory: $1" >&2; return 1; }
  dir=$(cd "$1" && pwd -P) || return
  name=${dir##*/}; name=${name#.}
  [[ $name =~ ^[a-z0-9][a-z0-9_-]*$ && $order =~ ^[0-9][0-9]$ ]] || {
    echo 'pack: lowercase folder name and two-digit order required' >&2; return 1;
  }
  # A foreign entry must not remove an existing registration at another order.
  if [[ -e $PACKS_DIR/$order-$name || -L $PACKS_DIR/$order-$name ]]; then
    if [[ ! -L $PACKS_DIR/$order-$name ]] || ! link_target_matches "$PACKS_DIR/$order-$name" "$dir"; then
      echo "SKIP     foreign registration $PACKS_DIR/$order-$name"; return 0
    fi
  fi
  for e in "$PACKS_DIR"/[0-9][0-9]-"$name"; do
    if [[ -L $e && $e != "$PACKS_DIR/$order-$name" ]]; then run rm -- "$e" || return; fi
  done
  link_to "$dir" "$PACKS_DIR/$order-$name" skip || return
  if ((DRY)) && [[ ! -L $PACKS_DIR/$order-$name ]]; then PACKS_PENDING+=("$order $name $dir"); fi
  return 0
}

pack_link() { PACK_WANTED+=("$2"); link_to "$1" "$2" skip; }

pack_prune() {
  local dir d l w keep target
  dir=$(cd "$1" && pwd -P)
  while IFS= read -r d; do
    [[ -d $d ]] || continue
    for l in "$d"/*; do
      [[ -L $l ]] || continue
      target=$(link_target_path "$l") || continue
      [[ $target == "$dir"/* ]] || continue
      keep=0
      for w in "${PACK_WANTED[@]}"; do [[ $w != "$l" ]] || keep=1; done
      if ((!keep)); then echo "prune    $l"; run rm -- "$l" || return; fi
    done
  done < <(pack_dropins)
}

pack_remove() {
  local e found=0
  for e in "$PACKS_DIR"/[0-9][0-9]-"$1"; do
    [[ -L $e ]] || continue
    found=1; PACK_WANTED=()
    pack_prune "$(link_target_path "$e")" || return
    run rm -- "$e" || return
  done
  ((found)) || { echo "pack: '$1' is not registered" >&2; return 1; }
}

# packages.linux is a plain list of Ubuntu apt package names, one per line.
# Validate the entire file before asking apt to do anything.
pack_linux_packages() {
  local dir=$1 line state package
  local packages=() elevate=()
  [[ -f $dir/packages.linux ]] || return 0
  while IFS= read -r line || [[ -n $line ]]; do
    line=${line%%#*}
    read -r package <<< "$line"
    [[ -n $package ]] || continue
    [[ $package =~ ^[a-z0-9][a-z0-9+.-]*(:[a-z0-9]+)?$ ]] || {
      echo "pack: invalid apt package entry in $dir/packages.linux" >&2; return 1;
    }
    state=$(dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null) || state=''
    [[ $state == installed ]] || packages+=("$package")
  done < "$dir/packages.linux"
  ((${#packages[@]})) || return 0
  if ((DRY)); then printf '[dry-run] apt-get install -y -- %s\n' "${packages[*]}"; return 0; fi
  if ((EUID != 0)); then elevate=(sudo); fi
  "${elevate[@]}" apt-get update || return
  "${elevate[@]}" apt-get install -y -- "${packages[@]}"
}

pack_install() {
  local order=$1 name=$2 dir=$3 pfx=$1-$2 d f target
  local args=()
  PACK_WANTED=()
  [[ -d $dir ]] || { echo "pack: missing $name at $dir" >&2; return 1; }
  dir=$(cd "$dir" && pwd -P) || return
  echo "== pack $name (order $order) $dir"
  for f in "$REPO/skills"/*; do
    if [[ -L $f ]] && { target=$(link_target_path "$f") || target=""; } && [[ $target == "$dir"/* ]]; then
      echo "FAIL     $f: reconcile approved native skill links before retiring this shared import" >&2
      INCOMPLETE=1
      return 1
    fi
  done
  pack_linux_packages "$dir" || return
  for d in "$dir"/skills/*/; do
    [[ -f $d/SKILL.md ]] || continue
    echo "skills: reconcile ${d%/} into approved native consumers; shared store unchanged"
  done
  for f in "$dir"/shell/*.zsh; do
    [[ ! -f $f ]] || pack_link "$f" "$HOME/.zshrc.d/$pfx-${f##*/}" || return
  done
  for f in "$dir"/secrets/*.example; do
    [[ ! -f $f ]] || pack_link "$f" "$SECRETS_OVERLAYS/$pfx-${f##*/}" || return
  done
  for f in "$dir"/mcp/*.json; do
    [[ ! -f $f ]] || pack_link "$f" "$HOME/.secrets/mcp.d/$pfx-${f##*/}" || return
  done
  if [[ -f $dir/git/gitconfig.local.example && ! -e $HOME/.gitconfig.local && ! -L $HOME/.gitconfig.local ]]; then
    run cp "$dir/git/gitconfig.local.example" "$HOME/.gitconfig.local" || return
  fi
  pack_prune "$dir" || return
  if [[ -f $dir/pack.linux.sh ]]; then
    (( ! DRY )) || args=(--dry-run)
    BOOTSTRAP_DIR=$REPO PACK_DIR=$dir PACK_NAME=$name PACK_ORDER=$order bash "$dir/pack.linux.sh" "${args[@]}" || return
  fi
  return 0
}

packs_install_all() {
  local order name dir failed=0
  while read -r order name dir; do
    [[ -n $order ]] || continue
    if ! pack_install "$order" "$name" "$dir"; then INCOMPLETE=1; failed=1; fi
  done < <(packs_list)
  return "$failed"
}

packs_status() {
  local order name dir d l ok bad failed=0 target
  while read -r order name dir; do
    [[ -n $order ]] || continue
    if [[ ! -d $dir ]]; then echo "pack $order $name MISSING $dir"; failed=1; continue; fi
    dir=$(cd "$dir" && pwd -P) || { failed=1; continue; }
    ok=0; bad=0
    while IFS= read -r d; do
      for l in "$d"/*; do
        [[ -L $l ]] || continue
        target=$(link_target_path "$l") || continue
        [[ $target == "$dir"/* ]] || continue
        if [[ -e $l ]]; then ok=$((ok+1)); else bad=$((bad+1)); failed=1; fi
      done
    done < <(pack_dropins)
    echo "pack $order $name $dir links ok=$ok broken=$bad"
  done < <(packs_list)
  return "$failed"
}
