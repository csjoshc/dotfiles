"""`av tb` and `av tb take <id>`: the robot contract — stdout is exactly one JSON object under
--json, diagnostics go to stderr, and the exit status says what happened (0 done, 1 failure,
2 usage, 3 refused, 4 no such task). The server is faked at api_get/api_post; av.py decides the
wiring."""

import email
import http.client
import io
import json
import os
import sys
import urllib.parse
from argparse import Namespace
from datetime import UTC, datetime
from pathlib import Path

import fake_bd
import pytest

import av

pytestmark = pytest.mark.pure

SESSION = {"harness": "codex", "session_id": "s-9", "rex_block": None, "pid": 4242}
TASK = {"id": "t-1", "title": "a stopped task", "state": "stopped", "label": "Stopped",
        "updated": "2026-11-16T12:00:00+00:00", "worktree": "/p/.worktrees/t-1", "branch": "task/t-1",
        "agent": None, "take": ""}
RUNNING = {"ok": False, "kind": "refused", "error": "t-1 is Working: its agent (codex s-1) runs it",
           "agent": {"harness": "codex", "session": "s-1", "where": "board"}}


@pytest.fixture()
def api(monkeypatch, tmp_path):
    """The server as the CLI reaches it: ensure() passes, and api_get/api_post answer the dicts the
    test queues, in order."""
    made: dict[str, list] = {"gets": [], "posts": [], "answers": []}
    monkeypatch.setattr(av, "ensure", lambda: None)
    monkeypatch.setattr(av, "git_top", lambda: str(tmp_path))
    monkeypatch.setattr(av, "session_env", lambda: dict(SESSION))

    def api_get(path):
        made["gets"].append(path)
        return made["answers"].pop(0)

    def api_post(path, body, timeout=5):
        made["posts"].append((path, body))
        return made["answers"].pop(0)

    monkeypatch.setattr(av, "api_get", api_get)
    monkeypatch.setattr(av, "api_post", api_post)
    return made


def exits(fn, *args):
    try:
        fn(*args)
    except SystemExit as e:
        return e.code
    return 0


def test_tb_json_prints_one_object_on_stdout(api, capsys):
    api["answers"].append({"ok": True, "tasks": [TASK]})
    assert exits(av.cmd_tb, Namespace(action=None, json=True)) == 0
    out, err = capsys.readouterr()
    assert json.loads(out) == {"ok": True, "tasks": [TASK]}
    assert err == ""
    [asked] = api["gets"]
    assert asked.startswith("/api/tb?project=")


def test_tb_lists_the_tasks(api, capsys):
    api["answers"].append({"ok": True, "tasks": [TASK, dict(TASK, id="t-2", state="working",
                             agent={"harness": "codex", "session": "s-1", "where": "board"}, take="runs it")]})
    assert exits(av.cmd_tb, Namespace(action=None, json=False)) == 0
    out, _ = capsys.readouterr()
    rows = [line.split("\t") for line in out.splitlines()]
    assert [row[0] for row in rows] == ["t-1", "t-2"]
    assert rows[0][1] == "stopped" and rows[1][1] == "working" and "codex" in rows[1][2]



def test_tb_take_exit_codes(api, capsys):
    api["answers"].append(dict(RUNNING))
    assert exits(av.cmd_tb, Namespace(action="take", id="t-1", json=True)) == 3
    said = json.loads(capsys.readouterr().out)
    assert said["ok"] is False and said["agent"]["where"] == "board"
    api["answers"].append({"ok": False, "kind": "missing", "error": "no such task", "agent": None})
    assert exits(av.cmd_tb, Namespace(action="take", id="t-404", json=True)) == 4
    assert json.loads(capsys.readouterr().out)["ok"] is False
    # A failure answer is 1; the JSON object still lands on stdout.
    api["answers"].append({"ok": False, "kind": "failure", "error": "the tracker did not answer", "agent": None})
    assert exits(av.cmd_tb, Namespace(action="take", id="t-1", json=True)) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False



def test_tb_json_contract_with_take_ready(api, capsys):
    """A take of a Ready task answers the same one-object contract as any take: exactly one JSON
    object on stdout, nothing on stderr, exit 0."""
    ready = {"ok": True, "bead": "t-2", "worktree": "/p/.worktrees/t-2", "branch": "task/t-2"}
    api["answers"].append(ready)
    assert exits(av.cmd_tb, Namespace(action="take", id="t-2", json=True)) == 0
    out, err = capsys.readouterr()
    assert json.loads(out) == ready and err == ""
    [post] = api["posts"]
    assert post[0] == "/api/tb/take" and post[1]["bead"] == "t-2"


