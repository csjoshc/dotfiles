"""`av hook agent`: what each harness's hook prints back, and whose hook it answers. Pure."""

import io
import json
import os
from argparse import Namespace

import pytest
from server_support import own_host, page

import av

pytestmark = pytest.mark.pure


@pytest.fixture()
def posted(monkeypatch):
    """Calls the hook would make to the server; each answers with one waiting request."""
    calls = []

    def api_post(path, body):
        calls.append(body)
        return {"notices": ["Doc requests ..."]}

    monkeypatch.setattr(av, "ensure", lambda: None)
    monkeypatch.setattr(av, "api_post", api_post)
    monkeypatch.setattr(av, "harness_process", lambda: ("devin", 4242))
    monkeypatch.delenv("DEVIN_PROJECT_DIR", raising=False)
    return calls


def run_hook(monkeypatch, capsys, harness, payload):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    av.cmd_hook(Namespace(harness=harness))
    out = capsys.readouterr().out
    return json.loads(out) if out else None


def test_devin_stop_hook_keeps_the_turn_going_with_the_requests(posted, monkeypatch, capsys):
    monkeypatch.setenv("DEVIN_PROJECT_DIR", "/repo")
    out = run_hook(monkeypatch, capsys, "devin", {"hook_event_name": "Stop", "session_id": "dv"})
    assert out == {"decision": "block", "reason": "Doc requests ..."}
    # Devin's payload has no cwd or pid: the project dir and the devin process stand in.
    assert posted[0]["harness"] == "devin"
    assert posted[0]["cwd"] == "/repo"
    assert posted[0]["pid"] == 4242


def test_freebuff_template_reads_its_requests_as_plain_text(posted, monkeypatch, capsys):
    """Freebuff has no hooks: its root template runs this command and puts what it prints in the turn."""
    monkeypatch.setattr(av, "harness_process", lambda: ("freebuff", 777))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"hook_event_name": "UserPromptSubmit"})))
    av.cmd_hook(Namespace(harness="freebuff"))
    assert capsys.readouterr().out == "Doc requests ...\n"
    # The payload names no session: the freebuff process above the command is one.
    assert (posted[0]["harness"], posted[0]["session_id"], posted[0]["pid"]) == ("freebuff", "freebuff-777", 777)


@pytest.mark.parametrize("above", [None, ("devin", 4242)], ids=["a plain shell", "another harness"])
def test_freebuff_check_outside_freebuff_names_no_session_and_says_so(posted, monkeypatch, capsys, above):
    monkeypatch.setattr(av, "harness_process", lambda: above)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"hook_event_name": "UserPromptSubmit"})))
    av.cmd_hook(Namespace(harness="freebuff"))
    out, err = capsys.readouterr()
    assert out == "" and posted == []
    # Not a turn with nothing to do: the requests it could not take are named as held.
    assert err == "av: no freebuff process above this hook; requests stay held until one runs it\n"


def test_freebuff_names_one_session_whichever_command_runs(posted, monkeypatch, capsys):
    """The page binds what the hook will deliver to: freebuff is its process, spelled the same by both.
    Otherwise a page opens with no session and every request on it stays held for good."""
    monkeypatch.setattr(av, "harness_process", lambda: ("freebuff", 777))
    monkeypatch.setenv("REX_BLOCK", "b1")
    for var in ("CLAUDE_CODE_SESSION_ID", "OPENCODE_SESSION_ID", "CODEX_THREAD_ID", "CLAUDE_PID"):
        monkeypatch.delenv(var, raising=False)
    assert av.session_env() == {"harness": "freebuff", "session_id": "freebuff-777", "rex_block": "b1", "pid": 777}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"hook_event_name": "UserPromptSubmit"})))
    av.cmd_hook(Namespace(harness="freebuff"))
    assert posted[0]["session_id"] == av.session_env()["session_id"] == "freebuff-777"


