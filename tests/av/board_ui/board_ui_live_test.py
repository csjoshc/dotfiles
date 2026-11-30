"""The board client in a real Chrome driven by agent-browser: it loads board.json, applies the
server's events in place with no reload, keeps the view and the drawer in the address and under Back,
and says what the page is doing — loading, failed, empty, reconnecting, a newer build.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
import shutil
import socket
import threading
from datetime import UTC, datetime, timedelta

import pytest
from avlib import board, core, deliver, views
from avlib.routes import board_events, board_repos, shell
from browser_support import AGENT_BROWSER, wait_for

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


def _js(page, script: str):
    return page("eval", script)["result"]


def _there(page, element_id: str) -> bool:
    """Whether the element with this id is in the page and drawn."""
    return _js(page, f"!!document.getElementById({json.dumps(element_id)})?.checkVisibility()")


def _text(page, element_id: str) -> str:
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _state(page, read: str):
    """A value of the store's state, read through the hook the address asked for: `state` names it."""
    return _js(page, f"((state) => {read})(window.__board.getState())")


def _dispatch(page, action: dict) -> None:
    _js(page, f"window.__board.dispatch({json.dumps(action)})")


def _fragment(page) -> list[str]:
    """The pairs of the address's fragment."""
    return page("get", "url")["url"].partition("#")[2].split("&")


def _tasks() -> list[dict]:
    """Every task's view in board order, as the board's API answers it now."""
    return views.snapshot(board_repos.gather())["tasks"]


def _view(seed, state: str) -> dict:
    """The view of the seeded task in `state`."""
    bead = seed.task(state)
    return next(view for view in _tasks() if view["id"] == bead)


def _shown(page, kind: str, tasks: list[dict]) -> list[str]:
    """The ids of the elements of one kind — card, row or node — the page draws for `tasks`, sorted:
    an id once for each element that carries it, and never a part of one (a card's button)."""
    known = {f"{kind}-{view['short']}" for view in tasks}
    drawn = _js(
        page,
        f"[...document.querySelectorAll('[id^=\"{kind}-\"]')].filter((el) => el.checkVisibility()).map((el) => el.id)",
    )
    return sorted(found for found in drawn if found in known)


def _all(kind: str, tasks: list[dict]) -> list[str]:
    return sorted(f"{kind}-{view['short']}" for view in tasks)


WEEK = timedelta(days=7)


def _recent(view: dict) -> bool:
    """Whether a done task's close is inside the week the unfolded Done column shows."""
    return bool(view.get("closed")) and datetime.fromisoformat(view["closed"]) >= datetime.now(UTC) - WEEK


def _loaded(page, tasks: list[dict]) -> None:
    """Wait for a card for every task that draws one: Done starts folded — open each folded
    column head — and a column longer than the virtualising count draws only the cards in view,
    so its first card is enough for it."""
    counts: dict[str, int] = {}
    for view in tasks:
        counts[view["column"]] = counts.get(view["column"], 0) + 1
    want = sorted(
        f"card-{v['short']}"
        for v in tasks
        if counts[v["column"]] <= 100 and (v["column"] != "done" or _recent(v))
    )
    firsts: dict[str, str] = {}
    for view in tasks:
        if counts[view["column"]] > 100:
            firsts.setdefault(view["column"], f"card-{view['short']}")

    def ready() -> bool:
        for fold in _js(
            page,
            "[...document.querySelectorAll('.col-fold[aria-expanded=\"false\"]')].map((el) => el.id)",
        ):
            _js(page, f"document.getElementById({json.dumps(fold)}).click()")
        shown = set(_shown(page, "card", tasks))
        return all(card in shown for card in [*want, *firsts.values()])

    wait_for(ready, "a card for every task")


@pytest.fixture()
def streams(monkeypatch):
    """`streams()` cuts every event stream the test's server has open, as the server's process
    ending does. The listeners answer in this process and keep a stream's connection for as long as
    its page holds it, so a stream ends here only when its connection is cut."""
    opened: list[socket.socket] = []
    real = shell.Page._sse

    def sse(handler, signed, subject):
        opened.append(handler.connection)
        real(handler, signed, subject)

    monkeypatch.setattr(shell.Page, "_sse", sse)

    def cut() -> None:
        for connection in opened:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # its page closed it first
        opened.clear()
        # No page is subscribed any more; each stream's own loop leaves at its next write.
        with deliver.LOCK:
            deliver.SUBSCRIBERS.clear()

    return cut


