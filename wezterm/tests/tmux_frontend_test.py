"""The Mac tmux frontend: which config loads, that its key map and tmux.conf agree, the tab bar
rules (tmux.conf formats and bar.py), and attach/prune/close against a private tmux server."""
import fcntl
import importlib.util
import os
import pty
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from typing import cast

# wezterm/tests/run.sh runs this with -I, which keeps the script directory off sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from wezterm_support import WEZ, WEZTERM, show_keys  # noqa: E402  (needs the sys.path above)

TMUX_DIR = WEZ / "tmux"
TMUX = shutil.which("tmux") or ""  # "" keeps skipUnless falsy and the type str
# What tmux draws for the tab list: each tab's format, the current one's for the current tab.
TABS = "#{W:#{E:window-status-format},#{E:window-status-current-format}}"

spec = importlib.util.spec_from_file_location("bar", TMUX_DIR / "bar.py")
assert spec and spec.loader
bar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bar)
sys.path.insert(0, str(WEZ.parent / "herdr"))
sys.path.insert(0, str(WEZ.parent / "lib"))
import procinfo  # noqa: E402
import project_label  # noqa: E402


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

    def test_cmd_up_and_down_switch_spaces_only_where_the_backend_has_them(self):
        # Herdr spaces and native workspaces switch; tmux leaves the keys unbound because cycling
        # sessions would share one session between windows and orphan the one left behind.
        herdr, native, tmux = (self.default_table(show_keys(WEZ, f)) for f in ("herdr", "native", "tmux"))
        for key, herdr_input, step in (("UpArrow", "(", -1), ("DownArrow", ")", 1)):
            with self.subTest(key=key):
                self.assertRegex(herdr, rf'\n\s*SHIFT \| SUPER +{key} +-> +SendString\("\\u\{{2\}}{re.escape(herdr_input)}"\)')
                self.assertRegex(native, rf"\n\s*SHIFT \| SUPER +{key} +-> +SwitchWorkspaceRelative\({step}\)")
                self.assertNotRegex(tmux, rf"\n\s*SHIFT \| SUPER +{key} ")
        self.assertNotIn("SwitchWorkspaceRelative", tmux)

    def test_cmd_up_and_down_walk_agents_only_where_the_backend_orders_them(self):
        # Herdr's sidebar orders agents across spaces; the backups jump by attention, so only Down exists.
        herdr, native, tmux = (self.default_table(show_keys(WEZ, f)) for f in ("herdr", "native", "tmux"))
        self.assertRegex(herdr, r'\n\s*SUPER +UpArrow +-> +SendString\("\\u\{2\}\\u\{10\}"\)')
        self.assertRegex(herdr, r'\n\s*SUPER +DownArrow +-> +SendString\("\\u\{2\}N"\)')
        self.assertRegex(native, r'\n\s*SUPER +DownArrow +-> +EmitEvent\("user-defined-\d+"\)')
        self.assertRegex(tmux, r'\n\s*SUPER +DownArrow +-> +SendString\("\\u\{1b\}\[9040~"\)')
        for table in (native, tmux):
            self.assertNotRegex(table, r"\n\s*SUPER +UpArrow ")
            self.assertNotRegex(table, r"\n\s*(SUPER +A|SHIFT \| SUPER +[aA]) ")

    def test_native_opt_out_keeps_native_splits(self):
        out = show_keys(WEZ, "native")
        self.assertIn("SplitHorizontal", out)
        self.assertNotRegex(out, self.TMUX_SPLIT)

    @unittest.skipUnless(sys.platform == "darwin", "the file switch is the Mac default")
    def test_native_file_switches_the_mac_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp)
            for name in ("wezterm.lua", "lib", "tmux", "herdr"):
                (config / name).symlink_to(WEZ / name)
            self.assertIn(r'SendString("\u{2}v")', show_keys(config, None))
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
local first = require("frontend").selected()
io.open(wezterm.config_dir .. "/native", "w"):close()
package.loaded.frontend = nil -- a reload loads the module afresh
wezterm.log_error("FRONTEND " .. tostring(first) .. " " .. tostring(require("frontend").selected()))
return {{}}
""")
            self.assertIn("FRONTEND herdr herdr", show_keys(config, None))

    @unittest.skipUnless(sys.platform == "darwin", "the fallback guards the Mac default")
    def test_missing_herdr_link_fails_without_silently_changing_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp)
            (config / "lib").symlink_to(WEZ / "lib")
            (config / "wezterm.lua").write_text(f"""
