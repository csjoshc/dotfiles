"""The Herdr app frontend: the helper behind its mod, the keys it binds and the setup that installs it.

The helper drives the window and the core through two CLIs, so the tests hand it a fake of both and
check what it asks for; `herdr-app check` loads the real mod only where the app is installed.
"""
import copy
import importlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MOD = ROOT / "herdr-app/mods/dotfiles"  # link-ok: the suite of that folder
KEYS = json.loads((ROOT / "herdr-app/keys.json").read_text(encoding="utf-8"))  # link-ok: the suite of that folder
APP = shutil.which("herdr-app")
# Behaviors of the binding reference the app cannot do yet; a chord the others bind stays unbound here.
GAPS = {
    "pane.broadcast": "no synchronize-panes command, and a mod cannot see keys typed into a terminal",
    "selection.copy_mode": "selection commands exist (terminal.select, terminal.adjust_selection) but no key mode",
    "selection.quick_select": "not built: a list of the paths, hashes and URLs on screen, as Rex has",
}
# Behaviors WezTerm inherits from its defaults, which the reference lists without a chord.
INHERITED = {
    "clipboard.copy_paste": ("cmd-c", "cmd-v"),
    "font.size": ("cmd-=", "cmd--", "cmd-0"),
    "help.command_palette": ("ctrl-shift-p",),
    "window.new": ("cmd-n",),
}
WEZTERM_KEYS = {"DownArrow": "down", "UpArrow": "up", "LeftArrow": "left", "RightArrow": "right",
                "Backspace": "backspace", "Enter": "enter"}
WEZTERM_MODS = {"CMD": "cmd", "SHIFT": "shift", "OPT": "alt", "CTRL": "ctrl"}


@pytest.fixture
def commands(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "wsl"))
    return importlib.import_module("herdr_app_commands")


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "utils/tools"))
    return importlib.import_module("herdr_app_setup")


# contract: wsl/herdr_app_commands.py, Tools. app() answers what `herdr-app do` prints (`herdr-app commands`
# lists each command and its arguments), hc() what `hc --json` prints, and rpc() the core's API (`hc schema`).
# contract-version: herdr-app 0.1.16 and herdr-core 0.1.21; the answers below were read from the live app, not recorded.
class Window:
    """What the helper is given in place of the two CLIs: every call is kept, and each answers from a table."""

    def __init__(self, commands, terminals=None, tree=None, refuse=()):
        self.commands, self.env, self.calls, self.refuse = commands, {"PATH": "/usr/bin"}, [], set(refuse)
        self.terminals = terminals or {}
        self.tree = tree or {"id": "tab", "type": "row", "children": [{"id": "p1", "type": "block", "content": {"terminal": "t1"}}]}
        self.version, self.made, self.shown = 7, 1, {"t1": "p1"}
        self.names: dict[str, str] = {}
        self.app_writes_first = False  # the next doc.set loses to a write of the app's

    def app(self, command, **arguments):
        self.calls.append((command, arguments))
        if command in self.refuse:
            raise self.commands.ToolError(f"{command}: refused")
        if command == "terminal.open":
            self.made += 1
            self.shown[f"t{self.made}"] = f"p{self.made}"
            return {"pane": f"p{self.made}", "terminal": f"t{self.made}"}
        if command == "terminal.park":
            self.shown.pop(arguments["terminal"], None)
        if command == "terminal.keep":
            self.shown[arguments["terminal"]] = "kept"
            return {"pending": True, "tab": "tb-new", "pane": "kept"}
        if command == "pane.close":
            self.shown = {terminal: pane for terminal, pane in self.shown.items() if pane != arguments["pane"]}
        return {"ok": True}

    def spaces(self):
        shown = [{"terminal": terminal, "pane": pane} for terminal, pane in self.shown.items()]
        return [{"id": "sp", "tabs": [{"id": "tab", "terminals": shown}]}]

    def hc(self, *arguments):
        self.calls.append(("hc", arguments))
        if arguments[0] == "get":
            return self.terminals[arguments[1]]
        if arguments[0] == "ls":
            return {"terminals": [{"address": terminal, "agent": name} for terminal, name in self.names.items()]}
        if arguments[0] == "label":
            self.shown[arguments[1]] = "adopted"
        return None

    def read(self, terminal, lines):
        self.calls.append(("read", (terminal, lines)))
        return b"history\n"

    def rpc(self, method, **params):
        self.calls.append((method, params))
        if method == "doc.get":
            return {"version": self.version, "value": {"spaces": [{"tabs": [{"id": "tab", "root": copy.deepcopy(self.tree)}]}]}}
        if self.app_writes_first:
            self.app_writes_first, self.version = False, self.version + 1
        if params["version"] != self.version:
            raise self.commands.ToolError("doc.set: version mismatch")
        self.tree, self.version = params["value"]["spaces"][0]["tabs"][0]["root"], self.version + 1
        return {"version": self.version}

    def did(self, command):
        return [arguments for name, arguments in self.calls if name == command]


