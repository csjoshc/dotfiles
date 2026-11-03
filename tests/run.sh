#!/usr/bin/env bash
# Entry point for every test in this repo. Six suites, in order:
#   bootstrap  the *_test.sh and *_test.py files here: bootstrap.sh, lib/ and the shared config,
#              against throwaway homes. No terminal emulator involved; they only need bash, git,
#              python3, jq and uv, so they run the same from any shell or terminal.
#   iterm2     iterm2/tests: Dynamic Profile, daemon against a fake API, notify dual-mode, installer.
#   warp       warp/tests: the settings/keybindings merge, the installer and notify.sh's Warp
#              branch, against a throwaway home. Needs no Warp app.
#   wezterm    wezterm/tests/run.sh: the Lua config, notify.sh in a private mux, the OMP and opencode
#              checks. Needs the WezTerm app; skipped with a note when it is not installed.
#   wsl        wsl/tests/run.sh: the Ubuntu runtime (zshrc, tmux macros, agent hooks, packages).
#   skills     every tracked skills/**/test_*.py (merge gate, skillsmith, sync, tdd, reviews) via uv.
# windows/tests needs PowerShell and runs from Windows by hand.
# Usage: tests/run.sh [--strict] [--bootstrap | --iterm2 | --warp | --wezterm | --wsl | --skills]
# Each suite ends with one line: `pass <suite>`, `fail <suite>` or `skip <suite>: <why>`. A skip is
# `unsupported` (this OS cannot run it) or `missing: <prerequisite>`; --strict fails on `missing`
# so CI cannot go green by not running. Each *_test.sh also runs alone.
# Mac installer checks need iTerm2 open: their isolated HOME and recording AppleScript still use real
# app-process discovery, otherwise three launch/restart assertions fail.
# Installed-agent tests (wsl/tests/*_live.py) are not part of this run; tests/live.sh runs them
# per module, gated on the agent binaries rather than the OS.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
suites=(bootstrap iterm2 warp wezterm wsl skills)
strict=0
usage() { echo "usage: tests/run.sh [--strict] [--bootstrap | --iterm2 | --warp | --wezterm | --wsl | --skills]" >&2; exit 2; }
for arg in "$@"; do
  case $arg in
    --strict) strict=1 ;;
    --bootstrap) suites=(bootstrap) ;;
    --iterm2) suites=(iterm2) ;;
    --warp) suites=(warp) ;;
    --wezterm) suites=(wezterm) ;;
    --wsl) suites=(wsl) ;;
    --skills) suites=(skills) ;;
    *) usage ;;
  esac
done

status=0
passed=0 failed=0 skipped=0
# A test passes when its summary line reports " 0 failed".
suite() {
  local name=$1 out
  shift
  echo "== $name"
  out=$("$@" 2>&1)
  echo "$out" | tail -4
  grep -q " 0 failed" <<<"$out" || status=1
}
report() { # report <suite> pass|fail|skip [reason]
  case $2 in
    pass) passed=$((passed + 1)); echo "pass $1" ;;
    fail) failed=$((failed + 1)); echo "fail $1" ;;
    skip)
      skipped=$((skipped + 1)) skip=1; echo "skip $1: $3"
      if [[ $strict -eq 1 && $3 == missing* ]]; then echo "strict: $1 skipped ($3)" >&2; failed=$((failed + 1)); fi ;;
  esac
}