local ok, result = pcall(dofile, "{WEZ}/wezterm.lua")
print("CONFIG:" .. tostring(ok) .. ":" .. tostring(result))
return {{}}
""")
            out = show_keys(config, None)
            self.assertIn("CONFIG:false:", out)
            self.assertIn("Herdr configuration missing", out)
            self.assertNotIn("Using the native setup", out)


class KeyMapTests(unittest.TestCase):
    """tmux_frontend.lua and tmux.conf each hold half of every user key; neither may drift."""

    def setUp(self):
        self.lua = (WEZ / "lib/tmux_frontend.lua").read_text()
        self.shortcuts = (WEZ / "lib/shortcuts.lua").read_text()

    def test_every_overridden_behavior_exists_in_shortcuts(self):
        bound = set(re.findall(r'(?:bind|default_key)\("([a-z_.]+)"', self.shortcuts))
        overridden = set(re.findall(r'\["([a-z_.]+)"\] =', self.lua))
        self.assertEqual(overridden - bound, set())

    @unittest.skipUnless(TMUX, "tmux is required")
    @unittest.skipUnless(Path(WEZTERM).exists() or shutil.which("wezterm"), "WezTerm not installed")
    def test_every_user_key_sent_is_declared_and_bound_in_tmux(self):
        out = show_keys(WEZ, "tmux")
        user_key = r'SendString\("\\u\{1b\}\[9(\d{3})~"\)'
        sent = {int(n) for n in re.findall(user_key, out)}
        self.assertTrue(sent, "no tmux user keys sent by WezTerm")
        if sys.platform == "darwin":
            for key in "123456789":  # Cmd+1..9, built in a loop
                self.assertRegex(ConfigSelectionTests.default_table(out), rf"(?m)^\s*SUPER +{key} +-> +{user_key}")
        options, keys = self.tmux_keymap()
        declared = {int(n): code for n, code in re.findall(r"^user-keys\[(\d+)\] (.+)$", options, re.M)}
        self.assertEqual(sent - declared.keys(), set(), "sent but not declared in user-keys")
        self.assertEqual({n: declared[n] for n in sent}, {n: rf"\033[{9000 + n}~" for n in sent},
                         "user-keys[n] must send ESC [ 9000+n ~")
        bound = {int(n) for n in re.findall(r"-T root\s+User(\d+)\s", keys)}
        self.assertEqual(sent - bound, set(), "sent but not bound")

    def tmux_keymap(self):
        server, env = f"wezterm-keys-{os.getpid()}", {k: v for k, v in os.environ.items() if k != "TMUX"}
        try:
            subprocess.run([TMUX, "-L", server, "-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d"],
                           env=env, check=True, capture_output=True, timeout=10)
            options = subprocess.run([TMUX, "-L", server, "show-options", "-s", "user-keys"], env=env,
                                     check=True, capture_output=True, text=True, timeout=10).stdout
            keys = subprocess.run([TMUX, "-L", server, "list-keys"], env=env,
                                  check=True, capture_output=True, text=True, timeout=10).stdout
            return options, keys
        finally:
            subprocess.run([TMUX, "-L", server, "kill-server"], env=env, capture_output=True, timeout=10)

    @unittest.skipUnless(TMUX, "tmux is required")
    def test_option_chords_reach_programs(self):
        # WezTerm's left Option sends ESC+key, so any root M- binding would steal Option+key
        # from every program.
        self.assertEqual(set(re.findall(r'\] = (\w+)\(', self.lua)), {"user"})
        _, keys = self.tmux_keymap()
        meta = [k for k in re.findall(r"^bind-key\s+(?:-r\s+)?-T root\s+(M-\S+)", keys, re.M)
                if not re.search("Mouse|Wheel", k)]
        self.assertTrue(re.search(r"-T root\s+User37\s", keys), "user keys not loaded")
        self.assertEqual(meta, [])
        # The P menu dispatches keys; one that sends a dropped M- key types ESC+key into the pane.
        menu = re.search(r"-T prefix\s+P\s+display-menu (.*)", keys)
        assert menu, "no P menu"
        self.assertNotRegex(menu.group(1), r"send-keys -K \S+ \S+ M-")
        bound = set(re.findall(r"-T root\s+(User\d+)\s", keys))
        self.assertLessEqual(set(re.findall(r"(User\d+)", menu.group(1))), bound)


@unittest.skipUnless(TMUX, "tmux is required")
class AppearanceTests(unittest.TestCase):
    """Light mode: tmux.conf picks theme-light.conf from the appearance file at server start, and
    re-sourcing a theme (what tmux_frontend.lua does on Cmd+Shift+T) switches a live server."""

    THEMED = ("@th_bar", "@th_active", "@th_tint_waiting", "status-style", "window-style", "message-style",
              "popup-style")

    def start(self, mode):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        if mode:
            (Path(tmp.name) / "dotfiles").mkdir()
            (Path(tmp.name) / "dotfiles" / "appearance").write_text(mode + "\n")
        self.server = f"wezterm-look-{os.getpid()}"
        self.env = {k: v for k, v in os.environ.items() if k != "TMUX"} | {"XDG_STATE_HOME": tmp.name}
        self.addCleanup(lambda: self.tmux("kill-server"))
        self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "s", "cat")

    def tmux(self, *args):
        return subprocess.run([TMUX, "-L", self.server, *args], env=self.env, capture_output=True,
                              text=True, timeout=10).stdout

    def options(self):
        return {name: self.tmux("show-options", "-gv", name).strip() for name in self.THEMED}

    def test_both_themes_set_the_same_options(self):
        def names(mode):
            text = (TMUX_DIR / f"theme-{mode}.conf").read_text()
            return re.findall(r"^set(?:w)? -g (\S+)", text, re.M)
        self.assertEqual(sorted(names("dark")), sorted(names("light")))

    def test_a_light_file_starts_the_server_in_latte(self):
        self.start("light")
        self.assertEqual(self.tmux("show-options", "-gv", "@th_bar").strip(), "#e6e9ef")
        pill = self.tmux("display-message", "-p", "-t", "s", TABS)
        self.assertIn("fg=#eff1f5,bg=#1e66f5]", pill)

    def test_no_file_starts_dark_and_a_round_trip_restores_it(self):
        self.start(None)
        dark = self.options()
        self.assertEqual(dark["@th_bar"], "#181825")
        self.tmux("source-file", str(TMUX_DIR / "theme-light.conf"))
        self.assertEqual(self.tmux("show-options", "-gv", "status-style").strip(), "bg=#e6e9ef,fg=#4c4f69")
        self.tmux("source-file", str(TMUX_DIR / "theme-dark.conf"))
        self.assertEqual(self.options(), dark)


@unittest.skipUnless(TMUX, "tmux is required")
class TabFormatTests(unittest.TestCase):
    """The tab pills: the @bar_ formats in tmux.conf, which follow agent_status.lua format-tab-title,
    rendered on a private server."""

    def setUp(self):
        self.server = f"wezterm-tabs-{os.getpid()}"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # No appearance file there, so the pills are the dark ones whatever mode you are in.
        self.env = {k: v for k, v in os.environ.items() if k != "TMUX"} | {"XDG_STATE_HOME": tmp.name}
        self.addCleanup(lambda: self.tmux("kill-server"))
        # A one-letter folder, so a full label fits in a pill.
        self.root = Path(os.path.realpath(tmp.name)) / "p"
        self.root.mkdir()
        self.pane = self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-P", "-F", "#{pane_id}",
                              "-s", "s", "-c", str(self.root), "cat").strip()

    def tmux(self, *args):
        return subprocess.run([TMUX, "-L", self.server, *args], env=self.env, capture_output=True,
                              text=True, timeout=10).stdout

    def test_no_tab_format_runs_a_job(self):
        # A #() job on the tab path put 100-300 ms on every tab open, close and switch.
        options = self.tmux("show-options", "-g").splitlines()
        self.assertEqual([o for o in options if o.startswith(("status-left", "window-status", "@bar_")) and "#(" in o], [])

    def program(self, name, title):
        """The first tab runs a program called `name` (tmux names a pane by its executable)."""
        path = self.root / name
        shutil.copy(cast(str, shutil.which("sleep")), path)  # sleep is always on PATH
        if sys.platform == "darwin":
            # A copy keeps Apple's platform signature, and tmux then cannot read its directory.
            subprocess.run(["codesign", "-s", "-", "-f", str(path)], check=True, capture_output=True)
        self.tmux("respawn-pane", "-k", "-t", self.pane, str(path), "300")
        self.tmux("select-pane", "-t", self.pane, "-T", title)
        # Until the program has started, tmux reports no command or directory for the pane.
        for _ in range(50):
            if self.tmux("display-message", "-p", "-t", self.pane,
                         "#{pane_current_command} #{pane_current_path}").strip() == f"{name} {self.root}":
                return
            time.sleep(0.1)
        self.fail(f"{name} did not start")

    def pills(self):
        return self.tmux("display-message", "-p", "-t", "s", TABS).rstrip("\n").split("#[default]")[:-1]

    @staticmethod
    def text(pill):
        """What a pill shows: styles dropped, ## drawn as #."""
        return re.sub(r"#\[[^]]*\]", "", pill.replace("##", "\0")).replace("\0", "#")

    def split(self, status):
        pane = self.tmux("split-window", "-d", "-P", "-F", "#{pane_id}", "-t", self.pane, "cat").strip()
        self.tmux("set-option", "-p", "-t", pane, "@bootstrap_agent", status)

    def test_waiting_wins_over_done_and_fills_the_pill(self):
        self.tmux("set-option", "-p", "-t", self.pane, "@bootstrap_agent", "done")
        self.split("waiting")
        [pill] = self.pills()
        self.assertIn("bg=#f5a142", pill)
        self.assertIn("\uf0f3 ", pill)
        self.assertNotIn("\uf00c", pill)

    def test_count_shows_on_the_icon_when_more_than_one(self):
        self.tmux("set-option", "-p", "-t", self.pane, "@bootstrap_agent", "done")
        self.split("done")
        self.split("processing")
        self.assertIn("\uf00c2 ", self.pills()[0])

    def test_every_tab_in_order_with_the_current_one_marked(self):
        self.tmux("rename-window", "-t", self.pane, "a")
        self.tmux("new-window", "-d", "-t", "s:", "-n", "b", "cat")
        first, second = self.pills()
        self.assertEqual((self.text(first), self.text(second)), ("\ue0b6 1: a \ue0b4", "\ue0b6 2: b \ue0b4"))
        self.assertIn("fg=#11111b,bg=#89b4fa] #[underscore]1", first)
        self.assertIn("fg=#a6adc8,bg=#45475a] 2", second)

    def test_broadcast_and_pane_count_mark_the_tab(self):
        self.split("")
        self.tmux("set-window-option", "-t", self.pane, "synchronize-panes", "on")
        self.assertRegex(self.text(self.pills()[0]), "^\ue0b6 1: \uf012 .* \u00b72 \ue0b4$")

    def test_a_renamed_tab_keeps_its_name_and_a_hash_cannot_start_a_style(self):
        self.tmux("rename-window", "-t", self.pane, "my #[fg=red]tab")
        [pill] = self.pills()
        self.assertIn("my ##[fg=red]tab", pill)
        self.assertEqual(self.text(pill), "\ue0b6 1: my #[fg=red]tab \ue0b4")

    def test_long_labels_stop_at_32_cells(self):
        self.tmux("rename-window", "-t", self.pane, "#" + "a" * 60)
        self.split("")
        shown = self.text(self.pills()[0])
        self.assertEqual(len(shown), 32)
        self.assertTrue(shown.endswith("\u2026 \u00b72 \ue0b4"), shown)

    def test_agents_are_named_from_their_program_or_title(self):
        folder = self.root.name
        for name, title, label in (
                ("2.1.317", "\u2733 Claude Code", f"\u273b \u00b7 {folder}"),
                ("2.1.317", " \u2802 Fix the bug", f"\u273b \u00b7 {folder} \u00b7 Fix the bug"),
                ("node", "oc | Refactor", f"opencode \u00b7 {folder} \u00b7 Refactor"),
                ("omp", "\u03c0 tmp", f"omp \u00b7 {folder} \u00b7 tmp"),
                ("vim", "vim notes.md", "vim notes.md"),
                ("vim", "vim", folder)):
            with self.subTest(name=name, title=title):
                self.program(name, title)
                self.assertEqual(self.text(self.pills()[0]), f"\ue0b6 1: {label} \ue0b4")

    def test_a_repo_label_shows_only_in_its_directory(self):
        self.program("vim", "vim")
        self.tmux("set-option", "-p", "-t", self.pane, "@bar_label", "proj@main")
        self.tmux("set-option", "-p", "-t", self.pane, "@bar_label_path", str(self.root))
        self.assertIn(": proj@main ", self.text(self.pills()[0]))
        self.tmux("set-option", "-p", "-t", self.pane, "@bar_label_path", "/elsewhere")
        self.assertIn(f": {self.root.name} ", self.text(self.pills()[0]))
        # A new tab has no label of its own yet; the session's, for the same directory, stands in.
        self.tmux("set-option", "-t", "s", "@bar_session_label", "proj@topic")
        self.tmux("set-option", "-t", "s", "@bar_session_path", str(self.root))
        self.assertIn(": proj@topic ", self.text(self.pills()[0]))


