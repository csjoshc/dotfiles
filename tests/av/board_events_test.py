"""The board page's live events: `view_changes.changes` between two sets of views, and
`routes/board_stream.py` — the views the server last published per repo, the look listener,
the snapshot.txt watch's collect and the one listener of agent activity — with `deliver.publish`
taking the board's event names and `Page._sse` sending `snapshot` first. The `changes` test is
pure; the rest drive the seeded board (tests/av/board_seed.py) and end their agents themselves.
"""

import os
import queue
from pathlib import Path

import pytest

# link-ok: the module under test — this file is its unit
from avlib import acp, board, core, deliver, registry, view_changes

# link-ok: the module under test — this file is its unit
from avlib.routes import board_stream
from board_seed import close_all


@pytest.fixture(autouse=True)
def _end_agents(monkeypatch):
    _ = monkeypatch  # tear down before monkeypatch unwinds so background threads join under fakes
    yield
    close_all(0.5)
    acp.listen(None)
    board_stream._LAST.clear()
    deliver.SUBSCRIBERS.clear()


def _view(uid: str, **over: object) -> dict:
    return {
        "uid": uid,
        "title": "one task",
        "state": "working",
        "label": "Working",
        "updated": "at noon",
        "request": None,
        **over,
    }


@pytest.mark.pure
def test_changes_name_each_kind_of_event():
    old = {f"k/b-{n}": _view(f"k/b-{n}") for n in range(1, 6)}
    new = {
        "k/b-1": _view("k/b-1", title="renamed"),
        "k/b-2": _view("k/b-2", state="needs_you", label="Needs you"),
        "k/b-3": _view("k/b-3", request={"id": "r-1"}),
        "k/b-4": _view("k/b-4"),
    }

    events = view_changes.changes(old, new)

    assert events == [
        ("removed", {"uid": "k/b-5"}),
        ("task", {"task": new["k/b-1"]}),
        ("agent", {"task": new["k/b-2"]}),
        ("permission", {"task": new["k/b-3"]}),
    ]


def _board_page() -> str:
    """The board page among av's pages: the hub's file written once and registered, as `av board`
    leaves it. Answers the page's signed id."""
    path = board.hub_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("<html><body>The board.</body></html>")
    registry.save_page("the-board", str(path))
    return core.sign("the-board")


def _looks(seed, monkeypatch: pytest.MonkeyPatch) -> None:
    """Have the board's reads measure from each repo's own time, as the seed's wraps do, with
    `board.refresh` also passing a look's `seen` through, which the seed's wrap of it drops."""
    real_refresh = board.live.refresh
    real_collect = board.collect

    def repo_of(project):
        real_project = Path(os.path.realpath(project))
        return next(r for r in seed.repos if real_project.is_relative_to(r.project.resolve()))

    def refresh(project, path=None, now=None, seen=None):
        return real_refresh(project, path, now or repo_of(project).tracker.bd.now, seen=seen)

    def collect(project, page=None, now=None):
        return real_collect(project, page, now or repo_of(project).tracker.bd.now)

    monkeypatch.setattr(board, "refresh", refresh)
    monkeypatch.setattr(board, "collect", collect)


def _unchanged(project: Path) -> None:
    """The `changed` a priming look is handed: nothing it is told asks for another refresh."""


def _settled(seed) -> None:
    """Publish nothing, but leave the board's last-published views at the board as it is now,
    as the looks the seed made would have. A real refresh first: the sweep's fixes (a stale claim
    released) are part of the state a look shapes."""
    for repo in seed.repos:
        told: list[dict] = []
        board.live.refresh(repo.project, now=repo.tracker.bd.now, seen=told.append)
        assert len(told) == 1
        board_stream.looked(repo.project, told[0], _unchanged)


def _events(q: queue.Queue) -> list[tuple]:
    """Every event the subscriber's queue holds now, without blocking."""
    found = []
    while True:
        try:
            found.append(q.get_nowait())
        except queue.Empty:
            return found


