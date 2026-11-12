"""The Rex frontend: rex/init.lua's actions, the helper behind them and the agent status route.

init.lua runs under the system lua against a fake `rex` table (fixtures/rex_init_test.lua), so its
calls are checked without a Rex server; the real `rex config check` runs only where Rex is installed.
"""
import importlib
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


@pytest.mark.e2e
@pytest.mark.skipif(not REX, reason="Rex not installed")
def test_rex_accepts_the_config():
    result = subprocess.run([str(REX), "config", "check", str(INIT)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not [line for line in (result.stdout + result.stderr).splitlines() if line.startswith(("error", "warning"))]


@pytest.mark.pure
def test_a_shell_or_an_unreadable_process_gets_a_plain_split(commands, monkeypatch):
    monkeypatch.setattr(commands.leases, "process", lambda pid: None)
    monkeypatch.setattr(commands.procinfo, "cwd", lambda pid: "/work")
    monkeypatch.setattr(commands.procinfo, "argv", lambda pid: ["-zsh"])
    assert commands.plan(1, {}) == {"cwd": "/work"}
    monkeypatch.setattr(commands.procinfo, "argv", lambda pid: (_ for _ in ()).throw(FileNotFoundError()))
    assert commands.plan(1, {}) == {}


@pytest.mark.pure
def test_a_program_starts_in_its_own_lease_and_keeps_a_shell_after_it(commands, monkeypatch):
    monkeypatch.setattr(commands.leases, "process", lambda pid: None)
    monkeypatch.setattr(commands.procinfo, "cwd", lambda pid: "/repo")
    monkeypatch.setattr(commands.procinfo, "argv", lambda pid: ["claude", "--model", "a b"])
    monkeypatch.setattr(commands.leases, "allocate", lambda argv, env, cwd: dict(
        lease="/pool/1", lease_id="id", holder="h", revision="r", argv=[*argv, "--cwd", "/pool/1"]))
    assert commands.plan(1, {}) == {
        "cwd": "/pool/1", "command": ["zsh", "-ic", "claude --model 'a b' --cwd /pool/1; exec zsh"],
        "receipt": {"lease": "/pool/1", "lease_id": "id", "holder": "h", "revision": "r"}}
    # Outside a repository there is no lease to return, and the program starts where it was.
    monkeypatch.setattr(commands.leases, "allocate", lambda argv, env, cwd: dict(cwd=cwd, argv=argv))
    assert commands.plan(1, {}) == {"cwd": "/repo", "command": ["zsh", "-ic", "claude --model 'a b'; exec zsh"]}


@pytest.mark.pure
@pytest.mark.parametrize(("error", "why"), [
    (ValueError("no local branch at the detached source commit"), "no local branch at the detached source commit"),
    (FileNotFoundError(2, "missing", "treehouse"), "treehouse is not installed"),
    (subprocess.CalledProcessError(1, ["treehouse", "get"], stderr="warming\npool is full\n"), "pool is full"),
])
def test_no_lease_opens_a_shell_that_says_why_and_never_the_program(commands, monkeypatch, error, why):
    def refuse(argv, env, cwd):
        raise error
    monkeypatch.setattr(commands.leases, "process", lambda pid: None)
    monkeypatch.setattr(commands.procinfo, "cwd", lambda pid: "/repo")
    monkeypatch.setattr(commands.procinfo, "argv", lambda pid: ["claude"])
    monkeypatch.setattr(commands.leases, "allocate", refuse)
    plan = commands.plan(1, {})
    assert plan["cwd"] == "/repo" and "receipt" not in plan
    assert plan["notice"] == "clone: no worktree, opened a shell: " + why
    assert plan["command"][:2] == ["zsh", "-ic"] and "claude" not in plan["command"][2].split(";")[0].split()[:1]
    assert why in plan["command"][2] and plan["command"][2].endswith("; exec zsh")


@pytest.mark.pure
@pytest.mark.parametrize(("argv", "expected"), [
    (["claude"], "/exit"),
    (["node", "/opt/codex/bin/codex.js"], "/quit"),
    (["devin"], "/exit"),
    (["devin", "acp"], None),
    (["vim", "notes"], None),
    ([], None),
])
def test_only_a_known_agent_has_an_exit_command(commands, monkeypatch, argv, expected):
    monkeypatch.setattr(commands.procinfo, "argv", lambda pid: argv)
    monkeypatch.setattr(commands.leases, "process", lambda pid: type("Stat", (), {"start": "t0"}))
    assert commands.agent(7) == {"exit": expected, "start": "t0"}


@pytest.mark.pure
def test_wait_exit_ends_at_once_when_the_process_is_gone_or_replaced(commands, monkeypatch):
    monkeypatch.setattr(commands.leases, "process", lambda pid: type("Stat", (), {"start": "t1"}))
    assert commands.wait_exit(7, "t0", 5) is True
    assert commands.wait_exit(7, "t1", 0) is False
    monkeypatch.setattr(commands.leases, "process", lambda pid: (_ for _ in ()).throw(ProcessLookupError()))
    assert commands.wait_exit(7, "t1", 5) is True


@pytest.mark.pure
def test_scrollback_reports_a_clipboard_failure_without_losing_the_file(commands, monkeypatch):
    monkeypatch.setattr(commands.scrollback, "export", lambda cwd, history: f"{cwd}/x.txt")
    copied: list[str] = []
    monkeypatch.setattr(commands, "copy_text", copied.append)
    assert commands.save_scrollback("/repo", b"history") == {"path": "/repo/x.txt", "copied": True}
    assert copied == ["/repo/x.txt"]
    monkeypatch.setattr(commands, "copy_text", lambda text: (_ for _ in ()).throw(ValueError("no clipboard")))
    assert commands.save_scrollback("/repo", b"history") == {"path": "/repo/x.txt", "copied": False}


@pytest.mark.pure
def test_an_unknown_mode_is_a_usage_error(commands):
    with pytest.raises(ValueError, match="usage: rex_commands.py"):
        commands.run(["bogus"], {})


@pytest.mark.parametrize(("event", "state"), [("waiting", "blocked"), ("processing", "working"), ("done", "done"),
                                              ("error", "error"), ("idle", "idle"), ("clear", "clear")])
def test_notify_writes_one_status_record_on_the_pane_tty(tmp_path, event, state):
    tty = tmp_path / "tty"
    tty.touch()
    result = subprocess.run(["bash", str(ROOT / "rex/notify.sh"), event], env={"PATH": "/usr/bin:/bin", "REX_NOTIFY_TTY": str(tty)},
                            capture_output=True, text=True, timeout=10)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert tty.read_bytes() == f"\x1b]7501;state={state}:id=agent-hook\x1b\\".encode()


def test_notify_ignores_an_unknown_event_and_a_missing_tty(tmp_path):
    tty = tmp_path / "tty"
    tty.touch()
    for event, target in (("bogus", tty), ("waiting", tmp_path / "absent")):
        result = subprocess.run(["bash", str(ROOT / "rex/notify.sh"), event], env={"PATH": "/usr/bin:/bin", "REX_NOTIFY_TTY": str(target)},
                                capture_output=True, text=True, timeout=10)
        assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert tty.read_bytes() == b"" and not (tmp_path / "absent").exists()
