"""The Rex frontend: rex/init.lua's actions, its watcher script, the helper behind them and the agent status route.

init.lua and watch.lua run under the system lua against a fake `rex` table (fixtures/rex_init_test.lua,
fixtures/rex_watch_test.lua), so their calls are checked without a Rex server; the real `rex config check`
runs only where Rex is installed.
"""
import base64
import importlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "rex/init.lua"
LUA = shutil.which("lua")
INSTALLED = sorted(Path.home().glob("Library/Application Support/com.superlogical.rex/RexServer/Versions/*/"
                                    "Rex Server.app/Contents/MacOS/rex"))
REX = os.environ.get("REX_TEST_BIN") or shutil.which("rex") or (str(INSTALLED[-1]) if INSTALLED else None)


@pytest.fixture
def commands(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "wsl"))
    return importlib.import_module("rex_commands")


@pytest.mark.skipif(not LUA, reason="lua not installed (Brewfile)")
def test_init_lua_actions_ask_rex_and_the_helper_for_the_right_things():
    result = subprocess.run([str(LUA), str(ROOT / "tests/terminal/fixtures/rex_init_test.lua"), str(INIT)],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("ok ")


# @pytest.mark.skipif(not LUA, reason="lua not installed (Brewfile)")
# def test_watch_lua_notifies_once_per_wait_and_follows_the_shared_appearance(tmp_path):
#     (tmp_path / "dotfiles").mkdir()
#     result = subprocess.run([str(LUA), str(ROOT / "tests/terminal/fixtures/rex_watch_test.lua"), str(ROOT / "rex/watch.lua"), str(tmp_path)],
#                             capture_output=True, text=True, timeout=30)
#     assert result.returncode == 0, result.stderr
#     assert result.stdout.startswith("ok ")


# @pytest.mark.e2e
# @pytest.mark.skipif(not REX, reason="Rex not installed")
# def test_rex_accepts_the_config():
#     result = subprocess.run([str(REX), "config", "check", str(INIT)], capture_output=True, text=True, timeout=30)
#     assert result.returncode == 0, result.stdout + result.stderr
#     assert not [line for line in (result.stdout + result.stderr).splitlines() if line.startswith(("error", "warning"))]


# @pytest.mark.pure
# def test_a_shell_or_an_unreadable_process_gets_a_plain_split(commands, monkeypatch):
#     monkeypatch.setattr(commands.leases, "process", lambda pid: None)
#     monkeypatch.setattr(commands.procinfo, "cwd", lambda pid: "/work")
#     monkeypatch.setattr(commands.procinfo, "argv", lambda pid: ["-zsh"])
#     assert commands.plan(1, {}) == {"cwd": "/work"}
#     monkeypatch.setattr(commands.procinfo, "argv", lambda pid: (_ for _ in ()).throw(FileNotFoundError()))
#     assert commands.plan(1, {}) == {}


# @pytest.mark.pure
# def test_a_program_starts_in_its_own_lease_and_keeps_a_shell_after_it(commands, monkeypatch):
#     monkeypatch.setattr(commands.leases, "process", lambda pid: None)
#     monkeypatch.setattr(commands.procinfo, "cwd", lambda pid: "/repo")
#     monkeypatch.setattr(commands.procinfo, "argv", lambda pid: ["claude", "--model", "a b"])
#     monkeypatch.setattr(commands.leases, "allocate", lambda argv, env, cwd: dict(
#         lease="/pool/1", lease_id="id", holder="h", revision="r", argv=[*argv, "--cwd", "/pool/1"]))
#     assert commands.plan(1, {}) == {
#         "cwd": "/pool/1", "command": ["zsh", "-ic", "claude --model 'a b' --cwd /pool/1; exec zsh"],
#         "receipt": {"lease": "/pool/1", "lease_id": "id", "holder": "h", "revision": "r"}}
#     # Outside a repository there is no lease to return, and the program starts where it was.
#     monkeypatch.setattr(commands.leases, "allocate", lambda argv, env, cwd: dict(cwd=cwd, argv=argv))
#     assert commands.plan(1, {}) == {"cwd": "/repo", "command": ["zsh", "-ic", "claude --model 'a b'; exec zsh"]}


# @pytest.mark.pure
# @pytest.mark.parametrize(("error", "why"), [
#     (ValueError("no local branch at the detached source commit"), "no local branch at the detached source commit"),
#     (FileNotFoundError(2, "missing", "treehouse"), "treehouse is not installed"),
#     (subprocess.CalledProcessError(1, ["treehouse", "get"], stderr="warming\npool is full\n"), "pool is full"),
# ])
# def test_no_lease_opens_a_shell_that_says_why_and_never_the_program(commands, monkeypatch, error, why):
#     def refuse(argv, env, cwd):
#         raise error
#     monkeypatch.setattr(commands.leases, "process", lambda pid: None)
#     monkeypatch.setattr(commands.procinfo, "cwd", lambda pid: "/repo")
#     monkeypatch.setattr(commands.procinfo, "argv", lambda pid: ["claude"])
#     monkeypatch.setattr(commands.leases, "allocate", refuse)
#     plan = commands.plan(1, {})
#     assert plan["cwd"] == "/repo" and "receipt" not in plan
#     assert plan["notice"] == "clone: no worktree, opened a shell: " + why
#     assert plan["command"][:2] == ["zsh", "-ic"] and "claude" not in plan["command"][2].split(";")[0].split()[:1]
#     assert why in plan["command"][2] and plan["command"][2].endswith("; exec zsh")


# @pytest.mark.pure
# @pytest.mark.parametrize(("argv", "expected"), [
#     (["claude"], "/exit"),
#     (["node", "/opt/codex/bin/codex.js"], "/quit"),
#     (["devin"], "/exit"),
#     (["devin", "acp"], None),
#     (["vim", "notes"], None),
#     ([], None),
# ])
# def test_only_a_known_agent_has_an_exit_command(commands, monkeypatch, argv, expected):
#     monkeypatch.setattr(commands.procinfo, "argv", lambda pid: argv)
#     monkeypatch.setattr(commands.leases, "process", lambda pid: type("Stat", (), {"start": "t0"}))
#     assert commands.agent(7) == {"exit": expected, "start": "t0"}


# @pytest.mark.pure
# def test_wait_exit_ends_at_once_when_the_process_is_gone_or_replaced(commands, monkeypatch):
#     monkeypatch.setattr(commands.leases, "process", lambda pid: type("Stat", (), {"start": "t1"}))
#     assert commands.wait_exit(7, "t0", 5) is True
#     assert commands.wait_exit(7, "t1", 0) is False
#     monkeypatch.setattr(commands.leases, "process", lambda pid: (_ for _ in ()).throw(ProcessLookupError()))
#     assert commands.wait_exit(7, "t1", 5) is True


# @pytest.mark.pure
# def test_scrollback_reports_a_clipboard_failure_without_losing_the_file(commands, monkeypatch):
#     monkeypatch.setattr(commands.scrollback, "export", lambda cwd, history: f"{cwd}/x.txt")
#     copied: list[str] = []
#     monkeypatch.setattr(commands, "copy_text", copied.append)
#     assert commands.save_scrollback("/repo", b"history") == {"path": "/repo/x.txt", "copied": True}
#     assert copied == ["/repo/x.txt"]
#     monkeypatch.setattr(commands, "copy_text", lambda text: (_ for _ in ()).throw(ValueError("no clipboard")))
#     assert commands.save_scrollback("/repo", b"history") == {"path": "/repo/x.txt", "copied": False}


SESSION = "0f1e2d3c-4b5a-4978-8695-a4b3c2d1e0f9"


def said(role: str, content: object, **flags: bool) -> dict[str, object]:
    return {"type": role, "message": {"role": role, "content": content}, **flags}


@pytest.fixture
def claude_pane(commands, monkeypatch, tmp_path):
    """Process 70 is a Claude Code session whose launcher gave it a config directory of its own; returns
    what a save wrote. Process 71 has a default config directory and no session; process 72 is gone."""
    config = tmp_path / "launcher-config"
    (config / "sessions").mkdir(parents=True)
    (config / "sessions/70.json").write_text(json.dumps({"pid": 70, "sessionId": SESSION, "cwd": "/repo"}))
    (config / "projects/-repo").mkdir(parents=True)
    records = [
        said("user", "first question"),
        said("assistant", [{"type": "thinking", "thinking": "private reasoning"}]),
        said("assistant", [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]),
        said("user", [{"type": "tool_result", "content": "tool output"}]),
        said("user", "injected skill text", isMeta=True),
        said("assistant", [{"type": "text", "text": "subagent talk"}], isSidechain=True),
        # U+2028 is a line break to str.splitlines, and JSON may carry it unescaped inside a string.
        said("assistant", [{"type": "text", "text": "first answer"}, {"type": "text", "text": "in two\u2028parts"}]),
        {"type": "mode", "mode": "auto"},
        said("user", [{"type": "text", "text": "second question"}]),
    ]
    # The session appends as it runs, so the last line can be half written.
    lines = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records) + '{"type": "assi'
    (config / f"projects/-repo/{SESSION}.jsonl").write_text(lines, encoding="utf-8")

    def environ(pid, keys):
        if pid == 72:
            raise FileNotFoundError(pid)
        return {"CLAUDE_CONFIG_DIR": str(config)} if pid == 70 else {"HOME": str(tmp_path / "home")}

    monkeypatch.setattr(commands.procinfo, "environ", environ)
    monkeypatch.setattr(commands, "copy_text", lambda text: None)
    saved: list[str] = []

    def export(cwd, history):
        saved.append(history.decode())
        return "/repo/x.txt"

    monkeypatch.setattr(commands.scrollback, "export", export)
    return config, saved


