# shellcheck shell=bash
# Secrets onboarding: ~/.config/secrets/{work,personal}.env built from tracked templates plus the
# names that packs drop into templates.d. Names only; values are never read into output.
# Needs REPO, DRY and run() from the caller.

SECRETS_DIR="$HOME/.config/secrets"
# Overlays are owned by packs and sit next to the env files, so the base never names them.
SECRETS_OVERLAYS="$SECRETS_DIR/templates.d"

# Builds one source's template: its base plus matching overlays in file-name order.
# A name seen twice keeps its first line, so the base wins over a pack and an earlier pack wins
# over a later one. Built per call, so call it after the packs have installed.
secrets_load_template() {
  local f
  SECRETS_SOURCE=$1
  SECRETS_FILE="$SECRETS_DIR/$1.env"
  SECRETS_TEMPLATE_BASE="$REPO/secrets/$1.env.example"
  SECRETS_TEMPLATE="$(mktemp "${TMPDIR:-/tmp}/$1-env-template.XXXXXX")"
  trap 'rm -f "$SECRETS_TEMPLATE"' EXIT
  {
    cat "$SECRETS_TEMPLATE_BASE" 2>/dev/null
    for f in "$SECRETS_OVERLAYS"/*.example; do
      [[ -r $f ]] || continue
      # Legacy overlays were work-owned; a new personal store must not silently inherit them.
      case ${f##*/} in
        *personal.env.example) [[ $SECRETS_SOURCE == personal ]] || continue ;;
        *) [[ $SECRETS_SOURCE == work ]] || continue ;;
      esac
      echo; cat "$f"
    done
  } 2>/dev/null | awk '/^[A-Za-z_][A-Za-z0-9_]*=/ { k=$0; sub(/=.*/, "", k); if (seen[k]++) next } { print }' \
    >"$SECRETS_TEMPLATE" || true
}