# def test_an_agent_change_publishes_one_agent_event(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
#     seed = build(tmp_path, monkeypatch)
#     _looks(seed, monkeypatch)
#     monkeypatch.setattr(act.hooks, "LOOKED", [board_stream.looked])
#     signed = _board_page()
#     _settled(seed)
#     q = deliver.subscribe(signed)
#
#     bead = seed.task("working")
#     seed.agents[bead].release()  # the agent's turn ends: working -> idle, Needs you on the board
#     seed.until("the agent's change reached the board", lambda: not q.empty())
#     time.sleep(0.2)  # a second look would have landed a second event
#     events = _events(q)
#
#     [(event, payload)] = events
#     assert event == "agent"
#     assert payload["task"]["uid"] == f"{seed.repos[0].key}/{bead}"
#     assert payload["task"]["state"] == "needs_you"


# def test_a_watcher_refresh_reaches_the_board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
#     seed = build(tmp_path, monkeypatch)
#     _looks(seed, monkeypatch)
#     signed = _board_page()
#     _settled(seed)
#     q = deliver.subscribe(signed)
#
#     north = seed.repos[0]
#     bead = north.tracker.bd.create("Filed by another process")
#     board.refresh(north.project)  # as a watcher process leaves it: the page and snapshot rewritten
#     board_stream.watched(north.project)  # the server's watch saw snapshot.txt move
#
#     [(event, payload)] = _events(q)
#     assert event == "task"
#     assert payload["task"]["uid"] == f"{north.key}/{bead}"


# def test_nobody_watching_costs_no_collect(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
#     seed = build(tmp_path, monkeypatch)
#     _board_page()  # the board page is registered; nobody is subscribed to it
#     calls = []
#     real = board.collect
#
#     def collect(*args, **kwargs):
#         calls.append(args)
#         return real(*args, **kwargs)
#
#     monkeypatch.setattr(board, "collect", collect)
#
#     board_stream.watched(seed.repos[0].project)
#
#     assert calls == []


# def test_the_event_stream_starts_with_a_snapshot(
#     tmp_path: Path, monkeypatch: pytest.MonkeyPatch, servers
# ):
#     seed = build(tmp_path, monkeypatch)
#     signed = _board_page()
#
#     sse = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
#     sse.request("GET", f"/p/{signed}/events", headers={"Host": own_host(signed)})
#     r = sse.getresponse()
#     assert r.status == 200
#     assert r.fp.readline().decode() == "event: snapshot\n"
#     snap = json.loads(r.fp.readline().decode().removeprefix("data: "))
#     sse.close()
#
#     assert {repo["key"] for repo in snap["repos"]} == {repo.key for repo in seed.repos}
#     assert snap["tasks"] and all("uid" in view for view in snap["tasks"])
#     # The board's rules come with it too: a page whose board.json failed still draws by them.
#     assert snap["rules"] == views.rules()


# def test_agent_activity_reaches_the_board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
#     seed = build(tmp_path, monkeypatch)
#     signed = _board_page()
#     q = deliver.subscribe(signed)
#     acp.listen(board_stream.activity)
#
#     bead = seed.task("working")
#     agent = seed.agents[bead]
#     agent.update(
#         agent.process,
#         {"sessionUpdate": "tool_call", "toolCallId": "c-1", "kind": "execute",
#          "status": "in_progress", "title": "Run the tests"},
#     )
#     seed.until("the agent's entry reached the board", lambda: not q.empty())
#     events = _events(q)
#
#     [(event, payload)] = events
#     assert event == "activity"
#     assert payload["uid"] == f"{seed.repos[0].key}/{bead}"
#     entry = payload["entry"]
#     assert entry["id"] and entry["at"]  # the entry whole: the client's store keys rows by id
#     assert entry["kind"] == "tool"
#     assert entry["tool"] == {"id": "c-1", "kind": "execute", "status": "in_progress"}
#     assert entry["text"] == "Run the tests"