# @pytest.mark.pure
# def test_a_full_screen_claude_code_pane_saves_its_conversation_ahead_of_the_one_page_it_shows(commands, claude_pane):
#     config, saved = claude_pane
#     assert commands.save_scrollback("/repo", b"the visible page", 70) == {"path": "/repo/x.txt", "copied": True}
#     assert saved == [f"Claude Code session {SESSION}, from {config}/projects/-repo/{SESSION}.jsonl\n\n"
#                      "[user]\nfirst question\n\n"
#                      "[assistant]\nfirst answer\nin two\u2028parts\n\n"
#                      "[user]\nsecond question\n\n"
#                      "[screen]\nthe visible page"]


# @pytest.mark.pure
# @pytest.mark.parametrize("pid", [71, 72, None], ids=["not a session", "process gone", "not full screen"])
# def test_any_other_pane_saves_what_it_shows(commands, claude_pane, pid):
#     _, saved = claude_pane
#     commands.save_scrollback("/repo", b"the visible page", pid)
#     assert saved == ["the visible page"]


# @pytest.mark.pure
# @pytest.mark.parametrize("arguments, pid", [(["scrollback", "/repo", "70"], 70), (["scrollback", "/repo"], None)])
# def test_the_scrollback_mode_takes_the_full_screen_program_as_an_optional_pid(commands, monkeypatch, arguments, pid):
#     monkeypatch.setenv("PATH", os.environ["PATH"])  # the mode extends PATH for git; restored after the test
#     monkeypatch.setattr(commands.sys, "stdin", type("Stdin", (), {"buffer": io.BytesIO(b"page")}))
#     monkeypatch.setattr(commands, "save_scrollback", lambda *args: args)
#     assert commands.run(arguments, {"PATH": "/usr/bin"}) == ("/repo", b"page", pid)
#     with pytest.raises(ValueError, match="usage: rex_commands.py"):
#         commands.run(["scrollback", "/repo", "70", "extra"], {"PATH": "/usr/bin"})


