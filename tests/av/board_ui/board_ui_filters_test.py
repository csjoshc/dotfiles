"""The board's header toolbar and filter bar in a real Chrome driven by agent-browser: the one
toolbar of view and grouping switches, tools, text size and New task; the filter text and the five
facet selects that list only the values left, with counts; the grouping the browser keeps between
visits; and the text size, which scales the board and is kept.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
import re
from datetime import UTC, datetime, timedelta

import pytest
from avlib import board, core, deliver, views
from avlib.board import joined
from avlib.routes import board_api
from avlib.routes.common import theme_path
from browser_support import AGENT_BROWSER, wait_for

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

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
    "header-theme",
    "header-help",
    "zoom-out",
    "zoom-reset",
    "zoom-in",
    "header-new-task",
)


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


def _fragment(page) -> list[str]:
    """The pairs of the address's fragment."""
    return page("get", "url")["url"].partition("#")[2].split("&")


def _tasks() -> list[dict]:
    """Every task's view in board order, as the board's API answers it now."""
    return views.snapshot(joined.gather())["tasks"]


def _view(seed, state: str) -> dict:
    """The view of the seeded task in `state`."""
    bead = seed.task(state)
    return next(view for view in _tasks() if view["id"] == bead)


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


WEEK = timedelta(days=board_api.DONE_DAYS)  # the Done column's window, as the server sends it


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


def _colour(page, script: str) -> tuple[int, int, int]:
    """The `rgb(...)` the computed-style read answers, as (r, g, b)."""
    found = re.fullmatch(r"rgb\((\d+), (\d+), (\d+)\)", str(_js(page, script)))
    assert found is not None, script
    red, green, blue = found.groups()
    return (int(red), int(green), int(blue))