def _restart(listeners, streams, away=lambda: None) -> None:
    """Stop the server and start it again on the same ports and state, `away` run while it is down.
    A restart ends the streams, and the next process remembers nothing it told the board page."""
    start, stop = listeners
    stop()
    streams()
    board_events._LAST.clear()
    board_events._STALE.clear()
    away()
    start()


def _held_board_json(monkeypatch) -> threading.Event:
    """Make board.json slow: it reads the board when it is asked, and answers once the event this
    returns is set."""
    release = threading.Event()

    def slow(handler, signed, row, rest):
        answer = views.snapshot(board_repos.gather())
        release.wait(30)
        handler.send_response(200)
        handler.send_header("Content-Type", "application/json")
        handler.end_headers()
        handler.wfile.write(json.dumps(answer).encode())

    monkeypatch.setitem(shell._BOARD_GETS, "board.json", slow)
    return release


def _own_dist(web_dist, tmp_path, monkeypatch):
    """A copy of the built client for this test alone to change, served in the session's place: the
    session's build is every browser file's and is never written."""
    dist = tmp_path / "dist"
    shutil.copytree(web_dist, dist)
    monkeypatch.setenv("AV_WEB_DIST", str(dist))
    return dist


def _stamp_reads(monkeypatch) -> list[str]:
    """The reads of the build's stamp the server has answered, one entry each."""
    reads: list[str] = []
    real = shell._BOARD_GETS["web"]

    def web(handler, signed, row, rest):
        real(handler, signed, row, rest)
        if rest == "/web/stamp":
            reads.append(rest)

    monkeypatch.setitem(shell._BOARD_GETS, "web", web)
    return reads


def test_the_board_shows_every_task_at_load(board_at):
    page, seed = board_at()
    tasks = _tasks()
    # Both repos, every bead of each tracker.
    assert len(tasks) == sum(len(repo.tracker.bd.beads) for repo in seed.repos)
    assert len({view["repo"] for view in tasks}) == len(seed.repos) == 2
    _loaded(page, tasks)


def test_a_change_updates_in_place_without_a_reload(board_at):
    page, seed = board_at()
    tasks = _tasks()
    north = seed.repos[0]
    changed, kept = _view(seed, "ready"), _view(seed, "waiting")
    _loaded(page, tasks)
    page("set", "viewport", "900", "420")  # short enough that the board scrolls
    page("fill", "#filter-input", "o")  # every task's id holds an o, so every card stays
    wait_for(lambda: "q=o" in _fragment(page), "the filter text to reach the address")
    _loaded(page, tasks)
    scrolled = _js(
        page,
        f"""(() => {{
          window.avStayed = "yes";
          const card = document.getElementById({json.dumps("card-" + kept["short"])});
          card.avKept = "marked";
          // Whatever scrolls the cards: the nearest box around one that has more than it shows.
          let box = card.parentElement;
          while (box && !(box.scrollHeight > box.clientHeight && /auto|scroll/.test(getComputedStyle(box).overflowY))) {{
            box = box.parentElement;
          }}
          window.avScrolls = box ?? document.scrollingElement;
          window.avScrolls.scrollTop = 10000;
          return window.avScrolls.scrollTop;
        }})()""",
    )
    assert scrolled > 0
    address = page("get", "url")["url"]

    # The same length as the old title, so no line wraps differently under the scrolled view.
    title = "Make the board's empty state read best"
    assert len(title) == len(changed["title"]) and title != changed["title"]
    north.tracker.bd.beads[changed["id"]]["title"] = title
    board.refresh(north.project)  # as a watcher process leaves it
    board_events.watched(north.project)  # and the server's watch sees the snapshot move

    wait_for(lambda: title in _text(page, f"card-{changed['short']}"), "the card to show its new title")
    assert _js(page, f"document.getElementById({json.dumps('card-' + kept['short'])}).avKept") == "marked"
    assert _js(page, "window.avScrolls.scrollTop") == scrolled
    assert page("get", "value", "#filter-input")["value"] == "o"
    assert page("get", "url")["url"] == address and _js(page, "window.avStayed") == "yes"