class LabelTests(unittest.TestCase):
    """bar.py labels keeps each tab's repo@branch label where the tab formats read it, writing only changes."""

    LABELS = {"/a": "a@main", "/b": "b@main"}

    @staticmethod
    def row(active, pane, path, own=("", ""), session=("", "")):
        return bar.SEP.join([active, pane, path, *own, *session])

    def updates(self, *rows):
        return bar.label_updates("\n".join(rows), label_of=self.LABELS.__getitem__)

    def test_the_session_labels_the_current_tab_and_each_other_tab_gets_its_own(self):
        self.assertEqual(self.updates(self.row("1", "%1", "/a"), self.row("0", "%2", "/b")), [
            ["set-option", "-t", "%1", "@bar_session_label", "a@main"],
            ["set-option", "-t", "%1", "@bar_session_path", "/a"],
            ["set-option", "-p", "-t", "%2", "@bar_label", "b@main"],
            ["set-option", "-p", "-t", "%2", "@bar_label_path", "/b"]])

    def test_current_labels_write_nothing(self):
        session = ("/a", "a@main")
        self.assertEqual(self.updates(self.row("1", "%1", "/a", session=session),
                                      self.row("0", "%3", "/a", session=session),
                                      self.row("0", "%2", "/b", ("/b", "b@main"), session)), [])

    def test_a_branch_switch_relabels_the_tab(self):
        self.assertEqual(self.updates(self.row("0", "%2", "/b", ("/b", "b@old"))), [
            ["set-option", "-p", "-t", "%2", "@bar_label", "b@main"],
            ["set-option", "-p", "-t", "%2", "@bar_label_path", "/b"]])

    def test_a_tab_the_session_labelled_keeps_its_label_when_you_leave_it(self):
        session = ("/a", "a@main")
        self.assertEqual(self.updates(self.row("0", "%1", "/a", session=session),
                                      self.row("1", "%2", "/b", ("/b", "b@main"), session)), [
            ["set-option", "-t", "%2", "@bar_session_label", "b@main"],
            ["set-option", "-t", "%2", "@bar_session_path", "/b"],
            ["set-option", "-p", "-t", "%1", "@bar_label", "a@main"],
            ["set-option", "-p", "-t", "%1", "@bar_label_path", "/a"]])

    def test_a_row_split_by_a_newline_in_its_path_is_skipped(self):
        self.assertEqual(self.updates(bar.SEP.join(["0", "%2", "/x"]), "y" + bar.SEP * 4), [])

    def test_a_path_that_ran_out_of_time_keeps_its_label_and_the_current_tab_goes_first(self):
        asked = []

        def label_of(path):
            asked.append(path)
            return None if path == "/b" else self.LABELS[path]
        updates = bar.label_updates("\n".join([self.row("0", "%2", "/b", ("/b", "b@old")),
                                               self.row("1", "%1", "/a")]), label_of)
        self.assertEqual(asked, ["/a", "/b"])
        self.assertEqual(updates, [["set-option", "-t", "%1", "@bar_session_label", "a@main"],
                                   ["set-option", "-t", "%1", "@bar_session_path", "/a"]])


