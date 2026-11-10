#!/usr/bin/env bash
# The one caller of skillshare: bootstrap.sh (phase 4), wsl/lib/agents.sh and dt through utils/lib/check.sh skills.
# Usage: utils/lib/skills.sh status | apply [--dry-run]; sourced, it defines skills_status and skills_apply.
#   status  silent and 0 when every target is in sync and every pin matches; 1 with one line per
#           problem: a target `skillshare diff` reports unsynced, or an entry of
#           skills/.metadata.json whose directory is missing, is a symlink, whose files differ
#           from its hashes, or whose files hold hidden Unicode (FAIL).
#   apply   prints `Skills: <repo>/skills`, removes a pinned entry's stale copy (the link itself, or
#           the directory when its files differ from the pin, never one git tracks), then one
#           `skillshare install` with no argument rehydrates every missing entry at its pinned
#           commit, reads the pins again, then `skillshare sync`. There is no `update` and no
#           `--force`: `update <name>` refuses a changed copy and `--force` would also skip
#           skillshare's audit. --dry-run runs the same removal guards, prints the remove and
#           install lines and syncs with --dry-run.
# Hidden Unicode (zero-width, bidi and tag characters) in a pinned text file fails status and apply
# before anything is linked, before and after the rehydrate. skillshare's audit is not that gate: it
# blocks only its CRITICAL class (tag payloads), classes bidi and zero-width HIGH, and the no-arg
# rehydrate runs none (aggregate review, 2026-11-08). The rule is skill_audit.py's for owned skills.
# The config is the ~/.config/skillshare/config.yaml link to config/skillshare.yaml (utils/lib/links.sh,
# wsl/lib/shell.sh); nothing here sets SKILLSHARE_CONFIG. -g follows every subcommand (before it,
# skillshare prints its help and exits 1) so a project config in the caller's cwd never redirects a
# call. Drift is read from `diff --json`, never from an exit code: `sync --dry-run` exits 0 either way.
# A missing skills/.metadata.json means no pins.

# Run directly, REPO is this checkout; sourced, the caller's (utils/lib/check.sh sets it).
[[ ${BASH_SOURCE[0]} != "$0" ]] || REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

skills_tools() {
  command -v skillshare >/dev/null || { echo "skills: skillshare not installed (Brewfile / wsl/packages.tsv)"; return 1; }
  command -v jq >/dev/null || { echo "skills: jq not installed (Brewfile / wsl/lib/packages.sh)"; return 1; }
}

# One "<name>\t<ok|missing|symlink|changed>" or "<name>\thidden\t<file>" line per entry of
# skills/.metadata.json; nothing without the file. Hashes are "sha256:<hex>" per file; a listed file
# that is gone or differs makes the entry changed (apply reinstalls it, then reads again). One that
# matches but holds hidden Unicode makes it hidden, naming the first such file: the pinned content
# itself hides text, and no reinstall fixes that. Same regex and text-file suffixes as
# skills/skillsmith/scripts/skill_audit.py, copied, not imported: this runs from a bare checkout.
# Unreadable metadata is one line on stderr and exit 1.
skills_pins() {
  local meta=$REPO/skills/.metadata.json
  [[ -f $meta ]] || return 0
  # -I -S: stdlib only, and the import of site is a third of the interpreter's start.
  python3 -I -S - "$meta" "$REPO/skills" <<'EOF'
import hashlib, json, os, re, sys
meta, root = sys.argv[1], sys.argv[2]
HIDDEN = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\U000e0000-\U000e007f]")
TEXT = {".md", ".yaml", ".yml", ".sh", ".py", ".json", ".mmd"}
try:
    with open(meta, "rb") as fh:
        entries = json.load(fh)["entries"]
    items = sorted((name, dict(entry.get("file_hashes") or {})) for name, entry in entries.items())
except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
    sys.exit(f"skills/.metadata.json: {type(exc).__name__}: {exc}")
for name, hashes in items:
    path = os.path.join(root, name)
    # islink first: isdir follows the link, and the old skills/archify link is exactly the case to catch.
    if os.path.islink(path):
        print(f"{name}\tsymlink")
        continue
    if not os.path.isdir(path):
        print(f"{name}\tmissing")
        continue
    state, hidden = "ok", None
    for rel, want in hashes.items():
        try:
            with open(os.path.join(path, rel), "rb") as fh:
                data = fh.read()
        except OSError:
            data = None
        if data is None or "sha256:" + hashlib.sha256(data).hexdigest() != want:
            state = "changed"
            break
        if hidden is None and os.path.splitext(rel)[1] in TEXT and HIDDEN.search(data.decode("utf-8", "ignore")):
            hidden = rel
    if state == "ok" and hidden is not None:
        print(f"{name}\thidden\t{hidden}")
    else:
        print(f"{name}\t{state}")
EOF
}

# The one FAIL line for a pinned file that hides text; dt shows it as is, so status and apply share it.
skills_fail_hidden() {
  echo "FAIL     skills/$1/$2 holds hidden Unicode (zero-width, bidi or tag characters); remove the pin or reinstall"
}