def test_freebuff_first_hook_delivers_the_comment_filed_on_its_page(servers, tmp_path, monkeypatch, capsys):
    doc = tmp_path / "report.html"
    doc.write_text("<p>Draft report</p>")
    pid = os.getpid()
    monkeypatch.setattr(av, "harness_process", lambda: ("freebuff", pid))
    monkeypatch.setattr(av, "ensure", lambda: None)

    opened = av.show(doc, agent=None)
    assert opened["agent"] == f"freebuff-{pid}"
    signed = opened["id"]
    status, _, body = page(
        "POST", f"/p/{signed}/request", {"kind": "chat", "text": "Tighten the intro"}, own_host(signed)
    )
    assert status == 200, body
    filed = json.loads(body)["request"]
    assert filed["status"] == "held"

    def turn():
        monkeypatch.setattr("sys.stdin", io.StringIO('{"hook_event_name": "UserPromptSubmit"}'))
        av.cmd_hook(Namespace(harness="freebuff"))
        return capsys.readouterr().out

    output = turn()
    assert output.count(f"Request {filed['id']}:") == 1
    assert "comment: Tighten the intro" in output
    assert turn() == ""


def test_a_command_under_freebuff_names_the_binary_not_its_launcher(monkeypatch):
    """The npm launcher is a node process; the binary it starts is the session."""
    table = "   10     1 /sbin/launchd\n  500    10 node\n  600   500 /Users/u/.config/manicode/freebuff\n  700   600 /bin/bash\n"
    monkeypatch.setattr(av.subprocess, "run", lambda *args, **given: Namespace(stdout=table))
    monkeypatch.setattr(av.os, "getppid", lambda: 700)
    assert av.harness_process() == ("freebuff", 600)


@pytest.mark.parametrize("launcher", ["MainThread", "devin", "omp"])
def test_the_session_is_the_outermost_freebuff_not_the_child_it_runs_a_command_in(monkeypatch, launcher):
    """Every command it runs is a freebuff process of its own: the one the session started lasts, and a
    page bound to a child's pid would be bound to a session that is gone by its next turn."""
    table = (
        "   10     1 /sbin/launchd\n"
        f"  500    10 {launcher}\n"
        "  600   500 /Users/u/.config/manicode/freebuff\n"
        "  700   600 /Users/u/.config/manicode/freebuff\n"
        "  800   700 /bin/bash\n"
    )
    monkeypatch.setattr(av.subprocess, "run", lambda *args, **given: Namespace(stdout=table))
    monkeypatch.setattr(av.os, "getppid", lambda: 800)
    assert av.harness_process() == ("freebuff", 600)


def test_harness_process_skips_a_ps_line_it_cannot_read(monkeypatch):
    """A line ps cut short names no process: reading it must not fail every command's session lookup."""
    table = "  500    10 node\nbroken\n  600   500 /Users/u/.config/manicode/freebuff\n  800   600 /bin/bash\n"
    monkeypatch.setattr(av.subprocess, "run", lambda *args, **given: Namespace(stdout=table))
    monkeypatch.setattr(av.os, "getppid", lambda: 800)
    assert av.harness_process() == ("freebuff", 600)


def test_a_closed_agent_choice_is_said_not_raised(monkeypatch, capsys):
    monkeypatch.setattr(av, "api_get", lambda path: {"sessions": [{"id": "s1"}]})
    monkeypatch.setattr(av.sys, "stdin", type("Tty", (), {"isatty": lambda self: True})())

    def closed(prompt=""):
        raise EOFError

    monkeypatch.setattr("builtins.input", closed)
    with pytest.raises(SystemExit) as stopped:
        av.pick_agent("b1")
    assert stopped.value.code == 1
    assert "no such choice" in capsys.readouterr().err


def test_a_hook_that_fails_is_said_and_does_not_break_the_turn(posted, monkeypatch, capsys):
    def broke(path, body):
        raise RuntimeError("server down")

    monkeypatch.setattr(av, "api_post", broke)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"hook_event_name": "UserPromptSubmit"})))
    av.cmd_hook(Namespace(harness="claude"))
    out, err = capsys.readouterr()
    assert out == ""
    assert "av: hook claude UserPromptSubmit failed" in err and "server down" in err


def test_prompt_hook_adds_the_requests_as_context(posted, monkeypatch, capsys):
    out = run_hook(monkeypatch, capsys, "claude", {"hook_event_name": "UserPromptSubmit", "session_id": "c1"})
    assert out == {
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "Doc requests ..."}
    }


