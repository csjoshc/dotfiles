"""Colour, motion and assistive technology on the real board, in a real Chrome driven by agent-browser,
in the dark theme and the light: text against what is behind it, the states' colours, focus rings,
the system's theme and reduced motion, and what a screen reader is told: a role and a name for every
control, landmarks and headings, states in words, labels, reasons and live regions.
Contrast is computed here from the computed styles with the WCAG formula, walking up to the first
opaque background; the limits are the literals 4.5 and 3. The seeded board and the page come from
this directory's conftest; agent-browser and the runtime's packages or the file skips.
"""

import json
from contextlib import contextmanager

import pytest
from avlib import acp, act
from avlib.routes import board_stream
from board_ui_support import (
    attr_of as _attr,
)
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    tasks as _tasks,
)
from browser_support import wait_for

# The page's own helpers, installed on the window: `avRatio(element)`, its text's contrast against
# what is behind it; `avRing(element)`, its focus ring's contrast against what is behind the element,
# or 0 when it shows none; and `avName(element)`, the name a screen reader reads for it.
HELPERS = r"""(() => {
  const rgba = (text) => {
    const n = text.match(/[\d.]+/g).map(Number);
    return { r: n[0], g: n[1], b: n[2], a: n.length > 3 ? n[3] : 1 };
  };
  const over = (top, under) => ({
    r: top.r * top.a + under.r * (1 - top.a), g: top.g * top.a + under.g * (1 - top.a),
    b: top.b * top.a + under.b * (1 - top.a), a: 1,
  });
  // What is behind an element: its own background and its ancestors', laid over each other up to
  // the first opaque one, over white when none is.
  const ground = (el) => {
    const layers = [];
    for (let at = el; at; at = at.parentElement) {
      const paint = rgba(getComputedStyle(at).backgroundColor);
      if (paint.a > 0) layers.push(paint);
      if (paint.a >= 1) break;
    }
    return layers.reverse().reduce((under, top) => over(top, under), { r: 255, g: 255, b: 255, a: 1 });
  };
  const lum = ({ r, g, b }) => {
    const lin = (c) => ((c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  };
  const ratio = (one, two) => {
    const [hi, lo] = [lum(one), lum(two)].sort((x, y) => y - x);
    return (hi + 0.05) / (lo + 0.05);
  };
  window.avGround = (el) => { const { r, g, b } = ground(el); return `rgb(${Math.round(r)}, ${Math.round(g)}, ${Math.round(b)})`; };
  window.avRatio = (el) => {
    const back = ground(el);
    return ratio(over(rgba(getComputedStyle(el).color), back), back);
  };
  window.avRing = (el) => {
    const style = getComputedStyle(el);
    const back = ground(el.parentElement ?? el);
    if (style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0) {
      return ratio(over(rgba(style.outlineColor), back), back);
    }
    const shadow = style.boxShadow.match(/rgba?\([^)]*\)/);
    return shadow && style.boxShadow !== "none" ? ratio(over(rgba(shadow[0]), back), back) : 0;
  };
  const shown = (el) => [...el.childNodes].map((node) => node.nodeType === 3 ? node.textContent
    : node.nodeType === 1 && node.getAttribute("aria-hidden") !== "true" && !node.hidden ? shown(node) : "").join("");
  window.avName = (el) => {
    const by = el.getAttribute("aria-labelledby");
    if (by) return by.split(/\s+/).map((id) => document.getElementById(id)?.textContent ?? "").join(" ").trim();
    if (el.getAttribute("aria-label")) return el.getAttribute("aria-label").trim();
    const label = el.closest("label") ?? (el.id && document.querySelector(`label[for="${el.id}"]`));
    if (label) return label.textContent.trim();
    return (shown(el).trim() || el.getAttribute("title") || "").trim();
  };
  window.avDescribed = (el) => [
    el.getAttribute("aria-description") ?? "",
    ...(el.getAttribute("aria-describedby") ?? "").split(/\s+/).filter(Boolean)
      .map((id) => document.getElementById(id)?.textContent ?? ""),
  ].join(" ").trim();
  window.avLive = (el) => {
    for (let at = el; at; at = at.parentElement) {
      const live = at.getAttribute("aria-live");
      const role = at.getAttribute("role");
      if (live === "off") return "";
      if (live) return live;
      if (role === "alert") return "assertive";
      if (["status", "log"].includes(role)) return "polite";
    }
    return "";
  };
  return 1;
})()"""
# The controls a person meets on the board and its overlays: not those of av's own side panel.
CONTROLS = (
    "[...document.querySelectorAll('button, a[href], input, select, textarea, [role=switch], [role=button], [role=combobox]')]"
    ".filter((el) => !el.closest('#av-panel, #av-rail, #av-comment, [data-base-ui-focus-guard], [aria-hidden=true]') && el.checkVisibility())"
)
STATES = ("ready", "starting", "working", "needs_you", "failed", "stopped", "in_review", "done")


@pytest.fixture(autouse=True)
def _served(monkeypatch):
    """The look listener `server.serve` adds and the one listener of every agent's activity entries."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])
    acp.listen(board_stream.activity)
    yield
    acp.listen(None)


class _Checks:
    """The checkpoints of a test that may be marked as an expected failure: each one runs, and the
    test fails at its end naming every checkpoint that did not hold (a subtest that passes inside
    such a test would read as an unexpected pass)."""

    def __init__(self) -> None:
        self.failed: list[str] = []

    @contextmanager
    def test(self, name: str):
        try:
            yield
        except AssertionError as error:
            self.failed.append(f"{name}: {error}")

    def held(self) -> None:
        assert self.failed == [], "\n".join(self.failed)


def _view(bead: str) -> dict:
    return next(view for view in _tasks() if view["id"] == bead)


def _views(seed) -> dict[str, dict]:
    """The seeded task's view of each state that has a card of its own."""
    return {state: _view(seed.task(state, 0 if state in ("ready", "starting", "working", "needs_you") else 1)) for state in STATES}