class RepoLabelTests(unittest.TestCase):
    """project_label reads .git itself; git runs only for a layout it cannot read."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.repo = self.root / "proj"
        subprocess.run(["git", "init", "-qb", "topic", str(self.repo)], check=True)
        (self.repo / "sub").mkdir()

    def label(self, path):
        return project_label.repo_label(path, time.monotonic() + 5)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

    def test_branch_from_a_subdirectory_and_the_folder_outside_a_repo(self):
        self.assertEqual(self.label(self.repo / "sub"), "proj@topic")
        self.assertEqual(self.label(self.root), self.root.name)

    def test_detached_head_and_a_linked_worktree_match_git(self):
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        self.git("worktree", "add", "-qb", "side", str(self.root / "wt"))
        self.assertEqual(self.label(self.root / "wt"), "wt@side")
        self.git("checkout", "-q", "--detach")
        short = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "--short=7", "HEAD"],
                               capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(self.label(self.repo), f"proj@{short}")

    def test_an_unreadable_head_falls_back_to_git_and_a_spent_budget_raises(self):
        (self.repo / ".git" / "HEAD").write_text("ref: refs/heads/.invalid\n")
        self.assertIsNone(project_label.head_label(self.repo))
        with self.assertRaises(subprocess.TimeoutExpired):
            project_label.repo_label(self.repo, time.monotonic() - 1)


@unittest.skipUnless(TMUX, "tmux is required")
class BarFormatTests(unittest.TestCase):
    """The right side and the pane label, expanded on a private server; the golden file holds the
    exact styles, so a change to a segment's shape shows up as a diff (UPDATE_GOLDEN=1 rewrites it)."""

    GOLDEN = WEZ / "tests" / "golden" / "bar.txt"

    def setUp(self):
        self.server = f"wezterm-bar-{os.getpid()}"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = {k: v for k, v in os.environ.items() if k != "TMUX"} | {"XDG_STATE_HOME": tmp.name}
        self.addCleanup(lambda: self.tmux("kill-server"))
        self.pane = self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-P", "-F", "#{pane_id}",
                              "-s", "s", "-c", tmp.name, "cat").strip()
        self.tmux("rename-window", "-t", self.pane, "one")
        self.other = self.tmux("split-window", "-d", "-P", "-F", "#{pane_id}", "-t", self.pane, "cat").strip()
        self.tmux("new-window", "-d", "-t", "s:", "-n", "two", "cat")

    def tmux(self, *args):
        return subprocess.run([TMUX, "-L", self.server, *args], env=self.env, capture_output=True,
                              text=True, timeout=10).stdout

    def show(self, fmt, target=None):
        return self.tmux("display-message", "-p", "-t", target or self.pane, fmt).rstrip("\n")

    def border(self, pane):
        return self.show("#{E:pane-border-format}", pane)

    def test_the_active_pane_label_is_a_segment_and_the_others_stay_plain(self):
        self.assertEqual(TabFormatTests.text(self.border(self.pane)), "\ue0b6 1 cat \ue0b4")
        self.assertEqual(TabFormatTests.text(self.border(self.other)), " 2 cat ")

    def test_badges_count_the_session_and_the_clock_shows_only_when_calm(self):
        self.assertRegex(self.show("#{E:status-right}"), r"\d\d:\d\d $")
        self.tmux("set-option", "-p", "-t", self.pane, "@bootstrap_agent", "waiting")
        self.tmux("set-option", "-p", "-t", self.other, "@bootstrap_agent", "waiting")
        right = TabFormatTests.text(self.show("#{E:status-right}"))
        self.assertEqual(right, "\ue0b6 2 waiting \ue0b4 ")

    def test_golden_expansions(self):
        self.tmux("set-option", "-p", "-t", self.pane, "@bootstrap_agent", "waiting")
        self.tmux("set-option", "-p", "-t", self.other, "@bootstrap_agent", "done")
        self.tmux("new-window", "-d", "-t", "s:", "-n", "three", "cat")
        self.tmux("set-option", "-p", "-t", "s:3", "@bootstrap_agent", "error")
        self.tmux("set-window-option", "-t", self.pane, "synchronize-panes", "on")
        lines = []
        for style in ("rounded", "slanted", "square"):
            self.tmux("set-option", "-g", "@bar_style", style)
            lines += [f"[{style}] tabs", *self.show(TABS).split("#[default]")[:-1],
                      f"[{style}] right", self.show("#{E:status-right}"),
                      f"[{style}] border active", self.border(self.pane),
                      f"[{style}] border inactive", self.border(self.other)]
        got = "\n".join(lines) + "\n"
        if os.environ.get("UPDATE_GOLDEN"):
            self.GOLDEN.write_text(got, encoding="utf-8")
        self.assertEqual(got, self.GOLDEN.read_text(encoding="utf-8"))


