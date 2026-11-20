"""What the board test files (`board_<module>_test.py`) share: beads and whole boards (`_every_state`,
`_north`), bd's and gh's answers, and readers of the HTML a board draws."""

import json
import re
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest
from avlib import acp, board, pulls


def _issue(
    i: str, title: str = "t", status: str = "open", priority: int = 2, deps: Sequence[tuple[str, str]] = (), **kw
) -> dict:
    return {
        "id": i,
        "title": title,
        "status": status,
        "priority": priority,
        "issue_type": "task",
        **({"dependencies": [{"depends_on_id": d[0], "type": d[1]} for d in deps]} if deps else {}),
        **kw,
    }


def _shape(issues: Iterable[dict], ready: Iterable[str] = ()) -> dict:
    """board.shape over the two bd answers: export's JSONL, then `bd ready --json`."""
    exported = "\n".join(json.dumps(i) for i in issues)
    return board.shape(exported, json.dumps([{"id": r} for r in ready]))


def _started(branch: str, **meta: str) -> dict:
    """The run record a start from the board leaves in a bead's metadata, as `bd export` carries it."""
    return {"metadata": {"av_worktree": f"/work/{branch}", "av_branch": branch, "av_base": "main", "todo_touched": "x", **meta}}


def _url(number: int) -> str:
    return f"https://github.com/o/r/pull/{number}"


def _asking(command: str = "rm -rf build", **tool) -> dict:
    """A live agent waiting on a permission request for an execute of `command`, as acp draws its card."""
    options = [{"optionId": "y", "kind": "allow_once"}, {"optionId": "n", "kind": "reject_once"}]
    request = acp.card(7, {"title": "Run it", "kind": "execute", "rawInput": {"command": command}, **tool}, options)
    assert isinstance(request, dict)
    return {"status": "waiting", "request": request}


def _every_state() -> dict:
    """A board with one task in each row of the state table: bead id -> the state it is in."""
    issues = [
        _issue("p-ready"),
        _issue("p-starting", status="in_progress", **_started("task/starting")),
        _issue("p-blocked", deps=[("p-ready", "blocks")]),
        _issue("p-deferred", status="deferred", defer_until="2026-12-01T00:00:00Z"),
        _issue("p-held", status="in_progress", assignee="drive"),
        _issue("p-working", status="in_progress", **_started("task/working")),
        _issue("p-terminal", status="in_progress", **_started("task/terminal", av_terminal="copied")),
        _issue("p-asks", status="in_progress", **_started("task/asks")),
        _issue("p-idle", status="in_progress", **_started("task/idle")),
        _issue("p-failed", status="in_progress", **_started("task/failed")),
        _issue("p-stopped", status="in_progress", **_started("task/stopped")),
        _issue("p-review", status="in_progress", **_started("task/review")),
        _issue("p-draft", status="in_progress", external_ref="gh-12", **_started("task/draft")),
        _issue("p-landed", status="closed", close_reason="landed 0a1b2c3 on feat/x", closed_at="2026-11-10T00:00:00Z"),
        _issue("p-closed", status="closed", close_reason="Closed from the board", closed_at="2026-11-10T00:00:00Z"),
        _issue("p-cancelled", status="closed", close_reason=board.CANCEL_REASON, closed_at="2026-11-10T00:00:00Z"),
    ]
    data = _shape(issues, ready=["p-ready"])
    data["agents"] = {
        "p-starting": {"status": "starting"},
        "p-working": {"status": "working", "detail": "running the tests"},
        "p-asks": _asking(),
        "p-idle": {"status": "idle"},
        "p-failed": {"status": "failed", "cause": "the login expired"},
        "p-review": {"status": "working"},
    }
    data["pulls"] = {
        "p-review": {"number": 30, "state": "open", "url": _url(30), "branch": "task/review"},
        "p-draft": {"number": 12, "state": "draft", "url": _url(12)},
    }
    return data


def _states(data: dict) -> dict[str, str]:
    return {i["id"]: board.task_state(i, data) for i in data["issues"]}


def _named(attrs: str) -> str:
    """A button's accessible name, from its attributes."""
    found = re.search(r' aria-label="([^"]+)"', attrs)
    assert found, attrs
    return found[1]


def _bar(html: str) -> list[tuple[str, bool, str, str]]:
    """The action bar of a side panel as a reader meets it: (action, filled, what the button reads, the
    sentence beside it), in order."""
    found = re.findall(
        r'<div class="orch-action"><button class="orch-copy( orch-primary)?" type="button" '
        r'data-av-ask="([a-z_]+)" data-bead="[^"]+"([^>]*)>(<svg .*?</svg>|[^<]+)</button>'
        r'<p class="orch-effect" id="[^"]+">([^<]+)</p></div>',
        html,
    )
    # An icon's button reads as its accessible name.
    named = [(action, filled, _named(attrs) if inner.startswith("<svg") else inner, effect) for filled, action, attrs, inner, effect in found]
    return [(action, bool(filled), unescape(label), unescape(effect)) for action, filled, label, effect in named]


