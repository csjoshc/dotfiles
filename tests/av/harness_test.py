"""Delivery dispatch: which session a request reaches, through which transport, and which harnesses
hold theirs for their own hook. Every name in avlib/harness.NAMES, so a new harness cannot be added
with no way for a page's request to get to it."""

import os
from typing import Any

import pytest
from avlib import claude, codex, deliver, harness, opencode, registry, threads
from avlib.acp import harnesses, supervisor

pytestmark = pytest.mark.pure

SESSION = "sess-1"


@pytest.fixture()
def sent(monkeypatch):
    """Every transport as a recorder: (channel, address, config_dir, text) for each post."""
    recorded: list[tuple[str, str, str, str]] = []
    monkeypatch.setattr(claude, "socket_for", lambda sid: "/tmp/claude.sock" if sid == SESSION else None)
    monkeypatch.setattr(claude, "post", lambda sock, text: recorded.append(("claude", sock, "", text)))
    monkeypatch.setattr(opencode, "post", lambda sid, text: recorded.append(("opencode", sid, "", text)))
    monkeypatch.setattr(
        codex, "post", lambda sid, text, config_dir=None: recorded.append(("codex", sid, config_dir or "", text))
    )
    monkeypatch.setattr(supervisor, "holds", lambda sid: False)
    return recorded


def codex_and_opencode(monkeypatch, answer: bool) -> None:
    monkeypatch.setattr(codex, "alive", lambda: answer)
    monkeypatch.setattr(opencode, "alive", lambda: answer)


# The row a session is registry'd with, and what a post to it reaches: a channel name, or "" when the
# harness has no inbox and only a session av holds over ACP takes a post.
ROWS: dict[str, tuple[dict[str, Any], str]] = {
    "claude": ({"harness": "claude"}, "claude"),
    "codex": ({"harness": "codex", "config_dir": "/codex-home"}, "codex"),
    "freebuff": ({"harness": "freebuff", "pid": os.getpid()}, ""),
    "omp": ({"harness": "omp", "pid": os.getpid(), "socket": "/tmp/omp.sock"}, "claude"),
    "opencode": ({"harness": "opencode"}, "opencode"),
}


def test_the_rows_cover_every_harness_av_names():
    assert tuple(ROWS) == harness.NAMES


@pytest.mark.slow
@pytest.mark.parametrize("name", harness.NAMES)
def test_a_live_session_is_reachable_and_its_post_lands_on_its_channel(name, sent, monkeypatch):
    row = dict(ROWS[name][0])
    codex_and_opencode(monkeypatch, True)
    assert harness.reachable(SESSION, row) is True
    channel = ROWS[name][1]
    if not channel:
        # No inbox: a pull harness's hook takes its requests, so a post here must not look delivered.
        with pytest.raises(OSError):
            harness.post(SESSION, row, "hi")
        assert sent == []
        return
    harness.post(SESSION, row, "hi")
    [posted] = sent
    assert (posted[0], posted[3]) == (channel, "hi")
    # The address each channel needs: a socket for claude and omp, the session id for the rest.
    expected = {"claude": "/tmp/omp.sock" if name == "omp" else "/tmp/claude.sock",
                "codex": SESSION, "opencode": SESSION}[channel]
    assert posted[1] == expected


@pytest.mark.slow
@pytest.mark.parametrize("name", harness.NAMES)
def test_a_session_with_nothing_behind_it_is_unreachable(name, sent, monkeypatch):
    row = dict(ROWS[name][0])
    row.pop("pid", None)  # a harness process that is gone, a socket no extension bound
    row.pop("socket", None)
    codex_and_opencode(monkeypatch, False)
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    monkeypatch.setattr("avlib.core.pid_alive", lambda pid: False)
    assert harness.reachable(SESSION, row) is False
    if name in ("codex", "opencode"):
        # Their own transport refuses a dead session; this table's job is only to route to it.
        return
    # No address to write to: the caller keeps the request held rather than dropping it.
    with pytest.raises(OSError):
        harness.post(SESSION, row, "hi")
    assert sent == []


@pytest.mark.slow
@pytest.mark.parametrize("name", harness.NAMES)
def test_a_session_the_server_holds_over_acp_is_reachable_and_takes_a_prompt(name, sent, monkeypatch):
    """Whatever its harness: an agent av started itself is prompted, not held for a hook."""
    prompted: list[tuple[str, str]] = []
    monkeypatch.setattr(supervisor, "holds", lambda sid: True)
    monkeypatch.setattr(supervisor, "send", lambda sid, text: prompted.append((sid, text)))
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    codex_and_opencode(monkeypatch, False)
    row = {"harness": name}
    assert harness.reachable(SESSION, row) is True
    harness.post(SESSION, row, "hi")
    assert prompted == [(SESSION, "hi")] and sent == []


@pytest.mark.slow
def test_an_acp_refusal_leaves_the_post_undelivered(monkeypatch):
    monkeypatch.setattr(supervisor, "holds", lambda sid: True)
    monkeypatch.setattr(supervisor, "send", lambda sid, text: type("Refused", (), {"said": "the agent ended"})())
    harness.reachable(SESSION, {"harness": "codex"})
    with pytest.raises(OSError, match="the agent ended"):
        harness.post(SESSION, {"harness": "codex"}, "hi")


