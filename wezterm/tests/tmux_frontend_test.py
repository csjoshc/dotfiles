"""The Mac tmux frontend: which config loads, that its key map and tmux.conf agree, the tab bar
rules (bar.py), and attach/prune/close against a private tmux server."""
import importlib.util
import inspect
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

WEZ = Path(__file__).resolve().parents[1]
TMUX_DIR = WEZ / "tmux"
WEZTERM = os.environ.get("WEZTERM_TEST_BIN") or shutil.which("wezterm") or "/Applications/WezTerm.app/Contents/MacOS/wezterm"
TMUX = shutil.which("tmux")

spec = importlib.util.spec_from_file_location("bar", TMUX_DIR / "bar.py")
assert spec and spec.loader
bar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bar)
sys.path.insert(0, str(WEZ.parent / "wsl"))
import procinfo  # noqa: E402


def show_keys(config_dir, frontend):
    env = {k: v for k, v in os.environ.items() if not k.startswith("WEZTERM_")}
    if frontend:
        env["WEZTERM_FRONTEND"] = frontend
    run = subprocess.run([WEZTERM, "--config-file", str(config_dir / "wezterm.lua"), "show-keys"],
                         env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    return run.stdout + run.stderr


@unittest.skipUnless(Path(WEZTERM).exists() or shutil.which("wezterm"), "WezTerm not installed")
class ConfigSelectionTests(unittest.TestCase):
    """Cmd+D is the tell: a tmux user key under tmux, a native split otherwise."""
    TMUX_SPLIT = r'SendString\("\\u\{1b\}\[9000~"\)'

    def test_tmux_frontend_sends_tmux_keys(self):
        self.assertRegex(show_keys(WEZ, "tmux"), self.TMUX_SPLIT)

    # WezTerm actions on its own tabs and panes: under tmux they would act on the one pane WezTerm
    # draws, or open a hidden tab or split.
    NATIVE_LAYOUT = (r"->\s+(SpawnTab|SplitHorizontal|SplitVertical|SplitPane|ActivateTab|MoveTabRelative"
                     r"|ActivatePaneDirection|AdjustPaneSize|TogglePaneZoomState)\b")

    @staticmethod
    def default_table(out):
        return out.split("Default key table", 1)[-1].split("\nKey Table", 1)[0]

    def test_tmux_frontend_sends_wezterm_tab_and_pane_chords_to_tmux(self):
        self.assertRegex(self.default_table(show_keys(WEZ, "native")), self.NATIVE_LAYOUT)
        tmux = self.default_table(show_keys(WEZ, "tmux"))
        self.assertNotRegex(tmux, self.NATIVE_LAYOUT)
        # Ctrl+Tab is the next tab (user key 13), as it is natively.
        self.assertRegex(tmux, r'CTRL +Tab +-> +SendString\("\\u\{1b\}\[9013~"\)')

    def test_native_opt_out_keeps_native_splits(self):
        out = show_keys(WEZ, "native")
        self.assertIn("SplitHorizontal", out)
        self.assertNotRegex(out, self.TMUX_SPLIT)

    @unittest.skipUnless(sys.platform == "darwin", "the file switch is the Mac default")
    def test_native_file_switches_the_mac_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp)
            for name in ("wezterm.lua", "lib", "tmux"):
                (config / name).symlink_to(WEZ / name)
            self.assertRegex(show_keys(config, None), self.TMUX_SPLIT)
            (config / "native").touch()
            self.assertIn("SplitHorizontal", show_keys(config, None))

    @unittest.skipUnless(sys.platform == "darwin", "the file switch is the Mac default")
    def test_a_reload_keeps_the_frontend_the_process_started_with(self):
        # bootstrap.sh may add the link while native windows are open; their keys must not change.
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp)
            (config / "tmux").mkdir()
            (config / "tmux" / "attach.sh").touch()
            (config / "wezterm.lua").write_text(f"""
local wezterm = require("wezterm")
package.path = package.path .. ";{WEZ}/lib/?.lua"
wezterm.config_dir = {str(config)!r}
local first = require("tmux_frontend").enabled()
io.open(wezterm.config_dir .. "/native", "w"):close()
package.loaded.tmux_frontend = nil -- a reload loads the module afresh
wezterm.log_error("FRONTEND " .. tostring(first) .. " " .. tostring(require("tmux_frontend").enabled()))
return {{}}
""")
            self.assertIn("FRONTEND true true", show_keys(config, None))

    @unittest.skipUnless(sys.platform == "darwin", "the fallback guards the Mac default")
    def test_missing_tmux_link_falls_back_to_native(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp)
            for name in ("wezterm.lua", "lib"):
                (config / name).symlink_to(WEZ / name)
            out = show_keys(config, None)
            self.assertIn("SplitHorizontal", out)
            self.assertIn("run bootstrap.sh", out)