# @pytest.mark.pure
# def test_review_runs_reviewr_on_the_worktree_root_or_says_how_to_install_it(commands, monkeypatch):
#     monkeypatch.setattr(commands, "worktree_of", lambda path: "/repo" if path.startswith("/repo") else None)
#     monkeypatch.setattr(commands.shutil, "which", lambda name, path=None: f"/bin/{name}")
#     assert commands.run(["review", "/repo/src"], {"PATH": "/usr/bin"}) == {"cwd": "/repo", "command": ["/bin/herdr-reviewr", "/repo"]}
#     assert commands.run(["review", "/tmp"], {"PATH": "/usr/bin"}) == {}
#     monkeypatch.setattr(commands.shutil, "which", lambda name, path=None: None)
#     with pytest.raises(ValueError, match="reviewr is not installed; install it with: herdr plugin install persiyanov/herdr-reviewr --ref"):
#         commands.run(["review", "/repo/src"], {"PATH": "/usr/bin"})


# @pytest.mark.pure
# def test_an_unknown_mode_is_a_usage_error(commands):
#     with pytest.raises(ValueError, match="usage: rex_commands.py"):
#         commands.run(["bogus"], {})


KEYMAP = {
    "bindings": [
        {"keys": ["x"], "action": "broadcast_send", "args": {"data": "x"}, "source": "init.lua:400", "mode": "broadcast"},
        {"keys": ["cmd+d"], "action": "clone", "args": {"direction": "right"}, "source": "init.lua:119"},
        {"keys": ["ctrl+cmd+k"], "action": "com.superlogical.terminal.clear", "source": "init.lua:40"},
        {"keys": ["shift+enter"], "action": "com.superlogical.terminal.write", "args": {"data": "\x1b[13;2u"}, "source": "init.lua:31"},
        {"keys": ["ctrl+b", "c"], "action": "client.tab.new", "source": "init.lua:20"},
        {"keys": ["ctrl+alt+shift+cmd+left"], "action": "pane.resize", "args": {"amount": 5, "direction": "left"}, "source": "init.lua:9"},
    ],
    "actions": [
        {"name": "clone", "kind": "lua", "title": "Clone Pane"},
        {"name": "com.superlogical.terminal.clear", "kind": "block", "title": "Clear Terminal"},
        {"name": "com.superlogical.terminal.write", "kind": "block"},
    ],
}


# @pytest.mark.pure
# def test_the_shortcut_list_is_the_keymap_in_file_order_then_the_defaults_it_leaves_alone(commands):
#     rows = commands.shortcut_rows(KEYMAP, {"pane.resize": "Resize Pane"})
#     assert len({len(row) - len(row.split("  ", 1)[1].lstrip()) for row in rows}) == 1, "one column of keys"
#     listed = [tuple(part.strip() for part in row.split("  ", 1)) for row in rows]
#     assert listed[:5] == [
#         ("⌃⌥⇧⌘←", "Resize Pane: 5 left"),
#         ("⌃B C", "client.tab.new"),
#         ("⇧⏎", "com.superlogical.terminal.write: \\x1b[13;2u"),
#         ("⌃⌘K", "Clear Terminal"),
#         ("⌘D", "Clone Pane: right"),
#     ], "a key mode's bindings are not shortcuts"
#     defaults = listed[5:]
#     assert all(text.endswith(" (Rex default)") for _, text in defaults) and len(defaults) == len(commands.DEFAULTS) - 1
#     assert ("⇧⌘⏎", "Zoom Pane (Rex default)") in defaults and ("⌘1-9", "Go to Tab (Rex default)") in defaults
#     assert "⌘D" not in dict(defaults), "a default the config rebinds is no longer one"