def test_claude_hook_imported_by_devin_stays_silent(posted, monkeypatch, capsys):
    """Devin can load ~/.claude/settings.json hooks; its own entry is the one that reports."""
    monkeypatch.setenv("DEVIN_PROJECT_DIR", "/repo")
    out = run_hook(monkeypatch, capsys, "claude", {"hook_event_name": "UserPromptSubmit", "session_id": "dv"})
    assert out is None
    assert posted == []


def test_claude_hook_names_its_launchers_config_dir(posted, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/profiles/gateway")
    run_hook(monkeypatch, capsys, "claude", {"hook_event_name": "Stop", "session_id": "c1"})
    assert posted[0]["config_dir"] == "/profiles/gateway"


def test_claude_spawn_names_its_launchers_config_dir(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "c1")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/profiles/gateway")
    assert av.session_env()["config_dir"] == "/profiles/gateway"


def test_opencode_spawn_names_its_own_session(monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setenv("OPENCODE_SESSION_ID", "ses_9")
    monkeypatch.setenv("REX_BLOCK", "b1")
    assert av.session_env() == {"harness": "opencode", "session_id": "ses_9", "rex_block": "b1", "pid": None}


def test_codex_spawn_names_its_own_thread(monkeypatch):
    """Codex exports the thread id to the commands it runs, under its shared server too."""
    for var in ("CLAUDE_CODE_SESSION_ID", "OPENCODE_SESSION_ID", "REX_BLOCK", "CLAUDE_PID", "CODEX_HOME"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", "01a1-thread")
    assert av.session_env() == {"harness": "codex", "session_id": "01a1-thread", "rex_block": None, "pid": None}


def test_inside_codexs_sandbox_av_says_to_run_outside_it(monkeypatch):
    """The sandbox blocks loopback, so a running server looks stopped and a new one cannot be started."""
    monkeypatch.setenv("CODEX_SANDBOX", "seatbelt")
    monkeypatch.setattr(av.subprocess, "Popen", lambda *args, **given: pytest.fail("started a server in the sandbox"))
    monkeypatch.setattr(av, "healthy", lambda: False)
    with pytest.raises(RuntimeError, match="outside the sandbox"):
        av.ensure()
    monkeypatch.setattr(av, "healthy", lambda: True)  # a sandbox that lets loopback through
    av.ensure()


def test_ensure_starts_the_server_on_avs_runtime(monkeypatch, tmp_path):
    """The server needs cryptography, which av's runtime venv holds: ensure starts it there when it exists."""
    import runtime

    for var in ("CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED"):
        monkeypatch.delenv(var, raising=False)
    started: list[list[str]] = []
    up = iter([False, True, False, True])
    monkeypatch.setattr(av, "healthy", lambda: next(up))
    monkeypatch.setattr(av.subprocess, "Popen", lambda argv, **given: started.append(argv))
    monkeypatch.setattr(runtime, "venv", lambda: tmp_path / "venv")
    av.ensure()
    # No venv yet: the interpreter that runs av.
    assert started[0][0] == av.sys.executable and started[0][1:] == [str(av.HERE / "av.py"), "server", "run"]
    (tmp_path / "venv" / "bin").mkdir(parents=True)
    (tmp_path / "venv" / "bin" / "python").write_text("")
    av.ensure()
    assert started[1] == [str(tmp_path / "venv" / "bin" / "python"), str(av.HERE / "av.py"), "server", "run"]


def test_codex_spawn_names_its_launchers_home_and_no_claude_profile(monkeypatch):
    for var in ("CLAUDE_CODE_SESSION_ID", "OPENCODE_SESSION_ID", "CODEX_HOME"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", "01a1-thread")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/profiles/gateway")
    assert "config_dir" not in av.session_env()
    monkeypatch.setenv("CODEX_HOME", "/profiles/work")
    assert av.session_env()["config_dir"] == "/profiles/work"


def test_devin_spawn_is_tied_to_its_harness_process(monkeypatch):
    """Devin exports no session id to the commands it runs; the devin process above them stands in."""
    for var in ("CLAUDE_CODE_SESSION_ID", "OPENCODE_SESSION_ID", "REX_BLOCK", "CLAUDE_PID"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(av, "harness_process", lambda: ("devin", 4242))
    assert av.session_env() == {"harness": "devin", "session_id": None, "rex_block": None, "pid": 4242}
