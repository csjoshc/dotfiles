"""The board client in a real Chrome driven by agent-browser: it loads board.json, applies the
server's events in place with no reload, keeps the view and the drawer in the address and under Back,
and says what the page is doing — loading, failed, empty, reconnecting, a newer build.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
import shutil
import socket
import threading

import board_seed
import pytest
from avlib import board, deliver, views
from avlib.board import joined
from avlib.routes import board_stream, shell
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    task_view as _view,
)
from board_ui_support import (
    tasks as _tasks,
)
from board_ui_support import (
    text_of as _text,
)
from browser_support import wait_for


def _fragment(page) -> list[str]:
    """The pairs of the address's fragment."""
    return page("get", "url")["url"].partition("#")[2].split("&")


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
        if counts[v["column"]] <= 100 and (v["column"] != "done" or board_seed.recent(v))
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
    board_stream._LAST.clear()
    board_stream._STALE.clear()
    away()
    start()


def _held_board_json(monkeypatch) -> threading.Event:
    """Make board.json slow: it reads the board when it is asked, and answers once the event this
    returns is set."""
    release = threading.Event()

    def slow(handler, signed, row, rest):
        answer = views.snapshot(joined.gather())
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


@pytest.mark.board_smoke
def test_the_board_shows_every_task_at_load(board_at):
    page, seed = board_at()
    tasks = _tasks()
    # Both repos, every bead of each tracker.
    assert len(tasks) == sum(len(repo.tracker.bd.beads) for repo in seed.repos)
    assert len({view["repo"] for view in tasks}) == len(seed.repos) == 2
    _loaded(page, tasks)


@pytest.mark.board_smoke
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

    title = "Make the board's empty state read best"
    assert len(title) == len(changed["title"]) and title != changed["title"]
    north.tracker.bd.beads[changed["id"]]["title"] = title
    board.refresh(north.project)  # as a watcher process leaves it
    board_stream.watched(north.project)  # and the server's watch sees the snapshot move

    wait_for(lambda: title in _text(page, f"card-{changed['short']}"), "the card to show its new title")
    assert _js(page, f"document.getElementById({json.dumps('card-' + kept['short'])}).avKept") == "marked"
    top, maximum = _js(page, "[avScrolls.scrollTop, avScrolls.scrollHeight - avScrolls.clientHeight]")
    # A proportional font can wrap the new title differently and shrink the scroll range.
    assert top == pytest.approx(min(scrolled, maximum), abs=1)
    assert page("get", "value", "#filter-input")["value"] == "o"
    assert page("get", "url")["url"] == address and _js(page, "window.avStayed") == "yes"
def _system(page, media: str) -> None:
    page("set", "media", media)
    wait_for(lambda: _js(page, f'matchMedia("(prefers-color-scheme: {media})").matches'), f"the {media} system theme")