def terminal(pid=70, cols=160, rows=44, cwd="/repo"):
    return {"cols": cols, "rows": rows, "foreground": {"pid": pid, "cwd": cwd, "name": "claude"}}


def block(pane, weight=None):
    node = {"id": pane, "type": "block", "content": {"terminal": pane}}
    return {**node, "size": {"weight": weight}} if weight is not None else node


def shares(node):
    return [round(child.get("size", {}).get("weight", 1.0), 3) for child in node["children"]]


@pytest.mark.pure
@pytest.mark.parametrize(("size", "expected"), [
    ((160, 44), (2, 2)), ((113, 36), (1, 1)), ((280, 83), (3, 2)), ((700, 90), (4, 2)), ((80, 50), (1, 2)),
])
def test_the_fan_out_grid_is_the_one_every_terminal_uses(commands, size, expected):
    assert commands.grid(*size) == expected


@pytest.mark.pure
def test_a_shell_clones_as_a_plain_split_and_a_program_into_its_lease(commands, monkeypatch):
    window = Window(commands, {"t1": terminal()})
    swept = []
    monkeypatch.setattr(commands.leases, "sweep_later", lambda env, cwd: swept.append(cwd))
    monkeypatch.setattr(commands.shared, "plan", lambda pid, env: {"cwd": "/repo"})
    assert commands.clone(window, "t1", "right") == {}
    assert window.did("terminal.open") == [{"place": "right", "folder": "/repo"}]
    assert swept == []
    program = {"cwd": "/pool/3", "command": ["zsh", "-ic", "claude; exec zsh"], "receipt": {"lease": "/pool/3"}}
    monkeypatch.setattr(commands.shared, "plan", lambda pid, env: program)
    assert commands.clone(window, "t1", "down") == {}
    assert window.did("terminal.open")[-1] == {"place": "down", "folder": "/pool/3", "argv": program["command"]}
    assert swept == ["/pool/3"]


@pytest.mark.pure
def test_a_refused_open_returns_the_lease_and_a_refused_lease_says_why(commands, monkeypatch):
    returned = []
    monkeypatch.setattr(commands.leases, "rollback", lambda receipt, env: returned.append(receipt))
    monkeypatch.setattr(commands.leases, "sweep_later", lambda env, cwd: None)
    receipt = {"lease": "/pool/3"}
    monkeypatch.setattr(commands.shared, "plan", lambda pid, env: {"cwd": "/pool/3", "command": ["claude"], "receipt": receipt})
    with pytest.raises(commands.ToolError):
        commands.clone(Window(commands, {"t1": terminal()}, refuse={"terminal.open"}), "t1", "right")
    assert returned == [receipt]
    notice = "clone: no worktree, opened a shell: the pool is full"
    monkeypatch.setattr(commands.shared, "plan", lambda pid, env: {"cwd": "/repo", "command": ["zsh"], "notice": notice})
    assert commands.clone(Window(commands, {"t1": terminal()}), "t1", "right") == {"notice": notice}


