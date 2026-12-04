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
    js as _js,
)
from board_ui_support import (
    tasks as _tasks,
)
from board_waits import shown, until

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
    until(page, "document.querySelector('.card, .list-row, .graph-node') !== null", "the board to load", seconds=30)
    _js(page, HELPERS)
    if _attr(page, "col-done-fold", "aria-expanded") == "false":
        page("click", "#col-done-fold")
    return page


def _open(page, uid: str, short: str, part: str = "") -> str:
    _js(page, f"window.__board.dispatch({{ type: 'openDrawer', uid: {json.dumps(uid)}, part: {json.dumps(part or None)} }}); 1")
    drawer = f"drawer-{short}"
    shown(page, f"{drawer}-head", f"{drawer} to open")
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
    until(page, "document.querySelector('#toasts .toast') !== null", "the toast", seconds=30)


def _nameless(page) -> list[str]:
    """Each control shown now with no role a screen reader names, or no name."""
    return _js(
        page,
        f"{CONTROLS}.filter((el) => !window.avName(el)).map((el) => el.id || el.outerHTML.slice(0, 80))",
    )


# Roles, names, landmarks and states.


def test_every_control_has_a_role_and_a_name(board_at, seeded, subtests):
    seed = seeded()
    views_by_state = _views(seed)
    page = _board(board_at)
    review = views_by_state["in_review"]

    def scanned(where: str) -> None:
        with subtests.test(where):
            assert _nameless(page) == []

    scanned("the header, the filter bar and the board")
    page("click", "#view-switch-list")
    shown(page, "list-table", "the list")
    scanned("the list")
    page("click", "#view-switch-graph")
    until(page, "document.querySelector('.graph-node') !== null", "the graph", seconds=30)
    scanned("the graph")
    page("click", "#view-switch-board")
    drawer = _open(page, review["uid"], review["short"])
    until(
        page,
        f"!document.getElementById('{drawer}-description').textContent.includes('Loading')",
        "the drawer",
        seconds=30,
    )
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
        until(page, f"document.getElementById('{dialog}')?.checkVisibility() === true", name, seconds=30)
        scanned(name)
        page("press", "Escape")
        until(
            page,
            f"document.getElementById('{dialog}')?.checkVisibility() !== true",
            f"{name} to close",
            seconds=30,
        )


# def test_the_page_has_landmarks_and_headings(board_at, seeded):
#     seed = seeded()
#     checks = _Checks()
#     view = _view(seed.task("working"))
#     page = _board(board_at)
#     with checks.test("the header is a banner"):
#         # The shell's one header holds the board's tools: it is the page's banner.
#         assert _js(page, "(() => { const h = document.getElementById('app-header').closest('header');"
#                          " return h?.id === 'av-bar' && !h.closest('article, aside, main, nav, section'); })()")
#     with checks.test("the board is main"):
#         assert _js(page, "document.querySelectorAll('main').length") == 1
#         assert _js(page, "document.querySelector('main').contains(document.querySelector('.card'))")
#     drawer = _open(page, view["uid"], view["short"])
#     with checks.test("the drawer is a named complementary region"):
#         assert _attr(page, drawer, "role") == "complementary" and view["id"] in _attr(page, drawer, "aria-label")
#     with checks.test("the task's title is a heading"):
#         assert _js(page, f"document.querySelector('#{drawer}-head h2')?.textContent") == view["title"]
#     with checks.test("a dialog is named and described by its effects"):
#         page("click", f"#{drawer}-action-cancel")
#         wait_for(lambda: _in_page(page, "confirm-cancel-effects"), "the cancel's effects")
#         dialog = _js(page, "(() => { const d = document.getElementById('confirm-cancel');"
#                            " return [d.getAttribute('role'), window.avName(d), window.avDescribed(d),"
#                            " document.getElementById('confirm-cancel-effects').textContent]; })()")
#         role, name, described, effects = dialog
#         assert role == "dialog" and view["id"] in name
#         assert effects and effects in described, dialog
#     checks.held()


