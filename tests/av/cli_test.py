"""`av` commands short of the hook: refusals, the pages it opens, the board, the agent choice and
stopping the server. Pure."""

import io
import json
import os
import signal
import socket
import threading
import urllib.parse
from argparse import Namespace
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from avlib import core, registry
from avlib.board import live, paths, repos
from cli_support import PAGE_URL, record_browser
from fake_bd import answer_reads

import av

pytestmark = pytest.mark.pure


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
def refusing_server(monkeypatch, request):
    """An API origin that answers every post with 400 and REFUSAL as its body, the way the server refuses one;
    a test may name another (status, content type, body) as the fixture's param."""
    status, kind, sent = getattr(request, "param", (400, "application/json", json.dumps({"done": False, "said": REFUSAL})))

    class Refuse(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.end_headers()
            self.wfile.write(sent.encode())

        def log_message(self, format, *args):
            pass  # no request line on the test's stderr

    httpd = HTTPServer(("127.0.0.1", 0), Refuse)
    threading.Thread(target=httpd.serve_forever, args=(0.002,), daemon=True).start()
    monkeypatch.setenv("AV_PORT", str(httpd.server_port))
    # The real one asks /health and, with no answer it likes, starts a server process.
    monkeypatch.setattr(av, "ensure", lambda: None)
    yield sent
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


@pytest.mark.parametrize(
    "refusing_server",
    [(500, "text/plain", "internal error"), (401, "text/plain", "unauthorized")],
    indirect=True,
)
@pytest.mark.parametrize(
    "argv",
    [
        ("message", "send", "--file", "plan.md", "--text", "tighten this"),
        ("message", "respond", "plan.md", "done", "abc1"),
    ],
)
def test_an_error_status_that_is_no_refusal_fails_with_the_servers_words(refusing_server, monkeypatch, capsys, argv):
    # Not the {done: false, said} shape: nothing was held or answered, so the command must not succeed.
    assert run_av(monkeypatch, capsys, *argv) == (1, "", f"av: {refusing_server}\n")


def test_a_server_that_does_not_answer_is_reported_as_unreachable(monkeypatch, capsys):
    # red-first: exempt preservation; this line is the one a refused request used to get too, and it stays
    # for a server that gives no answer at all.
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    monkeypatch.setenv("AV_PORT", str(listener.getsockname()[1]))
    listener.close()  # nothing listens on the port any more: a connection to it is refused
    monkeypatch.setattr(av, "ensure", lambda: None)
    status, out, err = run_av(monkeypatch, capsys, "message", "respond", "plan.md", "done", "abc1")
    assert (status, out) == (1, "")
    assert err.startswith("av: server unreachable: ") and len(err.splitlines()) == 1


def test_av_page_prints_a_url_on_the_pages_hostname_and_av_doc_one_on_127_0_0_1(servers, monkeypatch, capsys, tmp_path):
    opened: list[str] = []
    record_browser(monkeypatch, opened)
    monkeypatch.setattr(av, "harness_process", lambda: None)  # the real one runs ps
    files = {"page": tmp_path / "report.html", "doc": tmp_path / "plan.md"}
    files["page"].write_text("<h1>report</h1>")
    files["doc"].write_text("# plan\n")
    printed = {}
    for command, file in files.items():
        monkeypatch.setattr("sys.argv", ["av", command, str(file)])
        av.main()
        [url] = capsys.readouterr().out.splitlines()
        printed[command] = urllib.parse.urlsplit(url)
    assert opened == [url.geturl() for url in printed.values()]
    # The page id is the one the registry holds for the file; the id in the path is that id, signed.
    page_ids = {subject: page_id for page_id, subject in registry.load_pages().items()}
    for command, file in files.items():
        page_id = page_ids[os.path.realpath(file)]
        signed = printed[command].path.removeprefix("/p/").removesuffix("/")
        assert printed[command].path == f"/p/{signed}/" and core.verify(signed) == page_id, command
        host = f"{page_id}.localhost" if command == "page" else "127.0.0.1"
        assert (printed[command].scheme, printed[command].netloc) == ("http", f"{host}:{core.page_port()}"), command


def test_a_server_that_cannot_bind_a_port_names_it(held_ports, monkeypatch, capsys):
    api_port, shell_port, content_port = (held.getsockname()[1] for held in held_ports)
    for free in held_ports[:2]:
        free.close()  # the content port stays taken, by the third socket
    held_ports[2].listen()  # listening, not merely bound: SO_REUSEADDR would let a second bind succeed

    def started(signum, frame):
        raise AssertionError("the server started")

    # A server that starts runs until it is stopped: the alarm makes that a failure of this test, not a hang.
    before = signal.signal(signal.SIGALRM, started)
    signal.setitimer(signal.ITIMER_REAL, 5)
    try:
        status, out, err = run_av(monkeypatch, capsys, "server", "run")
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
    assert status not in (0, None) and out == ""
    [line] = err.splitlines()
    assert line.startswith("av: ") and f"127.0.0.1:{content_port}" in line
    assert str(api_port) not in line and str(shell_port) not in line
    # The two ports bound before the one that was taken are free again.
    for port in (api_port, shell_port):
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", port), timeout=1)


def test_board_sweep_prints_findings_and_opens_nothing(surfaces, monkeypatch, capsys):
    # red-first: exempt preservation; the claim here now carries the lease bd gives one, and its fix is the reclaim as before.
    cli, record, tmp = surfaces
    held = {"id": "p-1", "title": "held", "status": "in_progress", "updated_at": "2020-01-01T00:00:00Z", "lease_expires_at": "2020-01-01T00:05:00Z"}
    answers = {"export": json.dumps(held), "ready": "[]"}
    monkeypatch.setattr(av.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(av, "git_top", lambda: str(tmp))
    answer_reads(monkeypatch, lambda project, *args: answers[args[0]])
    monkeypatch.setattr(live, "ensure_watcher", lambda top: record["started"].append("watcher"))
    cli("board", "sweep")
    assert capsys.readouterr().out == "p-1\tstale-claim\tbd reclaim --id p-1\n"
    cli("board", "sweep", "--json")
    [found] = json.loads(capsys.readouterr().out)
    assert found["bead"] == "p-1" and found["rule"] == "stale-claim" and found["command"] == "bd reclaim --id p-1"
    assert found["what"]
    # Both ran to the end (exit 0) with no server, watcher, page or browser.
    assert record == {"started": [], "bound": [], "browser": []}
    assert not paths.page_path(tmp).exists()
    # Nothing wrong: nothing printed, and an empty list for a reader of JSON.
    answers["export"] = json.dumps({**held, "status": "open"})
    cli("board", "sweep")
    cli("board", "sweep", "--json")
    assert capsys.readouterr().out == "[]\n"


def test_board_opens_the_one_board_at_this_repos_filter(surfaces, monkeypatch, capsys):
    cli, record, tmp = surfaces
    monkeypatch.setattr(av.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(av, "git_top", lambda: str(tmp))
    answers = {"export": json.dumps({"id": "p-1", "title": "held", "status": "open"}), "ready": "[]"}
    answer_reads(monkeypatch, lambda project, *args: answers[args[0]])
    monkeypatch.setattr(live, "ensure_watcher", lambda top: record["started"].append("watcher"))
    cli("board")
    hub = paths.hub_path()
    # The repo's board page is bound for its key (the page id's first part, "abc"), then the hub opens
    # filtered to it: the hub's file is written once, as the one-line record.
    assert record == {"started": ["watcher", "server"], "bound": [str(paths.page_path(tmp)), str(hub)],
                      "browser": [PAGE_URL + "#repo=abc"]}
    assert hub.read_text() == repos.RECORD
    shown = capsys.readouterr()
    assert shown.out == PAGE_URL + "#repo=abc\n" and str(hub) in shown.err


def test_board_all_with_no_board_registered_opens_nothing(surfaces, monkeypatch, capsys):
    cli, record, tmp = surfaces
    monkeypatch.setattr(av.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(av, "git_top", lambda: pytest.fail("the hub is of no one repo"))
    # A page that is no board does not count.
    registry.save_page("doc", str(tmp / "report.html"))
    with pytest.raises(SystemExit) as stopped:
        cli("board", "--all")
    assert stopped.value.code == 1
    shown = capsys.readouterr()
    assert shown.out == ""
    [reason] = shown.err.splitlines()
    assert reason.startswith("av: ") and "no board" in reason
    assert record == {"started": [], "bound": [], "browser": []}
    assert not paths.hub_path().exists()


def test_board_all_writes_the_hub_and_opens_it(surfaces, monkeypatch, capsys):
    cli, record, tmp = surfaces
    monkeypatch.setattr(av.shutil, "which", lambda name: f"/bin/{name}")
    answers = {"export": json.dumps({"id": "p-1", "title": "held", "status": "in_progress"}), "ready": "[]"}
    read = []

    def bd(project, *args):
        read.append((project, args[0]))
        return None if project.name == "broken" else answers[args[0]]

    answer_reads(monkeypatch, bd)
    monkeypatch.setattr(live, "ensure_watcher", lambda top: record["started"].append("watcher"))
    projects = [tmp.resolve() / name for name in ("alpha", "broken")]
    for project in projects:
        paths.page_path(project).parent.mkdir(parents=True)
        paths.page_path(project).write_text("<p>board</p>")
        registry.save_page(f"id-{project.name}", str(paths.page_path(project)))
    cli("board", "--all")
    hub = paths.hub_path()
    assert record == {"started": ["server"], "bound": [str(hub)], "browser": [PAGE_URL]}
    shown = capsys.readouterr()
    assert shown.out == PAGE_URL + "\n" and str(hub) in shown.err
    # The hub's file is the one board's subject alone: no repo is read to write it, as the client reads them.
    assert read == [] and hub.read_text() == repos.RECORD


@pytest.mark.parametrize("choice", ["0", "-1", "-2", "3", "abc"])
def test_pick_agent_rejects_zero_negative_and_out_of_range_choices(monkeypatch, capsys, choice):
    sessions = [{"id": "s1", "cwd": "/a"}, {"id": "s2", "cwd": "/b"}]
    monkeypatch.setattr(av, "api_get", lambda path: {"sessions": sessions})
    monkeypatch.setattr(av.sys, "stdin", type("Tty", (), {"isatty": lambda self: True})())
    monkeypatch.setattr("builtins.input", lambda prompt="": choice)
    with pytest.raises(SystemExit) as stopped:
        av.pick_agent("b1")
    assert stopped.value.code == 1
    assert capsys.readouterr().err == "av: no such choice\n"


def test_pick_agent_accepts_valid_one_based_choices(monkeypatch):
    sessions = [{"id": "s1", "cwd": "/a"}, {"id": "s2", "cwd": "/b"}]
    monkeypatch.setattr(av, "api_get", lambda path: {"sessions": sessions})
    monkeypatch.setattr(av.sys, "stdin", type("Tty", (), {"isatty": lambda self: True})())
    monkeypatch.setattr("builtins.input", lambda prompt="": "1")
    assert av.pick_agent("b1") == "s1"
    monkeypatch.setattr("builtins.input", lambda prompt="": "2")
    assert av.pick_agent("b1") == "s2"


@pytest.mark.parametrize(
    ("pid_text", "ps_result"),
    [
        ("4242", Namespace(returncode=0, stdout="/usr/bin/sleep 60\n")),
        ("4242", Namespace(returncode=0, stdout="rex server run\n")),
        ("4242", Namespace(returncode=0, stdout="vim /path/to/av.py\n")),
        ("4242", Namespace(returncode=0, stdout="/bin/sh -c echo av server run\n")),
        ("4242", Namespace(returncode=1, stdout="")),
        ("0", Namespace(returncode=0, stdout="/usr/bin/python3 /repo/av/av.py server run\n")),
        ("-1", Namespace(returncode=0, stdout="/usr/bin/python3 /repo/av/av.py server run\n")),
    ],
    ids=[
        "unrelated-process",
        "other-server-run",
        "editor-on-av",
        "words-in-an-argument",
        "missing-process",
        "zero-pid",
        "negative-pid",
    ],
)
def test_server_stop_refuses_to_kill_unrelated_or_stale_pid(monkeypatch, capsys, pid_text, ps_result):
    pidfile = core.state_dir() / "server.pid"
    pidfile.write_text(pid_text)
    killed: list[tuple[int, int]] = []
    ps_calls: list[tuple[tuple, dict]] = []

    def fake_run(*args, **kwargs):
        ps_calls.append((args, kwargs))
        return ps_result

    monkeypatch.setattr(av.subprocess, "run", fake_run)
    monkeypatch.setattr(av.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    with pytest.raises(SystemExit) as stopped:
        av.cmd_server(Namespace(action="stop"))
    assert stopped.value.code == 1
    assert killed == []
    assert not pidfile.exists()
    assert "not an av server" in capsys.readouterr().err


@pytest.mark.parametrize(
    "line",
    ["/usr/local/bin/av server run --listening 5 6 7\n", "/opt/venv/bin/python /repo/av/av.py server run --listening 5 6 7\n"],
    ids=["the binary", "av.py"],
)
def test_server_stop_signals_genuine_av_server_pid(monkeypatch, capsys, line):
    # red-first: exempt preservation; both the binary and the interpreter form were the server before.
    pidfile = core.state_dir() / "server.pid"
    pidfile.write_text("54321\n")
    killed: list[tuple[int, int]] = []
    seen_kwargs: list[dict] = []

    def fake_run(cmd, **kwargs):
        seen_kwargs.append({"cmd": cmd, **kwargs})
        return Namespace(returncode=0, stdout=line)

    monkeypatch.setattr(av.subprocess, "run", fake_run)
    monkeypatch.setattr(av.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    av.cmd_server(Namespace(action="stop"))
    assert killed == [(54321, 15)]
    assert not pidfile.exists()
    assert capsys.readouterr().out == "stopped\n"
    assert seen_kwargs[0]["cmd"] == ["ps", "-ww", "-o", "args=", "-p", "54321"]
    assert seen_kwargs[0]["timeout"] == 5


def test_server_stop_boots_the_supervisor_out_before_signalling(monkeypatch, capsys):
    """Under launchd the job goes first, so it cannot restart the server the stop just ended."""
    pidfile = core.state_dir() / "server.pid"
    pidfile.write_text("54321\n")
    events: list[object] = []

    def fake_run(cmd, **kwargs):
        return Namespace(returncode=0, stdout="/usr/local/bin/av server run\n")

    monkeypatch.setattr(av.subprocess, "run", fake_run)
    monkeypatch.setattr(av.runtime, "supervised", lambda: True)
    monkeypatch.setattr(av.runtime, "bootout", lambda: events.append("bootout"))
    monkeypatch.setattr(av.os, "kill", lambda pid, sig: events.append((pid, sig)))
    av.cmd_server(Namespace(action="stop"))
    assert events == ["bootout", (54321, 15)]
    assert not pidfile.exists()
    assert capsys.readouterr().out == "stopped\n"

    # A bootout that fails stops nothing: no signal, and the pidfile stays for the next try.
    pidfile.write_text("54321\n")
    monkeypatch.setattr(av.runtime, "bootout", lambda: "launchctl would not")
    with pytest.raises(SystemExit) as stopped:
        av.cmd_server(Namespace(action="stop"))
    assert stopped.value.code == 1
    assert events == ["bootout", (54321, 15)]
    assert pidfile.exists()
    assert "launchctl would not" in capsys.readouterr().err


def test_server_stop_keeps_pidfile_when_ps_times_out(monkeypatch, capsys):
    pidfile = core.state_dir() / "server.pid"
    pidfile.write_text("54321\n")
    killed: list[tuple[int, int]] = []

    def timeout_run(*args, **kwargs):
        raise av.subprocess.TimeoutExpired(args[0], kwargs.get("timeout", 5))

    monkeypatch.setattr(av.subprocess, "run", timeout_run)
    monkeypatch.setattr(av.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    with pytest.raises(SystemExit) as stopped:
        av.cmd_server(Namespace(action="stop"))
    assert stopped.value.code == 1
    assert killed == []
    assert pidfile.exists()
    assert "could not verify" in capsys.readouterr().err


def test_ensure_closes_server_log_fd_in_parent(monkeypatch):
    handles: list[io.IOBase] = []
    up = iter([False, True])
    monkeypatch.setattr(av, "healthy", lambda: next(up))

    def fake_popen(argv, **kwargs):
        handles.append(kwargs["stdout"])

    monkeypatch.setattr(av.subprocess, "Popen", fake_popen)
    av.ensure()
    assert len(handles) == 1
    assert handles[0].closed


def test_harness_process_passes_timeout_and_returns_none_on_timeout(monkeypatch):
    seen: list[dict] = []

    def timeout_run(cmd, **kwargs):
        seen.append(kwargs)
        raise av.subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 5))

    monkeypatch.setattr(av.subprocess, "run", timeout_run)
    assert av.harness_process() is None
    assert seen[0]["timeout"] == 5


def test_server_stop_replaces_non_utf8_ps_output_instead_of_crashing(monkeypatch, capsys):
    pidfile = core.state_dir() / "server.pid"
    pidfile.write_text("4242\n")
    killed: list[tuple[int, int]] = []

    def fake_run(cmd, **kwargs):
        decoded = b"/usr/bin/sleep \xff\xfe\n".decode("utf-8", errors=kwargs.get("errors", "strict"))
        return Namespace(returncode=0, stdout=decoded)

    monkeypatch.setattr(av.subprocess, "run", fake_run)
    monkeypatch.setattr(av.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    with pytest.raises(SystemExit) as stopped:
        av.cmd_server(Namespace(action="stop"))
    assert stopped.value.code == 1
    assert killed == []
    assert not pidfile.exists()
    assert "not an av server" in capsys.readouterr().err


def test_harness_process_replaces_non_utf8_ps_output(monkeypatch):
    def fake_run(cmd, **kwargs):
        decoded = b"1 0 launchd\n2 1 \xff\xfe\n".decode("utf-8", errors=kwargs.get("errors", "strict"))
        return Namespace(returncode=0, stdout=decoded)

    monkeypatch.setattr(av.subprocess, "run", fake_run)
    assert av.harness_process() is None


@pytest.mark.parametrize(
    ("ps_result", "expected_code", "expected_killed"),
    [
        (Namespace(returncode=1, stdout=""), 1, []),
        (Namespace(returncode=0, stdout="/opt/venv/bin/python /repo/av/av.py server run\n"), None, [(100, 15)]),
    ],
    ids=["stale-after-handover", "signaled-after-handover"],
)
def test_server_stop_preserves_pidfile_replaced_during_handover(
    monkeypatch, capsys, ps_result, expected_code, expected_killed
):
    pidfile = core.state_dir() / "server.pid"
    pidfile.write_text("100\n")
    killed: list[tuple[int, int]] = []

    def handover_run(cmd, **kwargs):
        # Simulate a restart handover writing the new server's PID while ps verifies the old one.
        pidfile.write_text("200\n")
        return ps_result

    monkeypatch.setattr(av.subprocess, "run", handover_run)
    monkeypatch.setattr(av.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    if expected_code is not None:
        with pytest.raises(SystemExit) as stopped:
            av.cmd_server(Namespace(action="stop"))
        assert stopped.value.code == expected_code
    else:
        av.cmd_server(Namespace(action="stop"))
        assert capsys.readouterr().out == "stopped\n"
    assert killed == expected_killed
    assert pidfile.read_text().strip() == "200"


def test_server_stop_signals_the_launchd_entry_point(monkeypatch, capsys):
    # launchd runs the server as `python -m avlib.server` (runtime.plist_text), not `av server run`,
    # so stop must take that argv too or it unlinks a live pidfile and leaves the job running.
    pidfile = core.state_dir() / "server.pid"
    pidfile.write_text("54322\n")
    killed: list[tuple[int, int]] = []

    def fake_run(cmd, **kwargs):
        return Namespace(returncode=0, stdout="/usr/bin/python3 -m avlib.server\n")

    monkeypatch.setattr(av.subprocess, "run", fake_run)
    monkeypatch.setattr(av.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    av.cmd_server(Namespace(action="stop"))
    assert killed == [(54322, 15)]
    assert not pidfile.exists()
    assert capsys.readouterr().out == "stopped\n"


def test_server_stop_signals_av_symlink_server_pid(monkeypatch, capsys):
    # red-first: exempt preservation; the "av" basename branch in _is_av_server had no positive test
    pidfile = core.state_dir() / "server.pid"
    pidfile.write_text("54321\n")
    killed: list[tuple[int, int]] = []

    def fake_run(cmd, **kwargs):
        return Namespace(returncode=0, stdout="/opt/homebrew/bin/python3 /Users/test/.local/bin/av server run\n")

    monkeypatch.setattr(av.subprocess, "run", fake_run)
    monkeypatch.setattr(av.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    av.cmd_server(Namespace(action="stop"))
    assert killed == [(54321, 15)]
    assert not pidfile.exists()
    assert capsys.readouterr().out == "stopped\n"



def test_threads_names_the_versions_serving_at_once(monkeypatch, capsys):
    """A handover leaves two versions serving: the listing says so once, before any row."""
    monkeypatch.setattr(av, "ensure", lambda: None)
    monkeypatch.setattr(av, "api_get", lambda path: {"threads": [], "serving": ["aaaa1111", "bbbb2222"]})
    av.cmd_threads(Namespace(action=None, page=None))
    assert capsys.readouterr().out == (
        "pages are served by 2 versions (aaaa1111, bbbb2222); reload them before acting\n"
    )
    # One version serving is the ordinary case, and says nothing.
    monkeypatch.setattr(av, "api_get", lambda path: {"threads": [], "serving": ["aaaa1111"]})
    av.cmd_threads(Namespace(action=None, page=None))
    assert capsys.readouterr().out == ""