def test_the_address_restores_view_and_drawer(board_at, seeded):
    opened = _view(seeded(), "working")
    page, _ = board_at(f"view=list&task={opened['uid']}")
    wait_for(lambda: _there(page, f"drawer-{opened['short']}"), "the drawer the address names")
    page("reload")
    wait_for(lambda: _js(page, "!!window.__board"), "the page to load again")
    assert _state(page, "[state.view, state.drawer?.uid]") == ["list", opened["uid"]]
    wait_for(lambda: _there(page, f"drawer-{opened['short']}"), "the drawer after the reload")
    # red-first: exempt the fix is this wait: the list is virtualised, so its row is drawn after the drawer
    wait_for(lambda: _there(page, f"row-{opened['short']}"), "the task's row after the reload")
    assert not _there(page, f"card-{opened['short']}")


def test_a_reconnect_catches_up_from_the_snapshot(board_at, listeners, streams):
    page, seed = board_at()
    north = seed.repos[0]
    changed = _view(seed, "ready")
    _loaded(page, _tasks())
    _js(page, "window.avStayed = 'yes'")
    title = "Renamed while the server was away"

    def rename():
        north.tracker.bd.beads[changed["id"]]["title"] = title
        board.refresh(north.project)

    _restart(listeners, streams, rename)

    wait_for(lambda: title in _text(page, f"card-{changed['short']}"), "the reconnect to bring the change", 40)
    # The page caught up where it stood: what was set on its window is still there.
    assert _js(page, "window.avStayed") == "yes"


def test_the_board_says_it_is_loading(board_at, monkeypatch):
    release = _held_board_json(monkeypatch)
    try:
        page, _ = board_at()
        wait_for(lambda: _there(page, "board-loading"), "the board to say it is loading")
        assert "loading" in _text(page, "board-loading").lower()
        assert not _there(page, "board-empty")
    finally:
        release.set()
    _loaded(page, _tasks())
    assert not _there(page, "board-loading")


def test_a_late_board_json_never_undoes_a_live_change(board_at, monkeypatch):
    release = _held_board_json(monkeypatch)
    try:
        page, seed = board_at()
        north = seed.repos[0]
        changed = _view(seed, "ready")
        wait_for(lambda: _there(page, "board-loading"), "the board to say it is loading")
        # A change reaches the page on its stream while board.json, read before the change, is out.
        title = "Renamed after board.json was read"
        north.tracker.bd.beads[changed["id"]]["title"] = title
        board.refresh(north.project)
        board_events.watched(north.project)
        heard = f"state.tasks.find((task) => task.uid === {json.dumps(changed['uid'])})?.title"
        wait_for(lambda: _state(page, heard) == title, "the change to reach the page's store")
    finally:
        release.set()
    wait_for(lambda: _there(page, f"card-{changed['short']}"), "the board to show")
    assert title in _text(page, f"card-{changed['short']}")


def test_a_failed_read_retries_behind_the_streamed_board(board_at, monkeypatch):
    real = shell._BOARD_GETS["board.json"]
    monkeypatch.setitem(
        shell._BOARD_GETS, "board.json", lambda handler, *rest: handler._reject(500, "the tracker is away")
    )
    page, _ = board_at()
    tasks = _tasks()
    # board.json fails, but the stream's snapshot holds the board: the cards show, beside a notice
    # that the full read failed and is tried again.
    _loaded(page, tasks)
    wait_for(lambda: _there(page, "board-read"), "the page to note the failed read")
    assert "full read failed" in _text(page, "board-read")
    assert not _there(page, "board-load-error")

    monkeypatch.setitem(shell._BOARD_GETS, "board.json", real)  # the server answers again
    wait_for(lambda: not _there(page, "board-read"), "the retry to clear the notice", 15)
    assert not _there(page, "board-load-error")
    _loaded(page, tasks)


