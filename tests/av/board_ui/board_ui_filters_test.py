"""The board's header toolbar and filter bar in a real Chrome driven by agent-browser: the one
toolbar of view and grouping switches, tools, text size and New task; the filter text and the five
facet selects that list only the values left, with counts; the grouping the browser keeps between
visits; and the text size, which scales the board and is kept.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
import re

import board_seed
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    tasks as _tasks,
)
from browser_support import wait_for

# Every control of the header, in the order it is drawn: each a labelled icon with a tooltip.
CONTROLS = (
    "view-switch-board",
    "view-switch-list",
    "view-switch-graph",
    "group-switch-none",
    "group-switch-epic",
    "header-needs-you",
    "header-notify",
    "header-attention",
    "header-new-task",
    "zoom-out",
    "zoom-reset",
    "zoom-in",
)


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
    # A closed menu may still be mounted: what matters is that it is out of view.
    wait_for(
        lambda: not _js(page, f"!!document.querySelector({json.dumps(menu)})?.checkVisibility()"),
        "the menu to close",
    )


def _options(page, field: str) -> list[dict]:
    """`[{value, text}]` of every option facet `field`'s select lists, in the order it lists them."""
    menu = f"#filter-{field}-menu"
    page("click", f"#filter-{field}")
    wait_for(
        lambda: _js(page, f"!!document.querySelector({json.dumps(menu)})?.checkVisibility()"),
        f"the {field} menu",
    )
    options = _js(
        page,
        f"[...document.querySelectorAll({json.dumps(menu + ' [data-value]')})]"
        ".map((el) => ({value: el.getAttribute('data-value'), text: el.textContent}))",
    )
    page("press", "Escape")
    wait_for(
        lambda: not _js(page, f"!!document.querySelector({json.dumps(menu)})?.checkVisibility()"),
        "the menu to close",
    )
    return options


def _pressed(page, element_id: str) -> str:
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.getAttribute('aria-pressed')")


def _pointed_at(page, selector: str) -> bool:
    """Whether the topmost element at the selector's centre is it or one inside it: what a pointer's
    click there would hit. A popup can be mounted and placed and still be covered — this reads that."""
    return _js(
        page,
        "(() => { const el = document.querySelector(" + json.dumps(selector) + ");"
        " if (!el) return false;"
        " const r = el.getBoundingClientRect();"
        " const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
        " return at !== null && (at === el || el.contains(at)); })()",
    )


def _reopen(page, fragment: str) -> None:
    """Open the board's address again as a new visit: a full load, never a fragment edit."""
    base = page("get", "url")["url"].partition("#")[0]
    page("open", "about:blank")
    page("open", f"{base}#{fragment}" if fragment else base)
    wait_for(lambda: _js(page, "!!window.__board"), "the board to load")


def _root_font(page) -> float:
    """The root's computed font size in px: what the zoom scales and every rem size follows."""
    return float(_js(page, "getComputedStyle(document.documentElement).fontSize").removesuffix("px"))


def test_choosing_a_repo_narrows_the_other_facets(board_at):
    page, seed = board_at()
    tasks = _tasks()
    south = seed.repos[1]
    theirs = {f"card-{view['short']}" for view in tasks if view["repo"] == south.key}
    assert theirs
    _loaded(page, tasks)

    _choose(page, "repo", south.key)
    wait_for(lambda: _shown(page, "card", tasks) == sorted(theirs), "the second repo's cards")
    # Of that repo's tasks alone: the epics the select now lists, each with its count.
    expected: dict[str, int] = {}
    for view in tasks:
        if view["repo"] == south.key:
            epic = view["epic"] or "none"
            expected[epic] = expected.get(epic, 0) + 1
    options = _options(page, "epic")
    assert sorted(option["value"] for option in options if option["value"]) == sorted(expected)
    for option in options:
        if not option["value"]:
            continue
        count = re.search(r"\((\d+)\)$", option["text"])
        assert count is not None and int(count.group(1)) == expected[option["value"]], option