skills_status() {
  local out drift pins name detail state bad=0
  skills_tools || return 1
  # stdout only: a warning on stderr would break jq. The exit code is ignored on purpose: output that is
  # not the JSON (no config, a help page) is the drift. So is no output: jq reads empty input as
  # nothing to report, which would pass a skillshare that crashed onto stderr.
  out=$(skillshare diff -g --json) || true
  if [[ $out != *[![:space:]]* ]] || ! drift=$(jq -r '.targets[] | select(.synced | not)
      | "\(.name)\t\(.error // "\([.items[] | select(.is_sync)] | length) to sync")"' <<<"$out" 2>/dev/null); then
    detail=$(printf '%s\n' "$out" | sed -n '/[[:alnum:]]/{s/^[^[:alnum:]]*//;p;q;}')
    echo "DRIFT    skillshare diff failed: ${detail:-no output} (link the config with ./bootstrap.sh, or bootstrap-wsl.sh in WSL; not skillshare init)"
    return 1
  fi
  pins=$(skills_pins) || { echo "DRIFT    skills/.metadata.json cannot be read"; return 1; }
  while IFS=$'\t' read -r name detail; do
    [[ -n $name ]] || continue
    echo "DRIFT    skillshare target $name is not in sync ($detail); run utils/lib/skills.sh apply"
    bad=1
  done <<<"$drift"
  while IFS=$'\t' read -r name state detail; do
    case $state in
      missing) echo "MISSING  skills/$name (pinned in skills/.metadata.json); run utils/lib/skills.sh apply"; bad=1 ;;
      symlink) echo "MISSING  skills/$name is a symlink, not the install pinned in skills/.metadata.json; run utils/lib/skills.sh apply"; bad=1 ;;
      changed) echo "DRIFT    skills/$name differs from its pin in skills/.metadata.json; run utils/lib/skills.sh apply"; bad=1 ;;
      hidden) skills_fail_hidden "$name" "$detail"; bad=1 ;;
    esac
  done <<<"$pins"
  return "$bad"
}

# Whether a pinned entry's stale copy may be removed: the name is a JSON key, so it is checked before
# any rm -rf, and a path git tracks is a first-party skill under a wrong key, never removed. The real
# run and the dry run ask the same question, so a dry run never promises what the real run refuses.
skills_removable() {
  local name=$1 tracked
  [[ $name =~ ^[a-z0-9][a-z0-9-]*$ ]] || { echo "FAIL     skills/.metadata.json key '$name' is not a skill name; nothing removed"; return 1; }
  tracked=$(git -C "$REPO" ls-files -- "skills/$name" 2>&1) ||
    { echo "FAIL     git ls-files failed in $REPO ($tracked); nothing removed"; return 1; }
  [[ -z $tracked ]] || { echo "FAIL     skills/$name is tracked by git, so skills/.metadata.json key '$name' is not a pinned install; nothing removed"; return 1; }
}

# Removes the stale copy skills_removable allowed so `install` rehydrates it: the link itself, or
# the directory (gitignored, no .git, so nothing is lost).
skills_remove() {
  local path=$REPO/skills/$1
  if [[ -L $path ]]; then rm "$path"
  elif [[ -d $path ]]; then rm -rf "$path"
  else echo "FAIL     skills/$1 is neither a link nor a directory"; return 1
  fi
}

skills_apply() {
  local dry=0 prefix= pins name state detail why missing=0 rc=0
  [[ ${1:-} != --dry-run ]] || { dry=1; prefix='[dry-run] '; }
  echo "Skills: $REPO/skills"
  skills_tools || return 1
  pins=$(skills_pins) || { echo "FAIL     skills/.metadata.json cannot be read"; return 1; }
  # Before anything is removed: a pin that hides text stops the run with nothing touched.
  while IFS=$'\t' read -r name state detail; do
    [[ $state != hidden ]] || { skills_fail_hidden "$name" "$detail"; return 1; }
  done <<<"$pins"
  while IFS=$'\t' read -r name state; do
    case $state in
      symlink) why="a symlink, not the pinned install" ;;
      changed) why="differs from its pin" ;;
      missing) why= ;;
      *) continue ;;
    esac
    if [[ -n $why ]]; then
      skills_removable "$name" || return 1
      echo "${prefix}remove   skills/$name ($why)"
      (( dry )) || skills_remove "$name" || return 1
    fi
    echo "${prefix}install  skills/$name (pinned in skills/.metadata.json)"
    missing=1
  done <<<"$pins"
  if (( missing && ! dry )); then
    skillshare install -g </dev/null || { echo "FAIL     skillshare install failed; nothing synced"; return 1; }
    # install exits 0 with a per-entry "install failed" (v0.29.2), so the pins are read again; that
    # read is also the hidden-Unicode check on what was just installed.
    pins=$(skills_pins) || { echo "FAIL     skills/.metadata.json cannot be read"; return 1; }
    while IFS=$'\t' read -r name state detail; do
      case $state in
        "" | ok) ;;
        hidden) skills_fail_hidden "$name" "$detail"; rc=1 ;;
        *) echo "FAIL     skills/$name is still $state after skillshare install"; rc=1 ;;
      esac
    done <<<"$pins"
    (( rc == 0 )) || return 1
    # install rewrites installed_at in the pin file; that one-line diff is accepted, not hidden.
    git -C "$REPO" diff --quiet -- skills/.metadata.json 2>/dev/null || rc=$?
    (( rc != 1 )) || echo "skills: skillshare rewrote installed_at in skills/.metadata.json; commit or discard that line"
  fi
  if (( dry )); then skillshare sync -g --dry-run; else skillshare sync -g; fi
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  set -euo pipefail
  # dt reads exit 1 as drift, so a bad argument exits 2 like utils/lib/check.sh.
  case "$*" in
    status) skills_status ;;
    apply | "apply --dry-run") skills_apply "${@:2}" ;;
    *) echo "usage: utils/lib/skills.sh status | apply [--dry-run]" >&2; exit 2 ;;
  esac
fi