def _board(board_at, fragment: str = "", theme: str = ""):
    """The board, wide enough for its columns beside a drawer, with its helpers installed and Done
    unfolded; in `theme` when one is given."""
    page, _ = board_at(fragment)
    if theme:
        page("set", "media", theme)
    page("set", "viewport", "1600", "900")
    wait_for(lambda: _js(page, "document.querySelector('.card, .list-row, .graph-node') !== null"), "the board to load")
    _js(page, HELPERS)
    if _attr(page, "col-done-fold", "aria-expanded") == "false":
        page("click", "#col-done-fold")
    return page


def _open(page, uid: str, short: str, part: str = "") -> str:
    _js(page, f"window.__board.dispatch({{ type: 'openDrawer', uid: {json.dumps(uid)}, part: {json.dumps(part or None)} }}); 1")
    drawer = f"drawer-{short}"
    wait_for(lambda: _in_page(page, f"{drawer}-head"), f"{drawer} to open")
    return drawer


def _close(page) -> None:
    _js(page, "window.__board.dispatch({ type: 'closeDrawer' }); window.__board.dispatch({ type: 'closeDialog' }); 1")


def _feed(page, uid: str, **changes) -> None:
    """Send the task's own view, with `changes`, as the server's live `task` event."""
    _js(
        page,
        f"""(() => {{ const state = window.__board.getState();
          const view = {{ ...state.tasks.find((task) => task.uid === {json.dumps(uid)}), ...{json.dumps(changes)} }};
          window.__board.dispatch({{ type: 'task', payload: {{ task: view }} }}); return 1; }})()""",
    )


def _refusal(page, uid: str, said: str) -> None:
    """A refusal as the board keeps one: the toast the server's words make."""
    _js(page, f"window.__board.dispatch({{ type: 'settled', uid: {json.dumps(uid)}, verb: 'stop', said: {json.dumps(said)}, done: false }}); 1")
    wait_for(lambda: _js(page, "document.querySelector('#toasts .toast') !== null"), "the toast")


def _nameless(page) -> list[str]:
    """Each control shown now with no role a screen reader names, or no name."""
    return _js(
        page,
        f"{CONTROLS}.filter((el) => !window.avName(el)).map((el) => el.id || el.outerHTML.slice(0, 80))",
    )


# Roles, names, landmarks and states.


def test_every_control_has_a_role_and_a_name(board_at, seeded, subtests):
    seed = seeded()
    shown = _views(seed)
    page = _board(board_at)
    review = shown["in_review"]

    def scanned(where: str) -> None:
        with subtests.test(where):
            assert _nameless(page) == []

    scanned("the header, the filter bar and the board")
    page("click", "#view-switch-list")
    wait_for(lambda: _js(page, "document.getElementById('list-table') !== null"), "the list")
    scanned("the list")
    page("click", "#view-switch-graph")
    wait_for(lambda: _js(page, "document.querySelector('.graph-node') !== null"), "the graph")
    scanned("the graph")
    page("click", "#view-switch-board")
    drawer = _open(page, review["uid"], review["short"])
    wait_for(lambda: _js(page, f"!document.getElementById('{drawer}-description').textContent.includes('Loading')"), "the drawer")
    scanned("the drawer")
    for opener, dialog, name in (
        (f"{drawer}-action-cancel", "confirm-cancel", "the cancel dialog"),
        (f"{drawer}-action-merge", "confirm-merge", "the merge dialog"),
        ("header-new-task", "new-task-dialog", "the new task dialog"),
        ("av-help", "help-overlay", "the help"),
        ("header-attention", "attention-panel", "the attention panel"),
        ("filter-state", "filter-state-menu", "a filter's menu"),
    ):
        page("click", f"#{opener}")
        wait_for(lambda dialog=dialog: _js(page, f"document.getElementById('{dialog}')?.checkVisibility() === true"), name)
        scanned(name)
        page("press", "Escape")
        wait_for(lambda dialog=dialog: not _js(page, f"document.getElementById('{dialog}')?.checkVisibility() === true"), f"{name} to close")
TEXTS = {
    "a card": ".card .card-title",
    "a column head": ".col-head .col-name",
    "a chip": ".drawer-chip",
    "a muted note": ".drawer-note",
    "a button": ".action-button .action-label",
    "a tooltip": ".tool-tip",
    "a toast": "#toasts .toast-said",
}


def _texts_reach_aa(board_at, seed, theme: str) -> list[str]:
    page = _board(board_at, theme=theme)
    working = _view(seed.task("working"))
    _open(page, working["uid"], working["short"])
    _refusal(page, working["uid"], "the tracker refused the stop")
    page("hover", "#header-needs-you")
    wait_for(lambda: _js(page, "document.querySelector('.tool-tip') !== null"), "a tool's tip")
    low = []
    for what, selector in TEXTS.items():
        ratio = _js(page, f"(() => {{ const el = document.querySelector({json.dumps(selector)}); return el ? window.avRatio(el) : -1; }})()")
        if ratio < 4.5:
            low.append(f"{what}: {ratio:.2f}")
    return low
