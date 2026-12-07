"""The routes' one error contract: a refusal is a 4xx in av's own words, naming the field a body or a query
lacks; any other failure, an OSError included, is 500 "internal error" on every listener, with its trace in
the server's log and none of its text in the answer. In-process servers (the `servers` fixture)."""

import http.client
import json

import pytest
from avlib import core, deliver, render
from avlib.routes import common, riddle_read, shell
from opened import open_page
from server_support import as_the_shell, call, page

pytestmark = pytest.mark.pure

SECRET = "/Users/someone/secret/path"


def get(port: int, path: str) -> tuple[int, str]:
    c = http.client.HTTPConnection(core.HOST, port)
    c.request("GET", path, headers={"Authorization": f"Bearer {core.token()}"})
    r = c.getresponse()
    return r.status, r.read().decode()


def test_a_missing_field_is_refused_in_words_that_name_it(servers, tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text("# Doc\n")
    signed = open_page(doc)
    asked = {
        "kind": lambda: page("POST", f"/p/{signed}/request", {"text": "x"})[::2],
        "text": lambda: page("POST", f"/p/{signed}/request", {"kind": "chat"})[::2],
        "kind ": lambda: call(servers, "/api/request", {"path": str(doc), "text": "x"}),
        "phase": lambda: call(servers, "/api/respond", {"path": str(doc)}),
        "path": lambda: call(servers, "/api/respond", {"phase": "done"}),
        "harness": lambda: call(servers, "/api/tb/take", {"project": str(tmp_path), "bead": "p-1", "session": "s"}),
    }
    for name, ask in asked.items():
        status, said = ask()
        # Words, not the bare key a KeyError would quote.
        assert status == 400 and name.strip() in said.decode() and " " in said.decode().strip(), (name, status, said)
    for path, name in (("/api/tasks", "project"), ("/api/tb", "project"), ("/api/pending", "path")):
        status, said = get(servers, path)
        assert status == 400 and name in said and " " in said.strip(), (path, status, said)


def test_a_path_past_the_filesystem_limit_names_no_file(tmp_path):
    # macOS resolves /tmp through a symlink and refuses this before the stat; Linux stats it and gets
    # ENAMETOOLONG, which used to escape file_in and reach the client as a 500.
    root = tmp_path / "site"
    root.mkdir()
    (root / "ok.txt").write_text("ok\n")
    assert common.file_in(root, "ok.txt") == root.resolve() / "ok.txt"
    assert common.file_in(root, "/".join(["a"] * 3000)) is None



def _failing(error: Exception):
    def fail(*args, **kwargs):
        raise error

    return fail


def test_500_carries_request_id_echoed(servers, tmp_path, monkeypatch, capsys):
    doc = tmp_path / "doc.md"
    doc.write_text("# Doc\n")
    signed = open_page(doc)
    monkeypatch.setattr(deliver, "submit_requests", _failing(RuntimeError(SECRET)))
    host = f"{core.HOST}:{core.page_port()}"
    c = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    c.request("POST", f"/p/{signed}/request", json.dumps({"kind": "chat", "text": "x"}), as_the_shell(host))
    r = c.getresponse()
    body = r.read()
    ref = r.getheader("X-AV-Request-Id")
    assert (r.status, body) == (500, b"internal error")
    # The same id names the one log line, so a report of the 500 can name the trace to read.
    assert ref and ref in capsys.readouterr().out


@pytest.mark.parametrize("error", [KeyError(SECRET), IndexError(SECRET), OSError(5, "I/O error", SECRET), RuntimeError(SECRET)],
                         ids=["KeyError", "IndexError", "OSError", "RuntimeError"])
def test_a_failure_of_avs_own_is_500_in_two_words_and_logged(servers, tmp_path, monkeypatch, capsys, error):
    doc = tmp_path / "doc.md"
    doc.write_text("# Doc\n")
    signed = open_page(doc)
    monkeypatch.setattr(deliver, "submit_requests", _failing(error))
    monkeypatch.setattr(shell, "choose_theme", _failing(error))
    answers = [
        call(servers, "/api/request", {"path": str(doc), "kind": "chat", "text": "x"}),
        page("POST", f"/p/{signed}/request", {"kind": "chat", "text": "x"})[::2],
        page("POST", f"/p/{signed}/theme", {"theme": "dark"})[::2],
    ]
    monkeypatch.setattr(riddle_read, "get", _failing(error))
    answers.append(page("GET", f"/p/{signed}/thoughts")[::2])
    monkeypatch.setattr(render, "render_markdown", _failing(error))
    answers.append(page("GET", f"/p/{signed}/")[::2])
    assert answers == [(500, b"internal error")] * len(answers)
    logged = capsys.readouterr().out
    assert logged.count(f"{type(error).__name__}") >= len(answers) and SECRET in logged

