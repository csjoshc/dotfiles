#!/usr/bin/env bash
# WezTerm-specific tests: the Lua config, notify.sh against a private mux, the agent hooks
# installer, the OMP checks and the opencode plugin. Terminal-agnostic bootstrap tests live in
# tests/ and tests/run.sh runs every suite, this one included.
#   links_test.lua   wezterm/lib/links.lua rules and the open-uri handler
#   broadcast_ids_test.sh  punctuation key callback ids stay stable across config loads (real WezTerm)
#   prune_test.lua   lib/prune.lua: which idle mux tabs get killed on attach
#   logic_test.lua   handlers in wezterm.lua against mocked windows/panes/focus
#   workspace_test.lua  workspace picker and project discovery handoff
#   palette_test.lua custom actions map to established shortcuts
#   windows_test.lua the config loaded as Windows: shortcut parity, Ctrl mouse key, status files
#   script_test.py   notify.sh against real panes in an isolated headless mux server
#   tmux_route_test.py  notify.sh inside tmux publishes to the tmux pane
#   tmux_frontend_test.py  the tmux default: config switch, key map, tab bar, sessions (macOS frontend)
#   tests/terminal/tmux_wsl_test.py  the overlay over lib/tmux/base.conf: Meta keys reach programs,
#                                    no root Alt macros (cross-folder, lives in tests/)
#   codex_notify_test.sh  codex-notify.sh against a fake wezterm-notify and chained client
#   wsl_bridge.sh  runs wsl_bridge_test.py (wsl_bridge.py and wsl.zsh) in tests/container/run.sh's Ubuntu
#                  image; no engine is a note, a failure when WEZTERM_TEST_STRICT=1
#   omp/e2e_test.py  production WezTerm config, zsh launcher and the live OMP profile contract
#   opencode/test.mjs  the opencode plugin against a fake opencode (needs node)
#   omp/notify_test.mjs  the OMP notify extension's verb mapping (needs node)
# TESTS_FAST=1 (tests/run.sh --fast) skips the slow tier: script_test.py, tmux_route_test.py and the two tmux
# frontend files, which start a real mux server or tmux servers and take about half a minute together.
# It also leaves out wsl_bridge_test.py, so --fast starts no container.
# The app sections (Lua tests, callback ids, script_test.py, the OMP end-to-end check) drive the WezTerm
# app and need it, python3, jq, node and omp on PATH. The tmux, Herdr, notify and node tests need
# python3, node and tmux. Without the app, or WEZTERM_BIN, the app sections print a note and the rest
# still run, so a Linux host tests what it has. Never touches your running WezTerm: the mux server gets
# its own socket and runtime dir under a temp directory.
# One selector runs a single OMP check instead (see run_dispatch.sh): --omp-ux-contract,
# --omp-interaction-contract, and the live-provider --omp-tui-e2e, --omp-e2e and --omp-search-live.
# One test file (wezterm/tests/logic_test.lua, wezterm/opencode/test.mjs) runs that file's section alone.
set -u
# The suites below test the native mux setup; the tmux_*_test.py files cover the tmux default.
export WEZTERM_FRONTEND=native
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../../lib/host_env.sh"
. "$here/../../lib/failure_names.sh"
bin=$(dirname "${WEZTERM_BIN:-/Applications/WezTerm.app/Contents/MacOS/wezterm}")
app=0
[[ -x ${WEZTERM_BIN:-$bin/wezterm} ]] && app=1
. "$here/run_dispatch.sh"
if [[ ${1-} == --* ]]; then
  run_omp_selector "$1" "$here"
  exit $?