run_bootstrap() {
  local out
  suite "agent memory links" "$here/agents_test.sh"
  echo "== notes store check"
  python3 -B -I "$here/notes_store_test.py" || status=1
  # DT_REPO unset: lint this repo, not a fixture.
  env -u DT_REPO -u DT_MANIFEST python3 -B "$repo/tools/dt.py" lint || status=1

  echo "== git config and sandbox twins (pytest)"
  # One xdist run for every ported file; a new pytest file goes on this line.
  out=$(cd "$repo" && uv run -q pytest -q -n auto tests/git_test.py tests/sandbox_test.py tests/dt_test.py 2>&1) || status=1
  echo "$out" | tail -3
  echo "== side panes"
  python3 -B -I "$here/side_diff_test.py" || status=1
  python3 -B -I "$here/side_pane_test.py" || status=1
  suite "git tidy" "$here/tidy_test.sh"
  suite "main guard" "$here/main_guard_test.sh"
  suite "commit-msg guard" "$here/commit_msg_guard_test.sh"
  suite "secrets onboarding" "$here/secrets_test.sh"
  suite "layers and packs" "$here/layers_test.sh"
  suite "Obsidian vault setup" "$here/vaults_test.sh"
  suite "skills updates" "$here/skills_update_test.sh"
  suite "brew drift audit" "$here/brew_drift_test.sh"
  suite "MCP starter config" "$here/mcp_master_test.sh"
  suite "status" "$here/status_test.sh"
  suite "fix-links" "$here/fix_links_test.sh"
  suite "test runner" "$here/runner_test.sh"
  suite "live runner" "$here/live_test.sh"
  suite "vscode defaults" "$here/vscode_test.sh"
  echo "== agent harness config owners"
  python3 -B -I "$repo/harness/tests/test_harness.py" 2>&1 | tail -3
  [[ ${PIPESTATUS[0]} -eq 0 ]] || status=1
  echo "== project runtimes"
  python3 -B -I "$here/runtime_test.py" || status=1
  python3 -B -I "$here/example_tool_test.py" || status=1
  echo "== one colour palette"
  python3 -B -I "$here/palette_test.py" || status=1
  echo "== cross-platform line endings"
  python3 -B -I "$here/line_endings_test.py" || status=1
  echo "== portable terminal evidence checks (no desktop)"
  python3 -B -m unittest discover -s "$here/terminal/unit" || status=1
}

run_iterm2() {
  local out
  echo "== iTerm2 mapping"
  out=$(python3 -B -I "$repo/iterm2/tests/logic_test.py" 2>&1) || status=1
  echo "$out" | tail -6
  echo "== iTerm2 daemon (fake API)"
  out=$(python3 -B -I "$repo/iterm2/tests/daemon_test.py" 2>&1) || status=1
  echo "$out" | tail -6
  # notify.sh detects the hosting terminal; a WezTerm-launched run must not look like WezTerm.
  suite "iTerm2 notify dual-mode" env -u WEZTERM_PANE "$repo/iterm2/tests/notify_test.sh"
  suite "iTerm2 installer" "$repo/iterm2/tests/install_test.sh"
}

run_warp() {
  local out
  echo "== Warp merge rules"
  out=$(python3 -B -I "$repo/warp/tests/config_test.py" 2>&1) || status=1
  echo "$out" | tail -3
  suite "Warp installer" "$repo/warp/tests/install_test.sh"
  suite "Warp notify" "$repo/warp/tests/notify_test.sh"
}

# A run_* function either reports its own skip and returns, or lets its tests set `status`.
run_wezterm() {
  if [[ ! -x ${WEZTERM_BIN:-/Applications/WezTerm.app/Contents/MacOS/wezterm} ]]; then
    report wezterm skip "missing: WezTerm.app (./bootstrap.sh --wezterm)"
    return
  fi
  echo "== terminal binding reference"
  python3 -B -I "$repo/tests/terminal_bindings_test.py" || status=1
  "$repo/wezterm/tests/run.sh" || status=1
}

run_wsl() {
  if [[ $(uname -s) != Linux ]]; then
    report wsl skip "unsupported (Linux only; run wsl/tests/run.sh in Ubuntu)"
    return
  fi
  local flag=(); [[ $strict -eq 1 ]] && flag=(--strict)
  "$repo/wsl/tests/run.sh" "${flag[@]}" || status=1
}

run_skills() {
  if ! command -v uv >/dev/null; then
    report skills skip "missing: uv (Brewfile)"
    return
  fi
  local out tests
  # Tracked files only: packs link their own skills into skills/, and those are not ours to run.
  tests=$(git -C "$repo" ls-files 'skills/**/test_*.py')
  # importlib mode: two test files share the basename test_merge_gate.py.
  # shellcheck disable=SC2086 # one path per word; tracked paths have no spaces
  out=$(cd "$repo" && uv run -q -- python -B -m pytest -q -p no:cacheprovider \
    --import-mode=importlib $tests 2>&1) || status=1
  echo "$out" | tail -3
}

for s in "${suites[@]}"; do
  status=0 skip=0
  "run_$s"
  [[ $skip -eq 1 ]] && continue
  if [[ $status -eq 0 ]]; then report "$s" pass; else report "$s" fail; fi
done
echo "$passed passed, $failed failed, $skipped skipped"
[[ $failed -eq 0 ]]
