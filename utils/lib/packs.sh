# shellcheck shell=bash
# Packs: private repos that plug into this one. Needs REPO, DRY, STAMP, INCOMPLETE, run() and
# link_to(). Shared by macOS (bootstrap.sh) and Linux under WSL (linux/wsl/packs.sh sets
# PACK_PLATFORM=linux first); only the package step, pack hook and extra links differ.
#
# A pack is a directory laid out by convention; bootstrap links each piece into a fixed drop-in
# point and never names the pack. Registering a pack puts a link NN-name -> dir in PACKS_DIR.
# NN (default 50) is the one ordering number: packs install in NN order, and the same prefix
# orders the pack's files inside each drop-in directory.
#
#   Brewfile                      brew bundle, only adds                        (macOS)
#   packages.linux                apt package names, one per line               (Linux)
#   skills/<name>/SKILL.md        definitions for approved native consumers, never shared imports
#   shell/*.zsh                   ~/.zshrc.d/NN-<pack>-<file>
#   mcp/*.json                    ~/.secrets/mcp.d/NN-<pack>-<file>; an entry with "scope": "repo"
#                                 loads only in repos registered with dt repo add (harness/repo_mcp.py)
#   harness/*.json                ~/.config/bootstrap/harness.d/NN-<pack>-<file>: extra agent
#                                 profiles, e.g. {"claude": ["~/.g-claude"]}, that harness/ adds its keys to
#   git/gitconfig.local.example   copied to ~/.gitconfig.local when missing (first pack wins)
#   wezterm/local.lua             ~/.config/wezterm/local.lua when nothing is there (macOS)
#   obsidian/<path>               overrides obsidian/<path> when an agent seeds a vault (BOM.md)
#   pack.sh / pack.linux.sh       optional, run last for anything else (gets --dry-run)

PACK_PLATFORM=${PACK_PLATFORM:-mac}
PACKS_DIR="${BOOTSTRAP_PACKS_DIR:-$HOME/.config/bootstrap/packs.d}"
# Repos that load the packs' "scope": "repo" MCP servers: links <name> -> dir, machine-local.
REPOS_DIR="${BOOTSTRAP_REPOS_DIR:-$HOME/.config/bootstrap/repos.d}"
# shellcheck disable=SC2034 # read by bootstrap.sh
PACK_DEFAULT_ORDER=50
# Registrations a dry run could not write, as "NN name dir" lines.
PACKS_PENDING=()
# Links the current pack layout asks for; pack_prune keeps only these.
PACK_WANTED=()

# Dirs a pack links into, one per line, scanned to find and remove links a pack no longer wants.
# The templates.d entry is no longer linked into; it stays so a link an earlier run made is pruned.
pack_dropins() {
  printf '%s\n' "$HOME/.zshrc.d" "$HOME/.config/secrets/templates.d" "$HOME/.secrets/mcp.d" "$HOME/.config/bootstrap/harness.d" "$REPO/skills"
  [[ $PACK_PLATFORM == linux ]] || printf '%s\n' "$HOME/.config/wezterm"
}

# Prints "NN name dir" per registered pack, in order.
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

