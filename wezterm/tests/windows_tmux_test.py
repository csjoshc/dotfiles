"""Load the production frontend in native Windows WezTerm, then cross into WSL."""
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid
from pathlib import Path

from wezterm_support import NO_WATCH

WEZ = Path(__file__).resolve().parents[1]
DISTRO = os.environ.get("WEZTERM_WSL_DISTRO", "Ubuntu-24.04")
WSL = ["wsl.exe", "--distribution", DISTRO, "--exec"]


def wezterm_binary():
    return os.environ.get("WEZTERM_TEST_BIN") or shutil.which("wezterm.exe")


@unittest.skipUnless(os.name == "nt", "native Windows WezTerm is required")
class WindowsTmuxTests(unittest.TestCase):
    def config(self, frontend=None):
        binary = wezterm_binary()
        self.assertTrue(binary, "native WezTerm is required")
        with tempfile.TemporaryDirectory(prefix="wezterm tmux ") as tmp:
            root = Path(tmp)
            report = root / "config.json"
            wrapper = root / "config.lua"
            wrapper.write_text('local w = require("wezterm")\n'
                               f'w.config_dir = {json.dumps(WEZ.as_posix())}\n'
                               'local c = assert(loadfile(w.config_dir .. "/wezterm.lua"))()\n'
                               f'local f = assert(io.open({json.dumps(report.as_posix())}, "w"))\n'
                               'f:write(w.json_encode({domain=c.default_domain, prog=c.default_prog, '
                               'domains=c.wsl_domains, env=c.set_environment_variables, '
                               'tab_bar=c.enable_tab_bar, tabs_in_bar=c.show_tabs_in_tab_bar})); f:close()\nreturn c\n',
                               encoding="utf-8")
            env = dict(os.environ)
            env.pop("WEZTERM_FRONTEND", None)
            if frontend:
                env["WEZTERM_FRONTEND"] = frontend
            result = subprocess.run([binary, "--config-file", str(wrapper), *NO_WATCH, "show-keys", "--lua"],
                                    env=env, capture_output=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("ERROR", result.stderr)
            config = json.loads(report.read_text(encoding="utf-8"))
            config["keys"] = result.stdout.split("key_tables =", 1)[0]
            return config

    def test_windows_default_herdr_keeps_explicit_host(self):
        config = self.config()
        self.assertEqual(config["env"]["DOTFILES_HERDR_HOST"], "wezterm")
        self.assertIn("/herdr/attach.sh", config["domains"][0]["default_prog"][2])
        # Herdr's drawn titlebar is that strip: the bar stays on and draws no tabs.
        self.assertTrue(config["tab_bar"])
        self.assertFalse(config["tabs_in_bar"])

    def test_explicit_tmux_attaches_in_the_wsl_domain(self):
        config = self.config("tmux")
        self.assertEqual(config["domain"], "WSL:" + DISTRO)
        program = config["domains"][0]["default_prog"]
        self.assertEqual(program[:2], ["/usr/bin/zsh", "-lc"])
        self.assertIn("attach.sh", program[2])
        self.assertFalse(config["tab_bar"])

    def test_native_fallback_keeps_the_login_shell_and_native_tabs(self):
        config = self.config("native")
        self.assertEqual(config["domains"][0]["default_prog"], ["/usr/bin/zsh", "-l"])
        self.assertNotEqual(config.get("tab_bar"), False)

    def test_tmux_keys_keep_windows_focus_distinct_from_resize(self):
        keys = self.config("tmux")["keys"]
        self.assertIn(r"key = 'LeftArrow', mods = 'SHIFT|ALT|CTRL', action = act.SendString '\u{1b}[9018~'", keys)
        self.assertIn(r"key = 'LeftArrow', mods = 'ALT|CTRL', action = act.SendString '\u{1b}[9022~'", keys)
        self.assertIn(r"key = 'X', mods = 'CTRL', action = act.SendString '\u{1b}[9031~'", keys)
        self.assertIn(r"key = 'phys:Space', mods = 'SHIFT|CTRL', action = act.SendString '\u{1b}[9032~'", keys)
        self.assertNotRegex(keys, r"act\.(SpawnTab|ActivateTab|CloseCurrentTab|ActivateCopyMode|QuickSelect)\b")

    def test_configured_argv_starts_a_real_tmux_client_through_wsl(self):
        config = self.config("tmux")
        name = "wezterm-test-" + uuid.uuid4().hex
        command = shlex.join(config["domains"][0]["default_prog"])
        proc = subprocess.Popen([*WSL, "env", "TERM=xterm-256color",
                                 "WEZTERM_TMUX_SERVER=" + name,
                                 "script", "-qec", command, "/dev/null"],
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            tmux = [*WSL, "/usr/bin/zsh", "-lc", 'exec tmux -L "$@"', "zsh", name]
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                result = subprocess.run([*tmux, "list-clients", "-F", "#{client_session}"],
                                        capture_output=True, text=True, timeout=5)
                if result.stdout.strip():
                    break
                time.sleep(.1)
            self.assertTrue(result.stdout.strip(), result.stderr)
            status = subprocess.check_output([*tmux, "show-option", "-gv", "status-position"], text=True, timeout=5)
            self.assertEqual(status.strip(), "top")
        finally:
            subprocess.run([*tmux, "kill-server"], capture_output=True, timeout=5)
            proc.kill()
            proc.communicate(timeout=5)

    @unittest.skipUnless(os.environ.get("WEZTERM_TEST_TMUX_GUI") == "1", "requires an interactive Windows desktop")
    def test_owned_window_moves_same_tmux_pane_to_a_new_native_window(self):
        binary = Path(wezterm_binary() or "missing")
        gui = binary.with_name("wezterm-gui.exe")
        name = "wezterm-test-" + uuid.uuid4().hex
        tmux = [*WSL, "/usr/bin/zsh", "-lc", 'exec tmux -L "$@"', "zsh", name]
        env = dict(os.environ, WEZTERM_FRONTEND="tmux", WEZTERM_TMUX_SERVER=name,
                   WSLENV=os.environ.get("WSLENV", "") + ":WEZTERM_TMUX_SERVER")

        def run(*argv, check=True):
            return subprocess.run([*tmux, *argv], capture_output=True, text=True, timeout=5, check=check).stdout.strip()

        def until(read, predicate=bool):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                result = read()
                if predicate(result):
                    return result
                time.sleep(.1)
            self.fail(f"expected tmux or WezTerm state did not appear: {result}")

        proc = subprocess.Popen([str(gui), "--config-file", str(WEZ / "wezterm.lua"), "start",
                                 "--always-new-process", "--class", name], env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            client = until(lambda: run("list-clients", "-F", "#{client_name}", check=False))
            pane, pid = run("split-window", "-h", "-P", "-F", "#{pane_id} #{pane_pid}", "sleep 120").split()
            run("send-keys", "-K", "-c", client, "User36")
            clients = until(lambda: run("list-clients", "-F", "#{pane_id} #{pane_pid}").splitlines(),
                            lambda rows: len(rows) == 2 and f"{pane} {pid}" in rows)
            self.assertEqual(len(clients), 2)
            sock = Path.home() / ".local/share/wezterm" / f"gui-sock-{proc.pid}"
            windows = subprocess.check_output([str(binary), "cli", "list", "--format", "json"],
                                             env=dict(env, WEZTERM_UNIX_SOCKET=str(sock)), encoding="utf-8", timeout=5)
            self.assertEqual(len({row["window_id"] for row in json.loads(windows)}), 2)
        finally:
            run("kill-server", check=False)
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