@pytest.mark.pure
def test_fan_out_fills_the_pane_with_an_even_grid_and_gives_the_focus_back(commands, monkeypatch):
    # 280x83 cells hold 3 columns of 2: three columns cannot come from halving, so the document levels them.
    window = Window(commands, {"t1": terminal(cols=280, rows=83)})
    swept = []
    monkeypatch.setattr(commands.leases, "sweep_later", lambda env, cwd: swept.append(cwd))
    monkeypatch.setattr(commands.shared, "plan", lambda pid, env: {"cwd": "/repo"})
    # The app flattens splits in one direction: the fake's tree is what three right splits leave behind.
    window.tree = {"id": "tab", "type": "row", "children": [block("p1", .5), block("p3", .25), block("p2", .25)]}
    assert commands.fan_out(window, "t1", "p1") == {}
    opened = window.did("terminal.open")
    assert [made["place"] for made in opened] == ["right", "right", "down", "down", "down"]
    # The widest pane splits next: the origin, then its first half again (the new pane holds the other half).
    assert [focus["pane"] for focus in window.did("pane.focus")] == ["p1", "p1", "p1", "p3", "p2", "p1"]
    assert shares(window.tree) == [.333, .333, .333]
    assert swept == []


@pytest.mark.pure
def test_a_fan_out_that_fails_keeps_what_it_started_and_says_so(commands, monkeypatch):
    window = Window(commands, {"t1": terminal(cols=160, rows=44)})
    plans = iter([{"cwd": "/pool/1", "command": ["claude"], "receipt": {"lease": "/pool/1"}}])

    def plan(pid, env):
        try:
            return next(plans)
        except StopIteration:
            raise ValueError("the pool is full") from None

    swept = []
    monkeypatch.setattr(commands.shared, "plan", plan)
    monkeypatch.setattr(commands.leases, "sweep_later", lambda env, cwd: swept.append(cwd))
    answer = commands.fan_out(window, "t1", "p1")
    assert answer == {"notice": "fan-out stopped; created panes retained: the pool is full"}
    assert len(window.did("terminal.open")) == 1 and not window.did("pane.close")
    assert swept == ["/pool/1"]


@pytest.mark.pure
def test_a_terminal_too_small_for_a_grid_is_left_alone(commands):
    window = Window(commands, {"t1": terminal(cols=113, rows=36)})
    assert commands.fan_out(window, "t1", "p1") == {}
    assert not window.did("terminal.open")


@pytest.mark.pure
def test_levelling_shares_what_the_group_holds_and_leaves_other_panes_alone(commands):
    column = {"id": "c", "type": "column", "size": {"weight": .1}, "children": [block("p2", .75), block("p4", .25)]}
    root = {"id": "tab", "type": "row", "children": [block("other", .5), block("p1", .4), column]}
    assert commands.level(root, {"p1", "p2", "p4"}) is True
    assert shares(root) == [.5, .25, .25] and shares(column) == [.5, .5]
    assert commands.level(root, {"p1", "p2", "p4"}) is False


@pytest.mark.pure
def test_a_resize_moves_the_far_divider_of_the_pane_and_the_near_one_at_the_edge(commands):
    def tree():
        left = {"id": "c", "type": "column", "size": {"weight": .5}, "children": [block("top"), block("bottom")]}
        return {"id": "tab", "type": "row", "children": [left, block("right", .5)]}

    root = tree()
    assert commands.move_divider(root, "top", "right") is True
    assert shares(root) == [.54, .46]
    root = tree()
    assert commands.move_divider(root, "right", "right") is True  # no pane beyond it: its near edge moves
    assert shares(root) == [.54, .46]
    root = tree()
    assert commands.move_divider(root, "top", "down") is True
    assert shares(root["children"][0]) == [1.14, .86] and shares(root) == [.5, .5]
    assert commands.move_divider(root, "right", "down") is False  # nothing above or below it
    root = tree()
    for _ in range(40):
        commands.move_divider(root, "top", "left")
    assert min(shares(root)) >= commands.RESIZE_FLOOR


