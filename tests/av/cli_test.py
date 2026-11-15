"""`av hook agent`: what each harness's hook prints back, and whose hook it answers. Pure."""

import io
import json
import socket
import threading
from argparse import Namespace
from http.server import BaseHTTPRequestHandler, HTTPServer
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


PAGE_URL = "http://127.0.0.1:7531/p/abc.def/"


@pytest.fixture()
def surfaces(monkeypatch, tmp_path):
    """Run `av doc` / `av page` beside plan.md and report.html, with every outside effect recorded: (run, record)."""
    record: dict[str, Any] = {"started": [], "bound": [], "browser": []}
    monkeypatch.setattr(av.server, "ensure", lambda: record["started"].append("server"))
    # An exec would replace the test process, and the pure guard in conftest.py does not see one.
    monkeypatch.setattr(av.os, "execvp", lambda program, argv: pytest.fail(f"exec of {program}"))

    def show(path, agent):
        record["bound"].append(str(path))
        return {"url": PAGE_URL, "id": "abc.def", "agent": None}

    monkeypatch.setattr(av, "show", show)
    monkeypatch.setattr(av, "open_url", lambda url: record["browser"].append(url))
    (tmp_path / "plan.md").write_text("# plan\n")
    (tmp_path / "report.html").write_text("<h1>report</h1>")
    monkeypatch.chdir(tmp_path)

    def cli(*argv):
        monkeypatch.setattr("sys.argv", ["av", *argv])
        av.main()

    return cli, record, tmp_path


def test_doc_prints_the_page_url_and_opens_the_browser(surfaces, capsys):
    cli, record, tmp = surfaces
    cli("doc", "plan.md")
    assert record["bound"] == [str(tmp / "plan.md")]
    assert capsys.readouterr().out == PAGE_URL + "\n"
    assert record["browser"] == [PAGE_URL]


@pytest.mark.parametrize(("command", "file"), [("doc", "plan.md"), ("page", "report.html")])
def test_in_tab_is_the_same_as_no_flag(surfaces, capsys, command, file):
    cli, record, tmp = surfaces
    cli(command, file)
    cli(command, file, "--in", "tab")
    assert capsys.readouterr().out == (PAGE_URL + "\n") * 2
    assert record["bound"] == [str(tmp / file)] * 2
    assert record["browser"] == [PAGE_URL] * 2


@pytest.mark.parametrize("place", ["split", "float", "here"])
@pytest.mark.parametrize(
    ("command", "target"),
    [("doc", "plan.md"), ("page", "report.html"), ("page", "http://localhost:3000/")],
)
def test_a_pane_mode_fails_with_one_hint_line_and_opens_nothing(surfaces, capsys, command, target, place):
    cli, record, _ = surfaces
    with pytest.raises(SystemExit) as stopped:
        cli(command, target, "--in", place)
    assert stopped.value.code == 1
    shown = capsys.readouterr()
    assert shown.out == ""
    [hint] = shown.err.splitlines()
    assert hint.startswith("av: ") and f"--in {place}" in hint and "--in tab" in hint
    assert record == {"started": [], "bound": [], "browser": []}


REFUSAL = "selection must be a string of at most 500 characters"


@pytest.fixture()
def refusing_server(monkeypatch):
    """An API origin that answers every post with 400 and REFUSAL as its body, the way the server refuses one."""

    class Refuse(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(400)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(REFUSAL.encode())

        def log_message(self, format, *args):
            pass  # no request line on the test's stderr

    httpd = HTTPServer(("127.0.0.1", 0), Refuse)
    threading.Thread(target=httpd.serve_forever, args=(0.02,), daemon=True).start()
    monkeypatch.setenv("AV_PORT", str(httpd.server_port))
    # The real one asks /health and, with no answer it likes, starts a server process.
    monkeypatch.setattr(av.server, "ensure", lambda: None)
    yield
    httpd.shutdown()
    httpd.server_close()


def run_av(monkeypatch, capsys, *argv):
    """Run `av <argv>` to its exit: (exit status, stdout, stderr)."""
    monkeypatch.setattr("sys.argv", ["av", *argv])
    with pytest.raises(SystemExit) as stopped:
        av.main()
    shown = capsys.readouterr()
    return stopped.value.code, shown.out, shown.err


@pytest.mark.parametrize(
    "argv",
    [
        ("message", "send", "--file", "plan.md", "--text", "tighten this"),
        ("message", "respond", "plan.md", "done", "abc1"),
    ],
)
def test_a_refused_request_prints_the_servers_reason(refusing_server, monkeypatch, capsys, argv):
    # All of stderr is the reason: nothing calls a server that answered unreachable.
    assert run_av(monkeypatch, capsys, *argv) == (1, "", f"av: {REFUSAL}\n")


def test_a_server_that_does_not_answer_is_reported_as_unreachable(monkeypatch, capsys):
    # red-first: exempt preservation; this line is the one a refused request used to get too, and it stays
    # for a server that gives no answer at all.
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    monkeypatch.setenv("AV_PORT", str(listener.getsockname()[1]))
    listener.close()  # nothing listens on the port any more: a connection to it is refused
    monkeypatch.setattr(av.server, "ensure", lambda: None)
    status, out, err = run_av(monkeypatch, capsys, "message", "respond", "plan.md", "done", "abc1")
    assert (status, out) == (1, "")
    assert err.startswith("av: server unreachable: ") and len(err.splitlines()) == 1