def _contrast(fg: tuple[int, int, int], bg: tuple[int, int, int]) -> float:
    """The WCAG contrast ratio of two colours."""

    def lum(rgb) -> float:
        channels = [c / 255 for c in rgb]
        channels = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    lighter, darker = sorted((lum(fg), lum(bg)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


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


def test_field_search_filters_and_totals_follow(board_at):
    page, _ = board_at()
    tasks = _tasks()
    review = sorted(f"card-{view['short']}" for view in tasks if view["column"] == "in_review")
    assert review
    _loaded(page, tasks)

    page("fill", "#filter-input", "state:review")
    wait_for(lambda: _shown(page, "card", tasks) == review, "only the In review cards")
    assert _text(page, "filter-totals") == f"{len(review)} of {len(tasks)} tasks"


def test_one_filter_serves_every_view(board_at):
    page, _ = board_at("state=needs_you")
    tasks = _tasks()
    filtered = sorted(view["short"] for view in tasks if view["column"] == "needs_you")
    assert 0 < len(filtered) < len(tasks)
    wait_for(
        lambda: _shown(page, "card", tasks) == [f"card-{short}" for short in filtered],
        "the filtered cards",
    )
    for switch, kind in (("view-switch-list", "row"), ("view-switch-graph", "node")):
        page("click", f"#{switch}")
        wait_for(
            lambda kind=kind, filtered=filtered: _shown(page, kind, tasks)
            == [f"{kind}-{short}" for short in filtered],
            f"the same tasks in the {kind}s",
        )


def test_zoom_scales_text_and_persists(board_at):
    page, _ = board_at()
    _loaded(page, _tasks())
    default = _root_font(page)
    try:
        page("click", "#zoom-in")
        page("click", "#zoom-in")
        wait_for(lambda: abs(_root_font(page) - default * 1.2) < 0.05, "the root at 120%")
        assert _text(page, "zoom-reset") == "120%"

        page("reload")
        wait_for(
            lambda: _js(page, "!!window.__board") and abs(_root_font(page) - default * 1.2) < 0.05,
            "the size to be kept",
        )
        assert _state(page, "state.zoom") == 120

        for _ in range(4):  # 120 down to the 80% end
            page("click", "#zoom-out")
        wait_for(lambda: _state(page, "state.zoom") == 80, "the bottom end")
        page("click", "#zoom-out")
        assert _state(page, "state.zoom") == 80 and abs(_root_font(page) - default * 0.8) < 0.05
    finally:
        _js(page, "localStorage.removeItem('av-board-zoom')")


def test_the_theme_tool_switches_and_is_kept(board_at):
    page, _ = board_at()
    _loaded(page, _tasks())
    page("set", "media", "dark")  # the board shows dark, with no choice kept
    assert _js(page, "document.documentElement.dataset.avTheme || 'none'") == "none"

    page("click", "#header-theme")
    wait_for(
        lambda: _js(page, "document.documentElement.dataset.avTheme") == "light",
        "the root to show the light theme",
    )
    wait_for(lambda: theme_path().exists() and theme_path().read_text().strip() == "light", "the kept theme")


def test_every_tool_has_a_label_and_tooltip(board_at):
    page, _ = board_at()
    page("set", "viewport", "1280", "800")
    _loaded(page, _tasks())
    for control in CONTROLS:
        assert _there(page, control), control
        # A visible label: some span of the tool's button holds text.
        labelled = _js(
            page,
            f"[...document.querySelectorAll({json.dumps('#' + control + ' span')})]"
            ".some((el) => el.checkVisibility() && el.textContent.trim())",
        )
        assert labelled, f"{control} shows no label"
        assert _js(page, f"document.getElementById({json.dumps(control)})?.ariaDescription"), control
        page("hover", f"#{control}")
        wait_for(
            lambda control=control: _js(
                page,
                "(() => { const tip = document.querySelector('.tool-tip');"
                f" return tip?.checkVisibility() && tip.textContent === document.getElementById({json.dumps(control)}).ariaDescription; }})()",
            ),
            f"the {control} tip",
        )
        page("hover", "#filter-input")


def test_the_switches_show_what_is_on(board_at):
    page, _ = board_at(first_visit=True)
    wait_for(lambda: _there(page, "app-header"), "the header")
    wait_for(lambda: _pressed(page, "group-switch-epic") == "true", "By epic pressed on a first visit")
    assert _pressed(page, "group-switch-none") == "false"

    page("click", "#view-switch-list")
    wait_for(lambda: _pressed(page, "view-switch-list") == "true", "List pressed")
    assert _pressed(page, "view-switch-board") == "false" and _pressed(page, "view-switch-graph") == "false"
    wait_for(lambda: "view=list" in _fragment(page), "the address to name the view")
    page("click", "#group-switch-none")
    wait_for(lambda: _pressed(page, "group-switch-none") == "true", "No grouping pressed")
    assert _pressed(page, "group-switch-epic") == "false"
    wait_for(lambda: "group=none" in _fragment(page), "the address to name no grouping")

    page("click", "#group-switch-epic")
    wait_for(lambda: "group=epic" in _fragment(page) and _pressed(page, "group-switch-epic") == "true", "By epic again")


def test_the_header_stays_in_view(board_at):
    page, _ = board_at(repos=1, tasks=150)
    tasks = _tasks()
    page("set", "viewport", "900", "400")
    _loaded(page, tasks)
    scrolled = _js(
        page,
        """(() => {
          const card = document.querySelector('[id^="card-"]');
          let box = card.parentElement;
          while (box && !(box.scrollHeight > box.clientHeight && /auto|scroll/.test(getComputedStyle(box).overflowY))) {
            box = box.parentElement;
          }
          box = box ?? document.scrollingElement;
          box.scrollTop = box.scrollHeight;
          return box.scrollTop;
        })()""",
    )
    assert scrolled > 0
    for element in ("app-header", "filter-bar"):
        inside = _js(
            page,
            f"(() => {{ const r = document.getElementById({json.dumps(element)}).getBoundingClientRect();"
            " return r.top >= 0 && r.bottom <= innerHeight && r.height > 0; })()",
        )
        assert inside, f"{element} scrolled out of view"


def test_the_toolbar_fits_a_phone(board_at):
    page, _ = board_at()
    page("set", "viewport", "375", "700")
    wait_for(lambda: _there(page, "app-header"), "the header")
    controls = _js(
        page,
        "[...document.querySelectorAll('#app-header [id]')].map((el) => {"
        " const r = el.getBoundingClientRect();"
        " return { id: el.id, left: r.left, right: r.right,"
        " name: el.getAttribute('aria-label') || el.textContent.trim() }; })",
    )
    assert {control["id"] for control in controls} >= set(CONTROLS)
    for control in controls:
        assert control["left"] >= -1 and control["right"] <= 376, control
        assert control["name"], f"{control['id']} has no accessible name"


def test_new_task_is_off_without_a_repo(board_at, seeded):
    seed = seeded()
    for repo in seed.repos:
        board.page_path(repo.project).unlink()
    page, _ = board_at()
    wait_for(lambda: _there(page, "app-header"), "the header")
    wait_for(lambda: _there(page, "board-empty"), "the board to say it holds no repo")

    assert _js(page, "document.getElementById('header-new-task').getAttribute('aria-disabled')") == "true"
    page("hover", "#header-new-task")
    wait_for(
        lambda: "no repo" in _js(page, "document.querySelector('.tool-tip')?.textContent ?? ''").lower(),
        "the tip to say why",
    )
    page("click", "#header-new-task")
    assert not _there(page, "new-task-dialog")


def test_clear_filters_resets_text_and_selects(board_at):
    page, seed = board_at()
    tasks = _tasks()
    _loaded(page, tasks)
    _choose(page, "repo", seed.repos[1].key)
    _choose(page, "state", "needs_you")
    page("fill", "#filter-input", "audit")
    wait_for(lambda: _there(page, "filter-clear"), "Clear to show")

    page("click", "#filter-clear")
    assert page("get", "value", "#filter-input")["value"] == ""
    wait_for(lambda: _text(page, "filter-repo") == "All repos", "the repo select back to any")
    assert _text(page, "filter-state") == "Any"
    assert _text(page, "filter-epic") == "Any" and _text(page, "filter-agent") == "Any"
    assert _text(page, "filter-time") == "Any"
    _loaded(page, tasks)


def test_a_filter_that_matches_nothing_reads_zero(board_at):
    page, _ = board_at()
    tasks = _tasks()
    _loaded(page, tasks)
    page("fill", "#filter-input", "nothing-matches-this")
    wait_for(lambda: _shown(page, "card", tasks) == [], "no card to show")
    assert _text(page, "filter-totals") == f"0 of {len(tasks)} tasks"


def test_a_chosen_value_stays_when_its_tasks_leave(board_at):
    page, seed = board_at()
    tasks = _tasks()
    south = seed.repos[1]
    theirs = [view for view in tasks if view["repo"] == south.key]
    _loaded(page, tasks)
    _choose(page, "repo", south.key)
    wait_for(lambda: _text(page, "filter-repo") != "All repos", "the repo to be chosen")

    hub = board.hub_page()
    assert hub is not None
    for view in theirs:  # the live events a board refresh sends
        deliver.publish(core.sign(hub), "removed", {"uid": view["uid"]})
    # The filter stays on the repo with no task left: no card shows, and no other repo's does.
    wait_for(lambda: _shown(page, "card", tasks) == [], "the cards to leave")

    trigger = _text(page, "filter-repo")
    assert south.name in trigger and "(0)" in trigger
    assert _state(page, "state.filters.repo") == south.key
    assert f"repo={south.key}" in _fragment(page)


def test_a_reload_keeps_filters_and_grouping(board_at):
    page, seed = board_at(first_visit=True)
    tasks = _tasks()
    south = seed.repos[1]
    wait_for(lambda: _there(page, "app-header"), "the header")
    _choose(page, "repo", south.key)
    _choose(page, "state", "needs_you")
    page("fill", "#filter-input", "the")
    page("click", "#group-switch-none")
    shown = sorted(
        f"card-{view['short']}"
        for view in tasks
        if view["repo"] == south.key and view["column"] == "needs_you" and "the" in view["title"].lower()
    )
    assert shown
    wait_for(lambda: _shown(page, "card", tasks) == shown, "the filtered cards")

    page("reload")
    wait_for(lambda: _js(page, "!!window.__board"), "the board to load again")
    assert _state(page, "state.group") == "none"
    assert _state(page, "state.filters.repo") == south.key and _state(page, "state.filters.state") == "needs_you"
    assert page("get", "value", "#filter-input")["value"] == "the"
    wait_for(lambda: _shown(page, "card", tasks) == shown, "the same cards after the reload")


def test_a_huge_paste_in_the_filter_is_capped(board_at):
    page, _ = board_at()
    _loaded(page, _tasks())
    page("focus", "#filter-input")
    page("keyboard", "inserttext", "x" * 10_000)
    value = page("get", "value", "#filter-input")["value"]
    assert len(value) <= 200
    # The page still answers a key: Backspace shortens the text, a letter lengthens it.
    page("press", "Backspace")
    wait_for(lambda: len(page("get", "value", "#filter-input")["value"]) < len(value), "the key to answer")


def test_the_filter_bar_scrolls_on_a_phone(board_at):
    page, _ = board_at()
    page("set", "viewport", "375", "700")
    wait_for(lambda: _there(page, "filter-bar"), "the filter bar")
    more = _js(
        page,
        "(() => { const bar = document.getElementById('filter-bar');"
        " if (!(bar.scrollWidth > bar.clientWidth)) return 0; bar.scrollLeft = bar.scrollWidth; return bar.scrollLeft; })()",
    )
    assert more > 0, "the filter bar does not scroll"
    inside = _js(
        page,
        "(() => { const r = document.getElementById('filter-time').getBoundingClientRect();"
        " return r.right <= innerWidth && r.width > 0; })()",
    )
    assert inside, "the last select is not inside the window"


def test_the_percentage_shows_and_resets(board_at):
    page, _ = board_at()
    _loaded(page, _tasks())
    default = _root_font(page)
    try:
        page("click", "#zoom-in")
        wait_for(lambda: _text(page, "zoom-reset") == "110%", "the percentage to show")
        page("click", "#zoom-reset")
        wait_for(lambda: _root_font(page) == default, "the size back at 100%")
        assert _text(page, "zoom-reset") == "100%" and _state(page, "state.zoom") == 100
    finally:
        _js(page, "localStorage.removeItem('av-board-zoom')")


def test_zoom_leaves_the_panel_alone(board_at):
    page, _ = board_at()
    _loaded(page, _tasks())
    was = _js(page, "getComputedStyle(document.getElementById('av-panel')).fontSize")
    try:
        page("click", "#zoom-in")
        page("click", "#zoom-in")
        wait_for(lambda: _state(page, "state.zoom") == 120, "the board's text at 120%")
        assert _js(page, "getComputedStyle(document.getElementById('av-panel')).fontSize") == was
    finally:
        _js(page, "localStorage.removeItem('av-board-zoom')")


def test_a_picked_grouping_is_remembered_on_the_next_visit(board_at):
    page, _ = board_at(first_visit=True)
    wait_for(lambda: _there(page, "app-header"), "the header")
    try:
        page("click", "#group-switch-none")
        wait_for(lambda: _state(page, "state.group") == "none", "the pick")
        _reopen(page, "test=1")
        wait_for(lambda: _there(page, "app-header"), "the header on the next visit")
        assert _state(page, "state.group") == "none"
        wait_for(lambda: _pressed(page, "group-switch-none") == "true", "No grouping pressed again")
        assert _pressed(page, "group-switch-epic") == "false"
    finally:
        _js(page, "localStorage.removeItem('av-board-group')")


def test_an_address_that_names_a_grouping_wins_over_the_kept_pick(board_at):
    page, _ = board_at()
    wait_for(lambda: _there(page, "app-header"), "the header")
    try:
        _js(page, "localStorage.setItem('av-board-group', 'none')")
        _reopen(page, "group=epic&test=1")
        wait_for(lambda: _there(page, "app-header"), "the board by epic")
        assert _state(page, "state.group") == "epic"
        assert _js(page, "localStorage.getItem('av-board-group')") == "none"  # the address kept no pick
        _reopen(page, "test=1")
        wait_for(lambda: _state(page, "state.group") == "none", "the kept pick on the next visit")
    finally:
        _js(page, "localStorage.removeItem('av-board-group')")


def test_a_kept_value_the_board_does_not_know_is_ignored(board_at):
    page, _ = board_at()
    wait_for(lambda: _there(page, "app-header"), "the header")
    try:
        _js(page, "localStorage.setItem('av-board-group', 'neither')")
        _reopen(page, "test=1")
        wait_for(lambda: _there(page, "app-header"), "the board grouped")
        assert _state(page, "state.group") == "epic"
        page("click", "#group-switch-none")
        wait_for(lambda: _state(page, "state.group") == "none", "the press to switch")
        assert _pressed(page, "group-switch-none") == "true"
    finally:
        _js(page, "localStorage.removeItem('av-board-group')")


def test_a_tool_tip_shows_over_the_header(board_at):
    page, _ = board_at()
    page("set", "viewport", "375", "700")
    wait_for(lambda: _there(page, "app-header"), "the header")
    page("hover", "#view-switch-board")
    wait_for(
        lambda: _js(page, "!!document.querySelector('.tool-tip')?.checkVisibility()"),
        "the tool's tip",
    )
    # Mounted and in view is not enough: what a pointer meets at the tip's middle is the tip itself.
    assert _pointed_at(page, ".tool-tip"), "the header draws over the tip"


@pytest.mark.parametrize("width", ["375", "1280"])
def test_a_facet_menu_opens_below_and_lists_any(board_at, width):
    page, _ = board_at()
    tasks = _tasks()
    page("set", "viewport", width, "700")
    _loaded(page, tasks)
    # On a phone the trigger's middle can sit past the bar's edge: scroll it into view first.
    _js(page, "document.getElementById('filter-state').scrollIntoView({block: 'nearest', inline: 'nearest'})")
    _choose(page, "state", "in_review")

    menu = "#filter-state-menu"
    _js(page, "document.getElementById('filter-state').scrollIntoView({block: 'nearest', inline: 'nearest'})")
    page("click", "#filter-state")
    wait_for(
        lambda: _js(page, f"!!document.querySelector({json.dumps(menu)})?.checkVisibility()"),
        "the state menu again",
    )
    boxes = _js(
        page,
        "(() => { const m = document.querySelector(" + json.dumps(menu) + ").getBoundingClientRect();"
        " const t = document.getElementById('filter-state').getBoundingClientRect();"
        " return { menuTop: m.top, triggerBottom: t.bottom, triggerTop: t.top }; })()",
    )
    # The menu opens under its trigger, never over it, so every option stays in view.
    assert boxes["menuTop"] >= boxes["triggerBottom"], boxes
    any_option = f"{menu} [data-value='']"
    assert _pointed_at(page, any_option), "a click on Any hits the header instead"
    page("click", any_option)
    wait_for(
        lambda: not _js(page, f"!!document.querySelector({json.dumps(menu)})?.checkVisibility()"),
        "the menu to close",
    )
    assert _text(page, "filter-state") == "Any"
    assert _state(page, "state.filters.state") == ""


def test_the_quiet_text_keeps_its_contrast(board_at):
    page, _ = board_at()
    _loaded(page, _tasks())
    page("set", "media", "dark")
    wait_for(
        lambda: _js(page, "getComputedStyle(document.documentElement).colorScheme") == "dark",
        "the dark theme",
    )
    row = "getComputedStyle(document.getElementById('filter-row')).backgroundColor"
    field = "document.getElementById('filter-input')"
    dark_checks = {
        "the placeholder": (
            f"getComputedStyle({field}, '::placeholder').color",
            f"getComputedStyle({field}).backgroundColor",
        ),
        "a facet's name": ("getComputedStyle(document.querySelector('.filter-name')).color", row),
        "the totals": ("getComputedStyle(document.getElementById('filter-totals')).color", row),
    }
    for name, (text, surface) in dark_checks.items():
        ratio = _contrast(_colour(page, text), _colour(page, surface))
        assert ratio >= 4.5, f"{name}: {ratio:.2f}"

    page("click", "#filter-state")
    menu = "#filter-state-menu"
    wait_for(
        lambda: _js(page, f"!!document.querySelector({json.dumps(menu)})?.checkVisibility()"),
        "the state menu",
    )
    ratio = _contrast(
        _colour(page, "getComputedStyle(document.querySelector('.filter-n')).color"),
        _colour(page, f"getComputedStyle(document.querySelector('{menu}')).backgroundColor"),
    )
    assert ratio >= 4.5, f"a count in a menu: {ratio:.2f}"
    page("press", "Escape")

    page("set", "media", "light")
    wait_for(
        lambda: _js(page, "getComputedStyle(document.documentElement).colorScheme") == "light",
        "the light theme",
    )
    switch = "document.getElementById('view-switch-board')"  # the pressed switch of the pair
    ratio = _contrast(
        _colour(page, f"getComputedStyle({switch}).color"),
        _colour(page, f"getComputedStyle({switch}).backgroundColor"),
    )
    assert ratio >= 4.5, f"the pressed switch: {ratio:.2f}"


def test_clear_leaves_focus_on_the_filter(board_at):
    page, _ = board_at()
    _loaded(page, _tasks())
    _choose(page, "state", "done")
    wait_for(lambda: _there(page, "filter-clear"), "Clear to show")

    page("focus", "#filter-clear")
    page("press", "Enter")
    wait_for(lambda: not _there(page, "filter-clear"), "the cleared filters")
    # The button is gone with the filters; the press hands its focus to the field, not the page.
    assert _js(page, "document.activeElement?.id") == "filter-input"