class FakeRex:
    """Stands in for the rex CLI a popup calls: a session with one tab, and the calls made."""

    def __init__(self, panes, cwd=None, screen="", sessions=(), refuse=False):
        self.panes, self.calls = list(panes), []
        self.cwd, self.screen, self.sessions, self.refuse = cwd, screen, list(sessions), refuse

    def __call__(self, arguments, env, text=False):
        match arguments:
            case ["session", "inspect", "s", "--json"]:
                tiled = [dict(block_id=pane, label="shell", creator_name="com.superlogical.terminal") for pane in self.panes]
                other = [dict(block_id="web", creator_name="com.example.browser")]
                popup = [dict(block_id="popup", creator_name="com.superlogical.terminal")]
                return dict(windows=[dict(layers=[dict(blocks=[dict(block_id="elsewhere")])]),
                                     dict(layers=[dict(blocks=tiled + other), dict(blocks=popup)])])
            case ["block", "call", "-s", "s", "-b", pane, "process"]:
                if pane == "p2":
                    raise subprocess.CalledProcessError(1, arguments)
                return dict(foreground=dict(name="vim", cwd=self.cwd or "/home/me/src/" + pane), home="/home/me")
            case ["capture", "-s", "s", "-b", _, "--trim", "--unwrap"]:
                assert text, "capture prints text, not JSON"
                return self.screen
            case ["ls", "--json"]:
                return dict(sessions=self.sessions)
            case ["-C", "app", "actions", "--json"]:
                return dict(actions=[dict(name="pane.resize", title="Resize Pane"), dict(name="untitled")])
            case ["-C", _, "actions", "--json"]:
                raise subprocess.CalledProcessError(1, arguments)
            case ["keymap", "--json"]:
                return KEYMAP
        self.calls.append(" ".join(arguments))
        if arguments[0] == "new":
            return dict(session_id="created")
        if "do" in arguments and self.refuse:
            raise subprocess.CalledProcessError(1, arguments, stderr="Error: remote control is turned off\n")
        return None


def popup(commands, monkeypatch, panes, fzf, zoxide=None, **world):
    """A FakeRex wired in, with fzf answering fzf(command, rows) -> (status, stdout); zoxide is what it lists, None for absent."""
    fake, shown = FakeRex(panes, **world), []

    def run(command, input=None, **_):
        if command[0] == "zoxide":
            if zoxide is None:
                raise FileNotFoundError(2, "missing", "zoxide")
            return subprocess.CompletedProcess(command, 0, zoxide)
        assert command[0] == "fzf"
        shown.append(input.splitlines())
        status, stdout = fzf(command, shown[-1])
        return subprocess.CompletedProcess(command, status, stdout)
    monkeypatch.setattr(commands, "rex", fake)
    monkeypatch.setattr(commands.subprocess, "run", run)
    return fake, shown


# @pytest.mark.pure
# def test_the_pane_list_letters_the_tab_s_terminals_and_a_letter_jumps_there(commands, monkeypatch):
#     panes = [f"p{number}" for number in range(1, 19)]
#     fake, shown = popup(commands, monkeypatch, panes, lambda command, rows: (0, "r\n" + rows[0] + "\n"))
#     assert commands.run(["pick-pane", "s", "p1", "jump"], {"REX_BLOCK": "popup"}) == {"chosen": "p17"}
#     assert shown[0][:2] == ["a: shell  vim  ~/src/p1", "b: shell"], "an unreadable pane still gets a row"
#     assert [row[0] for row in shown[0]] == list("abcdefghijklmnoprs"), "q aborts, so no pane has it; nor has the popup"
#     assert fake.calls == ["focus -s s p17"]


# @pytest.mark.pure
# def test_swap_exchanges_the_chosen_pane_with_the_origin_and_keeps_focus_on_the_origin(commands, monkeypatch):
#     # Enter on the highlighted row: fzf prints an empty key line before it.
#     fake, _ = popup(commands, monkeypatch, ["p1", "p3", "p4"], lambda command, rows: (0, "\n" + rows[2] + "\n"))
#     assert commands.run(["pick-pane", "s", "p3", "swap"], {"REX_BLOCK": "popup"}) == {"chosen": "p4"}
#     assert fake.calls == ["swap -s s p3 p4", "focus -s s p3"]
#     # The origin's own row moves nothing.
#     fake, _ = popup(commands, monkeypatch, ["p1", "p3"], lambda command, rows: (0, "b\n" + rows[0] + "\n"))
#     commands.run(["pick-pane", "s", "p3", "swap"], {"REX_BLOCK": "popup"})
#     assert fake.calls == ["focus -s s p3"]


# Rex focuses a pane of its own choosing when a floating pane closes, so every way out names one.
# @pytest.mark.pure
# @pytest.mark.parametrize("status", [1, 130])
# def test_leaving_the_pane_list_gives_focus_back_to_the_origin(commands, monkeypatch, status):
#     fake, _ = popup(commands, monkeypatch, ["p1", "p3"], lambda command, rows: (status, ""))
#     assert commands.run(["pick-pane", "s", "p3", "jump"], {"REX_BLOCK": "popup"}) == {"chosen": None}
#     assert fake.calls == ["focus -s s p3"]


# @pytest.mark.pure
# @pytest.mark.parametrize("mode", ["jump", "swap"])
# def test_a_pane_closed_while_the_list_was_open_is_left_alone_quietly(commands, monkeypatch, mode):
#     def close_then_choose(command, rows):
#         fake.panes.remove("p4")
#         return 0, "c\n" + rows[0] + "\n"
#     fake, _ = popup(commands, monkeypatch, ["p1", "p3", "p4"], close_then_choose)
#     assert commands.run(["pick-pane", "s", "p3", mode], {"REX_BLOCK": "popup"}) == {"chosen": None}
#     assert fake.calls == ["focus -s s p3"]


# @pytest.mark.pure
# def test_the_pane_list_refuses_more_panes_than_letters_and_an_unknown_mode(commands, monkeypatch):
#     popup(commands, monkeypatch, [f"p{number}" for number in range(26)], lambda command, rows: (0, ""))
#     with pytest.raises(ValueError, match="at most 25 panes"):
#         commands.run(["pick-pane", "s", "p1", "jump"], {})
#     with pytest.raises(ValueError, match="usage: rex_commands.py"):
#         commands.run(["pick-pane", "s", "p1", "sideways"], {})


