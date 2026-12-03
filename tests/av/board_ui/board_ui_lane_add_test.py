"""Under By epic every lane has a quick-add behind its band's "+ Add task", in a real Chrome driven by agent-browser: a task added in an epic's
lane is created under that epic's bead, in the repo the lane head names, and shows in that lane. The seeded board
(two repos sharing one epic) and the page come from this directory's conftest."""

import json

import pytest
from avlib import act, views
from avlib.board import joined
from avlib.routes import board_stream
from board_ui_support import in_page as _in_page
from board_ui_support import js as _js
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks: these listeners never call `serve`."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


def _snapshot() -> dict:
    return views.snapshot(joined.gather())


def _lane(entry: dict) -> str:
    """The element id of an epic's lane, from the short of the epic's own bead (the first of its uids)."""
    [short] = [view["short"] for view in _snapshot()["tasks"] if view["uid"] == entry["uids"][0]]
    return f"lane-{short}"


def _shared_epic() -> dict:
    [entry] = _snapshot()["epics"]
    return entry


def _bead_of(entry: dict, repo: str) -> str:
    """The id of the epic's bead in `repo`: its uid is `<repo>/<bead id>`."""
    uid = entry["uids"][entry["repos"].index(repo)]
    return uid[len(repo) + 1 :]


def _made(seed, repo: str, title: str) -> dict | None:
    """The bead titled `title` in the tracker of `repo`, None while it is not there."""
    [tracker] = [each.tracker for each in seed.repos if each.key == repo]
    return next((bead for bead in tracker.bd.beads.values() if bead["title"] == title), None)


def _adding(page, lane: str, field: str) -> None:
    """Open the lane (an idle epic's starts folded) and its band's "+ Add task", which shows `field`."""
    wait_for(lambda: _in_page(page, f"{lane}-toggle"), f"{lane}'s band")
    if _js(page, f"document.getElementById('{lane}-toggle').getAttribute('aria-expanded')") == "false":
        page("click", f"#{lane}-toggle")
    wait_for(lambda: _in_page(page, f"{lane}-add"), f"{lane}'s add")
    page("click", f"#{lane}-add")
    wait_for(lambda: _in_page(page, field), field)


def _add(page, lane: str, title: str) -> None:
    page("fill", f"#{lane}-quickadd-input", title)
    page("press", "Enter")


def _in_lane_todo(page, lane: str, title: str) -> bool:
    return _js(
        page,
        f"[...document.querySelectorAll('#{lane}-col-todo .card-title')].some((el) => el.textContent === {json.dumps(title)})",
    )


def test_every_lane_has_a_quick_add(board_at):
    page, seed = board_at("group=epic")
    wait_for(lambda: _in_page(page, "lane-none"), "the lanes to draw")
    names = {repo["key"]: repo["name"] for repo in _snapshot()["repos"]}
    entry = _shared_epic()
    lane = _lane(entry)
    first = entry["repos"][0]
    _adding(page, lane, f"{lane}-quickadd-input")
    _adding(page, "lane-none", "col-todo-quickadd-input")
    assert page("is", "visible", f"#{lane}-quickadd-input")["visible"]
    label = f"Add a task to {entry['title']} in {names[first]}"
    placeholder = _js(page, f"document.getElementById('{lane}-quickadd-input').placeholder")
    assert (placeholder, _js(page, f"document.getElementById('{lane}-quickadd-input').ariaLabel")) == (label, label)
    # The no-epic lane is drawn last and keeps its own quick-add.
    assert _js(page, "[...document.querySelectorAll('.lane')].at(-1).id") == "lane-none"
    assert _js(page, "document.getElementById('col-todo-quickadd-input')?.closest('.lane')?.id") == "lane-none"
    assert _js(page, "document.querySelectorAll('.quick-add input').length") == 2
