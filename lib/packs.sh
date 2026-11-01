# shellcheck shell=bash
# Packs: private repos that plug into this one. Needs REPO, DRY, STAMP, run() and link_to().
#
# A pack is a directory laid out by convention; bootstrap links each piece into a fixed drop-in
# point and never names the pack. Registering a pack puts a link NN-name -> dir in PACKS_DIR.
# NN (default 50) is the one ordering number: packs install in NN order, and the same prefix
# orders the pack's files inside each drop-in directory.
#
#   Brewfile                      brew bundle (only adds)
#   skills/<name>/SKILL.md        definitions for approved native consumers, never shared imports
#   shell/*.zsh                   ~/.zshrc.d/NN-<pack>-<file>
#   secrets/*.example             ~/.config/secrets/templates.d/NN-<pack>-<file> (names only)
#   mcp/*.json                    ~/.secrets/mcp.d/NN-<pack>-<file>
#   git/gitconfig.local.example   copied to ~/.gitconfig.local when missing (first pack wins)
#   wezterm/local.lua             ~/.config/wezterm/local.lua when nothing is there
#   obsidian/<path>               overrides obsidian/<path> when an agent seeds a vault (BOM.md)
#   pack.sh                       optional, run last for anything else (gets --dry-run)

PACKS_DIR="${BOOTSTRAP_PACKS_DIR:-$HOME/.config/bootstrap/packs.d}"
# shellcheck disable=SC2034 # read by bootstrap.sh
PACK_DEFAULT_ORDER=50
# Dirs a pack links into, scanned to find and remove links a pack no longer wants.
pack_dropins() {
  echo "$HOME/.zshrc.d" "$SECRETS_OVERLAYS" "$HOME/.secrets/mcp.d" "$REPO/skills" "$HOME/.config/wezterm"
}
# Registrations a dry run could not write, as "NN name dir" lines.
PACKS_PENDING=()

