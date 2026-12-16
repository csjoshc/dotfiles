# shellcheck shell=bash
# Obsidian vaults: seed a vault's .obsidian/ from obsidian/ here, then each pack's obsidian/ in NN
# order (a later layer's file replaces an earlier one at the same path). Needs REPO, DRY, jq and
# packs_list().
#
# Files are copied, never linked: a vault repo must hold real files to work on Obsidian mobile.
# vault add only fills what is missing; --update also overwrites what differs; vault capture
# goes the other way, writing a vault's changes back to the layer that owns each file.
# Vault-local files (app.json, workspace, bookmarks) live in no layer.

VAULTS_DIR="${BOOTSTRAP_VAULTS_DIR:-$HOME/.config/bootstrap/vaults.d}"
OBSIDIAN_BASE="${BOOTSTRAP_OBSIDIAN_BASE:-$REPO/obsidian}"
# Plugins kept out of the layers (too big); a vault may still enable them on its own.
# BOOTSTRAP_SKIP_PLUGINS keeps IDs per-vault; BOOTSTRAP_REMOVE_PLUGINS prunes platform-removed IDs.
SKIP_PLUGINS="${BOOTSTRAP_SKIP_PLUGINS:-obsidian-excalidraw-plugin}"
SKIP_PLUGINS_JSON='['
for _skip_id in ${SKIP_PLUGINS//,/ }; do
  [[ $_skip_id ]] && SKIP_PLUGINS_JSON+="\"${_skip_id}\","
done
SKIP_PLUGINS_JSON="${SKIP_PLUGINS_JSON%,}]"
REMOVE_PLUGINS="${BOOTSTRAP_REMOVE_PLUGINS:-}"
REMOVE_PLUGINS_JSON='['
for _remove_id in ${REMOVE_PLUGINS//,/ }; do
  if [[ $_remove_id ]]; then
    REMOVE_PLUGINS_JSON+="\"${_remove_id}\","
  fi
done
REMOVE_PLUGINS_JSON="${REMOVE_PLUGINS_JSON%,}]"
PLUGIN_FILES="main.js manifest.json styles.css data.json"
# obsidian-git keys that belong to each vault (push or not, how often), never to a layer.
# autoBackupAfterFileChange is per vault too: the Windows enrollment pause switches it
# off and that choice must not be flagged as drift on the next status check.
GIT_SYNC_KEYS='["autoSaveInterval", "autoPushInterval", "autoPullInterval", "autoPullOnBoot", "disablePush", "pullBeforePush", "autoBackupAfterFileChange"]'
GIT_DATA=plugins/obsidian-git/data.json

vault_git_sync_keys() { printf '%s\n' "$GIT_SYNC_KEYS"; }
# Runtime markers the TaskNotes plugin rewrites itself (release-notification state),
# owned per vault for the same reason no status check may flag or overwrite them.
TASKNOTES_DATA=plugins/tasknotes/data.json
TASKNOTES_STATE='["lastNotifiedReleaseVersion"]'

vault_layers() {
  local order name dir
  echo "$OBSIDIAN_BASE"
  while read -r order name dir; do
    [[ -n $order && -d $dir/obsidian ]] && echo "$dir/obsidian"
  done < <(packs_list)
  return 0
}

# Prints "relpath<TAB>source" per shared file, the source being the last layer that has it.
vault_files() {
  local layers rel l src
  layers=$(vault_layers)
  while read -r rel; do
    src=
    while read -r l; do [[ -f $l/$rel ]] && src=$l/$rel; done <<<"$layers"
    printf '%s\t%s\n' "$rel" "$src"
  # component.json is dt's manifest, syntax_check.py a repo tool and __pycache__ bytecode, not Obsidian settings; never seed any of them into a vault.
  done < <(while read -r l; do (cd "$l" && find . -type f ! -name .DS_Store ! -path './component.json' ! -path './syntax_check.py' ! -path '*/__pycache__/*' | sed 's|^\./||'); done <<<"$layers" | sort -u)
}

# Same content, ignoring per-vault sync keys, skipped plugins and platform-removed plugins.
vault_same() { # vault_same <relpath> <a> <b>
  local f
  case $1 in
    "$GIT_DATA") f="with_entries(select(.key | IN(${GIT_SYNC_KEYS}[]) | not))" ;;
    "$TASKNOTES_DATA") f="with_entries(select(.key | IN(${TASKNOTES_STATE}[]) | not))" ;;
    community-plugins.json)
      [[ $(jq -S ". - $SKIP_PLUGINS_JSON - $REMOVE_PLUGINS_JSON" "$2" 2>/dev/null) == \
         "$(jq -S ". - $SKIP_PLUGINS_JSON" "$3" 2>/dev/null)" ]]
      return ;;
    # Obsidian rewrites its JSON with its own formatting, so compare content, not bytes.
    *.json) f=. ;;
    # Obsidian rewrites CSS line endings; compare text without CRLF-only drift.
    *) cmp -s <(sed 's/\r$//' "$2") <(sed 's/\r$//' "$3"); return ;;
  esac
  [[ $(jq -S "$f" "$2" 2>/dev/null) == "$(jq -S "$f" "$3" 2>/dev/null)" ]]
}

