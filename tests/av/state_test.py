"""The state sweep and the thread listing: dead sessions, pages of removed files, quiet
threads and orphan journals are reaped; /api/threads shows what's left. Pure."""

import argparse
import http.client
import json
import os
import time

import pytest
from avlib import core, deliver, registry, restart, server, subjects, threads

import av

pytestmark = pytest.mark.pure

STALE = server.STALE_SECONDS
DEAD_PID = 4194303  # above macOS's pid ceiling: never alive


def test_served_versions_keeps_only_the_recent_ones(tmp_path):
    restart.record_served(tmp_path, "aaaa", now=100)
    restart.record_served(tmp_path, "bbbb", now=200)
    assert restart.served_versions(tmp_path, now=210) == ["aaaa", "bbbb"]
    # A version past the window no longer serves; reading drops its file.
    assert restart.served_versions(tmp_path, now=100 + restart.SERVED_WINDOW + 1) == ["bbbb"]
    assert sorted(path.name for path in (tmp_path / restart.SERVED).iterdir()) == ["bbbb"]


def _seen(sid, pid, seen, name="omp"):
    """A session row with `seen` backdated: note_session stamps now."""
    registry.note_session(registry.SessionIdentity(sid, name, "b1", "/tmp", pid))
    data = registry.load()
    data["sessions"][sid]["seen"] = seen
    registry.save(data)


def _age(path, seconds=STALE + 60):
    old = time.time() - seconds
    os.utime(path, (old, old))


def api(port, method, path, body=None):
    c = http.client.HTTPConnection(core.HOST, port)
    c.request(
        method,
        path,
        json.dumps(body) if body is not None else None,
        {"Authorization": f"Bearer {core.token()}"},
    )
    res = c.getresponse()
    data = json.loads(res.read())
    c.close()
    return res.status, data


def test_dead_old_session_reaped():
    _seen("s-dead", DEAD_PID, time.time() - STALE - 60)
    registry.bind("/tmp/a.md", "s-dead")
    out = server.sweep_stale(time.time())
    data = registry.load()
    assert out["sessions"] == 1
    assert "s-dead" not in data["sessions"]
    assert data["files"] == {}
    assert data["picks"] == {}


def test_live_session_outlives_old_seen():
    _seen("s-live", os.getpid(), time.time() - STALE - 60)
    server.sweep_stale(time.time())
    assert "s-live" in registry.load()["sessions"]



def test_dead_session_inside_window_kept():
    # A dead pid with a fresh `seen`: its SessionEnd may just not have run.
    _seen("s-new", DEAD_PID, time.time())
    server.sweep_stale(time.time())
    assert "s-new" in registry.load()["sessions"]



def test_pidless_unreachable_session_reaped():
    registry.note_session(registry.SessionIdentity("s-claude", "claude", "b1"))
    data = registry.load()
    data["sessions"]["s-claude"]["seen"] = time.time() - STALE - 60
    registry.save(data)
    server.sweep_stale(time.time())
    assert "s-claude" not in registry.load()["sessions"]



def test_page_of_removed_file_reaped(tmp_path):
    f = tmp_path / "gone.md"
    f.write_text("x")
    registry.save_page("p1", str(f))
    f.unlink()
    out = server.sweep_stale(time.time())
    assert out["pages"] == 1
    assert registry.load_pages() == {}



def test_quiet_thread_reaped(tmp_path):
    f = tmp_path / "a.md"
    f.write_text("x")
    registry.save_page("p1", str(f))
    registry.bind(str(f), "s-dead")
    _seen("s-dead", DEAD_PID, time.time() - STALE - 60)
    th = threads.Thread(str(f))
    th.add_request("chat", "hi")
    _age(th.path)
    server.sweep_stale(time.time())
    assert registry.load_pages() == {}
    assert str(f) not in registry.load()["files"]
    assert not th.path.exists()



def test_active_thread_kept(tmp_path):
    f = tmp_path / "a.md"
    f.write_text("x")
    registry.save_page("p1", str(f))
    threads.Thread(str(f)).add_request("chat", "hi")
    server.sweep_stale(time.time())
    assert "p1" in registry.load_pages()
    assert threads.journal_path(str(f)).exists()



def test_never_spoken_page_kept(tmp_path):
    # Pages from before the journal touch have nothing to age by.
    f = tmp_path / "a.md"
    f.write_text("x")
    registry.save_page("p1", str(f))
    server.sweep_stale(time.time())
    assert "p1" in registry.load_pages()



def test_orphan_journal_deleted_once_it_went_quiet():
    # `av send --file` files a request for a file no page shows: no page or binding names its journal yet.
    th = threads.Thread("/tmp/nothing-names-this.md")
    th.add_request("chat", "hi")
    assert server.sweep_stale(time.time())["journals"] == 0 and th.path.exists()
    _age(th.path)
    assert server.sweep_stale(time.time())["journals"] == 1 and not th.path.exists()



def test_quiet_app_thread_reaped(tmp_path):
    subject = subjects.spell(subjects.App(str(tmp_path), "http://localhost:5173"))
    registry.save_page("p1", subject)
    journal = threads.journal_path(deliver.thread_key(subject))
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.touch()
    _age(journal)
    server.sweep_stale(time.time())
    assert registry.load_pages() == {}
    assert not journal.exists()



def test_show_touches_journal(servers, tmp_path):
    f = tmp_path / "a.md"
    f.write_text("# hi")
    status, body = api(servers, "POST", "/api/show", {"path": str(f)})
    assert status == 200 and "url" in body
    assert threads.journal_path(str(f)).exists()



def test_threads_endpoint(servers, tmp_path):
    f = tmp_path / "a.md"
    f.write_text("# hi")
    api(servers, "POST", "/api/show", {"path": str(f), "harness": "claude", "session_id": "s1"})
    api(servers, "POST", "/api/request", {"path": str(f), "kind": "chat", "text": "hello"})
    status, body = api(servers, "GET", "/api/threads")
    assert status == 200
    (row,) = body["threads"]
    assert row["subject"] == str(f)
    assert row["agent"] == "claude"
    assert row["reachable"] is False
    assert row["requests"] == {"held": 1}
    assert row["last"]



def test_av_threads_prints(servers, tmp_path, capsys):
    f = tmp_path / "a.md"
    f.write_text("# hi")
    api(servers, "POST", "/api/show", {"path": str(f), "harness": "claude", "session_id": "s1"})
    api(servers, "POST", "/api/request", {"path": str(f), "kind": "chat", "text": "hello"})
    av.cmd_threads(argparse.Namespace())
    out = capsys.readouterr().out
    assert str(f) in out
    assert "claude (dead)" in out
    assert "held" in out



def test_av_threads_empty(servers, capsys):
    av.cmd_threads(argparse.Namespace())
    assert capsys.readouterr().out == ""

