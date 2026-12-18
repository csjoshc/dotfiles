#!/usr/bin/env bash
# Builds Freebuff with the patches in freebuff/patches (the Herdr and Rex reporters, the no-progress
# stop for the av root template, and no SDK type declarations) and installs it at the npm launcher's
# binary path, so plain `freebuff` has them. The build's own CODEBUFF_LOCAL_BUILD keeps the sign-in
# token in its file.
# The release it builds is the newest npm one that has been out a week, so a broken release is skipped.
# A release replaces the install; rerun this (BOM.md, WezTerm).
set -euo pipefail

MIRROR=https://github.com/CodebuffAI/freebuff
BUN_VERSION=1.3.14
# How long a release must be out before this build takes it: a release pulled or fixed within a
# week is skipped, and the patches only ever move to a snapshot that has settled.
RELEASE_MIN_AGE_DAYS=7

HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd -- "$HERE/.." && pwd)
SRC=${FREEBUFF_SRC:-$HOME/src/freebuff}
CONFIG_DIR=${XDG_CONFIG_HOME:-$HOME/.config}/manicode
BINARY=$CONFIG_DIR/freebuff
METADATA=$CONFIG_DIR/freebuff-metadata.json
STAMP=$CONFIG_DIR/freebuff-herdr.stamp
# Every patch goes into the build, in name order; no two touch the same file.
PATCHES=("$REPO"/freebuff/patches/*.patch)
case $(uname -s)-$(uname -m) in
  Linux-x86_64) TARGET=linux-x64 ;;
  Linux-aarch64|Linux-arm64) TARGET=linux-arm64 ;;
  Darwin-x86_64) TARGET=darwin-x64 ;;
  Darwin-arm64) TARGET=darwin-arm64 ;;
  *) echo "error: unsupported host $(uname -s) $(uname -m); this build targets Linux and macOS on x64 and arm64" >&2; exit 1 ;;
esac
PATCH_SHA=$(python3 -c 'import hashlib,sys;print(hashlib.sha256(b"".join(open(p, "rb").read() for p in sys.argv[1:])).hexdigest())' "${PATCHES[@]}")

# The launcher spawns $BINARY and trusts $METADATA. The stamp catches a changed patch or release,
# which the installed binary alone cannot show. A fresh machine has none: awk's failure there would
# end the run under `set -e` before it says a word, so it reads as no release instead.
installed_release() { awk 'NR==1{print $1}' "$STAMP" 2>/dev/null || true; }

installed() {
  [[ -x $BINARY ]] && grep -qa report-agent "$BINARY" && grep -qa "7501;" "$BINARY" || return 1
  local release
  release=$(installed_release)
  [[ -n $release ]] || return 1
  grep -q "\"version\": \"$release\"" "$METADATA" 2>/dev/null || return 1
  [[ $(cat "$STAMP" 2>/dev/null) == "$release $TARGET $PATCH_SHA" ]]
}

# Freebuff is optional: with no launcher and no build of this script's, there is nothing to patch,
# and installing Freebuff is the user's call, not this build's.
present() {
  command -v freebuff >/dev/null 2>&1 || [[ -x $BINARY ]]
}

# What the bootstraps and dt ask first: silent, exit 0 only when there is a Freebuff here.
if [[ ${1:-} == --present ]]; then
  present
  exit
fi

# The newest release npm has carried for RELEASE_MIN_AGE_DAYS, when it is newer than $1, the installed
# one. Nothing when npm cannot answer or every release is too young, so a caller keeps what it has.
target_release() {
  npm view freebuff time --json --fetch-timeout=10000 --fetch-retries=0 2>/dev/null |
    python3 -c '
import datetime, json, sys
try:
    times = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=int(sys.argv[1]))
installed = sys.argv[2]
def parts(version):
    try:
        return tuple(int(p) for p in version.split("."))
    except ValueError:
        return None
best = None
for version, stamp in times.items():
    if version in ("created", "modified") or parts(version) is None:
        continue
    if datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")) > cutoff:
        continue
    if best is None or parts(version) > parts(best):
        best = version
floor = parts(installed) or ()
print(best if best and parts(best) > floor else "")
' "$RELEASE_MIN_AGE_DAYS" "${1:-0.0.0}" || true
}

if [[ ${1:-} == --installed ]]; then
  if installed; then echo "installed: $BINARY reports to Herdr ($(installed_release))"; exit 0; fi
  echo "missing: no build with the Herdr reporter at $BINARY"
  exit 1
fi
# What dt asks: the build is there, and no release has been out long enough to replace it.
if [[ ${1:-} == --check ]]; then
  installed || { echo "missing: no build with the Herdr reporter at $BINARY"; exit 1; }
  current=$(installed_release)
  target=$(target_release "$current")
  if [[ -z $target ]]; then echo "installed: $BINARY reports to Herdr ($current)"; exit 0; fi
  echo "stale: Freebuff $target has been out $RELEASE_MIN_AGE_DAYS days, the build is $current"
  exit 1
fi
if ! present; then
  echo "skip: Freebuff is not installed (install it, then dt setup)"
  exit 0
fi
# The release this run builds: the newest one the week rule allows, or the installed one when only a
# patch changed. FREEBUFF_RELEASE pins a release by hand.
current=$(installed_release)
RELEASE=${FREEBUFF_RELEASE:-$(target_release "$current")}
RELEASE=${RELEASE:-$current}
if [[ -z $RELEASE ]]; then
  echo "error: npm named no Freebuff release older than $RELEASE_MIN_AGE_DAYS days" >&2
  exit 1
fi

# The launcher and the binary must be the same release: the launcher supplies env the build
# reads, and a newer launcher would replace this binary on its next run.
launcher_version=''
if command -v npm >/dev/null 2>&1; then
  launcher_root=$(npm root -g 2>/dev/null)/freebuff
  launcher_version=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$launcher_root/package.json" 2>/dev/null || true)
fi
if [[ $launcher_version != "$RELEASE" ]]; then
  command -v npm >/dev/null 2>&1 || { echo "error: npm is required to install freebuff@$RELEASE" >&2; exit 1; }
  echo "installing the Freebuff $RELEASE launcher"
  npm install --global "freebuff@$RELEASE"
fi

if installed; then
  echo "ok: $BINARY already reports to Herdr ($RELEASE)"
  exit 0
fi

bun_bin=$(command -v bun || true)
if [[ -z $bun_bin && -x $HOME/.bun/bin/bun ]]; then bun_bin=$HOME/.bun/bin/bun; fi
if [[ -z $bun_bin ]]; then
  # Homebrew ships bun, so a Mac takes it from the Brewfile and never from this download.
  if [[ $TARGET == darwin-* ]]; then
    echo "error: bun is missing; brew bundle installs it (Brewfile)" >&2
    exit 1
  fi
  echo "installing bun $BUN_VERSION to $HOME/.bun"
  # The installer appends PATH lines to the shell rc it finds; a throwaway HOME keeps a
  # dotfiles-managed rc untouched, while BUN_INSTALL still points at the real ~/.bun.
  tmp_home=$(mktemp -d)
  bun_install=$HOME/.bun
  env HOME="$tmp_home" BUN_INSTALL="$bun_install" bash -c "set -o pipefail; curl -fsSL https://bun.sh/install | bash -s -- bun-v$BUN_VERSION"
  rm -rf -- "$tmp_home"
  bun_bin=$bun_install/bin/bun
fi
# build.ts spawns `bun` by name, so its directory has to be on PATH for the child.
bun_dir=$(dirname -- "$bun_bin")
export PATH="$bun_dir:$PATH"

if ! git -C "$SRC" rev-parse --git-dir >/dev/null 2>&1; then
  # GitHub refuses a commit id as a ref, and a shallow clone of main loses the snapshot once
  # main moves, so this takes the whole public history once.
  echo "cloning $MIRROR into $SRC"
  mkdir -p "$(dirname -- "$SRC")"
  git clone --quiet --no-checkout "$MIRROR" "$SRC"
fi
# A snapshot newer than the clone is in the mirror's history by now. The base of a release is the
# mirror commit that first declares its version.
git -C "$SRC" fetch --quiet origin || true
BASE=${FREEBUFF_BASE:-$(git -C "$SRC" log -1 --format=%h -S"\"version\": \"$RELEASE\"" origin/main \
  -- freebuff/cli/release/package.json || true)}
[[ -n $BASE ]] || {
  echo "error: $SRC has no snapshot declaring $RELEASE; set FREEBUFF_SRC to a clone of $MIRROR" >&2
  exit 1
}

# The build runs in a checkout of the snapshot made for this run. One patched in place keeps the patches
# of its last build, and a changed patch neither applies over those nor reverses out of them.
work=$(mktemp -d "$(dirname -- "$SRC")/freebuff-build.XXXXXX")
trap 'git -C "$SRC" worktree remove --force "$work/src" 2>/dev/null; rm -rf -- "$work"' EXIT
git -C "$SRC" worktree prune
git -C "$SRC" worktree add --quiet --detach "$work/src" "$BASE"
for patch in "${PATCHES[@]}"; do
  git -C "$work/src" apply "$patch" || {
    echo "error: ${patch##*/} does not apply to the $BASE snapshot; rebase it" >&2
    exit 1
  }
  echo "applied ${patch##*/}"