@pytest.mark.pure
def test_a_resize_writes_the_version_it_read_and_tries_once_more_when_the_app_wrote_first(commands):
    window = Window(commands)
    window.tree = {"id": "tab", "type": "row", "children": [block("p1", .5), block("p2", .5)]}
    assert commands.resize(window, "p1", "right") == {}
    assert shares(window.tree) == [.54, .46]
    assert [params["version"] for params in window.did("doc.set")] == [7]
    window.calls.clear()
    window.app_writes_first = True
    commands.resize(window, "p1", "right")
    assert [params["version"] for params in window.did("doc.set")] == [8, 9]
    assert len(window.did("doc.get")) == 2 and shares(window.tree) == [.58, .42]
    with pytest.raises(commands.ToolError, match="in no tab"):
        commands.resize(window, "gone", "left")


@pytest.mark.pure
def test_closing_a_pane_lets_an_agent_exit_first(commands, monkeypatch):
    waits = []

    def still_running(pid, start, seconds):
        waits.append(seconds)
        return False

    monkeypatch.setattr(commands.shared, "agent", lambda pid: {"exit": "/exit", "start": "s"})
    monkeypatch.setattr(commands.shared, "wait_exit", still_running)
    window = Window(commands, {"t1": terminal()})
    assert commands.close(window, "t1", "p1") == {}
    keys = [arguments[2:] for arguments in window.did("hc") if arguments[0] == "keys"]
    # Enter goes separately, or the command arrives as one paste and is not submitted.
    assert keys == [("ctrl+c",), ("/", "e", "x", "i", "t"), ("enter",)]
    assert waits == [.3, .2, 5]
    assert window.did("pane.close") == [{"pane": "p1"}]


@pytest.mark.pure
def test_a_shell_closes_at_once_and_a_pane_that_went_with_its_agent_is_not_an_error(commands, monkeypatch):
    monkeypatch.setattr(commands.shared, "agent", lambda pid: {"exit": None, "start": "s"})
    window = Window(commands, {"t1": terminal()})
    commands.close(window, "t1", "p1")
    assert not [arguments for arguments in window.did("hc") if arguments[0] == "keys"]
    gone = Window(commands, {"t1": terminal()}, refuse={"pane.close"})
    gone.shown.clear()
    assert commands.close(gone, "t1", "p1") == {}
    still_there = Window(commands, {"t1": terminal()}, refuse={"pane.close"})
    with pytest.raises(commands.ToolError):
        commands.close(still_there, "t1", "p1")


@pytest.mark.pure
def test_a_pane_moves_to_a_tab_or_a_space_of_its_own_with_its_program_running(commands):
    window = Window(commands)
    assert commands.to_tab(window, "t1") == {}
    assert [name for name, _ in window.calls if name.startswith(("terminal.", "tab."))] == ["terminal.park", "terminal.keep", "tab.rename"]
    assert window.did("terminal.keep") == [{"terminal": "t1", "place": "tab"}]
    assert window.did("tab.rename") == [{"id": "tb-new", "name": ""}]
    window = Window(commands)
    assert commands.to_space(window, "t1") == {}
    label = next(arguments for arguments in window.did("hc") if arguments[0] == "label")
    space, tab = label[2].removeprefix("herdr.space="), label[3].removeprefix("herdr.tab=")
    assert re.fullmatch(r"sp[0-9a-f]{32}", space) and re.fullmatch(r"tb[0-9a-f]{32}", tab)
    assert window.did("space.select") == [{"id": space}]
    assert not window.did("terminal.kill") and not window.did("pane.close")


