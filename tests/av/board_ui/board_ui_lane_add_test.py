"""Under By epic every lane has a "+ Add task" button that opens the New task dialog seeded from the
lane, in a real Chrome driven by agent-browser: a task added in an epic's lane is created under that
epic's bead, in the repo the lane head names, and shows in that lane. The seeded board (two repos
sharing one epic) and the page come from this directory's conftest."""

import json

import pytest
from avlib import views
from avlib.act import hooks
from avlib.board import joined
from avlib.routes import board_stream
from board_ui_support import in_page as _in_page
from board_ui_support import js as _js
from browser_support import wait_for
from fake_bd import FakeBd, answer_writes


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks: these listeners never call `serve`."""
    monkeypatch.setattr(hooks, "LOOKED", [*hooks.LOOKED, board_stream.looked])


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


def _field(page, element_id: str) -> str:
    """The value a field of the dialog holds."""
    return page("get", "value", f"#{element_id}")["value"]


def _note(page, element_id: str) -> str:
    """What a status line of the dialog says, or "" while it is not drawn."""
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _add_button_in(lane: str) -> str:
    """The expression finding `lane`'s "+ Add task" button, whatever id the band gives it."""
    return f"[...document.querySelectorAll('#{lane} button')].find((el) => el.textContent.trim() === '+ Add task')"


def _open_lane(page, lane: str) -> None:
    """Open the lane (an idle epic's starts folded)."""
    wait_for(lambda: _in_page(page, f"{lane}-toggle"), f"{lane}'s band")
    if _js(page, f"document.getElementById('{lane}-toggle').getAttribute('aria-expanded')") == "false":
        page("click", f"#{lane}-toggle")


def _open_dialog(page, lane: str) -> None:
    """Open the lane and press its "+ Add task", which opens New task seeded from the lane."""
    _open_lane(page, lane)
    button = _add_button_in(lane)
    wait_for(lambda: _js(page, f"!!({button})?.checkVisibility()"), f"{lane}'s Add task button")
    _js(page, f"({button}).click(); 'clicked'")
    wait_for(lambda: _in_page(page, "new-task-title"), "the dialog's title")


def _create(page, title: str) -> str:
    """Fill the title, create, and answer the landed word once it shows."""
    page("fill", "#new-task-title", title)
    page("click", "#new-task-create")
    wait_for(lambda: _in_page(page, "new-task-landed"), "the landed word")
    return _note(page, "new-task-landed")


def _done(page) -> None:
    """Close the dialog on its landed word."""
    page("click", "#new-task-done")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")


def _cancel(page) -> None:
    """Close the dialog without creating."""
    page("click", "#new-task-cancel")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")


def _in_lane_todo(page, lane: str, title: str) -> bool:
    return _js(
        page,
        f"[...document.querySelectorAll('#{lane}-col-todo .card-title')].some((el) => el.textContent === {json.dumps(title)})",
    )


def test_every_lane_has_an_add_task_button(board_at):
    page, seed = board_at("group=epic")
    wait_for(lambda: _in_page(page, "lane-none"), "the lanes to draw")
    entry = _shared_epic()
    lane = _lane(entry)
    first = entry["repos"][0]
    lanes = [*(_lane(each) for each in _snapshot()["epics"]), "lane-none"]
    for each in lanes:
        _open_lane(page, each)
        button = _add_button_in(each)
        wait_for(lambda button=button: _js(page, f"!!({button})?.checkVisibility()"), f"{each}'s Add task button")
    _open_dialog(page, lane)
    assert _field(page, "new-task-repo") == first
    assert _field(page, "new-task-parent") == _bead_of(entry, first)
    _cancel(page)
    # The no-epic lane is drawn last and keeps its own Add task button.
    assert _js(page, "[...document.querySelectorAll('.lane')].at(-1).id") == "lane-none"
    _open_dialog(page, "lane-none")
    assert _field(page, "new-task-parent") == ""
    assert _field(page, "new-task-repo") == first
    _cancel(page)


def test_a_task_added_in_a_lane_joins_its_epic(board_at):
    page, seed = board_at("group=epic")
    entry = _shared_epic()
    lane = _lane(entry)
    first = entry["repos"][0]
    _open_dialog(page, lane)
    assert _field(page, "new-task-repo") == first
    assert _field(page, "new-task-parent") == _bead_of(entry, first)

    said = _create(page, "Write the lane notes")

    bead = _made(seed, first, "Write the lane notes")
    assert bead is not None and FakeBd._parent(bead) == _bead_of(entry, first)
    [view] = [view for view in _snapshot()["tasks"] if view["title"] == "Write the lane notes"]
    assert view["epic"] == entry["key"]
    assert view["id"] in said or view["short"] in said, said
    assert first in said, said
    _done(page)
    wait_for(lambda: _in_lane_todo(page, lane, "Write the lane notes"), "the new card in the epic's lane")


def test_a_shared_epics_lane_adds_to_the_repo_in_view(board_at):
    page, seed = board_at("group=epic&repo=south")
    entry = _shared_epic()
    lane = _lane(entry)
    _open_dialog(page, lane)
    assert _field(page, "new-task-repo") == "south"
    assert _field(page, "new-task-parent") == _bead_of(entry, "south")

    said = _create(page, "Tidy the south labels")

    assert "south" in said, said
    bead = _made(seed, "south", "Tidy the south labels")
    assert bead is not None and FakeBd._parent(bead) == _bead_of(entry, "south")
    assert _made(seed, entry["repos"][0], "Tidy the south labels") is None
    _done(page)


def test_a_refused_lane_add_keeps_the_text(board_at, seeded, monkeypatch):
    seeded()
    answer_writes(monkeypatch, lambda project, argv: (1, "the tracker refuses the create"))
    page, _ = board_at("group=epic")
    entry = _shared_epic()
    lane = _lane(entry)
    first = entry["repos"][0]
    _open_dialog(page, lane)
    page("fill", "#new-task-title", "Never lands")
    page("fill", "#new-task-details", "Kept text.")
    page("click", "#new-task-create")

    wait_for(lambda: "the tracker refuses the create" in _note(page, "new-task-said"), "the refusal to show")
    assert _in_page(page, "new-task-dialog")
    assert not _in_page(page, "new-task-landed")
    assert _field(page, "new-task-title") == "Never lands"
    assert _field(page, "new-task-details") == "Kept text."
    assert _field(page, "new-task-parent") == _bead_of(entry, first)
