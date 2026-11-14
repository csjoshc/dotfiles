"""Session/file/pane registry and the explicit (no-guessing) resolve rules. Pure."""

import pytest
from avlib import registry

pytestmark = pytest.mark.pure


def test_bind_and_bound():
    registry.note_session("s1", "claude", rex_block="b1", cwd="/repo")
    registry.bind("/repo/a.md", "s1")
    assert registry.bound("/repo/a.md") == "s1"
    assert registry.bound("/repo/b.md") is None


def test_single_session_pane_resolves():
    registry.note_session("s1", "claude", rex_block="b1")
    sid, candidates = registry.resolve_pane("b1")
    assert sid == "s1"
    assert candidates == ["s1"]


def test_ambiguous_pane_needs_agent():
    registry.note_session("s1", "claude", rex_block="b1")
    registry.note_session("s2", "claude", rex_block="b1")
    sid, candidates = registry.resolve_pane("b1")
    assert sid is None
    assert set(candidates) == {"s1", "s2"}
    sid, _ = registry.resolve_pane("b1", agent="s2")
    assert sid == "s2"
    # the pick sticks for later unqualified resolves
    sid, _ = registry.resolve_pane("b1")
    assert sid == "s2"


def test_unknown_agent_rejected():
    registry.note_session("s1", "claude", rex_block="b1")
    sid, candidates = registry.resolve_pane("b1", agent="ghost")
    assert sid is None
    assert candidates == ["s1"]


def test_drop_session_clears_picks():
    registry.note_session("s1", "claude", rex_block="b1")
    registry.resolve_pane("b1", agent="s1")
    registry.drop_session("s1")
    assert registry.load()["picks"] == {}
    assert registry.sessions_in("b1") == []


def test_held_files_for_pane_siblings():
    registry.note_session("s1", "claude", rex_block="b1")
    registry.note_session("s2", "claude", rex_block="b1")
    registry.bind("/a.md", "s1")
    registry.bind("/b.md", "s2")
    registry.bind("/elsewhere.md", "other")
    files = registry.held_files_for("s2", "b1")
    assert set(files) == {"/a.md", "/b.md"}