# Prints "NN name dir" per registered pack, in order.
packs_list() {
  local e base
  for e in "$PACKS_DIR"/[0-9][0-9]-*; do
    [[ -L $e ]] || continue
    base=$(basename "$e")
    echo "${base%%-*} ${base#*-} $(link_target_path "$e")"
  done
  (( ${#PACKS_PENDING[@]} )) && printf '%s\n' "${PACKS_PENDING[@]}"
  return 0
}

pack_add() { # pack_add <dir> <order>
  local dir name order=$2 e
  [[ -d $1 ]] || { echo "pack: $1 is not a directory"; exit 1; }
  dir=$(cd "$1" && pwd)
  # A dotted folder (~/.c3skills) registers under its plain name: the name is used in file names.
  name=$(basename "$dir"); name=${name#.}
  [[ $name =~ ^[a-z0-9][a-z0-9_-]*$ ]] || { echo "pack: name '$name' (the folder name) must be lowercase letters, digits, - or _"; exit 1; }
  [[ $order =~ ^[0-9][0-9]$ ]] || { echo "pack: --order must be two digits, like 50"; exit 1; }
  # Re-adding under a new order replaces the old entry instead of installing twice.
  for e in "$PACKS_DIR"/[0-9][0-9]-"$name"; do
    [[ -L $e && $e != "$PACKS_DIR/$order-$name" ]] && { echo "unlink   $e (re-registered as $order-$name)"; run rm "$e"; }
  done
  link_to "$dir" "$PACKS_DIR/$order-$name" skip
  (( DRY )) && [[ ! -L $PACKS_DIR/$order-$name ]] && PACKS_PENDING+=("$order $name $dir")
  return 0
}

pack_remove() { # pack_remove <name>
  local e found=0
  for e in "$PACKS_DIR"/[0-9][0-9]-"$1"; do
    [[ -L $e ]] || continue
    found=1
    PACK_WANTED=()
    pack_prune "$(link_target_path "$e")"
    echo "unlink   $e"
    run rm "$e"
  done
  (( found )) || { echo "pack: '$1' is not registered (see ./bootstrap.sh --status)"; exit 1; }
}

# Records a link as wanted, then makes it. The wanted list is what pack_prune keeps.
PACK_WANTED=()
pack_link() { # pack_link <source> <destination>
  PACK_WANTED+=("$2")
  link_to "$1" "$2" skip
}

# Removes symlinks into <dir> that the current layout no longer asks for: a renamed file, a
# deleted skill, an old naming scheme. Only symlinks pointing inside the pack are touched.
pack_prune() { # pack_prune <dir>
  local dir d l w keep target
  dir=$(cd "$1" && pwd -P)
  for d in $(pack_dropins); do
    [[ -d $d ]] || continue
    for l in "$d"/*; do
      [[ -L $l ]] || continue
      target=$(link_target_path "$l") || continue
      [[ $target == "$dir"/* ]] || continue
      keep=0
      for w in ${PACK_WANTED[@]+"${PACK_WANTED[@]}"}; do [[ $w == "$l" ]] && keep=1; done
      (( keep )) && continue
      echo "prune    $l (no longer provided by $(basename "$dir"))"
      run rm "$l"
    done
  done
}

pack_install() { # pack_install <order> <name> <dir>
  local order=$1 name=$2 dir=$3 f d pfx="$1-$2" target
  PACK_WANTED=()
  echo "== pack $name (order $order) $dir"
  if [[ ! -d $dir ]]; then
    echo "SKIP     $dir is missing; ./bootstrap.sh --remove-pack $name, or restore the folder"
    return
  fi
  dir=$(cd "$dir" && pwd -P) || return

  for f in "$REPO/skills"/*; do
    if [[ -L $f ]] && { target=$(link_target_path "$f") || target=""; } && [[ $target == "$dir"/* ]]; then
      echo "FAIL     $f: reconcile approved native skill links before retiring this shared import"
      INCOMPLETE=1
      return 1
    fi
  done

  if [[ -f $dir/Brewfile ]]; then
    if command -v brew >/dev/null; then
      # A failed tap or an offline run must not skip the links below, so it only warns.
      run brew bundle --file="$dir/Brewfile" || echo "WARN     brew bundle failed for $name; the links still run, re-run later"
    else
      echo "SKIP     brew not found; the Brewfile of $name was not run"
    fi
  fi

  for d in "$dir"/skills/*/; do
    [[ -f $d/SKILL.md ]] || continue
    echo "skills: reconcile ${d%/} into approved native consumers; shared store unchanged"
  done

  for f in "$dir"/shell/*.zsh; do [[ -f $f ]] && pack_link "$f" "$HOME/.zshrc.d/$pfx-$(basename "$f")"; done
  for f in "$dir"/secrets/*.example; do [[ -f $f ]] && pack_link "$f" "$SECRETS_OVERLAYS/$pfx-$(basename "$f")"; done
  for f in "$dir"/mcp/*.json; do [[ -f $f ]] && pack_link "$f" "$HOME/.secrets/mcp.d/$pfx-$(basename "$f")"; done
  [[ -f $dir/wezterm/local.lua ]] && pack_link "$dir/wezterm/local.lua" "$HOME/.config/wezterm/local.lua"

  if [[ -f $dir/git/gitconfig.local.example ]]; then
    # Never overwritten: a real ~/.gitconfig.local holds your own name and email.
    if [[ -e $HOME/.gitconfig.local ]]; then
      echo "ok       $HOME/.gitconfig.local exists, left as is"
    else
      echo "copy     $dir/git/gitconfig.local.example -> $HOME/.gitconfig.local (edit it)"
      run cp "$dir/git/gitconfig.local.example" "$HOME/.gitconfig.local"
    fi
  fi

  pack_prune "$dir"

  if [[ -x $dir/pack.sh ]]; then
    echo "run      $dir/pack.sh"
    local args=(); (( DRY )) && args=(--dry-run)
    BOOTSTRAP_DIR=$REPO PACK_DIR=$dir PACK_NAME=$name PACK_ORDER=$order "$dir/pack.sh" ${args[@]+"${args[@]}"} \
      || echo "WARN     $name pack.sh failed"
  fi
}

packs_install_all() {
  local order name dir n=0
  while read -r order name dir; do
    [[ -n $order ]] || continue
    pack_install "$order" "$name" "$dir"
    n=$((n + 1))
  done < <(packs_list)
  (( n )) || echo "packs: none registered (./bootstrap.sh --add-pack <dir>)"
}

# Layers, packs and link health in one view.
packs_status() {
  local order name dir d l ok bad target
  echo "base      $REPO ($(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo untracked))"
  echo "skills    $REPO/skills"
  while read -r order name dir; do
    [[ -n $order ]] || continue
    if [[ ! -d $dir ]]; then echo "pack $order  $name  MISSING $dir"; continue; fi
    ok=0; bad=0
    for d in $(pack_dropins); do
      for l in "$d"/*; do
        [[ -L $l ]] || continue
        target=$(link_target_path "$l") || continue
        [[ $target == "$(cd "$dir" && pwd -P)"/* ]] || continue
        if [[ -e $l ]]; then ok=$((ok + 1)); else bad=$((bad + 1)); fi
      done
    done
    echo "pack $order  $name  $dir  links ok=$ok broken=$bad"
  done < <(packs_list)
}
