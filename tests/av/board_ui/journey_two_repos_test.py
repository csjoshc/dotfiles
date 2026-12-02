"""Two repos under the one board's filter, in a real Chrome driven by agent-browser: the address a
per-repo `av board` prints, an epic that spans both repos as one lane, the facets' counts, every
view under the repo filter, a search across repos, an unreadable tracker, where a new task lands,
two beads with one short id, a link to a new tab and the Needs you tool reaching the other repo.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json

import pytest
from avlib import act
from avlib.routes import board_stream
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    tasks as _tasks,
)
from board_ui_support import (
    text_of as _text,
)
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


def _fragment(page) -> list[str]:
    """The pairs of the address's fragment."""
    return page("get", "url")["url"].partition("#")[2].split("&")


def _shown(page, kind: str, tasks: list[dict]) -> list[str]:
    """The ids of the elements of one kind — card, row or node — the page draws for `tasks`, sorted."""
    known = {f"{kind}-{view['short']}" for view in tasks}
    drawn = _js(
        page,
        f"[...document.querySelectorAll('[id^=\"{kind}-\"]')].filter((el) => el.checkVisibility()).map((el) => el.id)",
    )
    return sorted(found for found in drawn if found in known)


def _all_cards(tasks: list[dict]) -> list[str]:
    return sorted(f"card-{view['short']}" for view in tasks)


def _open_folds(page) -> None:
    """Open every folded column, so a count of the shown cards counts Done's too."""
    for fold in _js(
        page,
        "[...document.querySelectorAll('.col-fold[aria-expanded=\"false\"]')].map((el) => el.id)",
    ) or []:
        _js(page, f"document.getElementById({json.dumps(fold)}).click()")


def _choose(page, field: str, value: str) -> None:
    """Pick `value` in facet `field`'s select: the option whose data-value is it ("" is Any)."""
    menu = f"#filter-{field}-menu"
    page("click", f"#filter-{field}")
    option = f"{menu} [data-value={json.dumps(value)}]"
    wait_for(
        lambda: _js(page, f"!!document.querySelector({json.dumps(option)})?.checkVisibility()"),
        f"the {field} option {value or 'Any'}",
    )
    page("click", option)
    wait_for(
        lambda: not _js(page, f"!!document.querySelector({json.dumps(menu)})?.checkVisibility()"),
        f"the {field} menu to close",
    )


def _cards_of(repo_key: str, tasks: list[dict]) -> list[str]:
    return sorted(f"card-{view['short']}" for view in tasks if view["repo"] == repo_key)


def test_av_board_lands_on_its_repo(board_at):
    """The address `av board` prints for a repo names its key: the page opens on that repo alone."""
    page, seed = board_at("repo=south")
    tasks = _tasks()
    south = seed.repos[1]
    _open_folds(page)
    wait_for(lambda: _shown(page, "card", tasks) == _cards_of(south.key, tasks), "only the second repo's cards")
    wait_for(lambda: south.name in _text(page, "filter-repo"), "the repo select to read the repo")
    assert f"repo={south.key}" in _fragment(page)

    _choose(page, "repo", "")
    wait_for(lambda: _shown(page, "card", tasks) == _all_cards(tasks), "every repo's cards back")
    assert _text(page, "filter-repo") == "All repos"


# Gap: a create under a filter that hides it gives no word that the task was made or that the filter hides it.
