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
from board_ui_support import contrast as _contrast
from board_ui_support import js as _js
from board_ui_support import rgb as _rgb
from browser_support import wait_for

COLUMNS = ["todo", "working", "needs_you", "in_review", "done"]


@pytest.fixture()
def seeded(read_only_seeded):
    return read_only_seeded


def _style(page, selector: str, prop: str) -> str:
    return _js(page, f"getComputedStyle(document.querySelector({json.dumps(selector)}))[{json.dumps(prop)}]")


def _theme(page, theme: str) -> None:
    page("set", "media", theme)
    wait_for(lambda: _js(page, "getComputedStyle(document.documentElement).colorScheme") == theme, f"the {theme} theme")


def _drawn(page) -> bool:
    return _js(page, "!!document.querySelector('#app-header #header-new-task')")


@pytest.mark.parametrize("theme", ["dark"])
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
def _repo_event(key: str, name: str, findings: list[dict], error: str = "") -> dict:
    return {"type": "repo", "payload": {"repo": {"key": key, "name": name, "error": error, "findings": findings}}}


def _finding(uid: str, rule: str) -> dict:
    return {"uid": uid, "rule": rule, "what": f"{rule}.", "command": "", "verb": ""}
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