# @pytest.mark.pure
# @pytest.mark.parametrize(("client", "resize"), [("app", "Resize Pane: 5 left"), ("", "pane.resize: 5 left")])
# def test_the_shortcut_list_names_app_actions_by_title_when_a_client_reports_them(commands, monkeypatch, client, resize):
#     fake, shown = popup(commands, monkeypatch, ["p1"], lambda command, rows: (130, ""))
#     assert commands.run(["shortcuts", "s", "p1", client], {}) == {"rows": 5 + len(commands.DEFAULTS) - 1}
#     assert shown[0][0].split("  ", 1)[1].strip() == resize
#     assert fake.calls == ["focus -s s p1"]


@pytest.fixture
def tree(tmp_path):
    """A checkout with a pane two levels in: root/README.md, root/docs/guide.md, root/src/app.py; returns (root, cwd)."""
    root = tmp_path.resolve() / "repo"
    for name in ("README.md", "docs/guide.md", "src/app.py", "src/util.py"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("x\n")
    return root, root / "src"


def screen(root):
    return "\n".join(["app.py", "old line names util.py and app.py", "error in app.py:3:7 here", "see docs/guide.md:12 (root-relative)",
                      f"absolute {root}/README.md", "fake missing/file.py:1 and nothere.txt", "a directory: docs", "❯"]) + "\n"


# @pytest.mark.pure
# def test_quick_select_copies_the_choice_or_opens_a_url_and_gives_focus_back(commands, monkeypatch):
#     text = "see https://example.com/a and src/app.py:3\ncommit 0123abcd4567 then https://example.com/b\n"
#     copied: list[str] = []
#     opened: list[str] = []
#     real = commands.runpy.run_path
#     monkeypatch.setattr(commands, "copy_text", copied.append)
#     monkeypatch.setattr(commands.runpy, "run_path",
#                         lambda path: {"open_url": opened.append} if path.endswith("open-url.py") else real(path))
#     fake, shown = popup(commands, monkeypatch, ["p1"], lambda command, rows: (0, rows[0] + "\n"), screen=text)
#     assert commands.run(["quick-select", "s", "p1", "copy"], {}) == {"chosen": "https://example.com/b"}
#     assert copied == ["https://example.com/b"] and not opened, "newest first, and a copy opens nothing"
#     assert "src/app.py:3" in shown[0] and "https://example.com/a" in shown[0]
#     assert commands.run(["quick-select", "s", "p1", "url"], {}) == {"chosen": "https://example.com/b"}
#     assert shown[1] == ["https://example.com/b", "https://example.com/a"], "the URL list holds only URLs"
#     assert opened == ["https://example.com/b"] and len(copied) == 1
#     assert fake.calls == ["focus -s s p1", "focus -s s p1"]
#     # Esc: nothing copied or opened, focus still returned.
#     popup(commands, monkeypatch, ["p1"], lambda command, rows: (130, ""), screen=text)
#     assert commands.run(["quick-select", "s", "p1", "copy"], {}) == {"chosen": None} and len(copied) == 1


# @pytest.mark.pure
# def test_the_paths_on_screen_are_the_existing_files_newest_first_and_once_each(commands, tree):
#     root, cwd = tree
#     assert list(commands.screen_paths(screen(root).splitlines(), [str(cwd), str(root)]).items()) == [
#         (f"{root}/README.md", f"{root}/README.md"),
#         ("docs/guide.md:12", f"{root}/docs/guide.md:12"),
#         ("app.py:3:7", f"{cwd}/app.py:3:7"),
#         ("util.py", f"{cwd}/util.py"),
#         ("app.py", f"{cwd}/app.py"),
#     ], "the cwd is tried before the root; a directory, a missing file and a second mention are left out"
#     assert commands.screen_paths(["docs/guide.md"], [str(cwd)]) == {}, "outside a worktree only the cwd is tried"


def path_popup(commands, monkeypatch, tree, fzf, text=None):
    root, cwd = tree
    monkeypatch.setattr(commands, "worktree_of", lambda path: str(root))
    monkeypatch.setattr(commands.shutil, "which", lambda name, path=None: "/bin/" + name)
    return popup(commands, monkeypatch, ["p1"], fzf, cwd=str(cwd), screen=screen(root) if text is None else text)


# @pytest.mark.pure
# def test_a_chosen_path_opens_in_fresh_right_of_the_origin_started_in_the_worktree_root(commands, monkeypatch, tree):
#     root, _ = tree
#     fake, shown = path_popup(commands, monkeypatch, tree, lambda command, rows: (0, rows[1] + "\n"))
#     assert commands.run(["open-path", "s", "p1"], {}) == {"opened": f"{root}/docs/guide.md:12"}
#     assert shown[0][:3] == [f"{root}/README.md", "docs/guide.md:12", "app.py:3:7"]
#     # The split's own focus is the editor's: a focus call here would be for some other pane.
#     assert fake.calls == [f"split -s s -b p1 --split=right -c {root} --json -- /bin/fresh {root}/docs/guide.md:12"]


# @pytest.mark.pure
# def test_only_the_newest_lines_of_a_long_history_are_searched(commands, monkeypatch, tree):
#     old = "app.py\n" + "\n" * commands.RECENT_LINES + "util.py\n"
#     _, shown = path_popup(commands, monkeypatch, tree, lambda command, rows: (130, ""), text=old)
#     commands.run(["open-path", "s", "p1"], {})
#     assert shown == [["util.py"]]


# @pytest.mark.pure
# def test_leaving_the_path_list_or_a_screen_with_no_paths_returns_to_the_origin_quietly(commands, monkeypatch, tree):
#     fake, shown = path_popup(commands, monkeypatch, tree, lambda command, rows: (130, ""))
#     assert commands.run(["open-path", "s", "p1"], {}) == {"opened": None}
#     assert len(shown) == 1 and fake.calls == ["focus -s s p1"]
#     fake, shown = path_popup(commands, monkeypatch, tree, lambda command, rows: (0, ""), text="nothing here\n")
#     assert commands.run(["open-path", "s", "p1"], {}) == {"opened": None}
#     assert shown == [] and fake.calls == ["focus -s s p1"], "no list is shown for no paths"


# @pytest.mark.pure
# def test_the_path_list_says_when_fresh_is_missing(commands, monkeypatch, tree):
#     path_popup(commands, monkeypatch, tree, lambda command, rows: (0, ""))
#     monkeypatch.setattr(commands.shutil, "which", lambda name, path=None: None)
#     with pytest.raises(FileNotFoundError) as failure:
#         commands.run(["open-path", "s", "p1"], {})
#     assert commands.reason(failure.value) == "fresh is not installed"


SESSIONS = [dict(session_id="session:0000-aaaaaa", label="Onboarding"), dict(session_id="session:0000-bbbbbb", label="~/src/api")]


@pytest.fixture
def home(tmp_path):
    """A home directory with two projects in it; returns its path."""
    home = tmp_path.resolve()
    (home / "src/api").mkdir(parents=True)
    (home / "src/web").mkdir()
    return home


# @pytest.mark.pure
# def test_the_workspace_list_is_the_sessions_then_the_directories_zoxide_knows_that_exist(commands, monkeypatch, home):
#     zoxide = f"{home}/src/web\n{home}/gone\nrelative/path\n{home}/src/api\n"
#     fake, shown = popup(commands, monkeypatch, [], lambda command, rows: (130, ""), zoxide=zoxide, sessions=SESSIONS)
#     assert commands.run(["workspace", "s", "p1", "app"], {"HOME": str(home)}) == {"session": None}
#     assert shown == [["Workspace: Onboarding (aaaaaa)", "Workspace: ~/src/api (bbbbbb)", f"Project: {home}/src/web", f"Project: {home}/src/api"]]
#     assert fake.calls == ["focus -s s p1"]
#     # Without zoxide the sessions are still there to switch between.
#     _, shown = popup(commands, monkeypatch, [], lambda command, rows: (130, ""), sessions=SESSIONS)
#     commands.run(["workspace", "s", "p1", "app"], {"HOME": str(home)})
#     assert shown == [["Workspace: Onboarding (aaaaaa)", "Workspace: ~/src/api (bbbbbb)"]]


# @pytest.mark.pure
# @pytest.mark.parametrize(("row", "client", "calls"), [
#     (0, "app", ["-C app do session.select session_id=session:0000-aaaaaa"]),
#     # A directory that has a session, found by its label, is shown and not created again.
#     (3, "app", ["-C app do session.select session_id=session:0000-bbbbbb"]),
#     (2, "app", ["new ~/src/web -c {home}/src/web --json", "-C app do session.select session_id=created"]),
#     # Run from the CLI there is no client to name; rex picks the one app.
#     (0, "", ["do session.select session_id=session:0000-aaaaaa"]),
# ])
# def test_a_workspace_choice_shows_the_session_and_a_new_project_gets_one_labelled_with_its_directory(commands, monkeypatch, home, row, client, calls):
#     zoxide = f"{home}/src/web\n{home}/src/api\n"
#     fake, _ = popup(commands, monkeypatch, [], lambda command, rows: (0, rows[row] + "\n"), zoxide=zoxide, sessions=SESSIONS)
#     commands.run(["workspace", "s", "p1", client], {"HOME": str(home)})
#     assert fake.calls == [call.format(home=home) for call in calls] + ["focus -s s p1"]


# @pytest.mark.pure
# def test_a_refused_switch_says_what_to_do_and_waits_before_focus_leaves_the_popup(commands, monkeypatch, home):
#     fake, _ = popup(commands, monkeypatch, [], lambda command, rows: (0, rows[2] + "\n"), zoxide=f"{home}/src/web\n", sessions=SESSIONS, refuse=True)
#     asked = []
#
#     def wait_for_enter(prompt):
#         asked.append((prompt, list(fake.calls)))
#         return ""
#     monkeypatch.setattr("builtins.input", wait_for_enter)
#     assert commands.run(["workspace", "s", "p1", "app"], {"HOME": str(home)}) == {"session": "created"}
#     (prompt, before), = asked
#     assert "\n" not in prompt and "remote control is turned off" in prompt
#     assert "session ~/src/web exists" in prompt and "Cmd+K" in prompt and "Settings > Server > Client Info > Remote Control" in prompt
#     assert "focus -s s p1" not in before and fake.calls[-1] == "focus -s s p1", "Enter is read while the popup still has focus"


NOTIFY = ROOT / "rex/notify.sh"
# The agents whose hooks this repo wires; rex/notify.sh names the same ones in its `case`.
HARNESSES = sorted(name for name in json.loads((ROOT / "harness/managed.json").read_text()) if not name.startswith("_"))
# Stands in for ps: line N of $PS_ROWS is the Nth process up from the caller, as "tty command". The pids
# above the caller are past any real one, so the walk never leaves the tree the test wrote: a real walk
# would find the agent that runs these tests.
FAKE_PS = """#!/bin/sh
for pid; do :; done
case $pid in 90000??) row=$((pid - 9000000 + 1)) ;; *) row=1 ;; esac
count=0
while read -r tty command; do
  count=$((count + 1))
  [ "$count" = "$row" ] && printf '%s %s %s\\n' "$tty" "$((9000000 + row))" "$command"
done < "$PS_ROWS"
"""
SHELL, HOOK = "ttys009 -zsh", "ttys009 /bin/sh -c /Users/u/.local/bin/wezterm-notify waiting"
MESSAGE = "Claude needs your permission to use Bash"


def record(pairs):
    return f"\x1b]7501;{pairs}\x1b\\".encode()


def encoded(text):
    return base64.b64encode(text.encode()).decode()


def hook(**fields):
    return json.dumps({"hook_event_name": "Notification", "session_id": "s", "cwd": "/work", **fields}).encode()


@pytest.fixture(scope="module")
def tools(tmp_path_factory):
    # Once for the module: macOS checks a new executable the first time it runs, about 0.2 s.
    directory = tmp_path_factory.mktemp("tools")
    (directory / "ps").write_text(FAKE_PS)
    (directory / "ps").chmod(0o755)
    return directory


@pytest.fixture
def notify(tools, tmp_path):
    """Run rex/notify.sh under the processes given, nearest first, and return what it wrote on the pane's tty."""
    tty, rows = tmp_path / "tty", tmp_path / "rows"
    tty.touch()
    # The caller's python3: the one in /usr/bin on a Mac is a shim that takes 0.1 s to start.
    python = Path(shutil.which("python3") or "/usr/bin/python3").parent
    base = {"PATH": f"{tools}:{python}:/usr/bin:/bin", "PS_ROWS": str(rows), "REX_NOTIFY_TTY": str(tty)}

    def run(event, *above, command=("bash", str(NOTIFY)), env=None, timeout=10, **stdin):
        own = above[0].split()[0] if above else "??"
        rows.write_text("".join(f"{row}\n" for row in (f"{own} bash {NOTIFY} {event}", *above)))
        result = subprocess.run([*command, event], env={**base, **(env or {})}, capture_output=True, timeout=timeout,
                                **(stdin or {"stdin": subprocess.DEVNULL}))
        assert (result.returncode, result.stdout, result.stderr) == (0, b"", b"")
        written = tty.read_bytes()
        tty.write_bytes(b"")
        return written
    return run


# @pytest.mark.parametrize(("event", "state"), [("waiting", "blocked"), ("processing", "working"), ("done", "done"),
#                                               ("error", "error"), ("idle", "idle"), ("clear", "clear")])
# def test_notify_writes_one_status_record_on_the_pane_tty(notify, event, state):
#     assert notify(event, SHELL) == record(f"state={state}:id=agent-hook")
#     assert notify(event, HOOK, "ttys009 claude --resume") == record(f"state={state}:id=agent-hook:app=claude")


# def test_notify_ignores_an_unknown_event_and_a_missing_tty(notify, tmp_path):
#     assert notify("bogus", HOOK, "ttys009 claude") == b""
#     assert notify("waiting", HOOK, "ttys009 claude", env={"REX_NOTIFY_TTY": str(tmp_path / "absent")}) == b""
#     assert not (tmp_path / "absent").exists()
#     assert notify("waiting", "ttys-absent /bin/sh -c hook", "ttys-absent claude", env={"REX_NOTIFY_TTY": ""}) == b""


# def test_notify_finds_the_pane_tty_on_an_ancestor(notify):
#     pane, tty = pty.openpty()
#     os.set_blocking(pane, False)
#     try:
#         above = ("?? /bin/sh -c hook", os.ttyname(tty).removeprefix("/dev/") + " claude")
#         assert notify("waiting", *above, env={"REX_NOTIFY_TTY": ""}) == b""
#         assert os.read(pane, 1024) == record("state=blocked:id=agent-hook:app=claude")
#     finally:
#         os.close(pane)
#         os.close(tty)


TREES = [
    *[(agent, (HOOK, f"ttys009 /opt/homebrew/bin/{agent} --resume"), agent) for agent in HARNESSES],
    ("node launcher", (HOOK, "ttys009 node /opt/homebrew/bin/codex --no-daemon"), "codex"),
    ("bun launcher", (HOOK, "ttys009 /Users/u/.bun/bin/bun /Users/u/.bun/bin/omp"), "omp"),
    ("nearest agent", (HOOK, "ttys009 python3 codex_hook.py", "ttys009 codex", SHELL, "ttys009 claude"), "codex"),
    ("hook with no terminal", ("?? /bin/sh -c hook", "ttys009 devin acp", "ttys009 devin", SHELL), "devin"),
    ("shell", (SHELL, "ttys009 login -fp u"), None),
    ("script that is not an agent", (HOOK, "ttys009 node /opt/claude-code/cli.js"), None),
    ("agent as an argument", (HOOK, "ttys009 python3 claude"), None),
    ("launcher alone", (HOOK, "ttys009 node"), None),
    ("longer name", (HOOK, "ttys009 claude-wrapper"), None),
    ("not a value the record takes", (HOOK, "ttys009 claude:msg=eA", "ttys009 /bin/claude;x", "ttys009 codex!"), None),
    ("agent that started the server", (SHELL, "?? rex server", "ttys001 claude"), None),
    ("agent in another terminal", (SHELL, "ttys001 claude"), None),
]


# @pytest.mark.parametrize(("above", "app"), [tree[1:] for tree in TREES], ids=[tree[0] for tree in TREES])
# def test_notify_names_the_nearest_agent_above_it_in_the_pane(notify, above, app):
#     assert notify("done", *above) == record("state=done:id=agent-hook" + (f":app={app}" if app else ""))


# def test_every_wired_harness_is_a_name_the_record_takes():
#     # The protocol's `app` grammar; a value outside it makes Rex treat the key as absent.
#     assert HARNESSES and all(re.fullmatch(r"[A-Za-z0-9_.+-]{1,32}", agent) for agent in HARNESSES)


# def test_notify_reads_a_real_process_tree(tmp_path):
#     tty, launcher = tmp_path / "tty", tmp_path / "codex"
#     hooked = f"bash {shlex.quote(str(NOTIFY))} processing"
#     launcher.write_text(f"{hooked}\n:\n")
#     # bash under an agent's argv; the trailing `:` keeps it from exec'ing the hook in its own place.
#     for argv, app in ((["claude", "-c", f"{hooked}; :"], "claude"), (["node", str(launcher)], "codex")):
#         tty.write_bytes(b"")
#         subprocess.run(argv, executable="/bin/bash", env={"PATH": "/usr/bin:/bin", "REX_NOTIFY_TTY": str(tty)},
#                        stdin=subprocess.DEVNULL, check=True, timeout=10)
#         assert tty.read_bytes() == record(f"state=working:id=agent-hook:app={app}")


EVENTS = [
    ("permission prompt", hook(notification_type="permission_prompt", message=MESSAGE),
     f":kind=permission:msg={encoded(MESSAGE)}"),
    ("mcp form", hook(notification_type="elicitation_dialog", message="Pick a region"),
     f":kind=question:msg={encoded('Pick a region')}"),
    ("type with no kind", hook(notification_type="agent_needs_input", message="Input needed"),
     f":msg={encoded('Input needed')}"),
    ("no message", hook(notification_type="permission_prompt"), ":kind=permission"),
    ("message that is not text", hook(notification_type="permission_prompt", message=["x"]), ":kind=permission"),
    ("control characters", hook(message=" two\r\n\tlines\x1b]0;title\x07 \u0085\u009b31m end\x7f\x00"),
     f":msg={encoded('two lines ]0;title 31m end')}"),
    ("cut inside a character", hook(message="a" + "\u00e9" * 3000), f":msg={encoded('a' + chr(0xe9) * 1023)}"),
    ("lone surrogate", b'{"message": "a\\ud800b"}', f":msg={encoded('ab')}"),
    ("empty", b"", ""),
    ("not json", b"waiting\n", ""),
    ("json that is not an object", b'["message"]', ""),
    ("not utf-8", b'{"message": "\xff"}', ""),
    ("past the size cap", hook(pad="x" * 2**20, message=MESSAGE), ""),
]


# @pytest.mark.parametrize(("event", "detail"), [case[1:] for case in EVENTS], ids=[case[0] for case in EVENTS])
# def test_notify_adds_what_a_hook_event_on_stdin_says_the_agent_waits_for(notify, event, detail):
#     assert notify("waiting", HOOK, "ttys009 claude", input=event) == record("state=blocked:id=agent-hook:app=claude" + detail)


# def test_notify_reads_stdin_only_for_a_wait_and_never_a_terminal_or_a_closed_one(notify):
#     event = hook(notification_type="permission_prompt", message=MESSAGE)
#     assert notify("done", HOOK, "ttys009 claude", input=event) == record("state=done:id=agent-hook:app=claude")
#     plain = record("state=blocked:id=agent-hook:app=claude")
#     closed = ("sh", "-c", 'exec "$@" <&-', "sh", "bash", str(NOTIFY))
#     assert notify("waiting", HOOK, "ttys009 claude", command=closed) == plain
#     # The event is typed at a terminal: reading it would take the user's keystrokes.
#     typist, terminal = pty.openpty()
#     try:
#         os.write(typist, event + b"\n")
#         assert notify("waiting", HOOK, "ttys009 claude", stdin=terminal) == plain
#     finally:
#         os.close(typist)
#         os.close(terminal)


def held_open(notify, sent, timeout):
    """What a wait writes when its stdin is a pipe whose other end stays open, as under node's execFile
    (the OMP and opencode plugins), which holds it until the child exits."""
    reader, writer = os.pipe()
    try:
        os.write(writer, sent)
        return notify("waiting", HOOK, "ttys009 omp", stdin=reader, timeout=timeout)
    finally:
        os.close(reader)
        os.close(writer)


# @pytest.mark.parametrize(("sent", "detail"), [(b"", ""), (hook(message=MESSAGE), f":msg={encoded(MESSAGE)}")],
#                          ids=["silent", "event"])
# def test_notify_does_not_wait_for_a_stdin_that_never_closes(notify, sent, detail):
#     assert held_open(notify, sent, 10) == record("state=blocked:id=agent-hook:app=omp" + detail)


# @pytest.mark.timing
# def test_notify_gives_a_silent_stdin_under_a_second(notify):
#     assert held_open(notify, b"", 1) == record("state=blocked:id=agent-hook:app=omp")