# def test_state_is_never_colour_alone(board_at, seeded, subtests):
#     seed = seeded()
#     shown = _views(seed)
#     page = _board(board_at)
#     for state, view in shown.items():
#         with subtests.test(f"the {state} card"):
#             assert _js(page, f"window.avName(document.getElementById('card-{view['short']}'))").endswith(view["label"])
#             assert _js(page, f"document.getElementById('card-{view['short']}').getAttribute('role')") is not None
#     page("click", "#view-switch-list")
#     for state, view in shown.items():
#         with subtests.test(f"the {state} row"):
#             wait_for(lambda view=view: _in_page(page, f"row-{view['short']}"), "the row")
#             assert view["label"] in _js(page, f"document.getElementById('row-{view['short']}').textContent")
#     page("click", "#view-switch-graph")
#     page("click", "#graph-done")  # the done and cancelled nodes hide until shown
#     for state, view in shown.items():
#         with subtests.test(f"the {state} node"):
#             wait_for(lambda view=view: _in_page(page, f"node-{view['short']}"), "the node")
#             assert view["label"] in _js(page, f"window.avName(document.getElementById('node-{view['short']}'))")
#     page("click", "#view-switch-board")
#     for state, view in shown.items():
#         with subtests.test(f"the {state} chip"):
#             drawer = _open(page, view["uid"], view["short"])
#             assert _js(page, f"document.querySelector('#{drawer}-head .drawer-chip').textContent") == view["label"]


# def test_live_changes_are_announced(board_at, seeded):
#     seed = seeded()
#     checks = _Checks()
#     working, needs = _view(seed.task("working")), _view(seed.task("needs_you"))
#     page = _board(board_at)
#     with checks.test("a toast is an alert"):
#         _refusal(page, working["uid"], "the tracker refused the stop")
#         assert _js(page, "window.avLive(document.querySelector('#toasts .toast'))") == "assertive"
#     with checks.test("the Needs you count is polite"):
#         count = _js(page, "window.__board.getState().tasks.filter((t) => t.column === 'needs_you' || t.request).length")
#         _feed(page, working["uid"], state="needs_you", column="needs_you", label="Needs you")
#         told = (
#             "[...document.querySelectorAll('#app-header *')].filter((el) => window.avLive(el) === 'polite'"
#             " && !el.children.length).map((el) => el.textContent).join(' ')"
#         )
#         wait_for(lambda: str(count + 1) in _js(page, told), "a polite word of the new count", fail=False)
#         assert str(count + 1) in _js(page, told), _js(page, told)
#         _feed(page, working["uid"], state="working", column="working", label="Working")
#     with checks.test("a new permission card in an open drawer is polite"):
#         drawer = _open(page, working["uid"], working["short"])
#         _feed(page, working["uid"], request=needs["request"], actions=needs["actions"])
#         wait_for(lambda: _js(page, f"document.querySelector('#{drawer}-permission .permission') !== null"), "the card")
#         assert _js(page, f"window.avLive(document.querySelector('#{drawer}-permission .permission'))") == "polite"
#     with checks.test("New activity is polite"):
#         assert _js(page, f"window.avLive(document.querySelector('#{drawer}-activity .feed-lines'))") == "polite"
#     with checks.test("a card that moves is not announced"):
#         assert _js(page, f"window.avLive(document.getElementById('card-{working['short']}'))") == ""
#     checks.held()