def _detail_of(data: dict, bead: str) -> str:
    return board.panel._detail(next(i for i in data["issues"] if i["id"] == bead), data)


def _tracked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, issues: Iterable[dict], listed: list[dict]
) -> tuple[str, dict, list[Path]]:
    """board.collect over these issues with gh answering `listed`; the calls to gh are returned too."""
    answers = {"export": "\n".join(json.dumps(i) for i in issues), "ready": "[]"}
    calls: list[Path] = []

    def gh(project: Path) -> str:
        calls.append(project)
        return json.dumps(listed)

    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: answers[args[0]])
    monkeypatch.setattr(pulls, "_gh", gh)
    got = board.collect(tmp_path, tmp_path / "out" / "index.html")
    assert got is not None
    return got[0], got[1], calls


def _pull(number: int, state: str = "OPEN", draft: bool = False, head: str | None = None) -> dict:
    listed = {"number": number, "state": state, "isDraft": draft, "url": f"https://github.com/o/r/pull/{number}", "title": "t"}
    return listed | ({"headRefName": head} if head else {})


def _collected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    issues: Iterable[dict],
    now: datetime,
    listed: Iterable[dict] = (),
    takes: int | None = None,
) -> tuple[str, dict]:
    """board.collect at `now` over these issues, gh answering `listed`: (snapshot text, data). `takes` is how
    many beads bd says a prune would delete; with none given, bd has no answer to that."""
    answers: dict[str, str | None] = {"export": "\n".join(json.dumps(i) for i in issues), "ready": "[]"}
    answers["prune"] = None if takes is None else json.dumps({"prune_count": takes} if takes else {"pruned_count": 0})
    answers["where"] = None  # bd names no tracker elsewhere: the project's own
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: answers[args[0]])
    monkeypatch.setattr(pulls, "_gh", lambda project: json.dumps(list(listed)))
    got = board.collect(tmp_path, tmp_path / "out" / "index.html", now)
    assert got is not None
    return got


_NOON = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


class _Rows(HTMLParser):
    """The hub's table as the reader sees it: per body row, the text of each cell and the links in the row."""

    def __init__(self):
        super().__init__()
        self.rows: list[dict] = []
        self.body = self.cell = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tbody":
            self.body = True
        elif self.body and tag == "tr":
            self.rows.append({"cells": [], "links": []})
        elif self.body and tag == "td":
            self.rows[-1]["cells"].append("")
            self.cell = True
        elif self.body and tag == "a":
            self.rows[-1]["links"].append(dict(attrs))

    def handle_endtag(self, tag: str) -> None:
        if tag == "tbody":
            self.body = False
        elif tag == "td":
            self.cell = False

    def handle_data(self, data: str) -> None:
        if self.body and self.cell:
            self.rows[-1]["cells"][-1] += data


def _hub_rows(html: str) -> list[dict]:
    parser = _Rows()
    parser.feed(html)
    return parser.rows


def _north() -> dict:
    """A repo with a task in some of the states, two waiting and two done, and one finding."""
    data = _shape(
        [
            _issue("n-run", status="in_progress", updated_at="2026-02-27T09:30:00Z"),
            _issue("n-work", status="in_progress", **_started("task/work")),
            _issue("n-stop", status="in_progress", **_started("task/stop")),
            _issue("n-go", updated_at="2026-02-20T00:00:00Z"),
            _issue("n-stuck", deps=[("n-go", "blocks")]),
            _issue("n-later", status="deferred"),
            _issue("n-done", status="closed", updated_at="2026-01-05T00:00:00Z"),
            _issue("n-gone", status="closed"),
            _issue("n-cancel", status="closed", close_reason=board.CANCEL_REASON),
        ],
        ready=["n-go"],
    )
    data["agents"] = {"n-work": {"status": "working"}}
    data["findings"] = [{"bead": "n-run", "rule": "stale-claim", "what": "Claimed.", "command": "bd reclaim --id n-run"}]
    return data


def _answers(monkeypatch: pytest.MonkeyPatch, *issues) -> dict[str, str]:
    """bd's two answers, held in a dict a test changes to move the data on."""
    answers = {"export": "\n".join(json.dumps(i) for i in issues), "ready": "[]"}
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: answers[args[0]])
    return answers