@unittest.skipUnless(TMUX, "tmux is required")
class OverflowTests(unittest.TestCase):
    """More tabs than fit: tmux scrolls the window list to the current tab and marks the rest."""

    def test_the_current_tab_stays_in_view(self):
        server = f"wezterm-overflow-{os.getpid()}"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = {k: v for k, v in os.environ.items() if k != "TMUX"} | {"XDG_STATE_HOME": tmp.name,
                                                                     "TERM": "xterm-256color"}

        def tmux(*args):
            return subprocess.run([TMUX, "-L", server, *args], env=env, capture_output=True, text=True,
                                  timeout=10).stdout
        self.addCleanup(lambda: tmux("kill-server"))
        tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "s", "-c", tmp.name, "cat")
        for _ in range(12):
            tmux("new-window", "-d", "-t", "s:", "-c", tmp.name, "cat")
        for index in range(1, 14):
            tmux("rename-window", "-t", f"s:{index}", f"tab{index:02d}")
        tmux("select-window", "-t", "s:11")
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 20, 100, 0, 0))
        client = subprocess.Popen([TMUX, "-L", server, "attach", "-t", "s"], env=env, stdin=slave,
                                  stdout=slave, stderr=slave, start_new_session=True)
        os.close(slave)
        self.addCleanup(client.wait, 10)
        self.addCleanup(client.kill)
        os.set_blocking(master, False)
        out, deadline = b"", time.monotonic() + 5
        while time.monotonic() < deadline and not (b"tab11" in out and b"<" in out):
            try:
                out += os.read(master, 65536)
            except BlockingIOError:
                time.sleep(0.05)
        self.assertIn(b"tab11", out, "the current tab scrolled out of view")
        self.assertNotIn(b"tab01", out)
        self.assertIn(b"<", out, "no marker for the tabs hidden on the left")


