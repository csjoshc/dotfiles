"""`av board`: what a board is made from (`board/inputs.py`), the tracker, the ticket files, the pull
requests and the exports kept of the tracker. Pure."""

import json
import os
from datetime import timedelta
from pathlib import Path

import pytest
from avlib import deliver, pulls, threads
from avlib.board import inputs
from avlib.board import state as board_state
from avlib.board.paths import task_subject
from board_support import _NOON, _collected, _issue, _pull, _started, _tracked
from fake_bd import answer_reads

pytestmark = pytest.mark.pure


def test_gh_is_not_asked_when_no_bead_tracks_a_pull(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1"), _issue("p-2", external_ref="jira-9"), _issue("p-3", external_ref="gh-x")]
    _, data, calls = _tracked(tmp_path, monkeypatch, issues, [_pull(417)])
    assert calls == [] and data["pulls"] == {}
    assert not (tmp_path / "out").exists()


def test_a_pull_that_merges_moves_the_snapshot(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1", external_ref="gh-417")]
    before, _, _ = _tracked(tmp_path, monkeypatch, issues, [_pull(417)])
    # Within the minute gh is not asked again, and the same answer is the same snapshot.
    assert _tracked(tmp_path, monkeypatch, issues, [_pull(417, "MERGED")])[0] == before
    old = (tmp_path / "out" / ".pulls.json").stat().st_mtime - 61
    os.utime(tmp_path / "out" / ".pulls.json", (old, old))
    after, data, _ = _tracked(tmp_path, monkeypatch, issues, [_pull(417, "MERGED")])
    assert after != before and data["pulls"]["p-1"]["state"] == "merged"



def test_a_ticket_has_landed_when_its_stage_says_complete(tmp_path: Path):
    tickets = {
        # As `todo.py land` leaves a ticket: both fields in its frontmatter, quoted.
        "a.md": '---\nid: A\nStage: "COMPLETE"\nLanded: "0a1b2c3d4e5f60718293a4b5c6d7e8f901234567 on feat/x"\n---\n\n## Scope\n',
        # Mid-landing: the commit is on the feature branch and the ticket is not complete yet.
        "b.md": '---\nid: B\nStage: "BUILD"\nLanded: "0a1b2c3 on feat/x"\n---\n',
        # Complete with nothing said to have landed (a gate's PASS), bare as spec writes a field.
        "c.md": "---\nid: C\nStage: COMPLETE\n---\n",
        # The words below the frontmatter are prose, not fields.
        "d.md": '---\nid: D\nStage: "NEW"\n---\n\nStage: "COMPLETE"\nLanded: "0a1b2c3 on feat/x"\n',
        "e.md": 'Stage: "COMPLETE"\n',
        # What landed becomes part of a command a reader copies: only a commit and a branch name are taken.
        "f.md": '---\nStage: "COMPLETE"\nLanded: "0a1b2c3 on feat/x`touch /tmp/owned`"\n---\n',
        # Its task is closed: the file is not even read.
        "g.md": '---\nStage: "COMPLETE"\nLanded: "0a1b2c3 on feat/x"\n---\n',
    }
    for name, text in tickets.items():
        (tmp_path / name).write_text(text)
    issues = [_issue(f"p-{name[0]}", spec_id=name, **({"status": "closed"} if name == "g.md" else {})) for name in tickets]
    issues.append(_issue("p-gone", spec_id="gone.md"))
    assert inputs.landed(inputs.spec_files(tmp_path, issues), issues) == {
        "a.md": "0a1b2c3d4e5f60718293a4b5c6d7e8f901234567 on feat/x",
        "c.md": "",
        "f.md": "",
    }



def test_the_board_reads_a_landing_as_todo_writes_it(tmp_path: Path):
    # Todo's writer makes the ticket here, so a change to how it writes the two fields fails this
    # test first, before a landed ticket's task stops closing.
    import importlib.util
    import sys

    # link-ok: todo's writer is the behavior under test, and it loads standalone.
    spec = importlib.util.spec_from_file_location("plan_io_for_the_board", Path(__file__).resolve().parents[2] / "skills/todo/scripts/plan_io.py")
    assert spec is not None and spec.loader is not None
    plan_io = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = plan_io
    spec.loader.exec_module(plan_io)
    source = "---\nid: A\ntitle: A\nStage: NEW\nDepends-On: []\nFiles:\n  - action: MODIFY\n    path: source.py\n---\n## Scope\nTest\n"
    ticket = plan_io.Ticket("A", tmp_path / "a.md", plan_io.parse_ticket(source), text=source)
    landed = "0a1b2c3d4e5f60718293a4b5c6d7e8f901234567 on feat/x"
    ticket.path.write_text(plan_io.updated_text(ticket, {"Landed": landed, "Stage": plan_io.Stage.COMPLETE}))
    issues = [_issue("p-1", spec_id="a.md")]
    assert inputs.landed(inputs.spec_files(tmp_path, issues), issues) == {"a.md": landed}



def _old_closed(tmp_path: Path, monkeypatch, issues, takes=None) -> dict:
    """The old-closed finding over these issues at noon, or {} when there is none."""
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON, takes=takes)
    return next((f for f in data["findings"] if f["rule"] == "old-closed"), {})


def test_old_beads_are_exported_to_a_file_before_their_prune_is_handed_over(tmp_path: Path, monkeypatch):
    old = _issue("p-1", status="closed", closed_at="2026-01-01T00:00:00Z", comment_count=1)
    issues = [_issue("p-live"), old]
    archive = tmp_path / ".agent-local" / "archive" / "beads"
    found = _old_closed(tmp_path, monkeypatch, issues, takes=1)
    # The path is said from the project, where the command is run, and its directory is there: bd makes none.
    assert found["command"] == "bd export -o .agent-local/archive/beads/2026-11-16.jsonl" and archive.is_dir()
    assert sorted(archive.iterdir()) == []

    # What `bd export -o` writes there holds the bead as the tracker has it: the prune is handed over.
    (archive / "2026-11-16.jsonl").write_text("".join(json.dumps(i) + "\n" for i in issues))
    found = _old_closed(tmp_path, monkeypatch, issues, takes=1)
    assert found["command"] == "bd prune --older-than 90d --force" and "2026-11-16.jsonl" in found["what"]

    # The bead changed since that export: it is exported again, to a file of its own. An export is never
    # written over: an earlier one may hold beads a prune has deleted since.
    found = _old_closed(tmp_path, monkeypatch, [_issue("p-live"), {**old, "comment_count": 2}], takes=1)
    assert found["command"] == "bd export -o .agent-local/archive/beads/2026-11-16-2.jsonl"
    # A file there that is no export of bd's holds nothing.
    (archive / "2026-11-16-2.jsonl").write_text("not json\n")
    found = _old_closed(tmp_path, monkeypatch, issues, takes=1)
    assert found["command"] == "bd export -o .agent-local/archive/beads/2026-11-16-3.jsonl"



def test_the_last_export_is_the_last_one_named_not_the_last_one_touched(tmp_path: Path, monkeypatch):
    # WSL stamps two writes made in the same clock tick with one mtime, so the newest export there was
    # picked at random. archive_path only ever makes a higher name: the name says which came later.
    old = _issue("p-1", status="closed", closed_at="2026-01-01T00:00:00Z", comment_count=1)
    issues = [_issue("p-live"), old]
    archive = tmp_path / ".agent-local" / "archive" / "beads"
    archive.mkdir(parents=True)
    first, second = archive / "2026-11-16.jsonl", archive / "2026-11-16-2.jsonl"
    first.write_text("".join(json.dumps(i) + "\n" for i in issues))
    second.write_text("not json\n")
    # The older name touched later: the newest export is still the one named -2, and it holds nothing.
    os.utime(second, (1, 1))
    os.utime(first, (2, 2))
    found = _old_closed(tmp_path, monkeypatch, issues, takes=1)
    assert found["command"] == "bd export -o .agent-local/archive/beads/2026-11-16-3.jsonl"



def test_from_a_worktree_the_export_goes_to_the_checkout_that_holds_the_tracker(tmp_path: Path, monkeypatch):
    # A linked worktree has no tracker of its own: bd reads the main checkout's. An export kept in the
    # worktree would go when the worktree does, with the beads a prune had deleted since.
    main, worktree = tmp_path / "main", tmp_path / "worktree"
    (main / ".git").mkdir(parents=True)
    # A repo that commits `.beads` has that directory in every worktree; bd still reads the main checkout's.
    (worktree / ".beads").mkdir(parents=True)
    issues = [_issue("p-live"), _issue("p-1", status="closed", closed_at="2026-01-01T00:00:00Z")]
    answers = {"export": "\n".join(json.dumps(i) for i in issues), "ready": "[]", "prune": json.dumps({"prune_count": 1})}
    answers["where"] = json.dumps({"path": str(main / ".agent-local" / "beads")})
    answer_reads(monkeypatch, lambda project, *args: answers[args[0]])
    got = inputs.collect(worktree, worktree / "out" / "index.html", _NOON)
    assert got is not None
    [found] = got[1]["findings"]
    kept = main / ".agent-local" / "archive" / "beads"
    assert found["command"] == f"bd export -o {kept / '2026-11-16.jsonl'}" and kept.is_dir()
    assert not (worktree / ".agent-local").exists()
    # An export there holds the bead: the prune follows, as in the tracker's own checkout.
    (kept / "2026-11-16.jsonl").write_text("".join(json.dumps(i) + "\n" for i in issues))
    got = inputs.collect(worktree, worktree / "out" / "index.html", _NOON)
    assert got is not None
    [found] = got[1]["findings"]
    assert found["command"] == "bd prune --older-than 90d --force"


def test_from_a_worktree_the_delivery_subject_is_spelled_from_the_tracker_home(tmp_path: Path, monkeypatch):
    # A brief is bound under the tracker home at start, but the CLI collects from its own git top: from a
    # linked worktree that top is the worktree's, so the subject must be spelled from the tracker home (as
    # the archive is) or the held replies read off another journal as none.
    main, worktree = tmp_path / "main", tmp_path / "worktree"
    (main / ".git").mkdir(parents=True)
    (worktree / ".beads").mkdir(parents=True)
    handed_issue = _issue("p-1", status="in_progress", **_started("task/p-1", av_terminal="copied"))
    subject = task_subject(main, "p-1")
    threads.Thread(subject).add_request("chat", "a reply waiting")
    answers = {
        "export": json.dumps(handed_issue),
        "ready": "[]",
        "where": json.dumps({"path": str(main / ".agent-local" / "beads")}),
    }
    answer_reads(monkeypatch, lambda project, *args: answers[args[0]])
    monkeypatch.setattr(pulls, "_gh", lambda project: "[]")
    from_main = inputs.collect(main, main / "out" / "index.html", _NOON)
    from_worktree = inputs.collect(worktree, worktree / "out" / "index.html", _NOON)
    assert from_main is not None and from_worktree is not None
    spelled_main = from_main[1]["delivery"]["p-1"]["subject"]
    spelled_worktree = from_worktree[1]["delivery"]["p-1"]["subject"]
    assert spelled_main == spelled_worktree == subject
    assert threads.journal_path(spelled_worktree) == threads.journal_path(subject)
    deliver.fill_delivery(from_worktree[1])
    assert from_worktree[1]["delivery"]["p-1"]["held"] == 1



def test_bd_is_asked_what_a_prune_would_take_only_when_a_bead_is_old_enough(tmp_path: Path, monkeypatch):
    calls: list[tuple[str, ...]] = []
    old = _issue("p-1", status="closed", closed_at="2026-01-01T00:00:00Z")
    answers = {"export": json.dumps(_issue("p-live")), "ready": "[]", "prune": json.dumps({"pruned_count": 0})}

    def read(_project: Path, *args: str) -> str:
        calls.append(args)
        return answers[args[0]]

    answer_reads(monkeypatch, read)
    assert inputs.collect(tmp_path, tmp_path / "out" / "index.html", _NOON) is not None
    assert calls == [("export",), ("ready", "--json")]
    # One bead of that age: bd says how many a prune would take, by the preview that deletes nothing.
    answers["export"] = "\n".join(json.dumps(i) for i in (_issue("p-live"), old))
    got = inputs.collect(tmp_path, tmp_path / "out" / "index.html", _NOON)
    assert calls[2:] == [("export",), ("ready", "--json"), ("prune", "--older-than", "90d", "--dry-run", "--json")]
    # None: a live bead names the old one, so bd keeps it, and there is nothing to hand over or to make.
    assert got is not None and got[1]["findings"] == []
    assert not (tmp_path / ".agent-local" / "archive").exists()



def test_collect_callers_unchanged_shape(tmp_path: Path, monkeypatch):
    """The shaped dict gained a revision, then a delivery entry, and nothing else moved: every
    caller's keys and values are the ones collect shaped before it, so a read layer consumer needs
    no rewriting."""
    issues = [_issue("p-1"), _issue("p-2", deps=[("p-1", "blocks")])]
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON)
    assert set(data) == {
        "issues", "by_id", "children", "prerequisites", "dependents", "ready", "runs", "agents",
        "trust", "delivery", "blocked", "parents", "edges", "layers", "specs", "landed", "pulls",
        "reviews", "prunable", "archive", "findings", "prefix", "merge", "revision",
    }
    assert data["delivery"] == {}
    assert data["revision"] == 0
    assert [i["id"] for i in data["issues"]] == ["p-1", "p-2"]
    assert data["prerequisites"] == {"p-2": ["p-1"]} and data["blocked"] == {"p-2": ["p-1"]}
    assert data["parents"] == {} and data["children"] == {} and data["runs"] == {}
    assert data["ready"] == set() and data["agents"] == {}
    assert data["layers"] == {"p-1": 0, "p-2": 1}