# Writes <from> over <to>, keeping the per-vault parts <to> already has. No-op on a dry run.
vault_put() { # vault_put <relpath> <from> <to>
  (( DRY )) && return
  mkdir -p "$(dirname "$3")"
  if [[ -f $3 && $1 == "$GIT_DATA" ]]; then
    jq -s ".[0] + (.[1] | with_entries(select(.key | IN(${GIT_SYNC_KEYS}[]))))" "$2" "$3" >"$3.tmp" && mv "$3.tmp" "$3"
  elif [[ -f $3 && $1 == "$TASKNOTES_DATA" ]]; then
    jq -s ".[0] + (.[1] | with_entries(select(.key | IN(${TASKNOTES_STATE}[]))))" "$2" "$3" >"$3.tmp" && mv "$3.tmp" "$3"
  elif [[ $1 == community-plugins.json ]]; then
    # Without the vault copy, a seed drops excluded ids; with one, vault-local
    # skipped entries a user enabled stay enabled.
    if [[ -f $3 ]]; then
      jq -s "(.[0] - $SKIP_PLUGINS_JSON - $REMOVE_PLUGINS_JSON) + [.[1][] | select(IN(${SKIP_PLUGINS_JSON}[]) and (IN(${REMOVE_PLUGINS_JSON}[]) | not))]" "$2" "$3" >"$3.tmp" && mv "$3.tmp" "$3"
    else
      jq ". - $SKIP_PLUGINS_JSON - $REMOVE_PLUGINS_JSON" "$2" >"$3.tmp" && mv "$3.tmp" "$3"
    fi
  else
    cp "$2" "$3"
  fi
}

# Appends the lines of obsidian.gitignore the vault's .gitignore lacks; prints how many.
vault_gitignore() { # vault_gitignore <dir>
  if [[ -z ${VAULT_IGNORE_SRC-} ]]; then echo "vault_gitignore: VAULT_IGNORE_SRC is not set (the caller names the template)" >&2; return 1; fi
  local line n=0
  while read -r line; do
    grep -qxF "$line" "$1/.gitignore" 2>/dev/null && continue
    n=$((n + 1))
    (( DRY )) || echo "$line" >>"$1/.gitignore"
  done <"$VAULT_IGNORE_SRC"
  echo "$n"
}

vault_gitignore_matches() { # vault_gitignore_matches <template> <vault-gitignore>
  local line
  [[ -f $2 ]] || return 1
  while IFS= read -r line || [[ -n $line ]]; do
    [[ -z $line ]] && continue
    grep -qxF -- "$line" "$2" || return 1
  done <"$1"
}

