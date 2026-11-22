"""Native Windows WezTerm -> wsl.exe -> production bridge acceptance.

Requires the WSL distro (WEZTERM_WSL_DISTRO, default Ubuntu-24.04) with Python, Git and zsh.
No GUI or terminal input. Only the export callback registration/window/pane use a test seam;
process execution, argument transport, UNC files and repository data are real.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from wezterm_support import NO_WATCH

DISTRO = os.environ.get("WEZTERM_WSL_DISTRO", "Ubuntu-24.04")
# Plain Ctrl chords the shell and TUIs need; no effective binding may take them.
CTRL_PASSTHROUGH = ["a", "c", "d", "e", "f", "h", "t", "v", "w", "z", "=", "-", "0", "LeftArrow", "RightArrow"]


def find_binary() -> Path:
    override = os.environ.get("WEZTERM_TEST_BIN")
    if override:
        return Path(override).resolve(strict=True)
    candidates = sorted((Path(os.environ["LOCALAPPDATA"]) / "Programs").glob("WezTerm-nightly-*/**/wezterm.exe"))
    if not candidates:
        raise RuntimeError("Native nightly WezTerm missing; set WEZTERM_TEST_BIN")
    return candidates[-1]


def ctrl_failures(binary: Path, config_dir: Path, env: dict[str, str]) -> list[str]:
    """Load the production config natively and check its effective key table, defaults included."""
    result = subprocess.run(
        [str(binary), "--config-file", str(config_dir / "wezterm.lua"), *NO_WATCH, "show-keys", "--lua"],
        env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=60, check=False,
    )
    # WezTerm falls back to defaults and exits zero after a config error.
    if result.returncode or result.stderr.strip() or "act." not in result.stdout:
        raise RuntimeError(f"Production config failed to load:\n{result.stderr}")
    failures = []
    for key in CTRL_PASSTHROUGH:
        for action in re.findall(rf"key = '{re.escape(key)}', mods = 'CTRL', action = ([^\n]+?) }},?$", result.stdout.split("\n  key_tables = {", 1)[0], re.M):
            if "DisableDefaultAssignment" not in action:
                failures.append(f"CTRL+{key} is taken by {action}")
    return failures

HARNESS = r'''
local wezterm = require("wezterm")
assert(wezterm.target_triple:find("windows"), "native Windows required")
wezterm.config_dir = os.getenv("ACCEPTANCE_CONFIG_DIR")
package.path = wezterm.config_dir .. "/lib/?.lua;" .. package.path
local wsl = require("wsl")
local util = require("util")
local passed, failures = 0, {}
local function check(name, ok, detail)
  if ok then passed = passed + 1
  else failures[#failures + 1] = name .. " :: " .. tostring(detail or "") end
end
local cwd = os.getenv("ACCEPTANCE_LINUX_REPO")
local expected = { "smart ‘left’ and ’right’ “double”", "O'Brien", " space\tend ",
  "", "trailing/", "C:\\space dir\\", "line\nend", "$HOME; $(false) & |" }
local argv = { "/usr/bin/python3", "-c",
  "import json,os,sys; print(json.dumps({'argv':sys.argv[1:],'cwd':os.getcwd()}))" }
for _, arg in ipairs(expected) do argv[#argv + 1] = arg end
local ok, out, err = wsl.run(argv, cwd)
check("real Linux argv process succeeds", ok, err)
local decoded, result = pcall(wezterm.json_parse, out)
check("Linux argv output is JSON", decoded, out)
if decoded then
  check("Linux cwd is exact", result.cwd == cwd, result.cwd)
  check("Linux argument count includes empty string", #result.argv == #expected, #result.argv)
  for index, arg in ipairs(expected) do
    check("Linux argv " .. index .. " is exact", result.argv[index] == arg,
      wezterm.to_string(result.argv[index]))
  end
end
ok, out, err = wsl.run({ "/usr/bin/python3", "-c",
  "import sys; print('expected stderr',file=sys.stderr); sys.exit(23)" }, cwd)
check("Linux exit failure reaches native API", not ok and err:find("expected stderr", 1, true), err)
check("UNC directory exists", util.exists(cwd), wsl.native_path(cwd))
check("UNC file exists", util.exists(cwd .. "/tracked.txt"))
check("UNC missing path does not exist", not util.exists(cwd .. "/does-not-exist"))
-- File links to a checkout on the Windows drive must reach the editor even
-- when the WSL UNC server does not expose the distro's /mnt/c mount.
local checkout_file = wsl.linux_path(wezterm.config_dir) .. "/wezterm.lua"
local original_on, original_background, original_find_bin =
  wezterm.on, wezterm.background_child_process, util.find_bin
local open_uri, opened
wezterm.on = function(name, callback) if name == "open-uri" then open_uri = callback end end
wezterm.background_child_process = function(args) opened = args end
util.find_bin = function() return "code.exe" end
require("links").apply({})
open_uri(nil, { get_current_working_dir = function() return nil end }, "fileline:" .. checkout_file)
check("Windows-drive WSL file link reaches the editor", opened and
  opened[1] == "code.exe" and opened[2] == "--remote" and
  opened[3] == "wsl+" .. wsl.distribution and opened[4] == checkout_file,
  "file link did not reach the editor")
wezterm.on, wezterm.background_child_process, util.find_bin =
  original_on, original_background, original_find_bin
require("agent_status").refresh_repo_label(cwd)
local cached = wezterm.GLOBAL["git_" .. cwd] or ""
check("repo label uses real Linux Git branch", cached:match("\t(.*)$") ==
  "repo space ‘quote’@acceptance/native-wsl", cached)
-- Callback registration seam only: keep the real action and capture its Lua
-- function because this CLI has no GUI window to dispatch an action into.
local callback
local original_callback = wezterm.action_callback
wezterm.action_callback = function(fn)
  callback = fn
  return original_callback(fn)
end
require("export")
wezterm.action_callback = original_callback
assert(callback, "export callback was not registered")
local saved, toast
-- contract: https://wezterm.org/config/lua/window/index.html (nightly 20261010-083911-e2a98e1b)
-- Only GUI dispatch is represented here; child processes, Git and files stay real.
local window = {
  copy_to_clipboard = function(_, path) saved = path end,
  toast_notification = function(_, title, message, url, timeout)
    assert(type(title) == "string" and type(message) == "string" and url == nil and
      type(timeout) == "number", "real positional toast signature")
    toast = message
  end,
}
-- contract: https://wezterm.org/config/lua/pane/index.html (same installed nightly)
local pane = {
  get_domain_name = function() return "WSL:" .. wsl.distribution end,
  pane_id = function() return 987654321 end,
  get_current_working_dir = function() return "/stale-osc7-directory" end,
  get_dimensions = function() return { scrollback_rows = 3 } end,
  get_lines_as_text = function(_, rows)
    assert(rows == 3)
    return "acceptance scrollback ‘quote’\nsecond line\n\n"
  end,
}
-- The real zsh hook records the pane; `exec true` skips zshexit so the record survives.
-- The CLI pane fixture has stale OSC 7 data to prove the record takes precedence.
ok, out, err = wsl.run({ "/usr/bin/env", "WEZTERM_PANE=987654321",
  "WEZTERM_WSL_BRIDGE=" .. wsl.linux_path(wezterm.config_dir .. "/wsl_bridge.py"), "/usr/bin/zsh", "-fc",
  'source "$1"; cd -- "$2"; exec true', "zsh", wsl.linux_path(wezterm.config_dir .. "/wsl.zsh"), cwd }, cwd)
check("zsh hook records the pane through the Windows status dir", ok, err)
local state = wsl.state(pane)
check("native Lua reads bridge metadata", state and state.cwd == cwd and type(state.pid) == "number")
check("metadata overrides stale OSC 7 cwd", util.pane_cwd(pane) == cwd, util.pane_cwd(pane))
callback(window, pane)
check("export reports a real Linux repo file", saved and saved:sub(1, #cwd + 22) ==
  cwd .. "/.agent-local/handoff/", toast)
if saved then
  local file = io.open(wsl.native_path(saved), "r")
  local text = file and file:read("*a")
  if file then file:close() end
  check("export writes exact scrollback through UNC", text ==
    "acceptance scrollback ‘quote’\nsecond line\n", text)
end
ok, out, err = wsl.run({ "git", "check-ignore", ".agent-local/handoff/x" }, cwd)
check("export adds working local Git exclusion", ok and out:find(".agent-local/handoff/x", 1, true), out .. err)
ok, out, err = wsl.run({ "git", "status", "--porcelain" }, cwd)
check("export leaves disposable Git repo clean", ok and out == "", out .. err)
-- Exercise the actual hook entry point, including its WSL branch selection,
-- rather than calling the Python notify operation directly.
local status_files = require("status_files")
for _, verb in ipairs({ "waiting", "done", "clear" }) do
  ok, out, err = wsl.run({ "/usr/bin/env", "WEZTERM_PANE=987654323",
    "WEZTERM_WSL_BRIDGE=" .. wsl.linux_path(wezterm.config_dir .. "/wsl_bridge.py"),
    "/bin/bash", wsl.linux_path(wezterm.config_dir .. "/../bin/agent-notify.sh"), verb }, cwd)
  check("notify.sh " .. verb .. " succeeds without terminal output", ok and out == "", out .. err)
  local status = status_files.read(987654323)
  check("native status reads notify.sh " .. verb,
    (verb == "clear" and status == nil) or
    (verb ~= "clear" and status and status:match("^" .. verb .. ":%d+$")), status)
end
-- A disposable Linux PTY observes real OSC output without opening a GUI or
-- supplying terminal input. Only event dispatch/window data are adapted here.
local helper = wsl.linux_path(os.getenv("ACCEPTANCE_PTY_HELPER"))
ok, out, err = wsl.run({ "/usr/bin/python3", helper, "start",
  wsl.linux_path(wezterm.config_dir .. "/wsl_bridge.py"), cwd }, cwd)
check("real isolated PTY observer starts", ok, err)
local events = {}
local original_on = wezterm.on
wezterm.on = function(name, fn)
  events[name] = fn
  return original_on(name, fn)
end
-- apply's startup cleanup is covered elsewhere. Keep this fixture's real
-- metadata and status files alive while registering its event callbacks.
wezterm.GLOBAL.status_files_reset = true
require("agent_status").apply()
wezterm.on = original_on
local focused_pane = {
  pane_id = function() return 987654324 end,
  get_domain_name = function() return "WSL:" .. wsl.distribution end,
  get_current_working_dir = function() return "/stale-osc7-directory" end,
}
local tab = {
  active_pane = function() return focused_pane end,
  panes = function() return { focused_pane } end,
  get_title = function() return "acceptance" end,
}
local focused_window = {
  is_focused = function() return true end,
  window_id = function() return 987654324 end,
  mux_window = function() return { tabs = function() return { tab } end } end,
  set_right_status = function() end,
  active_workspace = function() return "default" end,
}
ok, out, err = wsl.run({ "/usr/bin/env", "WEZTERM_PANE=987654324",
  "WEZTERM_WSL_BRIDGE=" .. wsl.linux_path(wezterm.config_dir .. "/wsl_bridge.py"),
  "/bin/bash", wsl.linux_path(wezterm.config_dir .. "/../bin/agent-notify.sh"), "waiting" }, cwd)
check("real PTY receives waiting tint", ok and select(1,
  wsl.run({ "/usr/bin/python3", helper, "expect", "waiting" }, cwd)), err)
-- Background API adapter: execute the exact queued argv using the real native
-- synchronous API so assertions cannot race an unfinished background clear.
local original_background = wezterm.background_child_process
wezterm.background_child_process = function(argv)
  local success, stdout, stderr = wezterm.run_child_process(argv)
  check("queued clear succeeds at native process boundary", success, stdout .. stderr)
end
events["update-status"](focused_window, focused_pane)
wezterm.background_child_process = original_background
check("focus clears shared native status", status_files.read(987654324) == nil)
ok, out, err = wsl.run({ "/usr/bin/python3", helper, "expect", "clear" }, cwd)
check("focus sends real reset to Linux PTY", ok, err)
local original_process, format_processes = wezterm.run_child_process, 0
wezterm.run_child_process = function(argv)
  format_processes = format_processes + 1
  return original_process(argv)
end
local formatted = events["format-tab-title"]({ active_pane = {
    pane_id = 987654324, current_working_dir = "/stale-osc7-directory", title = "zsh" },
  tab_id = 987654324, window_id = 987654324, is_active = true,
  tab_title = "", tab_index = 0 }, nil, nil, nil, false, 100)
wezterm.run_child_process = original_process
check("tab formatter starts no process", format_processes == 0, format_processes)
local title = ""
for _, item in ipairs(formatted) do
  if type(item) == "table" and item.Text then title = title .. item.Text end
end
check("tab formatter uses metadata cache with stale OSC 7", title:find(
  "repo space ‘quote’@acceptance/native-wsl", 1, true), title)
ok, out, err = wsl.run({ "/usr/bin/python3", helper, "stop" }, cwd)
check("isolated PTY observer stops", ok, err)
local config = {}
wsl.configure(config)
local report = assert(io.open(os.getenv("ACCEPTANCE_REPORT"), "w"))
report:write(wezterm.json_encode({ marker = "NATIVE_WSL_ASSERTIONS_EXECUTED",
  passed = passed, failures = failures, domain = config.wsl_domains[1],
  environment = config.set_environment_variables }))
report:close()
return config
'''

PTY_HELPER = r'''
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import subprocess
import sys
import termios
import time

root = Path(os.environ["WEZTERM_AGENT_STATUS_DIR"])
record = root / "pane-987654324.json"
capture = root / "pty-capture"
stop = root / "pty-stop"
operation = sys.argv[1]
if operation == "start":
    subprocess.Popen([sys.executable, __file__, "serve", *sys.argv[2:]],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(150):
        if record.exists():
            break
        time.sleep(.02)
    else:
        raise SystemExit("PTY observer did not initialize")
elif operation == "serve":
    master, slave = pty.openpty()
    def claim_terminal():
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                             stdin=slave, stdout=slave, stderr=slave,
                             start_new_session=True, preexec_fn=claim_terminal)
    try:
        # Same record wsl.zsh writes, pointing at this PTY's foreground child.
        start = Path(f"/proc/{child.pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
        record.write_text(json.dumps({"cwd": sys.argv[3], "tty": os.ttyname(slave),
                                      "pid": child.pid, "start": start}))
        content = b""
        deadline = time.monotonic() + 30
        while not stop.exists() and time.monotonic() < deadline:
            if select.select([master], [], [], .05)[0]:
                content += os.read(master, 65536)
                capture.write_bytes(content)
    finally:
        child.terminate()
        child.wait()
        os.close(slave)
        os.close(master)
        record.unlink(missing_ok=True)
elif operation == "expect":
    expected = {"waiting": b"\x1b]11;#4a3524\x1b\\", "clear": b"\x1b]111\x1b\\"}[sys.argv[2]]
    for _ in range(150):
        if capture.exists() and expected in capture.read_bytes():
            break
        time.sleep(.02)
    else:
        raise SystemExit("expected OSC missing: " + repr(expected))
elif operation == "stop":
    stop.touch()
    for _ in range(150):
        if not record.exists():
            break
        time.sleep(.02)
    else:
        raise SystemExit("PTY observer did not stop")
'''


def wsl_run(*args: str, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        ["wsl.exe", "--distribution", DISTRO, "--exec", *args],
        env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=60,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"WSL command failed ({result.returncode}): {result.stderr}")
    return result.stdout


def linux_path(path: Path) -> str:
    return wsl_run("/usr/bin/wslpath", "-u", str(path)).strip()


def shell_acceptance(config_dir: Path, temp: Path, root: str, report: dict) -> None:
    """Execute the configured login program with a disposable zsh startup directory.

    The startup file sources the production hook. No user's startup files,
    history or terminal are changed; -c supplies a bounded observer command.
    """
    startup = temp / "zsh"
    startup.mkdir()
    hook = linux_path(config_dir / "wsl.zsh")
    # Quote the path as one zsh argument, including literal apostrophes.
    quoted_hook = "'" + hook.replace("'", "'\\''") + "'"
    (startup / ".zshrc").write_text(
        'path=("$HOME/.local/bin" $path)\n'
        'command -v fzf >/dev/null || exit 81\n'
        'source <(fzf --zsh)\n'
        f"source {quoted_hook}\n", encoding="utf-8", newline="\n",
    )
    env = dict(os.environ)
    env.update(report["environment"])
    env.update(WEZTERM_PANE="987654322",
               WEZTERM_AGENT_STATUS_DIR=str(temp / "shell-status"))
    command = r'''
[[ -o login && -o interactive ]] || exit 71
(( ${chpwd_functions[(Ie)_wezterm_wsl_record]} )) || exit 74
(( ${zshexit_functions[(Ie)_wezterm_wsl_forget]} )) || exit 75
[[ $(bindkey -lL main) == 'bindkey -A emacs main' ]] || exit 82
[[ $(bindkey -M emacs '^A') == *' beginning-of-line' ]] || exit 83
[[ $(bindkey -M emacs '^E') == *' end-of-line' ]] || exit 84
[[ $(bindkey -M emacs '^U') == *' kill-whole-line' ]] || exit 85
[[ $(bindkey -M emacs '\e[1;5D') == *' backward-word' ]] || exit 86
[[ $(bindkey -M emacs '\e[1;5C') == *' forward-word' ]] || exit 87
(( ${+widgets[fzf-cd-widget]} )) || exit 88
[[ $(bindkey -M emacs '\e^C') == *' fzf-cd-widget' ]] || exit 89
cd -- "$1" || exit 76
[[ -r "$WEZTERM_AGENT_STATUS_DIR/pane-$WEZTERM_PANE.json" ]] || exit 77
print -r -- NATIVE_WSL_LOGIN_HOOK_EXECUTED
cat -- "$WEZTERM_AGENT_STATUS_DIR/pane-$WEZTERM_PANE.json"
exit 0
'''
    domain = report["domain"]
    output = wsl_run(
        "/usr/bin/env", f"ZDOTDIR={linux_path(startup)}",
        *domain["default_prog"], "-i", "-c", command, "acceptance", root,
        env=env,
    )
    marker = "NATIVE_WSL_LOGIN_HOOK_EXECUTED\n"
    if marker not in output:
        raise RuntimeError(f"Login shell observer marker missing: {output}")
    state = json.loads(output.split(marker, 1)[1].strip())
    if state["cwd"] != root or not isinstance(state["pid"], int) or not state["start"]:
        raise RuntimeError(f"Login shell wrote incorrect cwd/identity: {state}")
    if (temp / "shell-status" / "pane-987654322.json").exists():
        raise RuntimeError("Login shell zshexit hook left pane metadata behind")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-dir", type=Path, default=Path(os.environ.get(
        "WEZTERM_TEST_CONFIG_DIR", str(Path(__file__).resolve().parents[1]))))
    args = parser.parse_args()
    if sys.platform != "win32":
        raise RuntimeError("This acceptance test requires native Windows")
    config_dir = args.config_dir.resolve(strict=True)
    binary = find_binary()
    root = wsl_run("/usr/bin/mktemp", "-d", "/tmp/wezterm-native-wsl-XXXXXXXX").strip()
    if not re.fullmatch(r"/tmp/wezterm-native-wsl-[A-Za-z0-9]{8}", root):
        raise RuntimeError(f"Refusing unverified Linux temporary path: {root!r}")
    try:
        repo = root + "/repo space ‘quote’"
        wsl_run("/usr/bin/python3", "-c", """