def test_trim_closed_hook(tmp_path: Path, monkeypatch):
    """A closed bead outside the Done window leaves every lookup, open and recent beads keep their
    objects, and the shaped dict handed in is not changed: a caller keeps the full board."""
    issues = [
        _issue("p-open"),
        _issue("p-recent", status="closed", closed_at="2026-11-14T00:00:00Z"),
        _issue("p-old", status="closed", closed_at="2026-11-01T00:00:00Z"),
    ]
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON)
    data["delivery"] = {"p-open": {"held": 1}, "p-old": {"held": 2}}
    trimmed = board_state.trim_closed(data, _NOON)
    assert [i["id"] for i in trimmed["issues"]] == ["p-open", "p-recent"]
    # The bead-keyed delivery lookup is filtered with the rest; the handed-in dict keeps its copy.
    assert set(trimmed["delivery"]) == {"p-open"} and set(data["delivery"]) == {"p-open", "p-old"}
    assert set(trimmed["by_id"]) == {"p-open", "p-recent"} and trimmed["layers"] == {"p-open": 0, "p-recent": 0}
    # The open bead is the same object, with what it held, and the original is untouched.
    assert trimmed["by_id"]["p-open"] is data["by_id"]["p-open"]
    assert [i["id"] for i in data["issues"]] == ["p-open", "p-recent", "p-old"]
    # Nothing older than the window: the dict comes back itself, so a read can trim every time.
    assert board_state.trim_closed(trimmed, _NOON) is trimmed


def test_a_finding_that_time_creates_moves_the_snapshot(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1", status="in_progress", updated_at="2026-11-15T12:00:00Z")]
    before, data = _collected(tmp_path, monkeypatch, issues, _NOON)
    assert data["findings"] == []
    # bd says the same an hour on, and so does the snapshot.
    assert _collected(tmp_path, monkeypatch, issues, _NOON + timedelta(hours=1))[0] == before
    after, data = _collected(tmp_path, monkeypatch, issues, _NOON + timedelta(days=1))
    assert after != before and [f["rule"] for f in data["findings"]] == ["stale-claim"]