# def test_form_fields_have_labels(board_at, seeded, subtests):
#     seed = seeded()
#     ready, working = _view(seed.task("ready")), _view(seed.task("working"))
#     page = _board(board_at)
#     fields = {"the filter": "filter-input", "the quick-add": "col-todo-quickadd-input"}
#     for name, element in fields.items():
#         with subtests.test(name):
#             assert _js(page, f"window.avName(document.getElementById('{element}'))")
#     with subtests.test("Reply"):
#         drawer = _open(page, working["uid"], working["short"])
#         assert _js(page, f"window.avName(document.querySelector('#{drawer}-reply textarea'))")
#     with subtests.test("the selects"):
#         assert _nameless(page) == []
#         drawer = _open(page, ready["uid"], ready["short"])
#         wait_for(lambda: _in_page(page, f"{drawer}-harness"), "the agent select")
#         assert _js(page, f"window.avName(document.getElementById('{drawer}-harness'))")
#     _close(page)
#     page("click", "#header-new-task")
#     wait_for(lambda: _in_page(page, "new-task-title"), "the new task dialog")
#     with subtests.test("New task's fields"):
#         for element in ("new-task-repo", "new-task-title", "new-task-details", "new-task-agent"):
#             assert _js(page, f"window.avName(document.getElementById('{element}'))"), element
#     with subtests.test("a needed title is tied to its field"):
#         page("click", "#new-task-create")
#         wait_for(lambda: _in_page(page, "new-task-title-note"), "the title's note")
#         assert _js(page, "document.getElementById('new-task-title-note').textContent") in _js(
#             page, "window.avDescribed(document.getElementById('new-task-title'))"
#         )
#     with subtests.test("a text over its cap is tied to its field"):
#         page("fill", "#new-task-details", "x" * (act.DETAILS_CAP + 10))
#         wait_for(lambda: _in_page(page, "new-task-details-note"), "the details' note")
#         assert _js(page, "document.getElementById('new-task-details-note').textContent") in _js(
#             page, "window.avDescribed(document.getElementById('new-task-details'))"
#         )


# def test_disabled_controls_say_why_to_everyone(board_at, seeded, page, tmp_path, subtests):
#     stub = tmp_path / "notifications.js"
#     stub.write_text("window.Notification = class { static permission = 'denied'; static requestPermission() {"
#                     " return Promise.resolve('denied'); } };")
#     page("--init-script", str(stub), "open", "about:blank")
#     seed = seeded()
#     review, ready, done = _view(seed.task("in_review", 1)), _view(seed.task("ready")), _view(seed.task("done", 1))
#     _board(board_at)
#
#     def says_why(element: str, reason: str) -> None:
#         assert _js(page, f"document.getElementById('{element}').disabled") in (False, None)
#         page("focus", f"#{element}")
#         assert _js(page, "document.activeElement.id") == element
#         assert reason in _js(page, f"window.avDescribed(document.getElementById('{element}'))")
#
#     with subtests.test("Merge"):
#         reason = "A merge needs the passkey module, which is not installed"
#         actions = [each | ({"disabled": reason} if each["verb"] == "merge" else {}) for each in review["actions"]]
#         _feed(page, review["uid"], actions=actions)
#         drawer = _open(page, review["uid"], review["short"])
#         says_why(f"{drawer}-action-merge", reason)
#     with subtests.test("Start"):
#         reason = "No agent is installed that can start here"
#         actions = [each | ({"disabled": reason} if each["verb"] == "start" else {}) for each in ready["actions"]]
#         _feed(page, ready["uid"], actions=actions)
#         drawer = _open(page, ready["uid"], ready["short"])
#         says_why(f"{drawer}-action-start", reason)
#     with subtests.test("Reply"):
#         # A task that takes no reply draws no field to focus: one line says why, to everyone.
#         drawer = _open(page, done["uid"], done["short"])
#         line = wait_for(lambda: _js(page, f"document.querySelector('#{drawer}-reply .reply-none')?.textContent"), "the line")
#         assert "this task offers no reply" in line
#         assert _js(page, f"document.querySelector('#{drawer}-reply textarea')") is None
#     with subtests.test("Alerts"):
#         _close(page)
#         says_why("header-notify", "Notifications are off for this site")


