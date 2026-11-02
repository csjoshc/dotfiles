# shellcheck shell=bash
# Throwaway environment shared by the bootstrap tests. fixture_init makes $tmp (removed on exit) and
# $tmp/bin with a no-op stub for each external command bootstrap.sh runs, so a new one is one edit
# here instead of one per test. Needs $repo.
# fixture_init owns the EXIT trap: a test that needs its own cleanup must set it after fixture_init
# and remove "$tmp" itself.

stub() { # stub <command> <shell body>
  printf '#!/bin/sh\n%s\n' "$2" >"$tmp/bin/$1"
  chmod +x "$tmp/bin/$1"
}

fixture_init() {
  tmp=$(mktemp -d "$(cd -P "${TMPDIR:-/tmp}" && pwd)/bootstrap-test.XXXXXX")
  trap 'rm -rf "$tmp"' EXIT
  mkdir -p "$tmp/bin" "$tmp/apps"
  ln -s "$(command -v python3.12 || command -v python3)" "$tmp/bin/python3"
  stub brew 'exit 0'
  # The real code CLI writes logs under the throwaway HOME and breaks the idempotence diff.
  stub code 'exit 0'
  omp_version=$(sed -n 's/^OMP_VERSION=//p' "$repo/lib/status.sh")
  [[ -n $omp_version ]] || { echo "fixture: OMP_VERSION not found in $repo/lib/status.sh" >&2; exit 1; }
  # Pinned version for the status check; config get/set go to a fake that writes config.yml.
  stub omp "[ \"\$1\" = --version ] && { echo omp/$omp_version; exit 0; }
exec python3 '$repo/harness/tests/fake_omp.py' \"\$@\""
  # No installed apps: the iTerm2 and Warp checks would otherwise judge this machine.
  export BOOTSTRAP_APPS_DIR=$tmp/apps
}

# An uncommitted copy of the repo at $copy, for tests that rewrite files and never look at git.
fixture_copy_only() {
  copy=$tmp/repo
  mkdir -p "$copy"
  rsync -a --exclude .git --exclude .worktrees "$repo/" "$copy/"
}

# A committed copy of the repo at $copy, so the dirty check does not depend on your working tree.
fixture_copy_repo() {
  fixture_copy_only
  git -C "$copy" init -q && git -C "$copy" add -A \
    && git -C "$copy" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qm copy
}

# Skill links are sync.py's own suite; a fresh --no-sync home has none, so the audit is a stub.
# Commits the stub so the copy stays clean.
fixture_stub_sync() {
  printf 'import sys\nsys.exit(0)\n' >"$copy/skills/sync/sync.py"
  git -C "$copy" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qam stub
}