def test_a_harness_with_no_resume_command_offers_no_attach(monkeypatch):
    """The failure side of the opencode spike: a row whose ACP id was not shown to resume in its TUI
    carries no resume command, so the board refuses the hand-off instead of copying a form that opens
    nothing. opencode's own row keeps its TUI continue command; the live test proved the ACP id is
    the TUI's session id, not the TUI command itself."""
    from avlib.board import state

    issue = {"id": "wb-1", "metadata": {"av_harness": "opencode"}}
    assert state.no_terminal(issue, {"runs": {}}) == ""
    monkeypatch.setitem(harnesses.HARNESSES, "opencode", harnesses.Harness("opencode", "opencode", ("acp",)))
    assert state.no_terminal(issue, {"runs": {}}) == (
        "opencode has no command that continues this conversation in a terminal")


@pytest.mark.slow
def test_freebuff_names_its_process_and_others_keep_the_id_they_report():
    """One rule for the id, so a page's show and the hook that delivers to it agree."""
    assert harness.session_id("freebuff", 777, None) == "freebuff-777"
    assert harness.session_id("freebuff", None, None) is None  # no process, no session to name
    assert harness.session_id("freebuff", 777, "given") == "given"  # a runtime that does export one
    for name in ("claude", "codex", "omp", "opencode"):
        assert harness.session_id(name, 777, None) is None
        assert harness.session_id(name, 777, "reported") == "reported"


@pytest.mark.slow
def test_harness_rejects_a_name_it_does_not_run():
    assert harness.check("freebuff") == "freebuff"
    with pytest.raises(ValueError):
        harness.check("cursor")


@pytest.mark.slow
def test_removed_rows_take_no_new_starts():
    """A removed harness is refused by name, so neither Start nor New task resolves it to a live row,
    and no server agent starts. `av tb` names its harness from the same set, so it names no removed row."""
    from avlib.act import lifecycle

    for name in ("g-claude", "g-omp", "g-opencode", "devin"):
        assert name not in harness.NAMES
        with pytest.raises(ValueError):
            harness.check(name)
        assert name not in harnesses.HARNESSES
        row, why = lifecycle.harness_row(name)
        assert row is None and name in why and "one of" in why
        # The refusal lists only the rows that are left.
        assert "codex" in why and "opencode" in why and "freebuff-terminal" in why


@pytest.mark.slow
def test_only_freebuff_takes_requests_at_its_own_turn_boundary():
    assert harness.PULL == ("freebuff",)


@pytest.fixture()
def bound(tmp_path):
    """A file, a thread on it with one held request, and the session it is bound to."""

    def make(name: str) -> tuple[str, str]:
        subject_file = tmp_path / f"{name}.md"
        subject_file.write_text("x")
        subject = deliver.thread_key(str(subject_file))
        registry.note_session(registry.SessionIdentity(SESSION, name, pid=os.getpid(), socket="/tmp/omp.sock"))
        registry.bind(subject, SESSION)
        request = threads.Thread(subject).add_request("chat", "hi")
        return subject, request.id

    return make


@pytest.mark.slow
def test_freebuff_binds_its_page_before_any_hook_has_run(tmp_path, sent, monkeypatch):
    """`av board` and `av doc` open under freebuff with no hook run yet: the page must still bind the
    session, or a comment filed on it has nowhere to go and is held forever."""
    doc = tmp_path / "note.md"
    doc.write_text("x")
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    monkeypatch.setattr("avlib.core.pid_alive", lambda pid: True)
    shown = deliver.show(str(doc), registry.SessionIdentity(f"freebuff-{os.getpid()}", "freebuff", pid=os.getpid()))

    subject = deliver.thread_key(str(doc))
    assert registry.bound(subject) == f"freebuff-{os.getpid()}" == shown["agent"]
    snapshot = deliver.thread_snapshot(subject)
    assert snapshot["agentConnected"] is True and snapshot["agentPulls"] is True
    # Its transport is the template's hook, so nothing was posted to open it.
    assert sent == []


@pytest.mark.slow
@pytest.mark.parametrize("name", ["freebuff"])
def test_a_pull_harness_holds_its_requests_for_its_own_hook_to_take(name, bound, sent, monkeypatch):
    subject, rid = bound(name)
    assert deliver.try_flush(subject) is True
    # Reached, but not posted: its hook reads the thread when the turn starts.
    assert threads.Thread(subject).requests[rid].delivered is False
    assert sent == [] and deliver.thread_snapshot(subject)["agentPulls"] is True


@pytest.mark.slow
@pytest.mark.parametrize("name", ["claude", "codex", "opencode", "omp"])
def test_a_post_harness_is_delivered_at_once(name, bound, sent, monkeypatch):
    monkeypatch.setattr(codex, "alive", lambda: True)
    monkeypatch.setattr(opencode, "alive", lambda: True)
    subject, rid = bound(name)
    assert deliver.try_flush(subject) is True
    assert threads.Thread(subject).requests[rid].delivered is True
    [posted] = sent
    assert posted[3].startswith(f"Doc requests for {subject}") and "comment: hi" in posted[3]
    assert deliver.thread_snapshot(subject)["agentPulls"] is False


@pytest.mark.slow
@pytest.mark.parametrize("name", ["freebuff"])
def test_a_pull_harness_av_holds_over_acp_is_posted_like_any_other(name, bound, sent, monkeypatch):
    monkeypatch.setattr(supervisor, "holds", lambda sid: True)
    monkeypatch.setattr(supervisor, "send", lambda sid, text: None)
    subject, rid = bound(name)
    assert deliver.try_flush(subject) is True
    assert threads.Thread(subject).requests[rid].delivered is True
    assert deliver.thread_snapshot(subject)["agentPulls"] is False