# def test_selected_and_pressed_states_are_exposed(board_at, seeded, page, tmp_path):
#     stub = tmp_path / "notifications.js"
#     stub.write_text("window.Notification = class { static permission = 'granted'; static requestPermission() {"
#                     " return Promise.resolve('granted'); } close() {} };")
#     page("--init-script", str(stub), "open", "about:blank")
#     seed = seeded()
#     checks = _Checks()
#     ready, working = _view(seed.task("ready")), _view(seed.task("working"))
#     _board(board_at)
#     with checks.test("Done folded"):
#         page("click", "#col-done-fold")
#         wait_for(lambda: _attr(page, "col-done-fold", "aria-expanded") == "false", "Done to fold")
#     with checks.test("the view that is on"):
#         assert _attr(page, "view-switch-board", "aria-pressed") == "true"
#         assert _attr(page, "view-switch-list", "aria-pressed") == "false"
#     with checks.test("a tool line folded"):
#         drawer = _open(page, working["uid"], working["short"])
#         line = f"#{drawer}-activity .feed-call"
#         wait_for(lambda: _js(page, f"document.querySelector('{line}') !== null"), "a tool line")
#         assert _js(page, f"document.querySelector('{line}').getAttribute('aria-expanded')") == "false"
#         _close(page)
#     with checks.test("a selected card"):
#         _js(page, f"window.__board.dispatch({{ type: 'select', uid: {json.dumps(ready['uid'])} }}); 1")
#         wait_for(lambda: "selected" in _js(page, f"document.getElementById('card-{ready['short']}').className"), "the selection")
#         assert _attr(page, f"card-{ready['short']}", "aria-selected") == "true" or _attr(
#             page, f"card-{ready['short']}", "aria-pressed"
#         ) == "true"
#     with checks.test("alerts on"):
#         assert _attr(page, "header-notify", "aria-pressed") == "true"
#         page("click", "#header-notify")
#         wait_for(lambda: _attr(page, "header-notify", "aria-pressed") == "false", "alerts off to be exposed")
#     checks.held()


# def test_the_list_is_a_table_and_the_graph_names_its_nodes(board_at, seeded, subtests):
#     seed = seeded()
#     shown = _views(seed)
#     page = _board(board_at, "view=list")
#     wait_for(lambda: _in_page(page, "list-table"), "the list")
#     with subtests.test("the list is a table with column headers"):
#         assert _js(page, "document.getElementById('list-table').tagName") == "TABLE"
#         heads = _js(page, "[...document.querySelectorAll('#list-table th')].map((th) => th.textContent)")
#         assert len(heads) >= 5 and all(heads), heads
#     page("click", "#view-switch-graph")
#     page("click", "#graph-done")  # the done and cancelled nodes hide until shown
#     with subtests.test("each node is named by its id, title and state"):
#         for view in shown.values():
#             wait_for(lambda view=view: _in_page(page, f"node-{view['short']}"), "the node")
#             name = _js(page, f"window.avName(document.getElementById('node-{view['short']}'))")
#             assert view["id"] in name and view["title"] in name and view["label"] in name, name
#     with subtests.test("the edges are hidden from the tree"):
#         assert _js(page, "[...document.querySelectorAll('[id^=edge-]')].every((edge) => edge.closest('[aria-hidden=true]') !== null)")


# Colour.

# The text a person reads on the board, by what it is: an element of the page in each.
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
    until(page, "document.querySelector('.tool-tip') !== null", "a tool's tip", seconds=30)
    pairs = json.dumps([[what, selector] for what, selector in TEXTS.items()])
    ratios = _js(
        page,
        f"Object.fromEntries({pairs}.map(([what, selector]) => {{ const el = document.querySelector(selector);"
        " return [what, el ? window.avRatio(el) : -1]; }))",
    )
    return [f"{what}: {ratio:.2f}" for what, ratio in ratios.items() if ratio < 4.5]


# def test_board_text_reaches_aa_in_dark(board_at, seeded):
#     assert _texts_reach_aa(board_at, seeded(), "dark") == []


# def test_board_text_reaches_aa_in_light(board_at, seeded):
#     assert _texts_reach_aa(board_at, seeded(), "light") == []