fi
# With one test file as the argument (wezterm/tests/logic_test.lua) only its section runs; test-impact.toml
# makes each test file a unit that way. A file no section runs is an error, so a new one has to be added here.
only=${1-} ran=0
want() { # want <file under wezterm/>: whether its section runs
  [[ -z $only || $only == "wezterm/$1" ]] || return 1
  ran=1
}
# The app sections on a host without the app. Run for one file under WEZTERM_TEST_STRICT=1, a Mac without it
# fails, as tests/run.sh --strict fails the suite for it: a unit that ran nothing has not passed.
no_app() { # no_app <section> [what else it needs]
  echo "== $1: skipped (no WezTerm app${2-}; set WEZTERM_BIN or run it on the Mac)"
  [[ -z $only || ${WEZTERM_TEST_STRICT:-0} != 1 || $(uname -s) != Darwin ]] || status=1
}
fail() { # fail <file> [output]: the section failed; the push gate needs a name for it
  status=1
  name_failure "$@"
}
slow() { # slow <section>: whether --fast leaves it out
  [[ ${TESTS_FAST:-0} == 1 ]] || return 1
  echo "== $1: skipped (slow tier; tests/run.sh without --fast runs it)"
}
# lua <section> <file> <result lines>: a Lua test the app loads as its config.
# A one-shot run starts no config watcher: that blocks for seconds when fseventsd is busy.
lua() {
  want "tests/$2" || return 0
  ((app)) || { no_app "$1"; return 0; }
  local out
  echo "== $1"
  out=$("$bin/wezterm" --config-file "$here/$2" --config automatically_reload_config=false show-keys 2>&1 | grep -E "$3")
  echo "$out"
  grep -q " 0 failed" <<<"$out" || fail "wezterm/tests/$2"
}
"$here/reap.sh"
tmp=$(mktemp -d)
# Dark mode unless a test writes the file: your own Cmd+Shift+T choice must not change results.
export XDG_STATE_HOME="$tmp/state"
server=
cleanup() { [[ -n $server ]] && kill "$server" 2>/dev/null; rm -rf "$tmp"; }
trap cleanup EXIT

status=0
herdr=()
for f in herdr_frontend_test.py herdr_config_test.py; do
  want "tests/$f" && herdr+=("$here/$f")