secret_names() { sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' "$1"; }

# A store `secrets encrypt` sealed with sops: names stay readable, values are ciphertext, and sops
# signs every line, so a line written by hand breaks each later read (bin/secrets.py).
secrets_encrypted() { grep -q '^sops_version=' "$1" 2>/dev/null; }

# Prints "set" or "empty" for a variable, by sourcing the file in a subshell.
secret_state() { # secret_state <file> <name>
  if secrets_encrypted "$1"; then
    if grep -Eq "^(export +)?$2=.+" "$1"; then echo set; else echo empty; fi
    return
  fi
  # env -i: a variable already exported in the caller's shell must not count as set in the file.
  if env -i /bin/bash -c 'set -a; . "$1" >/dev/null 2>&1; [[ -n ${!2:-} ]]' _ "$1" "$2"; then echo set; else echo empty; fi
}

# A template line with a non-empty value is derived from other variables, not a secret to fill in.
secret_is_derived() { grep -Eq "^$2=.+" "$1"; }

secrets_hint() {
  local source failed=0
  for source in work personal; do secrets_hint_source "$source"; done
  mcp_helper_hint || failed=1
  return "$failed"
}

# ~/.skills was a whole-store link. skillshare links one skill at a time into each agent's root
# (config/skillshare.yaml) and shared/ is not a skill, so a consumer still launching that path
# dies with ENOENT before any network or VPN check.
mcp_helper_hint() {
  local f failed=0
  while IFS= read -r f; do
    [[ -f $f ]] || continue
    if grep -q '\.skills/shared/credential_exec\.py' "$f"; then
      echo "secrets: $f still launches ~/.skills/shared/credential_exec.py; use $REPO/skills/shared/credential_exec.py"
      failed=1
    fi
  done < <(mcp_user_configs)
  return "$failed"
}

# The user-scope MCP config of each consumer skills/sync/MCP.md reconciles, one path per line.
mcp_user_configs() {
  printf '%s\n' \
    "$HOME/.cursor/mcp.json" \
    "$HOME/.claude.json" \
    "$HOME/Library/Application Support/Claude/claude_desktop_config.json" \
    "$HOME/Library/Application Support/Code/User/mcp.json" \
    "$HOME/.config/opencode/opencode.json" \
    "$HOME/.omp/agent/mcp.json" \
    "$HOME/.codex/config.toml" \
    "$HOME/.config/devin/mcp_config.json"
}

# The configs the packs check reads for a repo-scoped server left at user scope (harness/repo_mcp.py).
# Claude Desktop has no folder scope and VS Code gets no rendered project file, so a server kept
# in either is the owner's choice (docs/dt.md). Cursor stays: Devin imports its file.
mcp_scoped_configs() {
  mcp_user_configs | grep -v -e '/Application Support/Claude/' -e '/Application Support/Code/'
}

# A store whose template declares no names has nothing to hold yet, so it is neither created nor
# nagged about; a file that exists anyway is still checked.
secrets_template_empty() { [[ -z $(secret_names "$SECRETS_TEMPLATE") ]]; }

secrets_hint_source() (
  [[ -r $REPO/secrets/$1.env.example ]] || return 0
  secrets_load_template "$1"
  if [[ ! -e $SECRETS_FILE ]]; then
    secrets_template_empty || echo "secrets: $SECRETS_FILE is missing; run ./bootstrap.sh --secrets"
    return
  fi
  local empty unverified states
  states=$(python3 -B "$REPO/utils/tools/secrets_advice.py" "$SECRETS_FILE" "$SECRETS_TEMPLATE")
  [[ $states != secrets:* ]] || { echo "$states"; return 0; }
  empty=$(awk '$1 == "empty" { print $2 }' <<<"$states" | paste -sd, - | sed 's/,/, /g')
  unverified=$(awk '$1 == "unverified" { print $2 }' <<<"$states" | paste -sd, - | sed 's/,/, /g')
  local how="fill them in (./bootstrap.sh --secrets shows how)"
  ! secrets_encrypted "$SECRETS_FILE" || how="fill them in with: secrets edit $SECRETS_SOURCE"
  [[ -z $empty ]] || echo "secrets: empty in $SECRETS_SOURCE.env: $empty; $how"
  [[ -z $unverified ]] || echo "secrets: unverified in $SECRETS_SOURCE.env: $unverified; shell expressions were not executed"
  secrets_migration_hint
)

secrets_migration_hint() {
  local other=personal names n
  [[ $SECRETS_SOURCE == personal ]] && other=work
  [[ -r $SECRETS_FILE ]] || return 0
  # The template loader replaces globals and its cleanup trap; isolate the other account's lookup.
  names=$(secrets_load_template "$other"; secret_names "$SECRETS_TEMPLATE")
  while IFS= read -r n; do
    [[ -n $n ]] || continue
    if grep -Eq "^$n=" "$SECRETS_FILE" && ! grep -Eq "^$n=" "$SECRETS_TEMPLATE"; then
      echo "secrets: owner-only migration: $n from $SECRETS_SOURCE.env to $other.env; reconcile privately, verify consumers, then remove the old assignment by hand. No values moved; no fallback."
    fi
  done <<<"$names"
  return 0
}

# Adds names (and their comment lines) that the template has and its env file lacks, e.g. after a
# new pack is registered. Existing lines and values are never touched.
secrets_append_missing() {
  local missing n
  missing=$(while IFS= read -r n; do grep -Eq "^$n=" "$SECRETS_FILE" || echo "$n"; done < <(secret_names "$SECRETS_TEMPLATE"))
  [[ -n $missing ]] || return 0
  if secrets_encrypted "$SECRETS_FILE"; then
    echo "missing  in $SECRETS_FILE: $(paste -sd, - <<<"$missing" | sed 's/,/, /g'); add them with: secrets edit $SECRETS_SOURCE"
    return
  fi
  echo "append   to $SECRETS_FILE: $(paste -sd, - <<<"$missing" | sed 's/,/, /g')"
  (( DRY )) && return
  [[ -z $(tail -c1 "$SECRETS_FILE") ]] || echo >>"$SECRETS_FILE"
  echo >>"$SECRETS_FILE"
  WANT=$missing awk '
    BEGIN { n = split(ENVIRON["WANT"], a, "\n"); for (i = 1; i <= n; i++) w[a[i]] = 1 }
    /^#/ { buf = buf $0 "\n"; next }
    /^[A-Za-z_][A-Za-z0-9_]*=/ { k = $0; sub(/=.*/, "", k); if (k in w) printf "%s%s\n", buf, $0; buf = ""; next }
    { buf = "" }' "$SECRETS_TEMPLATE" >>"$SECRETS_FILE"
}

secrets_setup() {
  local mode source
  for source in work personal; do
    [[ -r $REPO/secrets/$source.env.example ]] || { echo "template missing: $REPO/secrets/$source.env.example"; exit 1; }
  done
  if [[ ! -d $SECRETS_DIR ]]; then
    echo "create   $SECRETS_DIR (700)"
    run mkdir -p "$SECRETS_DIR"
    run chmod 700 "$SECRETS_DIR"
  else
    mode=$(stat -f %Lp "$SECRETS_DIR")
    if [[ $mode != 700 ]]; then
      echo "fix mode $SECRETS_DIR $mode -> 700"
      run chmod 700 "$SECRETS_DIR"
    else
      echo "ok       $SECRETS_DIR (700)"
    fi
  fi
  for source in work personal; do secrets_setup_source "$source"; done
  echo
  echo "Consumers load only named variables via $REPO/skills/shared/credential_exec.py."
  echo "See work_template/shell/example.zsh. Do not source either file into your global shell."
  echo "GUI apps use the existing MCP bridges with the same scoped helper, not whole-file exports."
  echo 'MCP ${VAR} references require credentialSource: "work" or "personal"; there is no fallback.'
}

secrets_setup_source() (
  secrets_load_template "$1"
  local mode n derived
  if [[ ! -e $SECRETS_FILE ]] && secrets_template_empty; then
    echo "skip     $SECRETS_FILE: no $SECRETS_SOURCE names declared; a pack overlay in templates.d adds them"
    return
  fi
  if [[ ! -e $SECRETS_FILE ]]; then
    echo "create   $SECRETS_FILE (600) from secrets/$SECRETS_SOURCE.env.example and matching templates.d overlays"
    if (( DRY )); then echo "[dry-run] cp template -> $SECRETS_FILE"; else (umask 077; cp "$SECRETS_TEMPLATE" "$SECRETS_FILE"); fi
  else
    mode=$(stat -f %Lp "$SECRETS_FILE")
    if [[ $mode != 600 ]]; then
      echo "fix mode $SECRETS_FILE $mode -> 600"
      run chmod 600 "$SECRETS_FILE"
    else
      echo "ok       $SECRETS_FILE (600), values left as is"
    fi
    secrets_append_missing
  fi
  echo
  if secrets_encrypted "$SECRETS_FILE"; then
    echo "Variables (names only; change values with: secrets edit $SECRETS_SOURCE, never by hand):"
  else
    echo "Variables (names only; fill the values into $SECRETS_FILE by hand):"
  fi
  if [[ ! -e $SECRETS_FILE ]]; then
    while IFS= read -r n; do
      if secret_is_derived "$SECRETS_TEMPLATE" "$n"; then echo "  $n: derived"; else echo "  $n: will start empty"; fi
    done < <(secret_names "$SECRETS_TEMPLATE")
  else
    while IFS= read -r n; do
      if secret_is_derived "$SECRETS_TEMPLATE" "$n"; then derived=" (derived)"; else derived=""; fi
      echo "  $n: $(secret_state "$SECRETS_FILE" "$n")$derived"
    done < <(secret_names "$SECRETS_TEMPLATE")
    while IFS= read -r n; do
      [[ $n != sops_* ]] || continue
      grep -Eq "^$n=" "$SECRETS_TEMPLATE" || echo "  $n: not in the template"
    done < <(secret_names "$SECRETS_FILE")
  fi
  secrets_migration_hint
)