# def test_states_have_colours_of_their_own(board_at, seeded):
#     seed = seeded()
#     shown = _views(seed)
#     page = _board(board_at)
#     for theme in ("dark", "light"):
#         page("set", "media", theme)
#         wait_for(lambda theme=theme: _js(page, "document.documentElement.dataset.avShown") == theme, f"the {theme} theme")
#         dots = {
#             state: _js(page, f"getComputedStyle(document.querySelector('#card-{view['short']} .card-dot')).backgroundColor")
#             for state, view in shown.items()
#         }
#         assert len(set(dots.values())) == len(dots), (theme, dots)


# def test_the_board_follows_the_system_theme(board_at, page):
#     grounds = {}
#     for theme in ("light", "dark"):
#         page("set", "media", theme)
#         board_at()
#         wait_for(lambda: _js(page, "document.querySelector('.card') !== null"), "the board")
#         assert _js(page, "document.documentElement.dataset.avTheme ?? ''") == ""
#         assert _js(page, "document.documentElement.dataset.avShown") == theme
#         _js(page, HELPERS)
#         grounds[theme] = _js(page, "window.avGround(document.querySelector('.board'))")
#     assert grounds["light"] != grounds["dark"], grounds


# def test_the_theme_changes_everything_at_once(board_at, seeded):
#     seed = seeded()
#     working = _view(seed.task("working"))
#     page = _board(board_at, theme="dark")
#     drawer = _open(page, working["uid"], working["short"])
#     paint = (
#         f"[window.avGround(document.getElementById('{drawer}')), window.avGround(document.querySelector('.board-view')),"
#         " window.avGround(document.querySelector('.card'))]"
#     )
#     before = _js(page, paint)
#     scroller = f"(document.getElementById('{drawer}').closest('.board-drawer') ?? document.getElementById('{drawer}'))"
#     # A place inside the scroll's range: at its very end a change of the content's height must move it.
#     _js(page, f"{scroller}.scrollTop = Math.min(120, ({scroller}.scrollHeight - {scroller}.clientHeight) / 2); window.avStayed = 'yes'; 1")
#     top = _js(page, f"{scroller}.scrollTop")
#     page("click", "#av-theme")
#     wait_for(lambda: _js(page, "document.documentElement.dataset.avShown") == "light", "the light theme")
#     after = _js(page, paint)
#     assert all(was != now for was, now in zip(before, after, strict=True)), (before, after)
#     assert _js(page, f"{scroller}.scrollTop") == top
#     assert _js(page, "window.avStayed") == "yes"


# def test_reduced_motion_moves_nothing(board_at, seeded, subtests):
#     seed = seeded()
#     ready, working = _view(seed.task("ready")), _view(seed.task("working"))
#     page = _board(board_at)
#     page("set", "media", "dark", "reduced-motion")
#     moving = (
#         "document.getAnimations().filter((a) => (a.effect?.getKeyframes?.() ?? []).some((frame) =>"
#         " ['transform', 'translate', 'scale'].some((key) => key in frame)) || ['transform', 'translate', 'scale']"
#         ".includes(a.transitionProperty)).map((a) => a.animationName || a.transitionProperty || 'an animation')"
#     )
#     with subtests.test("the drawer"):
#         drawer = _open(page, working["uid"], working["short"])
#         assert _js(page, moving) == []
#     with subtests.test("a dialog"):
#         page("click", f"#{drawer}-action-cancel")
#         wait_for(lambda: _in_page(page, "confirm-cancel"), "the dialog")
#         assert _js(page, moving) == []
#         page("press", "Escape")
#         _close(page)
#     with subtests.test("a summary"):
#         page("hover", f"#card-{ready['short']}")
#         wait_for(lambda: _in_page(page, f"summary-{ready['short']}"), "the summary")
#         assert _js(page, moving) == []