@pytest.mark.pure
def test_a_move_that_stops_after_the_pane_left_says_how_to_show_the_terminal_again(commands, monkeypatch):
    # A parked terminal runs on with no pane and no list shows it, so the error has to name the way back.
    way_back = re.escape("herdr-app do terminal.keep '{\"terminal\": \"t1\"}'")
    with pytest.raises(commands.ToolError, match="terminal.keep: refused; .*" + way_back):
        commands.to_tab(Window(commands, refuse={"terminal.keep"}), "t1")

    class NoLabel(Window):
        def hc(self, *arguments):
            if arguments[0] == "label":
                raise self.commands.ToolError("hc label: refused")
            return super().hc(*arguments)

    with pytest.raises(commands.ToolError, match="hc label: refused; .*" + way_back):
        commands.to_space(NoLabel(commands), "t1")

    class NeverAdopted(Window):
        def hc(self, *arguments):
            return None  # the label is taken and the app never shows the terminal

    monkeypatch.setattr(commands, "wait_for", lambda check, seconds=3.0: check())
    with pytest.raises(commands.ToolError, match="the new space did not appear; .*" + way_back):
        commands.to_space(NeverAdopted(commands), "t1")

    class NeverParks(Window):
        def app(self, command, **arguments):
            return {"pending": True}  # the app takes the park and the pane stays

    with pytest.raises(commands.ToolError, match="did not leave its tab in time; if it goes, .*" + way_back):
        commands.to_tab(NeverParks(commands), "t1")


@pytest.mark.pure
def test_review_opens_beside_the_pane_and_a_second_press_closes_it(commands, monkeypatch):
    monkeypatch.setattr(commands.shared, "review", lambda cwd, env: {"cwd": "/repo", "command": ["/bin/herdr-reviewr", "/repo"]})
    window = Window(commands, {"t1": terminal()})
    window.names = {"t1": "claude"}
    assert commands.review(window, "t1") == {}
    assert window.did("terminal.open") == [{"place": "right", "folder": "/repo", "argv": ["/bin/herdr-reviewr", "/repo"]}]
    window.names["t2"] = "herdr-reviewr"
    assert commands.review(window, "t1") == {}
    assert window.did("pane.close") == [{"pane": "p2"}] and len(window.did("terminal.open")) == 1
    monkeypatch.setattr(commands.shared, "review", lambda cwd, env: {})
    assert "not in a git worktree" in commands.review(Window(commands, {"t1": terminal()}), "t1")["notice"]


@pytest.mark.pure
def test_scrollback_asks_for_the_whole_history_and_says_where_it_went(commands, monkeypatch):
    saved = []

    def save(cwd, history):
        saved.append((cwd, history))
        return {"path": "/repo/.agent-local/handoff/s.txt", "copied": False}

    monkeypatch.setattr(commands.shared, "save_scrollback", save)
    window = Window(commands, {"t1": terminal()})
    answer = commands.save_scrollback(window, "t1")
    assert saved == [("/repo", b"history\n")] and window.did("read") == [("t1", commands.HISTORY)]
    assert answer == {"notice": "scrollback saved, path not copied: /repo/.agent-local/handoff/s.txt"}


@pytest.mark.pure
def test_an_unknown_mode_prints_the_usage(commands):
    with pytest.raises(ValueError, match="usage: herdr_app_commands.py"):
        commands.run(["clone", "sideways", "t1"], Window(commands))


def chord(text):
    """A keys.json chord as its modifiers and its key: cmd-shift-] and shift-cmd-] are one chord."""
    *mods, key = text.split("-") if not text.endswith("--") else [*text[:-2].split("-"), "-"]
    return frozenset(mods), key


def bound():
    return {chord(keys): action for section in KEYS.values() for keys, action in section.items()}