class KeyMapTests(unittest.TestCase):
    """tmux_frontend.lua and tmux.conf each hold half of every user key; neither may drift."""

    def setUp(self):
        self.lua = (WEZ / "lib/tmux_frontend.lua").read_text()
        self.conf = (TMUX_DIR / "tmux.conf").read_text()
        self.shortcuts = (WEZ / "lib/shortcuts.lua").read_text()

    def test_every_overridden_behavior_exists_in_shortcuts(self):
        bound = set(re.findall(r'(?:bind|default_key)\("([a-z_.]+)"', self.shortcuts))
        overridden = set(re.findall(r'\["([a-z_.]+)"\] =', self.lua))
        self.assertEqual(overridden - bound, set())

    def test_every_user_key_sent_is_declared_and_bound_in_tmux(self):
        sent = {int(n) for n in re.findall(r"user\((\d+)\)", self.lua)}
        sent |= {2 + i for i in range(1, 10)}  # Cmd+1..9, built in a loop
        pairs = re.findall(r'user-keys\[(\d+)\] "\\e\[9(\d{3})~"', self.conf)
        self.assertTrue(pairs)
        self.assertEqual([(int(n), int(code)) for n, code in pairs], [(int(n), int(n)) for n, _ in pairs],
                         "user-keys[n] must send ESC [ 9000+n ~")
        declared = {int(n) for n, _ in pairs}
        bound = {int(n) for n in re.findall(r"bind-key -n User(\d+) ", self.conf)}
        self.assertEqual(sent - declared, set(), "sent but not declared in user-keys")
        self.assertEqual(sent - bound, set(), "sent but not bound")

    @unittest.skipUnless(TMUX, "tmux is required")
    def test_option_chords_reach_programs(self):
        # WezTerm's left Option sends ESC+key, so a root M- binding (ours, or the Alt-as-Cmd ones
        # wsl/tmux.conf sets for Windows Terminal) would steal Option+key from every program.
        self.assertEqual(set(re.findall(r'\] = (\w+)\(', self.lua)), {"user"})
        server, env = f"wezterm-keys-{os.getpid()}", {k: v for k, v in os.environ.items() if k != "TMUX"}
        try:
            subprocess.run([TMUX, "-L", server, "-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d"],
                           env=env, check=True, capture_output=True, timeout=10)
            keys = subprocess.run([TMUX, "-L", server, "list-keys"], env=env,
                                  capture_output=True, text=True, timeout=10).stdout
        finally:
            subprocess.run([TMUX, "-L", server, "kill-server"], env=env, capture_output=True, timeout=10)
        meta = [k for k in re.findall(r"^bind-key\s+(?:-r\s+)?-T root\s+(M-\S+)", keys, re.M)
                if not re.search("Mouse|Wheel", k)]
        self.assertTrue(re.search(r"-T root\s+User37\s", keys), "user keys not loaded")
        self.assertEqual(meta, [])
        # The P menu dispatches keys; one that sends a dropped M- key types ESC+key into the pane.
        menu = re.search(r"-T prefix\s+P\s+display-menu (.*)", keys)
        self.assertTrue(menu, "no P menu")
        self.assertNotRegex(menu.group(1), r"send-keys -K \S+ \S+ M-")
        bound = set(re.findall(r"-T root\s+(User\d+)\s", keys))
        self.assertLessEqual(set(re.findall(r"(User\d+)", menu.group(1))), bound)