vault_abs() { # vault_abs <dir>: absolute path, the folder itself may not exist yet
  local parent
  parent=$(cd "$(dirname "$1")" 2>/dev/null && pwd) || { echo "vault: parent of $1 does not exist" >&2; return 1; }
  echo "$parent/$(basename "$1")"
}

# Prints one summary line; DRIFT detail is left to dt.
vault_add() { # vault_add <dir> [update]
  local dir name reg rel src dst update=${2:-} existing=0 copied=0 kept=0 updated=0 notes="" gitmode="" ign
  dir=$(vault_abs "$1") || exit 1
  name=$(basename "$dir")
  reg=$VAULTS_DIR/$name
  if [[ -L $reg && $(readlink "$reg") != "$dir" ]]; then
    echo "vault: '$name' is already registered for $(readlink "$reg"); rename one folder"; exit 1
  fi
  # A folder with files in it may hold notes or a repo: never let obsidian-git commit, push or
  # merge on first open. Without a remote it commits only: commit-and-sync pulls whenever
  # pullBeforePush is on, even with push off, and fails with "ambiguous argument 'undefined'".
  [[ -d $dir && -n $(ls -A "$dir" 2>/dev/null) ]] && existing=1
  gitmode=.
  (( existing )) && gitmode+=' | .autoSaveInterval = 0 | .autoPushInterval = 0 | .autoPullInterval = 0 | .autoPullOnBoot = false'
  [[ -z $(git -C "$dir" remote 2>/dev/null) ]] \
    && gitmode+=' | .disablePush = true | .pullBeforePush = false | .autoPullInterval = 0 | .autoPullOnBoot = false'
  (( DRY )) || mkdir -p "$dir"
  # The ignore file comes first, so obsidian-git's first commit already leaves the churn out.
  ign=$(vault_gitignore "$dir")
  (( ign )) && notes+=", .gitignore +$ign"
  if [[ ! -e $dir/.git ]]; then
    (( DRY )) || git init -q "$dir"
    notes+=", git init"
  fi
  while IFS=$'\t' read -r rel src; do
    # vault_gitignore already merged this template into the vault root.
    [[ $rel == vault.gitignore ]] && continue
    dst=$dir/.obsidian/$rel
    if [[ -e $dst ]]; then
      vault_same "$rel" "$src" "$dst" && continue
      if [[ -n $update ]]; then updated=$((updated + 1)); vault_put "$rel" "$src" "$dst"; else kept=$((kept + 1)); fi
      continue
    fi
    copied=$((copied + 1))
    (( DRY )) && continue
    if [[ $rel == "$GIT_DATA" && $gitmode != . ]]; then
      mkdir -p "$(dirname "$dst")"
      jq "$gitmode" "$src" >"$dst.tmp" && mv "$dst.tmp" "$dst"
      if (( existing )); then notes+=", obsidian-git auto sync off (existing folder)"
      else notes+=", obsidian-git commits only (no remote)"; fi
    else
      vault_put "$rel" "$src" "$dst"
    fi
  done < <(vault_files)
  if [[ ! -L $reg ]]; then
    (( DRY )) || { mkdir -p "$VAULTS_DIR"; ln -s "$dir" "$reg"; }
    notes+=", registered"
  fi
  local counts
  if [[ -n $update ]]; then
    counts="copied $copied, updated $updated"; (( DRY )) && counts="would copy $copied, would update $updated"
  else
    counts="copied $copied, kept $kept that differ (see dt)"; (( DRY )) && counts="would copy $copied, kept $kept that differ"
  fi
  echo "$( (( DRY )) && echo '[dry-run] ')vault  $name  $dir  $counts$notes"
}

