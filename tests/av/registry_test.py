"""Session/file/pane registry and the explicit (no-guessing) resolve rules. Pure."""


import fcntl
import json
import os
import threading

import pytest
from avlib import core, registry

pytestmark = pytest.mark.pure


def test_bind_and_bound():
    registry.note_session(registry.SessionIdentity("s1", "claude", rex_block="b1", cwd="/repo"))
    registry.bind("/repo/a.md", "s1")
    assert registry.bound("/repo/a.md") == "s1"
    assert registry.bound("/repo/b.md") is None


def test_single_session_pane_resolves():
    registry.note_session(registry.SessionIdentity("s1", "claude", rex_block="b1"))
    sid, candidates = registry.resolve_pane("b1")
    assert sid == "s1"
    assert candidates == ["s1"]



def test_ambiguous_pane_needs_agent():
    registry.note_session(registry.SessionIdentity("s1", "claude", rex_block="b1"))
    registry.note_session(registry.SessionIdentity("s2", "claude", rex_block="b1"))
    sid, candidates = registry.resolve_pane("b1")
    assert sid is None
    assert set(candidates) == {"s1", "s2"}
    sid, _ = registry.resolve_pane("b1", agent="s2")
    assert sid == "s2"
    # the pick sticks for later unqualified resolves
    sid, _ = registry.resolve_pane("b1")
    assert sid == "s2"



def test_unknown_agent_rejected():
    registry.note_session(registry.SessionIdentity("s1", "claude", rex_block="b1"))
    sid, candidates = registry.resolve_pane("b1", agent="ghost")
    assert sid is None
    assert candidates == ["s1"]



def test_drop_session_clears_picks():
    registry.note_session(registry.SessionIdentity("s1", "claude", rex_block="b1"))
    registry.resolve_pane("b1", agent="s1")
    registry.drop_session("s1")
    assert registry.load()["picks"] == {}
    assert registry.sessions_in("b1") == []


def test_a_listener_is_told_on_drop_and_reap_and_a_raising_one_stops_neither():
    told: list[str] = []
    saved = list(registry._ENDED)
    try:
        registry.on_session_end(lambda _sid: (_ for _ in ()).throw(RuntimeError("boom")))
        registry.on_session_end(told.append)
        registry.note_session(registry.SessionIdentity("s1", "claude", rex_block="b1"))
        registry.drop_session("s1")
        assert told == ["s1"]
        assert registry.session("s1") is None
        # A reaped session ended without saying so: the give-back still runs.
        registry.note_session(registry.SessionIdentity("s2", "claude", rex_block="b2"))
        registry.reap({"s2"}, set(), set())
        assert told == ["s1", "s2"]
        assert registry.session("s2") is None
    finally:
        registry._ENDED[:] = saved



def test_the_newest_claim_answers_a_bound_note():
    registry.note_session(registry.SessionIdentity("s1", "devin", pid=os.getpid()))
    registry.note_session(registry.SessionIdentity("s2", "claude"))

    # One rule: whoever claims last answers, and the harness shown follows it.
    assert registry.bind("/a.md", "s1") == "s1"
    assert registry.bind("/a.md", "s2") == "s2"
    assert registry.bound("/a.md") == "s2"
    assert registry.harness_of("/a.md") == "claude"
    # A claim of the session already bound changes nothing.
    assert registry.bind("/a.md", "s2") == "s2"
    assert registry.bound("/a.md") == "s2"


def test_held_files_for_pane_siblings():
    registry.note_session(registry.SessionIdentity("s1", "claude", rex_block="b1"))
    registry.note_session(registry.SessionIdentity("s2", "claude", rex_block="b1"))
    registry.bind("/a.md", "s1")
    registry.bind("/b.md", "s2")
    registry.bind("/elsewhere.md", "other")
    files = registry.held_files_for("s2", "b1")
    assert set(files) == {"/a.md", "/b.md"}



def test_cross_process_flock_preserves_concurrent_registry_writes():
    """Holding an independent flock on registry.lock (as a peer server during restart handover does)
    blocks a mutator until release so neither process's RMW update is lost."""
    lock_path = core.state_dir() / "registry.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    worker = threading.Thread(target=registry.note_session, args=(registry.SessionIdentity("s_new", "claude", rex_block="b1"),))
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        worker.start()
        worker.join(0.1)
        assert worker.is_alive(), "note_session did not wait on registry.lock"
        # Simulate the peer process finishing its RMW before releasing the flock.
        (core.state_dir() / "registry.json").write_text(
            json.dumps({"sessions": {"s_old": {"harness": "claude", "rex_block": "b1", "seen": 1.0}}, "files": {}, "picks": {}})
        )
    finally:
        os.close(fd)
        worker.join(5)
    assert not worker.is_alive()
    sessions = registry.load()["sessions"]
    assert set(sessions) == {"s_old", "s_new"}



def test_cross_process_flock_preserves_concurrent_page_writes():
    lock_path = core.state_dir() / "registry.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    worker = threading.Thread(target=registry.save_page, args=("p_new", "/repo/new.md"))
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        worker.start()
        worker.join(0.1)
        assert worker.is_alive(), "save_page did not wait on registry.lock"
        core.page_ids_path().write_text(json.dumps({"p_old": "/repo/old.md"}))
    finally:
        os.close(fd)
        worker.join(5)
    assert not worker.is_alive()
    assert registry.load_pages() == {"p_old": "/repo/old.md", "p_new": "/repo/new.md"}



def test_cross_pane_agent_resolves_without_overwriting_pane_pick():
    registry.note_session(registry.SessionIdentity("s1", "claude", rex_block="b1"))
    registry.note_session(registry.SessionIdentity("s2", "claude", rex_block="b1"))
    registry.note_session(registry.SessionIdentity("s_other", "claude", rex_block="b2"))
    assert registry.resolve_pane("b1", agent="s2")[0] == "s2"
    # Explicit --agent targeting a session in another pane still resolves,
    # without clobbering b1's saved pick.
    sid, candidates = registry.resolve_pane("b1", agent="s_other")
    assert sid == "s_other"
    assert set(candidates) == {"s1", "s2"}
    assert registry.load()["picks"]["b1"] == "s2"
    assert registry.resolve_pane("b1")[0] == "s2"