def test_a_failed_retry_behind_the_streamed_board_is_tried_again(board_at, monkeypatch):
    real = shell._BOARD_GETS["board.json"]
    asked = []

    def away(handler, *rest):
        asked.append(True)
        handler._reject(500, "the tracker is away")

    monkeypatch.setitem(shell._BOARD_GETS, "board.json", away)
    page, _ = board_at()
    _loaded(page, _tasks())
    wait_for(lambda: _there(page, "board-read"), "the page to note the failed read")
    # The first retry fails too: the notice says the read is tried again, so a third read follows.
    wait_for(lambda: len(asked) >= 2, "the first retry", 15)
    wait_for(lambda: len(asked) >= 3, "a retry after a failed retry", 15)
    monkeypatch.setitem(shell._BOARD_GETS, "board.json", real)
    wait_for(lambda: not _there(page, "board-read"), "the retry to clear the notice", 15)


def _system(page, media: str) -> None:
    page("set", "media", media)
    wait_for(lambda: _js(page, f'matchMedia("(prefers-color-scheme: {media})").matches'), f"the {media} system theme")


def test_the_headers_theme_choice_outlasts_a_change_of_the_systems(board_at):
    page, _ = board_at()
    _system(page, "light")
    wait_for(lambda: _there(page, "header-theme"), "the header")
    page("click", "#header-theme")
    shown = "document.documentElement.dataset.avShown"
    wait_for(lambda: _js(page, shown) == "dark", "the board to show the dark theme")
    # The shell's own switch says what a press of it does now.
    assert _js(page, 'document.querySelector("#av-theme").getAttribute("aria-label")') == "Switch to light theme"
    # The system goes dark and back: the choice made in the header holds.
    _system(page, "dark")
    _system(page, "light")
    assert _js(page, shown) == "dark"


def test_a_retry_that_is_out_keeps_the_streamed_board(board_at, monkeypatch):
    monkeypatch.setitem(
        shell._BOARD_GETS, "board.json", lambda handler, *rest: handler._reject(500, "the tracker is away")
    )
    page, _ = board_at()
    tasks = _tasks()
    _loaded(page, tasks)
    wait_for(lambda: _there(page, "board-read"), "the page to note the failed read")
    # The retry's board.json is slow to answer: while it is out, the cards the stream gave stay.
    release, asked = _held_board_json(monkeypatch), threading.Event()
    slow = shell._BOARD_GETS["board.json"]

    def entered(*args):
        asked.set()
        slow(*args)

    monkeypatch.setitem(shell._BOARD_GETS, "board.json", entered)
    try:
        assert asked.wait(15), "the retry never asked for board.json"
        assert not _there(page, "board-loading")
        _loaded(page, tasks)
    finally:
        release.set()
    wait_for(lambda: not _there(page, "board-read"), "the retry to clear the notice", 15)


def test_a_board_with_no_repo_says_how_to_add_one(board_at, seeded):
    seed = seeded()
    tasks = _tasks()
    # A repo is on the board while its own board page is among av's pages: with the files gone, none is.
    for repo in seed.repos:
        board.page_path(repo.project).unlink()
    page, _ = board_at()
    wait_for(lambda: _there(page, "board-empty"), "the board to say it holds no repo")
    said = _text(page, "board-empty")
    assert "No repo is on the board yet" in said and "av board" in said
    assert _js(page, "document.querySelectorAll('[id^=\"col-\"]').length") == 0
    assert _shown(page, "card", tasks) == []


def test_an_edited_address_moves_the_board_without_a_reload(board_at):
    page, _ = board_at()
    # The List virtualises its rows: a window shorter than the table draws only the rows in view.
    page("set", "viewport", "1600", "1600")
    tasks = _tasks()
    _loaded(page, tasks)
    _js(page, "window.avStayed = 'yes'")
    group = _state(page, "state.group")
    _js(page, "location.hash = 'view=list'")  # as typed over the address's fragment
    wait_for(lambda: _shown(page, "row", tasks) == _all("row", tasks), "the List to show")
    assert _shown(page, "card", tasks) == []
    # The edit named no grouping, so the board keeps the one it had, and says so in its address.
    assert _state(page, "state.group") == group == "none"
    wait_for(lambda: "group=none" in _fragment(page), "the address to name the grouping again")
    assert "view=list" in _fragment(page)
    assert _js(page, "window.avStayed") == "yes"


