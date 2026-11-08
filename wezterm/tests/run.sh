#!/usr/bin/env bash
# WezTerm-specific tests: the Lua config, notify.sh against a private mux, the agent hooks
# installer, the OMP checks and the opencode plugin. Terminal-agnostic bootstrap tests live in
# tests/ and tests/run.sh runs every suite, this one included.
#   links_test.lua   lib/links.lua rules and the open-uri handler
#   broadcast_ids_test.sh  punctuation key callback ids stay stable across config loads (real WezTerm)
#   prune_test.lua   lib/prune.lua: which idle mux tabs get killed on attach
#   logic_test.lua   handlers in wezterm.lua against mocked windows/panes/focus
#   workspace_test.lua  workspace picker and project discovery handoff
#   palette_test.lua custom actions map to established shortcuts
#   windows_test.lua the config loaded as Windows: shortcut parity, Ctrl mouse key, status files
#   script_test.py   notify.sh against real panes in an isolated headless mux server
#   tmux_route_test.py  notify.sh inside tmux publishes to the tmux pane
#   tmux_frontend_test.py  the tmux default: config switch, key map, tab bar, sessions (macOS frontend)
#   tmux_wsl_test.py  the overlay over wsl/tmux.conf: Meta keys reach programs, no root Alt macros
#   codex_notify_test.sh  codex-notify.sh against a fake wezterm-notify and chained client
#   wsl_bridge_test.py  wsl_bridge.py and wsl.zsh in tests/container/run.sh's Ubuntu image
#                       (no engine: a note, a failure when WEZTERM_TEST_STRICT=1)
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
set -u
# The suites below test the native mux setup; the tmux_*_test.py files cover the tmux default.
export WEZTERM_FRONTEND=native
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../../tests/host_env.sh"
bin=$(dirname "${WEZTERM_BIN:-/Applications/WezTerm.app/Contents/MacOS/wezterm}")
app=0
[[ -x ${WEZTERM_BIN:-$bin/wezterm} ]] && app=1
. "$here/run_dispatch.sh"
if (( $# )); then
  run_omp_selector "$1" "$here"
  exit $?
fi
"$here/reap.sh"
tmp=$(mktemp -d)
# Dark mode unless a test writes the file: your own Cmd+Shift+T choice must not change results.
export XDG_STATE_HOME="$tmp/state"
server=
cleanup() { [[ -n $server ]] && kill "$server" 2>/dev/null; rm -rf "$tmp"; }
trap cleanup EXIT

status=0
echo "== Herdr frontend and generated config (headless)"
uv run --frozen --project "$here/../.." pytest -q -p no:xdist \
  "$here/herdr_frontend_test.py" "$here/herdr_config_test.py" || status=1

if ((app)); then
  echo "== logic"
  out=$("$bin/wezterm" --config-file "$here/logic_test.lua" show-keys 2>&1 | grep -E "LOGIC TEST|FAIL")
  echo "$out"
  grep -q " 0 failed" <<<"$out" || status=1

  echo "== workspace"
  out=$("$bin/wezterm" --config-file "$here/workspace_test.lua" show-keys 2>&1 | grep -E "WORKSPACE TEST|WORKSPACE FAIL")
  echo "$out"
  grep -q " 0 failed" <<<"$out" || status=1

  echo "== palette"
  out=$("$bin/wezterm" --config-file "$here/palette_test.lua" show-keys 2>&1 | grep -E "PALETTE TEST|PALETTE FAIL")
  echo "$out"
  grep -q " 0 failed" <<<"$out" || status=1

  echo "== windows parity"
  out=$("$bin/wezterm" --config-file "$here/windows_test.lua" show-keys 2>&1 | grep -E "WINDOWS TEST|FAIL")
  echo "$out"
  grep -q " 0 failed" <<<"$out" || status=1

  echo "== broadcast callback ids"
  out=$(bash "$here/broadcast_ids_test.sh" 2>&1)
  echo "$out"
  grep -q " 0 failed" <<<"$out" || status=1

  echo "== links"
  out=$("$bin/wezterm" --config-file "$here/links_test.lua" show-keys 2>&1 | grep -E "LINKS TEST|FAIL")
  echo "$out"
  grep -q " 0 failed" <<<"$out" || status=1

  echo "== prune"
  out=$("$bin/wezterm" --config-file "$here/prune_test.lua" show-keys 2>&1 | grep -E "PRUNE TEST|FAIL")
  echo "$out"
  grep -q " 0 failed" <<<"$out" || status=1
else
  echo "== Lua config, callback ids and script: skipped (no WezTerm app; set WEZTERM_BIN or run it on the Mac)"
fi

if [[ ${TESTS_FAST:-0} == 1 ]]; then
  echo "== script, notify inside tmux, tmux frontend: skipped (slow tier; tests/run.sh without --fast runs them)"
else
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
    [[ -S $tmp/iso.sock ]] || { echo "mux server did not start:"; cat "$tmp/mux.log"; exit 1; }
    out=$(TEST_TMP=$tmp python3 -I "$here/script_test.py" 2>&1)
    echo "$out"
    grep -q " 0 failed" <<<"$out" || status=1
  else
    echo "== script: skipped (no WezTerm app; set WEZTERM_BIN or run it on the Mac)"
  fi

  echo "== notify inside tmux"
  python3 -B -I "$here/tmux_route_test.py" || status=1

  # The tmux frontend test drives the Mac frontend (config switch, tab bar, sessions); the overlay is shared.
  if [[ $(uname -s) == Darwin ]]; then
    echo "== tmux frontend"
    python3 -B -I "$here/tmux_frontend_test.py" || status=1
  else
    echo "== tmux frontend: skipped (macOS frontend)"
  fi
  echo "== tmux WSL overlay"
  python3 -B -I "$here/tmux_wsl_test.py" || status=1
fi

echo "== codex notify"
out=$("$here/codex_notify_test.sh" 2>&1)
echo "$out" | tail -4
grep -q " 0 failed" <<<"$out" || status=1

if [[ ${TESTS_FAST:-0} == 1 ]]; then
  echo "== WSL bridge and zsh hook: left out under --fast (container); tests/run.sh without it runs it"
else
  echo "== WSL bridge and zsh hook (Linux container)"
  # The Windows half's Linux side needs /proc and a pty, so it runs in Ubuntu like WSL does.
  out=$("$here/../../tests/container/run.sh" python3 -B wezterm/tests/wsl_bridge_test.py 2>&1)
  case $? in
    0) echo "$out" | tail -1 ;;
    # Exit 3 is no engine; the helper's last line names what is missing. Only --strict fails on it.
    3) echo "WSL BRIDGE: $(tail -1 <<<"$out")"
       [[ ${WEZTERM_TEST_STRICT:-0} == 1 ]] && status=1 ;;
    *) echo "$out"; status=1 ;;
  esac
fi

if ((app)); then
  echo "== OMP production config and zsh launch"
  out=$(python3 -B -I "$here/../omp/e2e_test.py" 2>&1) || status=1
  echo "$out"
  grep -q "OMP E2E TEST: production Zsh runs omp/" <<<"$out" || status=1
else
  echo "== OMP production config and zsh launch: skipped (needs the WezTerm app and omp)"
fi

echo "== opencode plugin"
out=$(node "$here/../opencode/test.mjs" 2>&1)
echo "$out" | tail -4
grep -q "PLUGIN TEST: ok" <<<"$out" || status=1

echo "== OMP notify extension"
out=$(node "$here/../omp/notify_test.mjs" 2>&1)
echo "$out" | tail -4
grep -q "OMP NOTIFY TEST: ok" <<<"$out" || status=1

exit $status