class BarTests(unittest.TestCase):
    """The WezTerm tab rules (agent_status.lua format-tab-title) as bar.py renders them."""

    @staticmethod
    def pill(rows, active=False, name="zsh", automatic="1", synced="0"):
        return bar.render_tab(["1", name, automatic, synced, str(len(rows))], rows, active,
                              label_of=lambda command, path, title: "dotfiles@main")

    def test_waiting_wins_over_done_and_fills_the_pill(self):
        out = self.pill([["1", "done", "zsh", "/r", "zsh"], ["0", "waiting", "zsh", "/r", "zsh"]])
        self.assertIn(f"bg={bar.KIND_BG['waiting']}", out)
        self.assertIn(bar.ICON["waiting"], out)
        self.assertNotIn(bar.ICON["done"], out)

    def test_count_shows_on_the_icon_when_more_than_one(self):
        out = self.pill([["1", "done", "zsh", "/r", "zsh"], ["0", "done", "zsh", "/r", "zsh"]])
        self.assertIn(bar.ICON["done"] + "2", out)

    def test_one_job_draws_every_tab(self):
        words = ("1", "x1", "xa", "x0", "x0", "x1", "xzsh", "x/r", "xzsh", "x.",
                 "0", "x2", "xb", "x0", "x0", "x1", "xzsh", "x/r", "xzsh", "xwaiting.")
        out = bar.tabs(*words)
        self.assertEqual(out.count(bar.CAP_L), 2)
        self.assertLess(out.index(": a"), out.index(" b "))
        self.assertIn(f"bg={bar.ACTIVE[0]}", out)
        self.assertIn(f"bg={bar.KIND_BG['waiting']}", out)

    def test_calm_tab_uses_active_and_inactive_colors(self):
        self.assertIn(f"bg={bar.ACTIVE[0]}", self.pill([["1", "", "zsh", "/r", "zsh"]], active=True))
        self.assertIn(f"bg={bar.INACTIVE[0]}", self.pill([["1", "", "zsh", "/r", "zsh"]]))

    def test_renamed_tab_keeps_its_name(self):
        self.assertIn("my tab", self.pill([["1", "", "zsh", "/r", "zsh"]], name="my tab", automatic="0"))

    def test_broadcast_marks_the_tab(self):
        self.assertIn(bar.SIGNAL, self.pill([["1", "", "zsh", "/r", "zsh"]], synced="1"))

    def test_long_labels_truncate_and_hash_is_escaped(self):
        out = bar.render_tab(["1", "x", "1", "0", "1"], [["1", "", "zsh", "/r", "t"]], False,
                             label_of=lambda *_: "#" + "a" * 60)
        self.assertIn("##", out)
        self.assertIn("\u2026", out)

    def test_claude_is_recognised_by_its_title_glyph(self):
        self.assertEqual(bar.agent_name("2.1.317", "\u2733 Claude Code"), "claude")
        self.assertEqual(bar.agent_name("omp", "\u03c0 tmp"), "omp")
        self.assertIsNone(bar.agent_name("zsh", "zsh"))

    def test_right_side_badges_then_clock(self):
        self.assertIn("2 waiting", bar.render_right(["waiting", "waiting", ""], False, "12:00"))
        self.assertNotIn("12:00", bar.render_right(["done"], False, "12:00"))
        self.assertIn("12:00", bar.render_right(["", "processing"], False, "12:00"))
        self.assertIn("BROADCAST", bar.render_right([], True, "12:00"))