# Writes a vault's changed shared files back to their layer, adds plugins it enabled to the base
# and removes base plugins it disabled. Review with git diff in each layer before committing.
vault_capture() { # vault_capture <dir>
  local dir o rel src id f layers enabled updated=0 new=0 added="" removed="" known
  dir=$(vault_abs "$1") || exit 1
  o=$dir/.obsidian
  [[ -f $o/community-plugins.json ]] || { echo "vault: $o/community-plugins.json not found"; exit 1; }
  enabled=$(jq -r ".[] | select(IN(${SKIP_PLUGINS_JSON}[]) | not) | select(IN(${REMOVE_PLUGINS_JSON}[]) | not)" "$o/community-plugins.json")
  layers=$(vault_layers)
  while IFS=$'\t' read -r rel src; do
    [[ -f $o/$rel ]] || continue
    if [[ $rel == plugins/*/* ]]; then
      id=${rel#plugins/}; id=${id%%/*}
      grep -qxF "$id" <<<"$enabled" || continue
    fi
    vault_same "$rel" "$o/$rel" "$src" && continue
    updated=$((updated + 1))
    vault_put "$rel" "$o/$rel" "$src"
  done < <(vault_files)
  # Plugins, snippets and themes the vault has that no layer knows go to the base.
  for id in $enabled; do
    known=0
    while read -r f; do [[ -d $f/plugins/$id ]] && known=1; done <<<"$layers"
    (( known )) && continue
    added+=" $id"
    for f in $PLUGIN_FILES; do
      [[ -f $o/plugins/$id/$f ]] && vault_put "plugins/$id/$f" "$o/plugins/$id/$f" "$OBSIDIAN_BASE/plugins/$id/$f"
    done
  done
  while read -r rel; do
    [[ -n $rel ]] || continue
    known=0
    while read -r f; do [[ -f $f/$rel ]] && known=1; done <<<"$layers"
    (( known )) && continue
    new=$((new + 1))
    vault_put "$rel" "$o/$rel" "$OBSIDIAN_BASE/$rel"
  done < <(cd "$o" && find snippets themes -type f ! -name .DS_Store 2>/dev/null)
  for f in "$OBSIDIAN_BASE"/plugins/*/; do
    id=$(basename "$f")
    grep -qxF "$id" <<<"$enabled" && continue
    removed+=" $id"
    (( DRY )) || rm -r "$f"
  done
  echo "$( (( DRY )) && echo '[dry-run] ')capture  $(basename "$dir")  updated $updated, new files $new, added${added:- none}, removed${removed:- none} (review: git diff in each layer)"
}

vault_remove() { # vault_remove <dir>
  local dir reg
  dir=$(cd "$1" 2>/dev/null && pwd) || dir=$1
  reg=$VAULTS_DIR/$(basename "$dir")
  [[ -L $reg && $(readlink "$reg") == "$dir" ]] || { echo "vault: $1 is not registered (see dt)"; exit 1; }
  echo "unlink   $reg (vault files left as they are)"
  (( DRY )) || rm "$reg"
}

# Per vault: shared files that match the layers, differ (DRIFT, one line each) or are missing.
vaults_status() {
  local e dir files rel src dst ok drift missing
  files=$(vault_files)
  for e in "$VAULTS_DIR"/*; do
    [[ -L $e ]] || continue
    dir=$(readlink "$e")
    if [[ ! -d $dir ]]; then echo "vault  $(basename "$e")  MISSING $dir"; continue; fi
    ok=0; drift=0; missing=0
    while IFS=$'\t' read -r rel src; do
      if [[ $rel == vault.gitignore ]]; then
        # Vaults may add private ignore rules; require only the shared template lines.
        if ! vault_gitignore_matches "$src" "$dir/.gitignore"; then
          missing=$((missing + 1)); echo "MISSING  $dir/.gitignore lacks rules from $src"
        else ok=$((ok + 1)); fi
        continue
      fi
      dst=$dir/.obsidian/$rel
      if [[ ! -e $dst ]]; then missing=$((missing + 1))
      elif vault_same "$rel" "$src" "$dst"; then ok=$((ok + 1))
      else drift=$((drift + 1)); echo "DRIFT    $dst differs from $src"; fi
    done <<<"$files"
    echo "vault  $(basename "$e")  $dir  ok=$ok drift=$drift missing=$missing"
  done
}