@pytest.mark.pure
def test_every_mod_command_a_key_names_is_one_the_mod_handles():
    source = (MOD / "main.js").read_text(encoding="utf-8")
    handled = set(re.findall(r'^  "([a-z-]+)": \(f\)', source, re.MULTILINE)) | set(re.findall(r'command === "([a-z-]+)"', source))
    named = {action.removeprefix("dotfiles.") for action in bound().values()
             if isinstance(action, str) and action.startswith("dotfiles.")}
    assert named <= handled, f"keys.json binds commands main.js does not handle: {sorted(named - handled)}"
    assert handled - named == set(), "a mod command no key reaches"


@pytest.mark.pure
def test_the_chords_of_the_binding_reference_are_bound_here_or_named_as_gaps():
    reference = json.loads((ROOT / "docs/terminal-bindings.json").read_text(encoding="utf-8"))["behaviors"]
    keys, missing, applicable = bound(), {}, 0
    for behavior in reference:
        target = behavior["targets"]["wezterm-mac"]
        if target["status"] == "not-applicable":
            continue
        applicable += 1
        wanted = [(frozenset(WEZTERM_MODS[mod] for mod in binding["mods"].split("|")), WEZTERM_KEYS.get(binding["key"], binding["key"].lower()))
                  for binding in target.get("bindings") or []]
        wanted += [chord(text) for text in INHERITED.get(behavior["id"], ())]
        unbound = [found for found in wanted if found not in keys]
        if unbound or not wanted:
            missing[behavior["id"]] = unbound
    assert set(missing) == set(GAPS), "a behavior is unbound without a reason in GAPS, or GAPS names one that is bound"
    assert (applicable - len(GAPS)) / applicable >= .8


@pytest.mark.pure
def test_the_layout_gets_the_mod_beside_the_status_block(setup):
    shipped = {"id": "root", "type": "row", "children": [{"id": "work", "type": "column", "children": [
        {"id": "main", "type": "block"}, {"id": "status", "type": "block", "size": {"px": 28}, "content": {"mod": "workspace-status"}}]}]}
    made = setup.with_mod(copy.deepcopy(shipped))
    row = made["children"][0]["children"][1]
    assert (row["id"], row["type"], row["size"]) == ("status-row", "row", {"px": 28})
    assert row["children"] == [{"id": "status", "type": "block", "content": {"mod": "workspace-status"}},
                               {"id": "dotfiles", "type": "block", "size": {"px": setup.WIDTH}, "content": {"mod": "dotfiles"}}]
    with pytest.raises(ValueError, match="no 'status' block"):
        setup.with_mod({"id": "root", "type": "row", "children": []})


@pytest.mark.pure
def test_setup_keeps_a_file_it_did_not_write_and_replaces_its_own(setup, tmp_path, capsys):
    home = tmp_path / "herdr-app"
    (home / "layouts").mkdir(parents=True)
    (home / "keys.json").write_text("the person's keys\n", encoding="utf-8")
    (home / "settings.json").write_text('{"zoom": 1.25, "telemetry": true}\n', encoding="utf-8")
    (home / "layouts/main.json").write_text(json.dumps({"id": "root", "type": "row", "children": [
        {"id": "status", "type": "block", "size": {"px": 28}}]}), encoding="utf-8")
    env = {"HERDR_APP_HOME": str(home), "XDG_STATE_HOME": str(tmp_path / "state")}
    first = setup.Setup(env, dry=False)
    first.show = lambda: None
    assert first.run() == 0
    kept = list(home.glob("keys.json.before-dotfiles-*"))
    assert [path.read_text(encoding="utf-8") for path in kept] == ["the person's keys\n"]
    settings = json.loads((home / "settings.json").read_text(encoding="utf-8"))
    assert (settings["zoom"], settings["telemetry"], settings["appearance"]) == (1.25, False, "dark")
    assert json.loads((home / "mods/dotfiles/paths.json").read_text(encoding="utf-8"))["helper"] == str(ROOT / "wsl/herdr_app_commands.py")
    assert setup.Setup(env, dry=False).check() == 0
    (home / "mods/dotfiles/main.js").write_text("// an older copy of ours\n", encoding="utf-8")
    again = setup.Setup(env, dry=False)
    again.wrote["mods/dotfiles/main.js"] = setup.digest("// an older copy of ours\n")
    again.show = lambda: None
    assert again.check() == 1
    assert again.run() == 0
    assert not list((home / "mods/dotfiles").glob("main.js.before-dotfiles-*"))
    assert "DRIFT" in capsys.readouterr().out