class _PtyWindow:
    """A child on a pty: writes go to the master, output is kept for OSC 52 checks."""

    def __init__(self, proc, master):
        self.proc = proc
        self.master = master
        self.output = bytearray()
        self.stdin = os.fdopen(os.dup(master), "wb", buffering=0)
        self.reader = threading.Thread(target=self.drain, daemon=True)
        self.reader.start()

    def drain(self):
        while True:
            try:
                data = os.read(self.master, 65536)
            except OSError:
                return
            if not data:
                return
            self.output += data

    def poll(self):
        return self.proc.poll()

    def terminate(self):
        self.proc.terminate()

    def kill(self):
        self.proc.kill()

    def wait(self, timeout=None):
        code = self.proc.wait(timeout)
        self.reader.join(5)
        return code

    def close(self):
        if not self.stdin.closed:
            self.stdin.close()
        try:
            os.close(self.master)
        except OSError:
            pass
        self.reader.join(5)


@unittest.skipUnless(TMUX, "tmux is required")
class SessionTests(unittest.TestCase):
    """attach.sh against a private server: cold start, detach on close, reattach, prune."""

    def setUp(self):
        self.server = f"wezterm-test-{os.getpid()}"
        # WezTerm's default TERM. Agent shells often have none, and the tmux client then won't attach.
        self.env = dict(os.environ, TERM="xterm-256color", WEZTERM_TMUX_SERVER=self.server, WEZTERM_TMUX_BIN=TMUX,
                        BOOTSTRAP_WSL=str(WEZ.parent / "herdr"))
        self.env.pop("TMUX", None)
        self.addCleanup(lambda: self.tmux("kill-server"))

    def tmux(self, *args):
        return subprocess.run([TMUX, "-L", self.server, *args], capture_output=True, text=True).stdout

    def window(self, seconds):
        """A WezTerm window for `seconds`: attach.sh on a pty, output kept for OSC 52."""
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
        proc = subprocess.Popen(
            ["perl", "-e", f"alarm {seconds}; exec @ARGV", "bash", str(TMUX_DIR / "attach.sh")],
            env=self.env, stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        window = _PtyWindow(proc, master)
        self.addCleanup(self.reap, window)
        return window

    @staticmethod
    def reap(window):
        if window.poll() is None:
            window.kill()
        window.wait(10)
        window.close()

    def sessions(self):
        return [line.split() for line in self.tmux("list-sessions", "-F", "#{session_id} #{session_attached}").splitlines()]

    def wait(self, cond, what):
        for _ in range(50):
            if cond():
                return
            time.sleep(0.1)
        self.fail(what)

    def stop_server(self, home):
        """Kill the server, then wait until it stops answering and the home tree stops changing.

        kill-server only asks; the server and its panes can still write into the test home
        while they shut down, so removing it at once races the writes (Directory not empty).
        The socket file alone is no signal: it stays behind, stale, after a kill with a
        client attached, so the settled condition is the server not answering commands.
        """
        self.tmux("kill-server")
        seen: dict[str, dict[str, tuple[int, int]]] = {}

        def settled():
            answering = subprocess.run([TMUX, "-L", self.server, "list-sessions"],
                                       capture_output=True, text=True, timeout=10)
            if answering.returncode == 0:
                return False
            try:
                now = {}
                for path in sorted(home.rglob("*")):  # scan-ok: walk the throwaway test home for post-kill writes
                    if path.is_file():
                        info = path.stat()
                        now[str(path)] = (info.st_size, info.st_mtime_ns)
            except OSError:
                return False
            if seen.get("now") != now:
                seen["now"] = now
                return False
            return True

        self.wait(settled, "tmux server still writing into the test home after kill-server")

    def test_cold_start_close_and_reopen_keep_one_session(self):
        first = self.window(30)
        # One sessions() per poll: a second call can find the list emptied and raise IndexError.
        self.wait(lambda: (s := self.sessions()) and s[0][1] == "1", "no session on cold start")
        self.assertEqual(self.tmux("show-options", "-gv", "status-position").strip(), "top")
        session = self.sessions()[0][0]
        # Close it now: waiting out the alarm, which only bounds a hung window, cost 3 s a run.
        first.terminate()
        first.wait(10)
        self.wait(lambda: (s := self.sessions()) and s[0][1] == "0", "closing did not detach")
        self.window(3)
        self.wait(lambda: (s := self.sessions()) and s[0][1] == "1", "reopen did not attach")
        self.assertEqual([s[0] for s in self.sessions()], [session])

    def test_user_programs_are_available_after_cold_start_and_stale_server_reattach(self):
        with ExitStack() as cleanup:
            home = Path(cleanup.enter_context(tempfile.TemporaryDirectory()))
            cleanup.callback(self.stop_server, home)
            bindir = home / ".local/bin"
            bindir.mkdir(parents=True)
            program = bindir / "user-agent"
            program.write_text('#!/bin/sh\nprintf launched > "$1"\n')
            program.chmod(0o755)
            minimal = "/usr/bin:/bin:/usr/sbin:/sbin"
            self.env.update(HOME=str(home), PATH=minimal, PYTHONDONTWRITEBYTECODE="1")
            first = self.window(30)
            self.wait(lambda: (s := self.sessions()) and s[0][1] == "1", "no cold attach")
            session = self.sessions()[0][0]
            self.tmux("new-window", "-d", "-t", session, "sleep 60")
            for phase in ("cold", "reattached"):
                with self.subTest(phase=phase):
                    marker = home / phase
                    self.tmux("run-shell", "user-agent " + shlex.quote(str(marker)))
                    self.assertTrue(marker.exists(), f"{phase}: tmux cannot launch a user-installed program")
                if phase == "cold":
                    first.terminate()
                    first.wait(10)
                    self.wait(lambda: self.sessions() == [[session, "0"]], "close did not detach")
                    self.tmux("set-environment", "-g", "PATH", minimal)
                    self.window(30)
                    self.wait(lambda: self.sessions() == [[session, "1"]], "did not reattach the existing server")

    def test_move_to_window_works_from_a_session_the_workspace_picker_made(self):
        self.env["WEZTERM_UNIX_SOCKET"] = "/gui.sock"
        self.window(5)
        self.wait(lambda: any(s[1] == "1" for s in self.sessions()), "no attach")
        # herdr/workspace.py makes its sessions with new-session -d, never through attach.sh.
        pane = self.tmux("new-session", "-d", "-P", "-F", "#{pane_id}", "-s", "picked", "sleep 300").strip()
        socket = self.tmux("display-message", "-p", "#{socket_path}").strip()
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "wezterm.log"
            fake = Path(tmp) / "wezterm"
            fake.write_text(f'#!/bin/sh\necho "$WEZTERM_UNIX_SOCKET $*" >> {shlex.quote(str(log))}\n')
            fake.chmod(0o755)
            env = dict(self.env, PATH=f"{tmp}{os.pathsep}{self.env['PATH']}")
            subprocess.run(["bash", str(TMUX_DIR / "move-to-window.sh"), socket, pane], env=env, check=True, timeout=10)
            self.assertIn("/gui.sock cli spawn --new-window", log.read_text() if log.exists() else "")
        self.assertNotIn(pane, self.tmux("list-panes", "-t", "picked", "-F", "#{pane_id}"))

    def test_idle_home_tabs_are_pruned_and_busy_ones_kept(self):
        self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "old", "-c", os.environ["HOME"])
        self.tmux("new-window", "-t", "old:", "-c", "/tmp", "sleep 300")
        # attach.sh prunes once, before it attaches, and only a tab whose shell already sits idle in $HOME: under load
        # the home tab's shell may still be starting when the window opens, and is then rightly kept.
        def settled():
            listed = self.tmux("list-panes", "-a", "-F", "#{pane_current_command}\t#{pane_current_path}")
            panes = [line.split("\t") for line in listed.splitlines()]
            idle = [cmd for cmd, path in panes if re.fullmatch(r"-?(zsh|bash|sh|fish)", cmd) and path == os.environ["HOME"]]
            return len(idle) == 1 and "sleep" in [cmd for cmd, _ in panes]
        self.wait(settled, "no idle home shell beside the busy pane")
        self.window(3)
        self.wait(lambda: any(s[1] == "1" for s in self.sessions()), "no attach")
        commands = self.tmux("list-panes", "-a", "-F", "#{pane_current_command}").split()
        self.assertIn("sleep", commands)
        self.assertEqual(len(commands), 1, commands)

    def test_the_tab_bar_draws_a_pane_title_as_text_and_labels_the_tab_from_git(self):
        # Any program can set its pane title (OSC 2); the bar must never run it. tmux turns a # in it
        # into _, and select-pane -T expands its argument as a format, so the program sets it here.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(os.path.realpath(tmp))
            marker, repo = root / "marker", root / "proj"
            subprocess.run(["git", "init", "-qb", "topic", str(repo)], check=True)
            title = 'x$(touch "$MARKER")`touch "$MARKER"`'
            program = f"printf '\\033]2;%s\\033\\\\' {shlex.quote(title)}; exec sleep 300"
            self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "t", "-c", str(repo), program)
            self.tmux("set-environment", "-g", "MARKER", str(marker))
            self.wait(lambda: self.tmux("display-message", "-p", "-t", "t", "#{pane_title}").strip() == title,
                      "the program did not set its title")
            self.window(10)
            self.wait(lambda: any(s[1] == "1" for s in self.sessions()), "no attach")
            self.wait(lambda: self.tmux("display-message", "-p", "-t", "t", "#{@bar_session_label}").strip()
                      == "proj@topic", "bar.py labels did not label the tab")
            self.assertIn(": x$(touch", self.tmux("display-message", "-p", "-t", "t", TABS))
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

    def test_prefix_aliases_and_quick_select_key_reach_their_helpers(self):
        # A key binding does not expand formats in send-keys arguments, so a literal
        # "#{client_name}" or "#{prefix}" there silently matches no client and no key.
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("select-pane.py", "quick-select.py"):
                Path(tmp, name).write_text(f"import pathlib, sys\npathlib.Path({tmp!r}, {name!r} + '.ran').touch()\n")
            self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "a", "-c", "/tmp")
            self.tmux("set-environment", "-g", "BOOTSTRAP_WSL", tmp)
            self.window(5)
            self.wait(lambda: any(s[1] == "1" for s in self.sessions()), "no attach")
            client = self.tmux("list-clients", "-F", "#{client_name}").split()[0]
            prefix = self.tmux("show-options", "-gv", "prefix").strip()
            self.tmux("send-keys", "-K", "-c", client, prefix, "j")
            self.wait(lambda: Path(tmp, "select-pane.py.ran").exists(), "prefix j did not reach select pane")
            self.tmux("send-keys", "-K", "-c", client, "User32")
            self.wait(lambda: Path(tmp, "quick-select.py.ran").exists(), "Ctrl+Shift+Space did not reach quick select")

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
        # The middle of the third pill on row 1, in the columns tmux draws: SGR press then release.
        first = self.tmux("display-message", "-p", "-t", "m", TABS).split("#[default]")[0]
        pill = len(re.sub(r"#\[[^\]]*\]", "", first))
        column = 2 * pill + pill // 2
        click = f"\x1b[<0;{column};1M\x1b[<0;{column};1m".encode()

        def clicked():
            # The client may not have drawn the bar yet, so keep clicking until it has.
            proc.stdin.write(click)
            proc.stdin.flush()
            time.sleep(0.2)
            return self.tmux("display-message", "-p", "-c", client, "#{window_index}").strip() == "3"
        self.wait(clicked, "clicking the third tab did not select it")

    def test_a_click_in_a_pane_keeps_the_clipboard_and_a_drag_copies(self):
        # A click with a jitter enters copy mode with nothing selected; copying that sent an empty
        # OSC 52 and wiped the Mac clipboard after every focus click.
        self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "k", "-c", "/tmp",
                  "printf 'hello world\\n'; exec sleep 300")
        proc = self.window(30)
        self.wait(lambda: any(s[1] == "1" for s in self.sessions()), "no attach")
        # pane_top counts from below the top status line, and SGR rows count from 1.
        row = int(self.tmux("display-message", "-p", "-t", "k", "#{pane_top}")) + 2

        # Press, a drag that stays on the cell, release: a click with a small jitter. Then a
        # drag over "hello". Each OSC 52 is one clipboard write; only the drag may make one.
        for code, column, end in [(0, 5, "M"), (32, 5, "M"), (0, 5, "m"),
                                  (0, 1, "M"), (32, 3, "M"), (32, 6, "M"), (0, 6, "m")]:
            proc.stdin.write(f"\x1b[<{code};{column};{row}{end}".encode())
            proc.stdin.flush()
            time.sleep(0.15)
        self.wait(lambda: "hello" in self.tmux("show-buffer"), "a drag over 'hello' did not copy it")
        self.tmux("kill-server")
        proc.wait(10)
        writes = re.findall(rb"\x1b\]52;[^;]*;([^\x07\x1b]*)", bytes(proc.output))
        self.assertEqual(writes, [b"aGVsbG8="], "a click wrote the clipboard")

    def test_option_click_on_the_cursor_row_sends_arrows_to_the_clicked_cell(self):
        # The program never echoes, so its cursor stays on "l" (x=11) and every click measures from it.
        # It runs in the inactive right pane, so the click must use pane-relative cells and focus it.
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "keys"
            program = f"printf 'prompt> hello world\\033[8D'; stty raw -echo; exec cat > {shlex.quote(str(log))}"
            self.tmux("-f", str(TMUX_DIR / "tmux.conf"), "new-session", "-d", "-s", "o", "-c", "/tmp", "sleep 300")
            pane = self.tmux("split-window", "-h", "-d", "-P", "-F", "#{pane_id}", "-t", "o:", program).strip()
            proc = self.window(30)
            self.wait(lambda: any(s[1] == "1" for s in self.sessions()), "no attach")
            self.wait(lambda: self.tmux("display-message", "-p", "-t", pane, "#{cursor_x}").strip() == "11"
                      and log.exists(), "the program did not start")
            left, top = map(int, self.tmux("display-message", "-p", "-t", pane, "#{pane_left} #{pane_top}").split())
            row = top + 2

            def alt_click(x, y):
                # SGR button 8 is Meta: the left button with Option (Alt off the Mac) held.
                for end in "Mm":
                    proc.stdin.write(f"\x1b[<8;{left + x + 1};{row + y}{end}".encode())
                    proc.stdin.flush()
                    time.sleep(0.15)

            alt_click(14, 1)  # another row: refused, so nothing may arrive
            alt_click(14, 0)
            alt_click(8, 0)
            expected = b"\x1b[C" * 3 + b"\x1b[D" * 3
            self.wait(lambda: len(log.read_bytes()) >= len(expected), "the clicks sent too few arrows")
            self.assertEqual(log.read_bytes(), expected)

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

            def agent_started():
                # The argv read fails with EIO while the process is mid-exec; that is
                # "not started yet" for this wait, not a reason to error out of it.
                try:
                    return procinfo.argv(pid)[:1] == ["claude"]
                except OSError:
                    return False
            self.wait(agent_started, "agent did not start")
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
            # One select can land before focus settles and fire no pane-focus-in at all, so
            # re-drive one focus change per poll, checking the hook file before the next:
            # toggling back inside the same poll would overwrite the file being waited for.
            up = [True]

            def hook_seen():
                if seen.exists() and seen.read_text() == str(evil):
                    return True
                self.tmux("select-pane", "-t", "q:", "-U" if up[0] else "-D")
                up[0] = not up[0]
                return False
            self.wait(hook_seen, "focus hook did not get the directory")
            self.assertFalse(marker.exists(), "a directory name ran as a command")


if __name__ == "__main__":
    unittest.main()
