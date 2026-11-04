# shellcheck shell=bash
# Throwaway environment shared by the bootstrap tests. fixture_init makes $tmp (removed on exit) and
# $tmp/bin with a no-op stub for each external command bootstrap.sh runs, so a new one is one edit
# here instead of one per test. Needs $repo.
# Sandbox in tests/bootstrap/conftest.py is the pytest twin: a new stub goes in both until this file goes.
# fixture_init owns the EXIT trap. A test that needs its own cleanup registers it with
# fixture_on_exit; a second `trap ... EXIT` would replace this one and leak $tmp.

stub() { # stub <command> <shell body>
  printf '#!/bin/sh\n%s\n' "$2" >"$tmp/bin/$1"
  chmod +x "$tmp/bin/$1"
}

FIXTURE_EXIT=()
fixture_on_exit() { FIXTURE_EXIT+=("$1"); } # fixture_on_exit <command string>, run before $tmp goes

fixture_exit() {
  local cmd
  for cmd in ${FIXTURE_EXIT[@]+"${FIXTURE_EXIT[@]}"}; do eval "$cmd" || true; done
  rm -rf "$tmp"
}

fixture_init() {
  tmp=$(mktemp -d "$(cd -P "${TMPDIR:-/tmp}" && pwd)/bootstrap-test.XXXXXX")
  trap fixture_exit EXIT
  mkdir -p "$tmp/bin" "$tmp/apps"
  ln -s "$(command -v python3.12 || command -v python3)" "$tmp/bin/python3"
  stub brew 'exit 0'
  # The real code CLI writes logs under the throwaway HOME and breaks the idempotence diff.
  stub code 'exit 0'
  # Any version passes the status check; config get/set go to a fake that writes config.yml.
  stub omp "[ \"\$1\" = --version ] && { echo omp/0.0.0; exit 0; }
exec python3 '$repo/harness/tests/fake_omp.py' \"\$@\""
  # cc-safety-net laid out as npm installs it (harness/ resolves the package from the bin link);
  # it denies everything, which is all the status probe asks. npm is stubbed so nothing downloads.
  local guard=$tmp/guard/lib/node_modules/cc-safety-net
  mkdir -p "$guard/dist/bin" "$guard/dist/pi"
  printf '{"name": "cc-safety-net"}\n' >"$guard/package.json"
  touch "$guard/dist/index.js" "$guard/dist/pi/index.js"
  printf '#!/bin/sh\necho %s\n' "'{\"hookSpecificOutput\":{\"permissionDecision\":\"deny\"}}'" >"$guard/dist/bin/cc-safety-net.js"
  chmod +x "$guard/dist/bin/cc-safety-net.js"
  ln -s "$guard/dist/bin/cc-safety-net.js" "$tmp/bin/cc-safety-net"
  stub npm 'exit 0'
  # No installed apps: the iTerm2 and Warp checks would otherwise judge this machine.
  export BOOTSTRAP_APPS_DIR=$tmp/apps
}

# An uncommitted copy of the repo at $copy, for tests that rewrite files and never look at git.
fixture_copy_only() {
  copy=$tmp/repo
  mkdir -p "$copy"
  rsync -a --exclude .git --exclude .venv --exclude .worktrees "$repo/" "$copy/"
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