def test_tb_take_posts_the_session_and_prints_the_worktree(api, capsys):
    api["answers"].append({"ok": True, "bead": "t-1", "worktree": "/p/.worktrees/t-1", "branch": "task/t-1"})
    assert exits(av.cmd_tb, Namespace(action="take", id="t-1", json=False)) == 0
    out, _ = capsys.readouterr()
    assert out == "/p/.worktrees/t-1\n"
    _, body = api["posts"][0]
    # The pid is this command's own, so the server's worktree check leaves out the caller's whole
    # process tree: the session it runs in, the shell between, and itself.
    assert body["session"] == "s-9" and body["harness"] == "codex" and body["pid"] == os.getpid()
    assert body["bead"] == "t-1" and Path(body["project"]) == Path(body["project"]).resolve()



def test_tb_take_without_a_session_to_bind_refuses(api, capsys, monkeypatch):
    monkeypatch.setattr(av, "session_env", lambda: {"harness": None, "session_id": None, "pid": None})
    assert exits(av.cmd_tb, Namespace(action="take", id="t-1", json=True)) == 3
    assert json.loads(capsys.readouterr().out)["ok"] is False
    assert api["posts"] == []



def test_av_task_bulk_per_item_answers(capsys, monkeypatch, tmp_path):
    """`av task apply` answers per item: the items av or bd can do land, and a bad item's answer names
    its own refusal, the ones after it run all the same."""
    bd = fake_bd.FakeBd(datetime(2026, 12, 5, 12, 0, tzinfo=UTC))
    monkeypatch.setattr(av, "git_top", lambda: str(tmp_path))
    fake_bd.answer_writes(monkeypatch, lambda project, argv: (bd.run(argv), bd.printed))
    items = [
        {"verb": "create", "title": "a good task"},
        {"verb": "create", "title": "under a parent nobody holds", "parent": "t-404"},
        {"verb": "edit", "bead": "t-1", "priority": "9"},
        {"verb": "create", "title": "the last task"},
    ]
    request = tmp_path / "items.jsonl"
    request.write_text("\n".join(json.dumps(item) for item in items))

    monkeypatch.setattr(sys, "argv", ["av", "task", "apply", "--file", str(request), "--json"])
    assert exits(av.main) == 3

    said = json.loads(capsys.readouterr().out)  # exactly one object on stdout
    assert said["ok"] is False
    assert [item["ok"] for item in said["items"]] == [True, False, False, True]
    assert [item["verb"] for item in said["items"]] == ["create", "create", "edit", "create"]
    # The good items landed: the bad ones stopped nothing after them.
    assert len(bd.beads) == 2 and said["items"][0]["bead"] in bd.beads
    # Each bad item's answer names its own refusal: bd's sentence, and av's rule.
    assert "parent issue t-404 not found" in said["items"][1]["said"]
    assert said["items"][2]["said"] == "a task's priority is 0 to 4, as 0 or P0"


def test_tb_json_prints_one_failure_object_when_the_server_cannot_answer(api, capsys, monkeypatch):
    """Through av.main() with real argv: a server that cannot be reached, did not start, or answers
    400 or 502 still leaves exactly one `{"ok": false, "kind": "failure", "said": ...}` object on
    stdout under --json, with exit 1."""

    def said(*argv: str) -> dict:
        monkeypatch.setattr(sys, "argv", ["av", *argv])
        assert exits(av.main) == 1
        out = capsys.readouterr().out
        body = json.loads(out)  # exactly one object on stdout: anything more would not parse
        assert body["ok"] is False and body["kind"] == "failure" and body["said"]
        return body

    def broke(exc):
        def api_get(path):
            raise exc

        def api_post(path, body, timeout=5):
            raise exc

        return api_get, api_post

    # The server did not start: ensure() gives up with RuntimeError.
    monkeypatch.setattr(av, "ensure", lambda: (_ for _ in ()).throw(RuntimeError("av server did not start")))
    assert "did not start" in said("tb", "--json")["said"]
    assert "did not start" in said("tb", "take", "t-1", "--json")["said"]
    # It cannot be reached: urlopen raises URLError.
    monkeypatch.setattr(av, "ensure", lambda: None)
    get, post = broke(urllib.error.URLError("connection refused"))
    monkeypatch.setattr(av, "api_get", get)
    monkeypatch.setattr(av, "api_post", post)
    assert "refused" in said("tb", "--json")["said"]
    assert "refused" in said("tb", "take", "t-1", "--json")["said"]
    # It answers 400 or 502: the body's words are the reason.
    headers = email.message.Message()
    get, post = broke(urllib.error.HTTPError("u", 400, "Bad Request", headers, io.BytesIO(b"bad project")))
    monkeypatch.setattr(av, "api_get", get)
    assert said("tb", "--json")["said"] == "bad project"
    get, post = broke(urllib.error.HTTPError("u", 502, "Bad Gateway", headers, io.BytesIO(b"upstream down")))
    monkeypatch.setattr(av, "api_post", post)
    assert said("tb", "take", "t-1", "--json")["said"] == "upstream down"