import pathlib,subprocess,sys
p=pathlib.Path(sys.argv[1]); p.mkdir()
subprocess.run(['git','init','-q','-b','acceptance/native-wsl',str(p)],check=True)
(p/'tracked.txt').write_text('acceptance\\n')
subprocess.run(['git','-C',str(p),'add','tracked.txt'],check=True)
subprocess.run(['git','-C',str(p),'-c','user.name=Acceptance','-c',
                'user.email=acceptance@example.invalid','-c','commit.gpgsign=false',
                'commit','-qm','acceptance fixture'],check=True)
""", repo)
        with tempfile.TemporaryDirectory(prefix="wezterm-wsl-acceptance-") as directory:
            temp = Path(directory)
            status = temp / "status"
            status.mkdir()
            env = dict(os.environ)
            env.update(WEZTERM_AGENT_STATUS_DIR=str(status),
                       ACCEPTANCE_CONFIG_DIR=str(config_dir),
                       ACCEPTANCE_LINUX_REPO=repo,
                       ACCEPTANCE_REPORT=str(temp / "report.json"),
                       ACCEPTANCE_PTY_HELPER=str(temp / "pty_helper.py"))
            (temp / "pty_helper.py").write_text(PTY_HELPER, encoding="utf-8", newline="\n")
            harness = temp / "observer.lua"
            harness.write_text(HARNESS, encoding="utf-8", newline="\n")
            result = subprocess.run(
                [str(binary), "--config-file", str(harness), *NO_WATCH, "show-keys", "--lua"],
                env=env, capture_output=True, encoding="utf-8", errors="replace",
                timeout=180, check=False,
            )
            report_file = temp / "report.json"
            # Native WezTerm can exit zero after falling back from a Lua error.
            if (result.returncode or re.search(r"\bERROR\b", result.stdout + result.stderr) or
                    not report_file.is_file()):
                raise RuntimeError(
                    f"Native Lua assertions did not finish: {result.stderr}\n{result.stdout}"
                )
            report = json.loads(report_file.read_text(encoding="utf-8"))
            if report.get("marker") != "NATIVE_WSL_ASSERTIONS_EXECUTED":
                raise RuntimeError("Native Lua assertion marker missing")
            failures = report["failures"]
            # Embedded Lua serializes an empty table as {}, including failures.
            if failures == {}:
                failures = []
            if not isinstance(report.get("passed"), int) or not isinstance(failures, list):
                raise RuntimeError(f"Malformed native Lua report: {report}")
            shell_acceptance(config_dir, temp, repo, report)
            failures += ctrl_failures(binary, config_dir, env)
            for failure in failures:
                print(f"WINDOWS WSL FAIL: {failure}")
            print(f"WINDOWS WSL ACCEPTANCE TEST: {report['passed']} passed, {len(failures)} failed")
            return int(bool(failures))
    finally:
        # Only this verified mktemp result is ever recursively removed.
        wsl_run("/usr/bin/rm", "-rf", "--", root)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError, KeyError) as error:
        print(f"WINDOWS WSL ACCEPTANCE ERROR: {error}", file=sys.stderr)
        sys.exit(1)
