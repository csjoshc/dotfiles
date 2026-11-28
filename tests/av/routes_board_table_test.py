"""The shell listener's table for the one board's routes (routes/board_api.py and
routes/board_web.py) and what they share (routes/board_repos.py): the board page reaches each
route function, no other page does, `gather` lists each registered repo, a post on the board page acts
on the repo it names and on none when it names none, a route of `board_api.POSTS` is taken as one of `_POSTS` is, and
a page the board answered is not drawn again. In-process servers (the `servers` fixture in
conftest.py), no subprocess; the request helpers are in server_support.py."""

import json
from pathlib import Path

import pytest
from avlib import board, registry
from avlib.routes import board_api, board_repos, board_web, shell
from opened import open_page
from server_support import STEP, Bd, board_page, own_host, page

pytestmark = pytest.mark.pure


def _the_board() -> str:
    """The signed id of the one board's page opened through the API: its file is the one the hub writes."""
    path = board.hub_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("<html><body><p>The one board.</p></body></html>")
    return open_page(path)


def _registered(project: Path, page_id: str) -> None:
    """The board page of `project` written and registered under `page_id`, as `av board` leaves it."""
    registry.save_page(page_id, str(board_page(project)))


def _tracker(monkeypatch: pytest.MonkeyPatch, beads: dict[Path, str]) -> None:
    """bd's two answers for each project the dict names, its bead's export and an empty ready list.
    A project it does not name has a tracker that cannot be read."""

    def _bd(project: Path, *args: str) -> str | None:
        bead = beads.get(project)
        if bead is None:
            return None
        exported = json.dumps({"_type": "issue", "id": bead, "title": "One task", "status": "open"}) + "\n"
        return {"export": exported, "ready": "[]"}.get(args[0])

    monkeypatch.setattr(board.inputs, "_bd", _bd)


def test_the_board_page_reaches_each_route_function(servers, tmp_path, monkeypatch):
    signed = _the_board()
    # The table keys each route's first part on the board's modules: board.json and task.json to the
    # API, every file under web/ to the page.
    assert shell._BOARD_GETS == {
        "board.json": board_api.board_json,
        "task.json": board_api.task_json,
        "web": board_web.asset,
    }
    calls: list[tuple[str, object, str, str, str]] = []

    def wrap(key: str, real):
        def seen(handler, signed, row, rest):
            calls.append((key, handler, signed, row, rest))
            return real(handler, signed, row, rest)

        return seen

    for key, real in list(shell._BOARD_GETS.items()):
        monkeypatch.setitem(shell._BOARD_GETS, key, wrap(key, real))
    host = own_host(signed)
    for route in ("/board.json", "/task.json", "/web/x"):
        # Whatever it answers — board.json is the board's JSON, task.json is not found without its
        # query, and web/ still names no file — the route's own function was asked.
        assert page("GET", f"/p/{signed}{route}", host=host)[0] == (200 if route == "/board.json" else 404)
    row = registry.load_pages()[signed.partition(".")[0]]
    assert [(key, s, r, rest) for key, _, s, r, rest in calls] == [
        ("board.json", signed, row, "/board.json"),
        ("task.json", signed, row, "/task.json"),
        ("web", signed, row, "/web/x"),
    ]
    assert all(isinstance(handler, shell.Page) for _, handler, *_ in calls)


def test_no_other_page_reaches_the_boards_routes(servers, tmp_path, monkeypatch):
    doc = tmp_path / "doc.md"
    doc.write_text("# Doc\n")
    signed = open_page(doc)
    calls: list[tuple] = []
    for key in list(shell._BOARD_GETS):
        monkeypatch.setitem(shell._BOARD_GETS, key, lambda *args: calls.append(args))
    for route in ("/board.json", "/task.json", "/web/x"):
        assert page("GET", f"/p/{signed}{route}")[0] == 404
    assert calls == []


def test_gather_answers_each_registered_repo(tmp_path, monkeypatch):
    north, south = tmp_path / "north", tmp_path / "south"
    _tracker(monkeypatch, {north: "n-1", south: "s-1"})
    _registered(north, "north-page")
    _registered(south, "south-page")
    rows = board_repos.gather()
    assert [(key, name) for key, name, _ in rows] == [("north-page", "north"), ("south-page", "south")]
    datas = {key: data for key, _, data in rows}
    north, south = datas["north-page"], datas["south-page"]
    assert north is not None and [i["id"] for i in north["issues"]] == ["n-1"]
    assert south is not None and [i["id"] for i in south["issues"]] == ["s-1"]