done

# The binary reads these as build-time constants (common/src/env-schema.ts), so without them it
# dies on startup. Values follow freebuff/e2e/README.md, with analytics on a dead port.
export NEXT_PUBLIC_CB_ENVIRONMENT=prod
export NEXT_PUBLIC_CODEBUFF_APP_URL=https://www.codebuff.com
export NEXT_PUBLIC_FREEBUFF_APP_URL=https://freebuff.com
export NEXT_PUBLIC_SUPPORT_EMAIL=support@freebuff.com
export NEXT_PUBLIC_POSTHOG_API_KEY=test
export NEXT_PUBLIC_POSTHOG_HOST_URL=http://127.0.0.1:9
export NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY=test
export NEXT_PUBLIC_STRIPE_CUSTOMER_PORTAL=http://127.0.0.1:9
export NEXT_PUBLIC_WEB_PORT=3000

# A fresh checkout has no node_modules; the frozen lockfile keeps the build reproducible.
(cd "$work/src" && "$bun_bin" install --frozen-lockfile && "$bun_bin" freebuff/cli/build.ts "$RELEASE")
grep -qa report-agent "$work/src/cli/bin/freebuff" && grep -qa "7501;" "$work/src/cli/bin/freebuff" || {
  echo "error: the build does not contain the Herdr and Rex reporters" >&2
  exit 1
}

install -d "$CONFIG_DIR"
install -m 0755 "$work/src/cli/bin/freebuff" "$BINARY"
if [[ -f $work/src/cli/bin/tree-sitter.wasm ]]; then
  install -m 0644 "$work/src/cli/bin/tree-sitter.wasm" "$CONFIG_DIR/tree-sitter.wasm"
fi
printf '{\n  "version": "%s",\n  "target": "%s"\n}\n' "$RELEASE" "$TARGET" > "$METADATA"
printf '%s %s %s\n' "$RELEASE" "$TARGET" "$PATCH_SHA" > "$STAMP"
echo "installed $BINARY ($RELEASE, $TARGET); the next release older than $RELEASE_MIN_AGE_DAYS days replaces it when this runs again"