done
if ((${#herdr[@]})); then
  echo "== Herdr frontend and generated config (headless)"
  uv run --frozen --project "$here/../.." pytest -q -p no:xdist "${herdr[@]}" || status=1
fi

lua logic logic_test.lua "LOGIC TEST|FAIL"
lua workspace workspace_test.lua "WORKSPACE TEST|WORKSPACE FAIL"
lua palette palette_test.lua "PALETTE TEST|PALETTE FAIL"
lua "windows parity" windows_test.lua "WINDOWS TEST|FAIL"
if want tests/broadcast_ids_test.sh; then
  if ((app)); then
    echo "== broadcast callback ids"
    out=$(bash "$here/broadcast_ids_test.sh" 2>&1)
    echo "$out"
    grep -q " 0 failed" <<<"$out" || fail wezterm/tests/broadcast_ids_test.sh
  else
    no_app "broadcast callback ids"
  fi
fi
lua links links_test.lua "LINKS TEST|FAIL"
lua prune prune_test.lua "PRUNE TEST|FAIL"

if want tests/script_test.py && ! slow script; then
  if ((app)); then
    # The block below is not indented: its heredoc terminator must start the line.
    echo "== script"
    mkdir -p "$tmp/rt"
    cat >"$tmp/mux.lua" <<LUA
local wezterm = require("wezterm")
local config = wezterm.config_builder()
config.unix_domains = { { name = "iso", socket_path = "$tmp/iso.sock" } }
config.default_prog = { "/bin/zsh", "-f" }
return config
LUA
    # XDG_RUNTIME_DIR keeps the server off your real pid-file lock.
    XDG_RUNTIME_DIR=$tmp/rt WEZTERM_UNIX_SOCKET= "$bin/wezterm-mux-server" --config-file "$tmp/mux.lua" >"$tmp/mux.log" 2>&1 &
    server=$!
    disown
    for _ in $(seq 1 50); do [[ -S $tmp/iso.sock ]] && break; sleep 0.1; done
    [[ -S $tmp/iso.sock ]] || { echo "mux server did not start:"; cat "$tmp/mux.log"; fail wezterm/tests/script_test.py; exit 1; }
    out=$(TEST_TMP=$tmp python3 -I "$here/script_test.py" 2>&1)
    echo "$out"
    grep -q " 0 failed" <<<"$out" || fail wezterm/tests/script_test.py
  else
    no_app script
  fi
fi

if want tests/tmux_route_test.py && ! slow "notify inside tmux"; then
  echo "== notify inside tmux"
  named wezterm/tests/tmux_route_test.py python3 -B -I "$here/tmux_route_test.py" || status=1
fi

# The tmux frontend test drives the Mac frontend (config switch, tab bar, sessions); the overlay is shared.
if want tests/tmux_frontend_test.py && ! slow "tmux frontend"; then
  if [[ $(uname -s) == Darwin ]]; then
    echo "== tmux frontend"
    # From the temp dir: a session it starts without -c opens its shell where this runs, and a prompt in
    # the checkout asks git for the status, which made the test depend on the name of every file.
    named wezterm/tests/tmux_frontend_test.py sh -c 'cd "$0" && exec python3 -B -I "$1"' "$tmp" "$here/tmux_frontend_test.py" || status=1
  else
    echo "== tmux frontend: skipped (macOS frontend)"
  fi
fi
# The overlay test lives in tests/terminal/ (it reads wsl/ and wezterm/ both); its selector is the full path.
if [[ -z $only || $only == tests/terminal/tmux_wsl_test.py ]] && ! slow "tmux WSL overlay"; then
  ran=1
  echo "== tmux WSL overlay"
  named tests/terminal/tmux_wsl_test.py python3 -B -I "$here/../../tests/terminal/tmux_wsl_test.py" || status=1
fi

if want tests/codex_notify_test.sh; then
  echo "== codex notify"
  out=$("$here/codex_notify_test.sh" 2>&1)
  echo "$out" | tail -4
  grep -q " 0 failed" <<<"$out" || fail wezterm/tests/codex_notify_test.sh
fi

# Its own script, so tests/repo/runner_test.py can drive its no-engine, strict and --fast paths alone.
if want tests/wsl_bridge_test.py; then
  "$here/wsl_bridge.sh" || status=1
fi

if want omp/e2e_test.py; then
  if ((app)); then
    echo "== OMP production config and zsh launch"
    out=$(python3 -B -I "$here/../omp/e2e_test.py" 2>&1) || e2e=$?
    echo "$out"
    [[ -z ${e2e-} ]] && grep -q "OMP E2E TEST: production Zsh runs omp/" <<<"$out" || fail wezterm/omp/e2e_test.py
  else
    no_app "OMP production config and zsh launch" " or omp"
  fi
fi

if want opencode/test.mjs; then
  echo "== opencode plugin"
  out=$(node "$here/../opencode/test.mjs" 2>&1)
  echo "$out" | tail -4
  grep -q "PLUGIN TEST: ok" <<<"$out" || fail wezterm/opencode/test.mjs
fi

if want omp/notify_test.mjs; then
  echo "== OMP notify extension"
  out=$(node "$here/../omp/notify_test.mjs" 2>&1)
  echo "$out" | tail -4
  grep -q "OMP NOTIFY TEST: ok" <<<"$out" || fail wezterm/omp/notify_test.mjs
fi

# run.ps1 runs these on Windows; a unit made of one has nothing to run here.
for f in windows_tmux_test.py windows_wsl_test.py; do
  [[ -n $only ]] && want "tests/$f" && echo "== $f: runs on Windows (wezterm/tests/run.ps1)"
done

if [[ -n $only && $ran == 0 ]]; then
  echo "wezterm/tests/run.sh: no section runs $only" >&2
  exit 2
fi
exit $status