def test_two_repos_of_one_name_are_told_apart(tmp_path, monkeypatch):
    work, home = tmp_path / "work" / "app", tmp_path / "home" / "app"
    _tracker(monkeypatch, {work: "w-1", home: "h-1"})
    _registered(work, "work-page")
    _registered(home, "home-page")
    assert [(key, name) for key, name, _ in board_repos.gather()] == [
        ("work-page", "work/app"),
        ("home-page", "home/app"),
    ]


def test_an_unreadable_tracker_gathers_as_none(tmp_path, monkeypatch):
    whole, broken = tmp_path / "whole", tmp_path / "broken"
    _tracker(monkeypatch, {whole: "w-1"})
    _registered(whole, "whole-page")
    _registered(broken, "broken-page")
    datas = {key: data for key, _, data in board_repos.gather()}
    assert datas["broken-page"] is None
    data = datas["whole-page"]
    assert data is not None and [i["id"] for i in data["issues"]] == ["w-1"]


def test_a_tracker_whose_collect_raises_gathers_as_none(tmp_path, monkeypatch):
    """A bd answer that does not parse raises out of `board.collect`: the gather marks that one repo
    unavailable and still answers the rest, as `board.watch` does."""
    whole, broken = tmp_path / "whole", tmp_path / "broken"
    _tracker(monkeypatch, {whole: "w-1", broken: "b-1"})
    _registered(whole, "whole-page")
    _registered(broken, "broken-page")
    collect = board.collect

    def raising(project: Path, *args, **kwargs):
        if project == broken:
            raise ValueError("not json")
        return collect(project, *args, **kwargs)

    monkeypatch.setattr(board, "collect", raising)
    datas = {key: data for key, _, data in board_repos.gather()}
    assert datas["broken-page"] is None
    data = datas["whole-page"]
    assert data is not None and [i["id"] for i in data["issues"]] == ["w-1"]


def test_a_post_on_the_board_page_acts_on_the_repo_it_names(servers, tmp_path, monkeypatch):
    bd = Bd(monkeypatch)
    project = tmp_path / "proj"
    repo = open_page(board_page(project))
    signed = _the_board()
    status, _, body = page("POST", f"/p/{signed}/act", {"repo": repo.partition(".")[0], **STEP}, own_host(signed))
    assert (status, json.loads(body)) == (200, {"done": True, "said": "claimed p-1"})
    assert bd.calls == [(project, ["bd", "reclaim", "--id", "p-1"])]
    # A post that names no repo is refused as a post on no board is, and one naming a repo the board
    # does not hold is refused too.
    status, _, reason = page("POST", f"/p/{signed}/act", STEP, own_host(signed))
    assert (status, reason.strip()) == (400, b"only a board page runs a step")
    status, _, reason = page("POST", f"/p/{signed}/act", {"repo": "nope", **STEP}, own_host(signed))
    assert (status, reason.strip()) == (400, b"no such repo on this board")
    # The repo's own board page takes none: its GET sends the browser to the one board.
    status, _, reason = page("POST", f"/p/{repo}/act", STEP, own_host(repo))
    assert (status, reason.strip()) == (400, b"only a board page runs a step")
    assert len(bd.calls) == 1


def test_a_board_post_route_is_found_in_its_table(servers, tmp_path, monkeypatch):
    signed = _the_board()
    host = own_host(signed)
    calls: list[tuple[str, dict]] = []

    def take(row: str, body: dict) -> dict:
        calls.append((row, body))
        return {"done": True}

    monkeypatch.setitem(board_api.POSTS, "/ticket", take)
    # A post that is not from the page's own shell is refused before the function runs.
    assert page("POST", f"/p/{signed}/ticket", {"bead": "b-1"}, host, {"Origin": None})[0] == 403
    assert calls == []
    status, content_type, body = page("POST", f"/p/{signed}/ticket", {"bead": "b-1"}, host)
    assert (status, content_type, json.loads(body)) == (200, "application/json", {"done": True})
    row = registry.load_pages()[signed.partition(".")[0]]
    assert calls == [(row, {"bead": "b-1"})]


def test_a_page_the_board_answered_is_not_drawn_twice(servers, tmp_path, monkeypatch):
    doc = tmp_path / "doc.md"
    doc.write_text("# Doc\n")
    signed = open_page(doc)
    calls: list[tuple[str, str]] = []

    def answer(handler, signed, row):
        calls.append((signed, row))
        handler._html("<p>The board.</p>")
        return True

    monkeypatch.setattr(board_web, "shell", answer)
    status, content_type, body = page("GET", f"/p/{signed}/")
    assert (status, content_type, body) == (200, "text/html; charset=utf-8", b"<p>The board.</p>")
    row = registry.load_pages()[signed.partition(".")[0]]
    assert calls == [(signed, row)]