def test_tb_json_prints_one_failure_object_for_each_way_the_request_fails(api, capsys, monkeypatch):
    """Through av.main() with real argv: every way the request can fail — a timeout, a connection the
    server dropped, an answer that is not JSON, and any other OSError or ValueError — leaves exactly
    one {"ok": false, "kind": "failure", "said": <why>} object on stdout under --json, exit 1, and no
    traceback."""

    def fails(*argv: str) -> dict:
        monkeypatch.setattr(sys, "argv", ["av", *argv])
        assert exits(av.main) == 1
        out, err = capsys.readouterr()
        body = json.loads(out)  # exactly one object on stdout: anything more would not parse
        assert set(body) == {"ok", "kind", "said"}
        assert body["ok"] is False and body["kind"] == "failure" and body["said"]
        assert "Traceback" not in err
        return body

    def broke(exc):
        def api_get(path):
            raise exc

        def api_post(path, body, timeout=5):
            raise exc

        return api_get, api_post

    for exc in (
        TimeoutError("request timed out"),
        http.client.RemoteDisconnected("Remote end closed connection without response"),
        json.JSONDecodeError("Expecting value", "the page is not JSON", 0),
        ConnectionResetError("connection reset by peer"),
        ValueError("the answer could not be read"),
    ):
        get, post = broke(exc)
        monkeypatch.setattr(av, "api_get", get)
        monkeypatch.setattr(av, "api_post", post)
        fails("tb", "--json")
        fails("tb", "take", "t-1", "--json")



def test_tb_json_prints_the_servers_failure_words_under_said(api, capsys, monkeypatch):
    """A failure answer the server words under `error` prints under `said`: every failure object the
    command prints has the one shape {"ok": false, "kind": "failure", "said": <why>}."""
    down = {"ok": False, "kind": "failure", "error": "the tracker of /p could not be read", "agent": None}
    one = {"ok": False, "kind": "failure", "said": "the tracker of /p could not be read"}
    api["answers"].append(dict(down))
    monkeypatch.setattr(sys, "argv", ["av", "tb", "--json"])
    assert exits(av.main) == 1
    assert json.loads(capsys.readouterr().out) == one
    api["answers"].append(dict(down))
    monkeypatch.setattr(sys, "argv", ["av", "tb", "take", "t-1", "--json"])
    assert exits(av.main) == 1
    assert json.loads(capsys.readouterr().out) == one



def test_tb_take_waits_sixty_seconds_and_the_list_five(capsys, monkeypatch, tmp_path):
    """A take may restore a worktree, whose fetch may take 30 s, so its request waits 60; the list
    keeps its 5. Through av.main() with the real api_get/api_post, the server faked at urlopen."""
    monkeypatch.setattr(av, "ensure", lambda: None)
    monkeypatch.setattr(av, "git_top", lambda: str(tmp_path))
    monkeypatch.setattr(av, "session_env", lambda: dict(SESSION))
    monkeypatch.setenv("AV_PORT", "7530")
    monkeypatch.setenv("AV_STATE", str(tmp_path / "state"))
    waits = []

    class _Response:
        def __init__(self, body):
            self._body = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self._body

    def urlopen(req, timeout=None):
        waits.append((req.get_method(), timeout))
        if req.get_method() == "POST":
            return _Response(b'{"ok": true, "bead": "t-1", "worktree": "/w", "branch": "task/t-1"}')
        return _Response(b'{"ok": true, "tasks": []}')

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(sys, "argv", ["av", "tb", "--json"])
    assert exits(av.main) == 0
    assert waits == [("GET", 5)]
    waits.clear()
    monkeypatch.setattr(sys, "argv", ["av", "tb", "take", "t-1", "--json"])
    assert exits(av.main) == 0
    assert waits == [("POST", 60)]

