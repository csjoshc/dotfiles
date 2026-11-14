"""`av hook agent`: what each harness's hook prints back, and whose hook it answers. Pure."""

import io
import json
import os
from argparse import Namespace
from typing import Any

import pytest

import av

pytestmark = pytest.mark.pure


@pytest.fixture()
def posted(monkeypatch):
    """Calls the hook would make to the server; each answers with one waiting request."""
    calls = []

    def api_post(path, body):
        calls.append(body)
        return {"notices": ["Doc requests ..."]}

    monkeypatch.setattr(av.server, "ensure", lambda: None)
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


def test_devin_spawn_is_tied_to_its_harness_process(monkeypatch):
    """Devin exports no session id to the commands it runs; the devin process above them stands in."""
    for var in ("CLAUDE_CODE_SESSION_ID", "OPENCODE_SESSION_ID", "REX_BLOCK", "CLAUDE_PID"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(av, "harness_process", lambda: ("devin", 4242))
    assert av.session_env() == {"harness": "devin", "session_id": None, "rex_block": None, "pid": 4242}


@pytest.fixture()
def surfaces(monkeypatch, tmp_path):
    """Run `av doc` / `av page` with every outside effect recorded: (run, record)."""
    record: dict[str, Any] = {"pane": [], "browser": [], "bound": [], "pane_exit": 0, "installed": {"glow", "cha"}}
    monkeypatch.setattr(av.server, "ensure", lambda: None)
    # the renderers a host has installed must not decide these tests
    monkeypatch.setattr(av.shutil, "which", lambda name: f"/bin/{name}" if name in record["installed"] else None)

    def show(path, agent):
        record["bound"].append(str(path))
        return {"url": "http://127.0.0.1:7531/p/abc.def/", "id": "abc.def", "agent": None}

    def run(argv, **kwargs):
        record["pane"].append(argv)
        record["pane_stdout"] = kwargs.get("stdout")
        return av.subprocess.CompletedProcess(argv, record["pane_exit"])

    monkeypatch.setattr(av, "show", show)
    monkeypatch.setattr(av.subprocess, "run", run)
    monkeypatch.setattr(av, "open_url", lambda url: record["browser"].append(url))
    (tmp_path / "plan.md").write_text("# plan\n")
    (tmp_path / "report.html").write_text("<h1>report</h1>")

    def cli(*argv):
        monkeypatch.setattr("sys.argv", ["av", *argv])
        av.main()

    return cli, record, tmp_path


def test_doc_opens_in_a_pane_bound_with_the_page_url_printed(surfaces, capsys):
    cli, record, tmp = surfaces
    cli("doc", str(tmp / "plan.md"))
    # bound first, so the pane has a page behind it to comment through
    assert record["bound"] == [str(tmp / "plan.md")]
    assert capsys.readouterr().out.strip() == "http://127.0.0.1:7531/p/abc.def/"
    [pane] = record["pane"]
    # av itself is the pane's process first: it marks the pane open, then becomes the renderer
    opened = f"exec {av.HERE / 'av.py'} pane {av.pane_lock(tmp / 'plan.md')}"
    assert pane[1] == "run" and pane[2] == f"{opened} glow --tui {tmp / 'plan.md'}"
    # the pane's own status line must not land in stdout, which carries the URL alone
    assert record["pane_stdout"] is av.sys.stderr
    assert record["browser"] == []


def test_html_page_opens_in_a_pane_as_a_read_only_render(surfaces, capsys):
    cli, record, tmp = surfaces
    cli("page", str(tmp / "report.html"))
    assert record["bound"] == [str(tmp / "report.html")]
    [pane] = record["pane"]
    # chat off: the terminal browser can't run the page's comment script, so the pane shows the page alone
    opened = f"exec {av.HERE / 'av.py'} pane {av.pane_lock(tmp / 'report.html')}"
    assert pane[2] == f"{opened} cha 'http://127.0.0.1:7531/p/abc.def/?chat=off'"
    assert record["browser"] == []


def test_without_a_pane_the_browser_opens_instead(surfaces, capsys):
    cli, record, tmp = surfaces
    record["pane_exit"] = 1  # side-pane found no terminal it can split
    cli("doc", str(tmp / "plan.md"))
    assert len(record["pane"]) == 1  # the pane was tried first
    assert record["browser"] == ["http://127.0.0.1:7531/p/abc.def/"]


def test_in_tab_opens_the_browser_and_no_pane(surfaces, capsys):
    cli, record, tmp = surfaces
    cli("page", str(tmp / "report.html"), "--in", "tab")
    assert record["pane"] == []
    assert record["browser"] == ["http://127.0.0.1:7531/p/abc.def/"]


def test_without_the_terminal_browser_an_html_page_opens_in_the_browser(surfaces, capsys):
    cli, record, tmp = surfaces
    record["installed"] = {"glow"}
    cli("page", str(tmp / "report.html"))
    assert record["pane"] == []  # no pane that would only show "command not found"
    assert record["browser"] == ["http://127.0.0.1:7531/p/abc.def/"]
    assert "cha is not installed" in capsys.readouterr().err


def test_a_file_whose_pane_is_still_open_gets_no_second_one(surfaces, capsys):
    cli, record, tmp = surfaces
    held = av.hold_pane(av.pane_lock(tmp / "plan.md"))  # what the open pane's renderer holds
    cli("doc", str(tmp / "plan.md"))
    # bound and printed all the same: a repeat call is how another session takes the file over
    assert record["bound"] == [str(tmp / "plan.md")]
    shown = capsys.readouterr()
    assert shown.out.strip() == "http://127.0.0.1:7531/p/abc.def/"
    assert "already open" in shown.err
    assert record["pane"] == [] and record["browser"] == []
    os.close(held)  # the pane is gone
    cli("doc", str(tmp / "plan.md"))
    assert len(record["pane"]) == 1


def test_an_open_pane_for_one_file_does_not_stop_another(surfaces):
    cli, record, tmp = surfaces
    held = av.hold_pane(av.pane_lock(tmp / "plan.md"))
    cli("page", str(tmp / "report.html"))
    os.close(held)
    assert len(record["pane"]) == 1


def test_the_panes_process_takes_the_lock_then_becomes_the_renderer(surfaces, monkeypatch):
    cli, record, tmp = surfaces
    lock = av.pane_lock(tmp / "plan.md")
    seen: dict[str, Any] = {}

    def execvp(program, argv):
        seen.update(program=program, argv=argv, open=av.pane_open(lock))

    monkeypatch.setattr(av.os, "execvp", execvp)
    cli("pane", str(lock), "glow", "--tui", "plan.md")
    assert seen == {"program": "glow", "argv": ["glow", "--tui", "plan.md"], "open": True}
