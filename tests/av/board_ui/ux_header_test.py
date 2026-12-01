"""The board's header and filter bar read at a glance, in a real Chrome at 1280 px in both themes: the
pressed switches raised, not filled with the accent New task alone carries; grouping off outside the
board; the attention count marked only for what needs the owner now; and the State facet as the
board's five columns, its counts and the totals agreeing with the column heads (which count the
tasks the filter passes, a hidden Done's included). The seeded board and
the page come from this directory's conftest; agent-browser and the runtime's packages or the file
skips."""

import json
import re

import pytest
from browser_support import wait_for

COLUMNS = ["todo", "working", "needs_you", "in_review", "done"]


def _js(page, script: str):
    return page("eval", script)["result"]


def _style(page, selector: str, prop: str) -> str:
    return _js(page, f"getComputedStyle(document.querySelector({json.dumps(selector)}))[{json.dumps(prop)}]")


def _rgb(colour: str) -> tuple[int, ...]:
    found = re.fullmatch(r"rgba?\((\d+), (\d+), (\d+)(?:, [\d.]+)?\)", colour)
    assert found is not None, colour
    return tuple(int(c) for c in found.groups())


def _contrast(fg: tuple[int, ...], bg: tuple[int, ...]) -> float:
    def lum(rgb) -> float:
        cs = [c / 255 for c in rgb]
        cs = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in cs]
        return 0.2126 * cs[0] + 0.7152 * cs[1] + 0.0722 * cs[2]

    lighter, darker = sorted((lum(fg), lum(bg)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _theme(page, theme: str) -> None:
    page("set", "media", theme)
    wait_for(lambda: _js(page, "getComputedStyle(document.documentElement).colorScheme") == theme, f"the {theme} theme")


def _drawn(page) -> bool:
    return _js(page, "!!document.querySelector('#app-header #header-new-task')")


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_pressed_switches_are_raised_and_new_task_is_the_one_solid_button(board_at, theme):
    page, _ = board_at("group=epic")
    page("set", "viewport", "1280", "800")
    wait_for(lambda: _drawn(page), "the board's tools in the header")
    _theme(page, theme)
    accent = _style(page, "#header-new-task", "backgroundColor")
    for pressed in ("#view-switch-board", "#group-switch-epic"):
        assert _js(page, f"document.querySelector({json.dumps(pressed)}).getAttribute('aria-pressed')") == "true"
        ground = _style(page, pressed, "backgroundColor")
        assert ground != accent, f"{pressed} filled with New task's accent"
        # Raised out of its group: a surface of its own, an edge and a shadow, its label at contrast.
        assert ground != _style(page, ".seg", "backgroundColor")
        assert _style(page, pressed, "boxShadow") != "none"
        ratio = _contrast(_rgb(_style(page, pressed, "color")), _rgb(ground))
        assert ratio >= 4.5, f"{pressed}: {ratio:.2f}"
    # Of every button in the header's page zone, only New task is filled with the accent.
    filled = _js(
        page,
        "[...document.querySelectorAll('#av-tools button')].filter((b) => getComputedStyle(b).backgroundColor"
        f" === {json.dumps(accent)}).map((b) => b.id)",
    )
    assert filled == ["header-new-task"]


def test_grouping_is_off_in_the_list_and_the_graph(board_at):
    page, _ = board_at()
    wait_for(lambda: _drawn(page), "the board's tools in the header")
    off = "['none', 'epic'].map((g) => document.getElementById(`group-switch-${g}`).getAttribute('aria-disabled'))"
    tips = "['none', 'epic'].map((g) => document.getElementById(`group-switch-${g}`).getAttribute('aria-description'))"
    for view in ("list", "graph"):
        page("click", f"#view-switch-{view}")
        wait_for(lambda: _js(page, off) == ["true", "true"], f"grouping off in the {view}")
        assert _js(page, tips) == ["Grouping applies to the board"] * 2
        page("click", "#group-switch-epic")
        assert _js(page, "window.__board.getState().group") == "none"
    page("click", "#view-switch-board")
    wait_for(lambda: _js(page, off) == [None, None], "grouping back on the board")


def _repo_event(key: str, name: str, findings: list[dict], error: str = "") -> dict:
    return {"type": "repo", "payload": {"repo": {"key": key, "name": name, "error": error, "findings": findings}}}


def _finding(uid: str, rule: str) -> dict:
    return {"uid": uid, "rule": rule, "what": f"{rule}.", "command": "", "verb": ""}


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_attention_count_is_marked_only_for_what_needs_you_now(board_at, theme):
    page, seed = board_at()
    page("set", "viewport", "1280", "800")
    wait_for(lambda: _drawn(page), "the board's tools in the header")
    _theme(page, theme)
    keys = [repo.key for repo in seed.repos]
    pills = "[...document.querySelectorAll('#header-attention .tool-count')].map((p) => [p.textContent, getComputedStyle(p).backgroundColor, p.dataset.quiet ?? ''])"
    urgent = "document.getElementById('header-attention')?.dataset.urgent ?? ''"

    def hold(findings: list[dict], want: str) -> None:
        """The repos' findings set to these, again while the server's own refresh may replace them."""

        def set_and_read() -> bool:
            events = [_repo_event(keys[0], keys[0], findings)] + [_repo_event(key, key, []) for key in keys[1:]]
            page("eval", f"{json.dumps(events)}.forEach((e) => window.__board.dispatch(e)); 1")
            return _js(page, urgent) == want

        wait_for(set_and_read, f"{want} urgent findings")

    # Housekeeping alone: one count, unmarked.
    housekeeping = [_finding(f"{keys[0]}/x", "missing-ticket"), _finding("", "old-closed")]
    hold(housekeeping, "0")
    [(text, ground, quiet)] = _js(page, pills)
    assert (text, quiet) == ("2", "true")
    # Unfilled, it lies on its group's ground.
    assert _rgb(ground) == (0, 0, 0) and ground.startswith("rgba")
    ratio = _contrast(_rgb(_style(page, "#header-attention .tool-count", "color")), _rgb(_style(page, ".seg", "backgroundColor")))
    assert ratio >= 4.5, f"the quiet count: {ratio:.2f}"

    # A stale claim needs the owner now: it alone is counted, and the count is filled.
    hold([*housekeeping, _finding(f"{keys[0]}/y", "stale-claim")], "1")
    [marked] = _js(page, pills)
    assert (marked[0], marked[2]) == ("1", "")
    assert marked[1] != ground
    ratio = _contrast(_rgb(_style(page, "#header-attention .tool-count:not([data-quiet])", "color")), _rgb(marked[1]))
    assert ratio >= 4.5, f"the marked count: {ratio:.2f}"


def _number(pattern: str, text: str) -> tuple[int, ...]:
    found = re.search(pattern, text)
    assert found is not None, text
    return tuple(int(n) for n in found.groups())


def _state_options(page) -> dict:
    page("click", "#filter-state")
    menu = "#filter-state-menu"
    wait_for(lambda: _js(page, f"!!document.querySelector({json.dumps(menu)})?.checkVisibility()"), "the state menu")
    options = _js(page, f"[...document.querySelectorAll('{menu} [data-value]')].map((el) => [el.dataset.value, el.textContent])")
    page("press", "Escape")
    wait_for(lambda: not _js(page, f"!!document.querySelector({json.dumps(menu)})?.checkVisibility()"), "the menu to close")
    return dict(options)


def _heads(page) -> dict:
    """Each column's cards over every lane, as the column heads count them."""
    return _js(
        page,
        "[...document.querySelectorAll('.col-head')].reduce((n, h) =>"
        " ({...n, [h.dataset.col]: (n[h.dataset.col] ?? 0) + Number(h.querySelector('.col-count').textContent)}), {})",
    )


@pytest.mark.parametrize("group", ["epic", "none"])
def test_the_state_facet_lists_the_five_columns_with_the_column_heads_counts(board_at, group):
    page, _ = board_at(f"group={group}")
    page("set", "viewport", "1280", "800")
    wait_for(lambda: _js(page, "document.querySelectorAll('.col-head').length") >= 5, "the columns")
    # Nothing filtered: no Clear.
    assert not _js(page, "!!document.getElementById('filter-clear')")
    options = _state_options(page)
    assert list(options) == ["", *COLUMNS]
    assert [re.sub(r" \(\d+\)$", "", options[key]) for key in COLUMNS] == ["To do", "Working", "Needs you", "In review", "Done"]
    counts = {key: _number(r"\((\d+)\)$", options[key])[0] for key in COLUMNS}
    heads = _heads(page)
    for key in COLUMNS:
        if key == "needs_you":
            # A task whose request stands open is in Needs you's filter as well as its own column.
            assert counts[key] >= heads.get(key, 0)
        else:
            assert counts[key] == heads.get(key, 0), key
    shown, total = _number(r"^(\d+) of (\d+) tasks$", _js(page, "document.getElementById('filter-totals').textContent"))
    assert shown == total == sum(heads.values())

    page("click", "#filter-state")
    todo = "#filter-state-menu [data-value='todo']"
    wait_for(lambda: _js(page, f"!!document.querySelector({json.dumps(todo)})?.checkVisibility()"), "the state menu")
    page("click", todo)
    wait_for(lambda: _js(page, "!!document.getElementById('filter-clear')"), "Clear while a filter is set")
    totals = _js(page, "document.getElementById('filter-totals').textContent")
    assert totals == f"{counts['todo']} of {total} tasks"
    page("click", "#filter-clear")
    wait_for(lambda: not _js(page, "!!document.getElementById('filter-clear')"), "Clear gone with the filter")