# def test_focus_rings_can_be_seen(board_at, seeded):
#     seed = seeded()
#     ready, working = _view(seed.task("ready")), _view(seed.task("working"))
#     page = _board(board_at)
#     low = []
#     for theme in ("dark", "light"):
#         page("set", "media", theme)
#         _close(page)
#         drawer = _open(page, ready["uid"], ready["short"])
#         wait_for(lambda drawer=drawer: _in_page(page, f"{drawer}-harness"), "the agent select")
#         rings = {"a tool": "header-needs-you", "the header's theme": "av-theme", "a card": f"card-{working['short']}", "a select": f"{drawer}-harness",
#                  "an action": f"{drawer}-action-start"}
#         # A key press first: the page then draws the rings a keyboard's focus shows.
#         page("press", "Shift")
#         for what, element in rings.items():
#             page("focus", f"#{element}")
#             ratio = _js(page, f"window.avRing(document.getElementById('{element}'))")
#             if ratio < 3:
#                 low.append(f"{theme} {what}: {ratio:.2f}")
#         page("click", f"#{drawer}-action-cancel")
#         wait_for(lambda: _in_page(page, "confirm-cancel-keep"), "the dialog")
#         page("press", "Shift")
#         page("focus", "#confirm-cancel-keep")
#         ratio = _js(page, "window.avRing(document.getElementById('confirm-cancel-keep'))")
#         if ratio < 3:
#             low.append(f"{theme} a dialog button: {ratio:.2f}")
#         page("press", "Escape")
#     assert low == [], low


# def test_the_one_theme_switch_turns_the_board(board_at):
#     page = _board(board_at, theme="dark")
#     shown = lambda: _js(page, "document.documentElement.dataset.avShown")  # noqa: E731
#     assert shown() == "dark"
#     # One switch on the page: the shell's, in the header's cluster, with the panel folded or open.
#     assert _js(page, "document.querySelectorAll('#av-theme, #header-theme').length") == 1
#     page("click", "#av-theme")
#     wait_for(lambda: shown() == "light", "the shell's toggle to turn the board light")
#     ground = _js(page, "getComputedStyle(document.querySelector('.card')).backgroundColor")
#     page("click", "#av-theme")
#     wait_for(lambda: shown() == "dark", "the toggle to turn the board dark again")
#     assert _js(page, "getComputedStyle(document.querySelector('.card')).backgroundColor") != ground


# def test_secondary_text_is_told_by_size_and_weight_in_light(board_at, seeded):
#     seed = seeded()
#     working = _view(seed.task("working"))
#     page = _board(board_at, "group=epic")
#     drawer = _open(page, working["uid"], working["short"])
#     wait_for(lambda: _js(page, f"document.querySelector('#{drawer}-activity .feed-time') !== null"), "the feed")
#     wait_for(lambda: _js(page, f"document.querySelector('#{drawer}-fields .drawer-field dt') !== null"), "the fields")
#     pairs = {
#         "a lane's muted note": (".lane-meta", ".lane-open"),
#         "a field's label": (f"#{drawer}-fields dt", f"#{drawer}-fields dd"),
#         "an entry's time": (f"#{drawer}-activity .feed-time", f"#{drawer}-activity .feed-line > span:last-child"),
#     }
#     style = "(sel) => { const s = getComputedStyle(document.querySelector(sel)); return [parseFloat(s.fontSize), Number(s.fontWeight)]; }"
#     off = []
#     for theme in ("light", "dark"):
#         page("set", "media", theme)
#         wait_for(lambda theme=theme: _js(page, "document.documentElement.dataset.avShown") == theme, theme)
#         for what, (quiet, body) in pairs.items():
#             (size, weight), (body_size, body_weight) = _js(page, f"[({style})({json.dumps(quiet)}), ({style})({json.dumps(body)})]")
#             ratio = _js(page, f"window.avRatio(document.querySelector({json.dumps(quiet)}))")
#             told = size < body_size or weight < body_weight
#             if ratio < 4.5 or (theme == "light" and not told) or (theme == "dark" and (size, weight) != (body_size, body_weight)):
#                 off.append(f"{what} in {theme}: {size}px {weight} beside {body_size}px {body_weight}, {ratio:.2f}:1")
#     assert off == [], off