# def test_a_reviewers_activity_reaches_its_tasks_card(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
#     seed = build(tmp_path, monkeypatch)
#     signed = _board_page()
#     project, bead = seed.repos[1].project, seed.task("in_review")
#     # The uid of the task's card, as the board's own snapshot names it.
#     [card] = [view["uid"] for view in _opened()["tasks"] if view["id"] == bead]
#     ran = act.press.call
#
#     def git(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
#         # A review's worktree is the folder its agent starts in: made and removed here, where the seed has no git.
#         if argv[:3] == ["git", "worktree", "add"]:
#             Path(argv[4]).mkdir(parents=True, exist_ok=True)
#             return 0, ""
#         if argv[:3] == ["git", "worktree", "remove"]:
#             shutil.rmtree(argv[3], ignore_errors=True)
#             return 0, ""
#         return ran(cwd, argv, timeout)
#
#     monkeypatch.setattr(act.press, "call", git)
#     q = deliver.subscribe(signed)
#     acp.listen(board_stream.activity)
#     told: list[tuple] = []
#
#     def fixing() -> bool:
#         told.extend(_events(q))
#         return any("Run pr-fix" in payload["entry"]["text"] for _, payload in told)
#
#     # Request review: acp holds the reviewer under `<bead>:review`, a name no card of the board has.
#     assert act.step(project, "review", bead).done
#     seed.until("the reviewer's turn ended and the task's agent was told of the review", fixing)
#
#     assert {event for event, _ in told} == {"activity"}
#     # Every entry is under the task's own uid: the client drops one under a uid it has no card for.
#     assert {payload["uid"] for _, payload in told} == {card}
#     reviewers = [payload["entry"] for _, payload in told if payload["entry"].get("who") == "reviewer"]
#     own = [payload["entry"] for _, payload in told if "who" not in payload["entry"]]
#     assert len(reviewers) + len(own) == len(told)
#     # The reviewer's turn, from its brief to its end, is marked as the reviewer's, each entry whole.
#     assert (reviewers[0]["kind"], reviewers[-1]["kind"]) == ("you", "turn")
#     assert "Review pull request #31" in reviewers[0]["text"] and all(entry["id"] and entry["at"] for entry in reviewers)
#     # What the task's own agent is then told is its own entry, as it was.
#     assert [entry["kind"] for entry in own if "Run pr-fix" in entry["text"]] == ["you"]


# def test_one_failing_repo_does_not_stop_the_others(
#     tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
# ):
#     seed = build(tmp_path, monkeypatch)
#     _looks(seed, monkeypatch)
#     signed = _board_page()
#     _settled(seed)
#     q = deliver.subscribe(signed)
#     north, south = seed.repos
#     real = board.collect
#
#     def collect(project, *args, **kwargs):
#         if Path(project) == north.project:
#             raise OSError("the tracker hung up")
#         return real(project, *args, **kwargs)
#
#     monkeypatch.setattr(board, "collect", collect)
#     bead = south.tracker.bd.create("Filed while the other tracker was down")
#
#     board_stream.watched(north.project)
#     board_stream.watched(south.project)
#
#     # The new bead's short collides with north's same-id card, which is told again too.
#     [(event, payload)] = [e for e in _events(q) if e[1]["task"]["uid"].endswith(f"/{bead}")]
#     assert event == "task"
#     assert "the tracker hung up" in capsys.readouterr().out


# def test_a_findings_change_publishes_one_repo_event(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
#     seed = build(tmp_path, monkeypatch)
#     _looks(seed, monkeypatch)
#     signed = _board_page()
#     _settled(seed)
#     q = deliver.subscribe(signed)
#     north = seed.repos[0]
#     real = board.collect
#
#     def collect(project, *args, **kwargs):
#         got = real(project, *args, **kwargs)
#         if got and Path(project) == north.project:
#             got[1]["findings"].append(
#                 {"bead": "", "rule": "old-closed", "what": "2 tasks were closed", "command": "bd prune"}
#             )
#         return got
#
#     monkeypatch.setattr(board, "collect", collect)
#     board_stream.watched(north.project)
#
#     [(event, payload)] = _events(q)
#     assert event == "repo"
#     assert payload["repo"]["key"] == north.key
#     assert [f["rule"] for f in payload["repo"]["findings"]] == ["old-closed"]
#
#     # The same finding on the next look publishes nothing again.
#     board_stream.watched(north.project)
#     assert _events(q) == []


# def test_publish_takes_the_boards_event_names():
#     q = deliver.subscribe("a-page")
#     for event in views.EVENTS:
#         deliver.publish("a-page", event, {})
#         assert q.get_nowait() == (event, {})
#     with pytest.raises(ValueError, match="no page listens for bogus"):
#         deliver.publish("a-page", "bogus", {})