pack_add() { # pack_add <dir> <order>
  local dir name order=$2 e
  [[ -d $1 ]] || { echo "pack: $1 is not a directory" >&2; return 1; }
  dir=$(cd "$1" && pwd -P) || return
  # A dotted folder (~/.example-pack) registers under its plain name: the name is used in file names.
  name=${dir##*/}; name=${name#.}
  [[ $name =~ ^[a-z0-9][a-z0-9_-]*$ ]] || {
    echo "pack: name '$name' (the folder name) must be lowercase letters, digits, - or _" >&2; return 1;
  }
  [[ $order =~ ^[0-9][0-9]$ ]] || { echo "pack: --order must be two digits, like 50" >&2; return 1; }
  # A foreign entry must not remove an existing registration at another order.
  if [[ -e $PACKS_DIR/$order-$name || -L $PACKS_DIR/$order-$name ]]; then
    if [[ ! -L $PACKS_DIR/$order-$name ]] || ! link_target_matches "$PACKS_DIR/$order-$name" "$dir"; then
      echo "SKIP     foreign registration $PACKS_DIR/$order-$name"; return 0
    fi
  fi
  # Re-adding under a new order replaces the old entry instead of installing twice.
  for e in "$PACKS_DIR"/[0-9][0-9]-"$name"; do
    if [[ -L $e && $e != "$PACKS_DIR/$order-$name" ]]; then
      echo "unlink   $e (re-registered as $order-$name)"; run rm -- "$e" || return
    fi
  done
  link_to "$dir" "$PACKS_DIR/$order-$name" skip || return
  if ((DRY)) && [[ ! -L $PACKS_DIR/$order-$name ]]; then PACKS_PENDING+=("$order $name $dir"); fi
  return 0
}

# A folder that is not a git repo counts too: agents started in a parent directory of repos read
# their project MCP files from there.
repo_add() { # repo_add <dir>: register a repo or folder for the packs' repo-scoped MCP servers
  local dir
  [[ -d $1 ]] || { echo "repo: $1 is not a directory" >&2; return 1; }
  dir=$(cd "$1" && pwd -P) || return
  run mkdir -p "$REPOS_DIR" || return
  link_to "$dir" "$REPOS_DIR/${dir##*/}" skip
}

repo_remove() { # repo_remove <dir>: forget its rendered files, then the registration
  local dir=$1 e found=0 args=()
  (( ! DRY )) || args=(--dry-run)
  [[ -d $dir ]] && dir=$(cd "$dir" && pwd -P)
  for e in "$REPOS_DIR"/*; do
    [[ -L $e ]] && link_target_matches "$e" "$dir" || continue
    found=1
    python3 "$REPO/harness/repo_mcp.py" --forget "$dir" ${args[@]+"${args[@]}"} || return
    echo "unlink   $e"
    run rm -- "$e" || return
  done
  ((found)) || { echo "repo: '$1' is not registered (see $REPOS_DIR)" >&2; return 1; }
}

# Renders repo-scoped MCP definitions into every registered repo; a dry run only reports, and
# includes a repo whose registration the dry run could not write.
repos_render() { # repos_render [<pending repo>]
  local args=()
  (( ! DRY )) || args=(--dry-run)
  [[ -z ${1:-} ]] || args+=(--repo "$1")
  python3 "$REPO/harness/repo_mcp.py" --repos-dir "$REPOS_DIR" ${args[@]+"${args[@]}"}
}

pack_remove() { # pack_remove <name>
  local e found=0
  for e in "$PACKS_DIR"/[0-9][0-9]-"$1"; do
    [[ -L $e ]] || continue
    found=1; PACK_WANTED=()
    pack_prune "$(link_target_path "$e")" || return
    echo "unlink   $e"
    run rm -- "$e" || return
  done
  ((found)) || { echo "pack: '$1' is not registered (see dt)" >&2; return 1; }
}

# Records a link as wanted, then makes it.
pack_link() { PACK_WANTED+=("$2"); link_to "$1" "$2" skip; }

# Removes symlinks into <dir> that the current layout no longer asks for: a renamed file, a
# deleted skill, an old naming scheme. Only symlinks pointing inside the pack are touched.
pack_prune() { # pack_prune <dir>
  local dir d l w keep target
  dir=$(cd "$1" && pwd -P) || return
  while IFS= read -r d; do
    [[ -d $d ]] || continue
    for l in "$d"/*; do
      [[ -L $l ]] || continue
      target=$(link_target_path "$l") || continue
      [[ $target == "$dir"/* ]] || continue
      keep=0
      for w in ${PACK_WANTED[@]+"${PACK_WANTED[@]}"}; do [[ $w != "$l" ]] || keep=1; done
      ((keep)) && continue
      echo "prune    $l (no longer provided by ${dir##*/})"
      run rm -- "$l" || return
    done
  done < <(pack_dropins)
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

# macOS only warns on a failed tap or an offline run, so the links below still happen.
pack_mac_packages() { # pack_mac_packages <dir> <name>
  [[ -f $1/Brewfile ]] || return 0
  if ! command -v brew >/dev/null; then echo "SKIP     brew not found; the Brewfile of $2 was not run"; return 0; fi
  run brew bundle --file="$1/Brewfile" || echo "WARN     brew bundle failed for $2; the links still run, re-run later"
}

# The optional last step: pack.sh (executable) on macOS, pack.linux.sh on Linux.
# A failure warns on macOS and fails the pack on Linux, where the hook owns required setup.
pack_hook() { # pack_hook <order> <name> <dir>
  local args=() hook=$3/pack.sh
  (( ! DRY )) || args=(--dry-run)
  if [[ $PACK_PLATFORM == linux ]]; then
    [[ -f $3/pack.linux.sh ]] || return 0
    BOOTSTRAP_DIR=$REPO PACK_DIR=$3 PACK_NAME=$2 PACK_ORDER=$1 bash "$3/pack.linux.sh" ${args[@]+"${args[@]}"}
    return
  fi
  [[ -x $hook ]] || return 0
  echo "run      $hook"
  BOOTSTRAP_DIR=$REPO PACK_DIR=$3 PACK_NAME=$2 PACK_ORDER=$1 "$hook" ${args[@]+"${args[@]}"} \
    || echo "WARN     $2 pack.sh failed"
}