def test_typing_adds_no_history_entries(board_at):
    page, _ = board_at()
    _loaded(page, _tasks())
    entries = _js(page, "history.length")
    page("focus", "#filter-input")
    page("keyboard", "type", "audit")  # five letters, one keystroke each
    _dispatch(page, {"type": "setFilter", "field": "state", "value": "needs_you"})
    wait_for(lambda: {"q=audit", "state=needs_you"} <= set(_fragment(page)), "the filters to reach the address")
    assert _js(page, "history.length") == entries


def test_a_view_the_client_cannot_draw_never_blanks_the_page(board_at):
    page, seed = board_at()
    broken = _view(seed, "ready")
    _loaded(page, _tasks())
    title = "A view with no actions"
    hub = board.hub_page()
    assert hub is not None
    deliver.publish(core.sign(hub), "task", {"task": {**broken, "title": title, "actions": None}})

    def drawn():
        if _there(page, "board-error"):
            return "said so"
        return "the board" if title in _text(page, f"card-{broken['short']}") else None

    shows = wait_for(drawn, "the event to reach the page")
    assert _js(page, "document.querySelector('#board-root').childElementCount") > 0
    if shows == "said so":
        assert _js(page, "document.querySelector('#board-error button').textContent") == "Reload"


def test_a_dropped_connection_shows_and_clears(board_at, listeners, streams):
    page, _ = board_at()
    tasks = _tasks()
    _loaded(page, tasks)
    start, stop = listeners
    stop()
    streams()
    wait_for(lambda: _there(page, "conn-status"), "the page to say it is reconnecting", 5)
    assert "reconnecting" in _text(page, "conn-status").lower()
    assert _shown(page, "card", tasks) == _all("card", tasks)

    start()
    wait_for(
        lambda: not _there(page, "conn-status") and _shown(page, "card", tasks) == _all("card", tasks),
        "the connection to come back",
        40,
    )


def test_back_closes_the_drawer(board_at):
    page, seed = board_at()
    tasks = _tasks()
    opened = _view(seed, "working")
    _loaded(page, tasks)
    page("fill", "#filter-input", "o")  # every task's id holds an o, so every card stays
    wait_for(lambda: "q=o" in _fragment(page), "the filter text to reach the address")
    address = page("get", "url")["url"]
    page("click", f"#card-{opened['short']}")
    wait_for(lambda: _there(page, f"drawer-{opened['short']}"), "the drawer to open")

    page("back")
    wait_for(lambda: not _there(page, f"drawer-{opened['short']}"), "Back to close the drawer")
    assert page("get", "url")["url"] == address
    assert page("get", "value", "#filter-input")["value"] == "o"
    assert _shown(page, "card", tasks) == _all("card", tasks) and _shown(page, "row", tasks) == []


def test_back_returns_to_the_last_view(board_at):
    page, _ = board_at()
    # The List virtualises its rows: a window shorter than the table draws only the rows in view.
    page("set", "viewport", "1600", "1600")
    tasks = _tasks()
    _loaded(page, tasks)
    board_address = page("get", "url")["url"]
    page("click", "#view-switch-list")
    wait_for(lambda: _shown(page, "row", tasks) == _all("row", tasks), "the List to show")

    page("back")
    _loaded(page, tasks)
    assert _shown(page, "row", tasks) == [] and page("get", "url")["url"] == board_address
    page("forward")
    wait_for(lambda: _shown(page, "row", tasks) == _all("row", tasks), "Forward to show the List again")
    assert _shown(page, "card", tasks) == []