@unittest.skipUnless(TMUX, "tmux is required")
class StampTests(unittest.TestCase):
    """status-interval is long, so each bar.py job's stamp must change whenever its output can, stay
    put on a title spinner frame, and reach the job's shell quoted."""

    def setUp(self):
        self.server = f"wezterm-stamp-{os.getpid()}"
        self.env = {k: v for k, v in os.environ.items() if k != "TMUX"}
        self.addCleanup(lambda: self.tmux("kill-server"))
        conf = (TMUX_DIR / "tmux.conf").read_text()
        self.stamps = {}
        for mode in ("tab", "right"):
            if mode == "tab":
                found = set(re.findall(r"bar\.py\" tabs (.*)\)'$", conf, re.M))
            else:
                found = set(re.findall(r"bar\.py\" right \S+ \S+ (.*)\)'$", conf, re.M))
            self.assertEqual(len(found), 1, mode)
            self.stamps[mode] = found.pop()
        self.pane = self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-P", "-F", "#{pane_id}",
                              "-s", "s", "-c", "/tmp", "sleep 300").strip()

    def tmux(self, *args):
        return subprocess.run([TMUX, "-L", self.server, *args], env=self.env, capture_output=True,
                              text=True, timeout=10).stdout

    def stamp(self, mode):
        return self.tmux("display-message", "-p", "-t", self.pane, self.stamps[mode])

    def test_stamps_name_every_fact_bar_reads(self):
        def names(text):
            return set(re.findall(r"[{:](@?[a-z][\w-]*)\}", text))
        # The tab stamp names the active pane by id where bar.py asks each pane whether it is active.
        # The tab job reads no tmux at all: every fact it renders must be on its command line.
        tab_facts = {"window_index", "window_name", "automatic-rename", "synchronize-panes", "window_panes",
                     "pane_current_command", "pane_current_path", "pane_title", "@bootstrap_agent"}
        self.assertLessEqual(tab_facts, names(self.stamps["tab"]))
        self.assertNotIn("tmux(", inspect.getsource(bar.tab) + inspect.getsource(bar.tabs))
        read = names(inspect.getsource(bar.right))
        self.assertLessEqual(read, names(self.stamps["right"]))
        self.assertIn("%H%M", self.stamps["right"], "the clock reruns once a minute")

    def test_a_status_on_the_active_pane_changes_both_stamps(self):
        before = self.stamp("tab"), self.stamp("right")
        self.tmux("set-option", "-p", "-t", self.pane, "@bootstrap_agent", "waiting")
        after = self.stamp("tab"), self.stamp("right")
        self.assertNotEqual(after[0], before[0])
        self.assertNotEqual(after[1], before[1])

    def test_a_spinner_frame_is_no_change_but_the_text_is(self):
        self.tmux("select-pane", "-t", self.pane, "-T", "\u25d0 fix the bug")
        frame = self.stamp("tab")
        self.tmux("select-pane", "-t", self.pane, "-T", "\u25d1 fix the bug")
        self.assertEqual(self.stamp("tab"), frame)
        self.tmux("select-pane", "-t", self.pane, "-T", "\u25d1 write the test")
        self.assertNotEqual(self.stamp("tab"), frame)
        # A leading space before the glyph is stripped too, as plain() does.
        self.tmux("select-pane", "-t", self.pane, "-T", " \u25d0 write the test")
        spaced = self.stamp("tab")
        self.tmux("select-pane", "-t", self.pane, "-T", " \u25d1 write the test")
        self.assertEqual(self.stamp("tab"), spaced)

    def test_untrusted_text_reaches_the_shell_quoted(self):
        self.tmux("select-pane", "-t", self.pane, "-T", "x$(touch nope) y")
        self.tmux("rename-window", "-t", self.pane, "w`id`")
        stamp = self.stamp("tab")
        self.assertIn(r"x\$\(touch\ nope\)\ y", stamp)
        self.assertIn(r"w\`id\`", stamp)