pack_install() { # pack_install <order> <name> <dir>
  local order=$1 name=$2 dir=$3 pfx=$1-$2 d f target
  PACK_WANTED=()
  echo "== pack $name (order $order) $dir"
  if [[ ! -d $dir ]]; then
    echo "SKIP     $dir is missing; dt pack remove $name, or restore the folder"
    # Linux setup treats a missing registered pack as incomplete; dt reports it.
    if [[ $PACK_PLATFORM == linux ]]; then return 1; fi
    return 0
  fi
  dir=$(cd "$dir" && pwd -P) || return

  for f in "$REPO/skills"/*; do
    if [[ -L $f ]] && { target=$(link_target_path "$f") || target=""; } && [[ $target == "$dir"/* ]]; then
      echo "FAIL     $f: reconcile approved native skill links before retiring this shared import" >&2
      INCOMPLETE=1
      return 1
    fi
  done

  if [[ $PACK_PLATFORM == linux ]]; then pack_linux_packages "$dir" || return
  else pack_mac_packages "$dir" "$name"; fi

  for d in "$dir"/skills/*/; do
    [[ -f $d/SKILL.md ]] || continue
    echo "skills: reconcile ${d%/} into approved native consumers; shared store unchanged"
  done

  for f in "$dir"/shell/*.zsh; do [[ ! -f $f ]] || pack_link "$f" "$HOME/.zshrc.d/$pfx-${f##*/}" || return; done
  for f in "$dir"/mcp/*.json; do [[ ! -f $f ]] || pack_link "$f" "$HOME/.secrets/mcp.d/$pfx-${f##*/}" || return; done
  for f in "$dir"/harness/*.json; do
    [[ ! -f $f ]] || pack_link "$f" "$HOME/.config/bootstrap/harness.d/$pfx-${f##*/}" || return
  done
  if [[ $PACK_PLATFORM != linux && -f $dir/wezterm/local.lua ]]; then
    pack_link "$dir/wezterm/local.lua" "$HOME/.config/wezterm/local.lua" || return
  fi

  if [[ -f $dir/git/gitconfig.local.example ]]; then
    # Never overwritten: a real ~/.gitconfig.local holds your own name and email.
    if [[ -e $HOME/.gitconfig.local || -L $HOME/.gitconfig.local ]]; then
      echo "ok       $HOME/.gitconfig.local exists, left as is"
    else
      echo "copy     $dir/git/gitconfig.local.example -> $HOME/.gitconfig.local (edit it)"
      run cp "$dir/git/gitconfig.local.example" "$HOME/.gitconfig.local" || return
    fi
  fi

  pack_prune "$dir" || return
  pack_hook "$order" "$name" "$dir"
}

# Installs every registered pack in NN order; returns 1 (and sets INCOMPLETE) if any failed.
packs_install_all() {
  local order name dir n=0 failed=0
  # dt pack add --dry-run wrote no registration, so it names the pack and this dry run plans it too.
  if ((DRY)) && [[ -n ${PACK_PENDING_DIR:-} ]]; then pack_add "$PACK_PENDING_DIR" "${PACK_PENDING_ORDER:-$PACK_DEFAULT_ORDER}" >/dev/null || true; fi
  while read -r order name dir; do
    [[ -n $order ]] || continue
    n=$((n + 1))
    # shellcheck disable=SC2034  # read by bootstrap.sh
    if ! pack_install "$order" "$name" "$dir"; then INCOMPLETE=1; failed=1; fi
  done < <(packs_list)
  (( n )) || echo "packs: none registered (dt pack add <dir>)"
  return "$failed"
}

# Layer header lines, then each pack's link health; returns 1 if a pack folder is missing or a
# link is broken.
packs_status() {
  local order name dir d l ok bad failed=0 target
  echo "base      $REPO ($(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo untracked))"
  echo "skills    $REPO/skills"
  while read -r order name dir; do
    [[ -n $order ]] || continue
    if [[ ! -d $dir ]]; then echo "pack $order  $name  MISSING $dir"; failed=1; continue; fi
    dir=$(cd "$dir" && pwd -P) || { failed=1; continue; }
    ok=0; bad=0
    while IFS= read -r d; do
      for l in "$d"/*; do
        [[ -L $l ]] || continue
        target=$(link_target_path "$l") || continue
        [[ $target == "$dir"/* ]] || continue
        if [[ -e $l ]]; then ok=$((ok + 1)); else bad=$((bad + 1)); failed=1; fi
      done
    done < <(pack_dropins)
    echo "pack $order  $name  $dir  links ok=$ok broken=$bad"
  done < <(packs_list)
  return "$failed"
}