def test_opening_and_closing_leaves_no_history_behind(board_at, seeded, page):
    seeded()  # the server answers before the board is opened
    earlier = f"http://{core.HOST}:{core.api_port()}/health"
    page("open", earlier)
    _, seed = board_at()
    opened = _view(seed, "working")
    _loaded(page, _tasks())
    for _ in range(3):
        page("click", f"#card-{opened['short']}")
        wait_for(lambda: _there(page, f"drawer-{opened['short']}"), "the drawer to open")
        wait_for(lambda: f"task={opened['uid']}" in _fragment(page), "the address to name the task")
        _dispatch(page, {"type": "closeDrawer"})
        wait_for(lambda: not _there(page, f"drawer-{opened['short']}"), "the drawer to close")
        wait_for(lambda: not any(pair.startswith("task=") for pair in _fragment(page)), "the address to drop the task")

    page("back")
    wait_for(lambda: page("get", "url")["url"] == earlier, "Back to show the page before the board")


def test_closing_a_drawer_the_address_opened_stays_on_the_board(board_at, seeded):
    opened = _view(seeded(), "working")
    tasks = _tasks()
    page, _ = board_at(f"task={opened['uid']}")
    wait_for(lambda: _there(page, f"drawer-{opened['short']}"), "the drawer the address names")
    path = _js(page, "location.pathname")

    _dispatch(page, {"type": "closeDrawer"})
    wait_for(lambda: not _there(page, f"drawer-{opened['short']}"), "the drawer to close")
    wait_for(lambda: not any(pair.startswith("task=") for pair in _fragment(page)), "the address to drop the task")
    assert _js(page, "location.pathname") == path
    _loaded(page, tasks)  # Done is folded here: open it before counting a card for every task
    assert _shown(page, "card", tasks) == _all("card", tasks)


def test_a_newer_build_offers_reload_and_never_reloads(board_at, streams, web_dist, tmp_path, monkeypatch):
    dist = _own_dist(web_dist, tmp_path, monkeypatch)
    page, _ = board_at()
    tasks = _tasks()
    _loaded(page, tasks)
    _js(page, "window.avStayed = 'yes'")

    (dist / "stamp").write_text("a later build\n")
    streams()  # the page's stream ends, and the browser opens it again

    wait_for(lambda: _there(page, "board-stale"), "the page to offer the newer build", 40)
    assert "newer board has been built" in _text(page, "board-stale")
    assert _js(page, "document.querySelector('#board-stale button').textContent") == "Reload"
    assert _shown(page, "card", tasks) == _all("card", tasks)
    assert _js(page, "window.avStayed") == "yes"


def test_reload_takes_the_newer_build(board_at, streams, web_dist, tmp_path, monkeypatch):
    dist = _own_dist(web_dist, tmp_path, monkeypatch)
    page, _ = board_at()
    tasks = _tasks()
    _loaded(page, tasks)
    _js(page, "window.avStayed = 'yes'")
    (dist / "stamp").write_text("a later build\n")
    streams()
    wait_for(lambda: _there(page, "board-stale"), "the page to offer the newer build", 40)

    page("click", "#board-stale button")
    wait_for(lambda: _js(page, "window.avStayed === undefined && !!window.__board"), "the page to load again")
    _loaded(page, tasks)
    assert not _there(page, "board-stale")


def test_the_same_build_offers_nothing(board_at, streams, web_dist, tmp_path, monkeypatch):
    dist = _own_dist(web_dist, tmp_path, monkeypatch)
    reads = _stamp_reads(monkeypatch)
    page, _ = board_at()
    _loaded(page, _tasks())
    wait_for(lambda: len(reads) == 1, "the stamp read at load")
    _js(page, "window.avStayed = 'yes'")

    streams()  # the stream opens again on the build the page was loaded from
    wait_for(lambda: len(reads) > 1, "the stamp read when the stream opened again", 40)
    (dist / "stamp").unlink()
    streams()  # and once more, with no stamp to read
    wait_for(lambda: len(reads) > 2, "the read of a stamp that is not there", 40)
    assert not _there(page, "board-stale")

    # The page was asking each time: on the next opening, a stamp that differs is offered.
    (dist / "stamp").write_text("a later build\n")
    streams()
    wait_for(lambda: _there(page, "board-stale"), "the page to offer the newer build", 40)
    # Three reads beside the one at load, and the page they were made from is the one first loaded.
    assert len(reads) == 4 and _js(page, "window.avStayed") == "yes"