@unittest.skipUnless(TMUX and shutil.which("script"), "tmux and script(1) are required")
class SessionTests(unittest.TestCase):
    """attach.sh against a private server: cold start, detach on close, reattach, prune."""

    def setUp(self):
        self.server = f"wezterm-test-{os.getpid()}"
        # WezTerm's default TERM. Agent shells often have none, and the tmux client then won't attach.
        self.env = dict(os.environ, TERM="xterm-256color", WEZTERM_TMUX_SERVER=self.server, WEZTERM_TMUX_BIN=TMUX,
                        BOOTSTRAP_WSL=str(WEZ.parent / "wsl"))
        self.env.pop("TMUX", None)
        self.addCleanup(lambda: self.tmux("kill-server"))

    def tmux(self, *args):
        return subprocess.run([TMUX, "-L", self.server, *args], capture_output=True, text=True).stdout

    def window(self, seconds):
        """A WezTerm window for `seconds`: attach.sh on a pseudo-terminal, then closed."""
        cmd = ["script", "-q", "/dev/null", "bash", str(TMUX_DIR / "attach.sh")]
        proc = subprocess.Popen(["perl", "-e", f"alarm {seconds}; exec @ARGV", *cmd], env=self.env,
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.reap, proc)
        return proc

    @staticmethod
    def reap(proc):
        proc.stdin.close()
        if proc.poll() is None:
            proc.kill()
        proc.wait(10)

    def sessions(self):
        return [line.split() for line in self.tmux("list-sessions", "-F", "#{session_id} #{session_attached}").splitlines()]

    def wait(self, cond, what):
        for _ in range(50):
            if cond():
                return
            time.sleep(0.1)
        self.fail(what)

    def test_cold_start_close_and_reopen_keep_one_session(self):
        first = self.window(3)
        self.wait(lambda: self.sessions() and self.sessions()[0][1] == "1", "no session on cold start")
        self.assertEqual(self.tmux("show-options", "-gv", "status-position").strip(), "top")
        session = self.sessions()[0][0]
        first.wait(10)
        self.wait(lambda: self.sessions() and self.sessions()[0][1] == "0", "closing did not detach")
        self.window(3)
        self.wait(lambda: self.sessions() and self.sessions()[0][1] == "1", "reopen did not attach")
        self.assertEqual([s[0] for s in self.sessions()], [session])

    def test_idle_home_tabs_are_pruned_and_busy_ones_kept(self):
        self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "old", "-c", os.environ["HOME"])
        self.tmux("new-window", "-t", "old:", "-c", "/tmp", "sleep 300")
        self.wait(lambda: "sleep" in self.tmux("list-panes", "-a", "-F", "#{pane_current_command}"), "busy pane")
        self.window(3)
        self.wait(lambda: any(s[1] == "1" for s in self.sessions()), "no attach")
        commands = self.tmux("list-panes", "-a", "-F", "#{pane_current_command}").split()
        self.assertIn("sleep", commands)
        self.assertEqual(len(commands), 1, commands)

    def test_bar_jobs_do_not_run_a_pane_title(self):
        # Any program can set its pane title (OSC 2), so the title is untrusted text in a #() job.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(os.path.realpath(tmp))
            marker, seen, shim = root / "marker", root / "seen", root / "shim"
            shim.mkdir()
            (shim / "bar.py").write_text(f"import sys\nopen({str(seen)!r}, 'a').write(' '.join(sys.argv) + '\\n')\n")
            self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "t", "-c", str(root), "sleep 300")
            self.tmux("set-environment", "-g", "WEZTERM_TMUX_DIR", str(shim))
            self.tmux("select-pane", "-t", "t:", "-T", f"x$(touch {marker})")
            self.window(5)
            self.wait(lambda: seen.exists() and "touch" in seen.read_text(), "no bar job ran with the title")
            self.assertFalse(marker.exists(), "a pane title ran as a command")

    def test_cmd_9_selects_the_last_tab(self):
        self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "n", "-c", "/tmp")
        for _ in range(2):
            self.tmux("new-window", "-t", "n:", "-c", "/tmp")
        self.tmux("select-window", "-t", "n:1")
        self.window(5)
        self.wait(lambda: any(s[1] == "1" for s in self.sessions()), "no attach")
        client = self.tmux("list-clients", "-F", "#{client_name}").split()[0]
        self.tmux("send-keys", "-K", "-c", client, "User11")
        self.wait(lambda: self.tmux("display-message", "-p", "-c", client, "#{window_index}").strip() == "3",
                  "Cmd+9 did not select the last tab")

    def test_clicking_a_tab_selects_it(self):
        self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "m", "-c", "/tmp")
        for _ in range(2):
            self.tmux("new-window", "-t", "m:", "-c", "/tmp")
        for index, name in enumerate("abc", 1):
            self.tmux("rename-window", "-t", f"m:{index}", name)
        self.tmux("select-window", "-t", "m:1")
        proc = self.window(30)
        self.wait(lambda: any(s[1] == "1" for s in self.sessions()), "no attach")
        client = self.tmux("list-clients", "-F", "#{client_name}").split()[0]
        # The middle of the third pill on row 1, in the columns bar.py draws: SGR press then release.
        pill = len(re.sub(r"#\[[^\]]*\]", "", bar.tabs(*("0", "x1", "xa", "x0", "x0", "x1", "xzsh", "x/tmp", "xzsh", "x."))))
        column = 2 * pill + pill // 2
        click = f"\x1b[<0;{column};1M\x1b[<0;{column};1m".encode()

        def clicked():
            # The bar is drawn by an async job, so keep clicking until it has appeared.
            proc.stdin.write(click)
            proc.stdin.flush()
            time.sleep(0.2)
            return self.tmux("display-message", "-p", "-c", client, "#{window_index}").strip() == "3"
        self.wait(clicked, "clicking the third tab did not select it")

    def test_close_pane_closes_a_plain_program_at_once(self):
        self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "c")
        pane = self.tmux("split-window", "-P", "-F", "#{pane_id}", "-t", "c:", "sleep 300").strip()
        socket = self.tmux("display-message", "-p", "#{socket_path}").strip()
        subprocess.run(["bash", str(TMUX_DIR / "close-pane.sh"), socket, pane], env=self.env, timeout=10, check=True)
        self.assertNotIn(pane, self.tmux("list-panes", "-a", "-F", "#{pane_id}").split())

    def test_close_pane_asks_an_agent_named_by_its_argv_to_exit(self):
        # Claude Code's native build runs as "2.1.317", so tmux's pane_current_command never says
        # "claude"; a bash started as `claude` has the same split between kernel name and argv.
        with tempfile.TemporaryDirectory() as tmp:
            typed, agent = Path(tmp) / "typed", Path(tmp) / "agent.sh"
            agent.write_text("exec -a claude /bin/bash -c 'trap \"\" INT; read -r line; printf %s \"$line\" > \"$0\"' \"$1\"\n")
            self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "a")
            pane = self.tmux("split-window", "-P", "-F", "#{pane_id}", "-t", "a:",
                             f"bash {shlex.quote(str(agent))} {shlex.quote(str(typed))}").strip()
            pid = int(self.tmux("display-message", "-p", "-t", pane, "#{pane_pid}"))
            self.wait(lambda: procinfo.argv(pid)[:1] == ["claude"], "agent did not start")
            self.assertNotEqual(self.tmux("display-message", "-p", "-t", pane, "#{pane_current_command}").strip(), "claude")
            socket = self.tmux("display-message", "-p", "#{socket_path}").strip()
            subprocess.run(["bash", str(TMUX_DIR / "close-pane.sh"), socket, pane], env=self.env, timeout=15, check=True)
            self.assertEqual(typed.read_text() if typed.exists() else "", "/exit")
            self.assertNotIn(pane, self.tmux("list-panes", "-a", "-F", "#{pane_id}").split())

    def test_focus_hook_does_not_run_a_directory_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(os.path.realpath(tmp))
            marker, seen, shim = root / "marker", root / "seen", root / "shim"
            evil = root / 'x$(touch "$MARKER")'
            evil.mkdir()
            shim.mkdir()
            # Record what the hook passes instead of sending OSC 7 to the client.
            (shim / "focus.sh").write_text(f'printf %s "$2" > {shlex.quote(str(seen))}\n')
            self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "q", "-c", str(evil))
            self.tmux("set-environment", "-g", "WEZTERM_TMUX_DIR", str(shim))
            self.tmux("set-environment", "-g", "MARKER", str(marker))
            self.tmux("split-window", "-t", "q:", "-c", str(root))
            self.window(5)
            self.wait(lambda: any(s[1] == "1" for s in self.sessions()), "no attach")
            self.tmux("select-pane", "-t", "q:", "-U")
            self.wait(lambda: seen.exists() and seen.read_text() == str(evil), "focus hook did not get the directory")
            self.assertFalse(marker.exists(), "a directory name ran as a command")


if __name__ == "__main__":
    unittest.main()