@pytest.mark.e2e
@pytest.mark.skipif(not APP, reason="the Herdr app is not installed")
def test_the_app_loads_the_mod():
    result = subprocess.run([str(APP), "check", str(MOD)], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.pure
def test_clone_targets_the_original_terminal_after_focus_moves(commands, monkeypatch):
    class OtherPaneFocused(Window):
        focus = "p2"
        opened_beside = None

        def app(self, command, **args):
            if command == "pane.focus":
                self.focus = args["pane"]
            if command == "terminal.open":
                self.opened_beside = self.focus
            return super().app(command, **args)

    window = OtherPaneFocused(commands, {"t1": terminal()})
    monkeypatch.setattr(commands.shared, "plan", lambda pid, env: {"cwd": "/repo"})
    commands.run(["clone", "right", "t1"], window)
    assert window.opened_beside == "p1"


@pytest.mark.pure
def test_the_picker_does_not_label_a_pane_with_its_cancel_key():
    source = (MOD / "main.js").read_text(encoding="utf-8")
    labels = re.search(r'const LETTERS = "([a-z]+)";', source)
    assert labels and "q" not in labels[1]


@pytest.fixture
def installer(setup, tmp_path, monkeypatch):
    (tmp_path / "layouts").mkdir()
    (tmp_path / "layouts/main.json").write_text('{"children":[{"id":"status"}]}', encoding="utf-8")
    monkeypatch.setattr(setup.Setup, "show", lambda self: None)
    return setup.Setup({"HERDR_APP_HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path)}, dry=False)


@pytest.mark.pure
def test_check_reports_a_layout_that_lost_the_command_mod(installer, tmp_path):
    assert installer.run() == 0
    path = tmp_path / "layouts/dotfiles.json"
    layout = json.loads(path.read_text(encoding="utf-8"))
    layout["theme"] = "custom"
    path.write_text(json.dumps(layout), encoding="utf-8")
    assert installer.check() == 0
    path.write_text('{"children":[]}', encoding="utf-8")
    assert installer.check() != 0


@pytest.mark.pure
def test_setup_keeps_foreign_settings_before_merging(installer, tmp_path):
    path = tmp_path / "settings.json"
    original = '{"font_size":18,"zoom":1.25}\n'
    path.write_text(original, encoding="utf-8")
    assert installer.run() == 0
    assert json.loads(path.read_text(encoding="utf-8"))["zoom"] == 1.25
    assert [p.read_text(encoding="utf-8") for p in tmp_path.glob("settings.json.before-dotfiles-*")] == [original]


@pytest.mark.pure
@pytest.mark.parametrize("unready", ["missing layout", "invalid settings"])
def test_setup_reports_an_incomplete_apply(installer, tmp_path, unready):
    if unready == "missing layout":
        (tmp_path / "layouts/main.json").unlink()
    else:
        (tmp_path / "settings.json").write_text("{", encoding="utf-8")
    assert installer.run() != 0


@pytest.mark.pure
def test_two_applies_in_one_second_retain_both_user_edits(installer, tmp_path):
    for edited in ("first", "second"):
        (tmp_path / "keys.json").write_text(edited, encoding="utf-8")
        assert installer.run() == 0
    backups = tmp_path.glob("keys.json.before-dotfiles-*")
    assert sorted(p.read_text(encoding="utf-8") for p in backups) == ["first", "second"]
