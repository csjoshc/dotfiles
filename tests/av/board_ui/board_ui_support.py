"""Shared DOM, colour/contrast, view, drawer, and dialog helpers for `tests/av/board_ui/*_test.py`.

Fixtures (`seeded`, `board_at`, `gh`, `posts`) live in `conftest.py`; plain helpers live here so no
test file imports from a sibling `*_test.py` or duplicates `_js` / WCAG contrast logic.
"""

from __future__ import annotations

import http.client
import json
import re
import shutil
import subprocess
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import board_seed
from avlib import core, deliver, passkey, views
from avlib.acp import client, supervisor
from avlib.act.landing import step
from avlib.board import joined, live
from avlib.routes import board_stream
from board_waits import gone, shown, until
from browser_support import make_fixtures, wait_for
from fake_acp import FakeAgent

# The List's state sort order (selectors.js WORKFLOW), not its default.
WORKFLOW = ("needs_you", "working", "in_review", "ready", "waiting", "done")

# Commit SHA the seed's in-memory gh reports as a pull request's head.
HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"

# The passkey window, kept from opening: each one the page asks for is recorded with its address,
# and is open until the test closes it.
WINDOWS = (
    "window.opened = []; window.open = (address) => { const win = { address, closed: false,"
    " focus() {}, close() { this.closed = true; } }; window.opened.push(win); return win; }; 1"
)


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

# --- DOM & store helpers ---


def js(page: Any, script: str) -> Any:
    """Evaluate `script` in the page and return its result."""
    return page("eval", script)["result"]


def read(page: Any, **reads: str) -> dict[str, Any]:
    """Several DOM reads in one round trip, by name: each `js` call is an agent-browser process, and a
    check of one state asks for half a dozen reads. Each value is a JS expression."""
    script = "({" + ", ".join(f"{json.dumps(name)}: {expression}" for name, expression in reads.items()) + "})"
    return js(page, script)


def in_page(page: Any, element_id: str) -> bool:
    """Whether an element with `element_id` exists in the DOM."""
    return bool(js(page, f"document.getElementById({json.dumps(element_id)}) !== null"))


def missing(page: Any, element_ids: Sequence[str]) -> list[str]:
    """Which of `element_ids` are not in the DOM, in one round trip: checking a dozen ids one at a time
    is a dozen agent-browser processes (about 90ms each)."""
    script = "[" + ", ".join(
        f"[{json.dumps(name)}, document.getElementById({json.dumps(name)}) !== null]" for name in element_ids
    ) + "]"
    return [name for name, there in js(page, script) if not there]


def visible(page: Any, element_id: str) -> bool:
    """Whether an element with `element_id` is in the DOM and visible."""
    return bool(js(page, f"!!document.getElementById({json.dumps(element_id)})?.checkVisibility()"))


def loaded(page: Any, tasks: list[dict]) -> None:
    """Wait for a card for every task that draws one: Done starts folded - open each folded column
    head - and a column longer than the virtualising count draws only the cards in view, so its
    first card is enough for it."""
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

    for fold in js(
        page,
        "[...document.querySelectorAll('.col-fold[aria-expanded=\"false\"]')].map((el) => el.id)",
    ):
        js(page, f"document.getElementById({json.dumps(fold)}).click()")
    wanted = json.dumps(sorted([*want, *firsts.values()]))
    until(
        page,
        f"{wanted}.every((id) => document.getElementById(id)?.checkVisibility())",
        "a card for every task",
        seconds=30,
    )


def text_of(page: Any, element_id: str) -> str:
    """The `textContent` of `element_id`, or `''` when absent."""
    return str(js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''"))


def attr_of(page: Any, element_id: str, name: str) -> str | None:
    """The value of attribute `name` on `element_id`, or `None` when absent."""
    return js(page, f"document.getElementById({json.dumps(element_id)})?.getAttribute({json.dumps(name)}) ?? null")


def store_state(page: Any, read: str) -> Any:
    """A value of the board store's state, read through the test hook (`state` names it)."""
    return js(page, f"((state) => {read})(window.__board.getState())")


def dispatch(page: Any, action: dict[str, Any]) -> None:
    """Dispatch `action` to the board store through the test hook."""
    js(page, f"window.__board.dispatch({json.dumps(action)})")


def box_or_none(page: Any, selector: str) -> dict[str, float] | None:
    """Bounding box of the first element matching `selector`, or `None` when not drawn."""
    return js(
        page,
        f"(() => {{ const el = document.querySelector({json.dumps(selector)}); if (!el) return null;"
        " const b = el.getBoundingClientRect();"
        " return { left: b.left, right: b.right, top: b.top, bottom: b.bottom, width: b.width, height: b.height }; })()",
    )


def box(page: Any, selector: str) -> dict[str, float]:
    """Bounding box of `selector`, asserting that it is drawn."""
    found = box_or_none(page, selector)
    assert found is not None, f"{selector} is not drawn"
    return found


def rect(page: Any, element_id: str) -> dict[str, float] | None:
    """Bounding box (`left`, `right`, `top`, `bottom`) of `element_id`, or `None` when absent."""
    return js(
        page,
        f"((box) => box && {{ left: box.left, right: box.right, top: box.top, bottom: box.bottom }})"
        f"(document.getElementById({json.dumps(element_id)})?.getBoundingClientRect())",
    )


# --- Board snapshot & view helpers ---


def tasks() -> list[dict[str, Any]]:
    """Every task's view in board order, as the board's API answers it now: the API fills each
    handed task's held count from its thread journal before it shapes the snapshot."""
    rows = joined.gather()
    for _, _, data in rows:
        if data is not None:
            deliver.fill_delivery(data)
    return views.snapshot(rows)["tasks"]


def task_view(seed: Any, state: str, repo: int = 0) -> dict[str, Any]:
    """The view of the seeded task in `state` (in `repo` when several hold it)."""
    bead = seed.task(state, repo)
    return next(view for view in tasks() if view["id"] == bead)


def repo_of(seed: Any, view: dict[str, Any]) -> Any:
    """The seeded repo whose bead prefix `view`'s task id carries."""
    return next(repo for repo in seed.repos if view["id"].startswith(f"{repo.name}-"))


def workflow_order(task: dict[str, Any]) -> int:
    """A task's place in the List's state sort: what waits on the owner first, Done last."""
    if task["column"] == "needs_you" or task["request"] is not None:
        return 0
    if task["column"] == "todo":
        return WORKFLOW.index("ready" if task["state"] == "ready" else "waiting")
    return WORKFLOW.index(task["column"])


def list_ready_shorts(page: Any) -> list[str]:
    """The store's task shorts in the List's default (bd ready) order, computed in the page.

    Evaluated in the browser context from the store's tasks with the selectors rule
    (LIST_SORTS.priority: unblocked, then priority, then oldest, then id): the JS unit
    suites pin that rule itself, this asks only that the drawn List runs in it. No
    Python copy of the tuple remains to drift from selectors.js."""
    return js(
        page,
        "(() => {"
        " const value = (task) => [task.blocked ? 1 : 0, task.priority ?? 5, Date.parse(task.created || '') || 0, task.id];"
        " const compare = (a, b) => {"
        "   for (let at = 0; at < a.length; at += 1) {"
        "     const [x, y] = [a[at], b[at]];"
        "     const step = typeof x === 'number' ? x - y"
        "       : String(x).localeCompare(String(y), undefined, { numeric: true, sensitivity: 'base' });"
        "     if (step) return step;"
        "   }"
        "   return 0;"
        " };"
        " return [...window.__board.getState().tasks]"
        "   .sort((a, b) => compare(value(a), value(b))).map((task) => task.short);"
        " })()",
    )


def ordered_tasks(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tasks in the List's default row order, by executing selectors.js in node.

    The page-less form for callers that hold task views but no page: node's real
    `order('list', ...)` over the items, never a Python restatement of its rule."""
    node = shutil.which("node")
    assert node, "missing: node (the selectors oracle runs av/web/src/state/selectors.js)"
    selectors = Path(__file__).resolve().parents[3] / "av/web/src/state/selectors.js"
    script = (
        f"import {{ order }} from {json.dumps(selectors.as_uri())};"
        " let raw = ''; for await (const chunk of process.stdin) raw += chunk;"
        " const tasks = JSON.parse(raw);"
        " const byUid = new Map(tasks.map((task) => [task.uid, task]));"
        " console.log(JSON.stringify(order('list', 'none', tasks, [], 0, null, {}).map((uid) => byUid.get(uid))));"
    )
    done = subprocess.run(
        [node, "--input-type=module", "-e", script],
        input=json.dumps(items), capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(done.stdout)


def graph_edges(items: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """The (prerequisite, dependent) pairs among the tasks the board shows, as uids."""
    uids = {task["uid"] for task in items}
    return {(need, task["uid"]) for task in items for need in task["needs"] if need in uids}


# --- Colour & WCAG contrast helpers ---


def rgb(colour: str) -> tuple[int, int, int]:
    """A computed style's `rgb(...)` or `rgba(...)` as `(r, g, b)`."""
    found = re.fullmatch(r"rgba?\((\d+), (\d+), (\d+)(?:, [\d.]+)?\)", str(colour))
    assert found is not None, colour
    red, green, blue = found.groups()
    return (int(red), int(green), int(blue))


def colour_of(page: Any, script: str) -> tuple[int, int, int]:
    """The `rgb(...)` a computed-style read answers, as `(r, g, b)`."""
    return rgb(str(js(page, script)))


def luminance(colour: Sequence[float]) -> float:
    """WCAG relative luminance of an 8-bit `(r, g, b)` colour."""
    channels = [c / 255 for c in colour[:3]]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(fg: Sequence[float], bg: Sequence[float]) -> float:
    """WCAG contrast ratio of two 8-bit RGB colours."""
    lighter, darker = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def css_contrast(fg: str, bg: str) -> float:
    """WCAG contrast ratio of two computed CSS colour strings (`rgb()`, `rgba()`, `color(srgb ...)`)."""

    def channels(colour: str) -> list[float]:
        inside = colour[colour.index("(") + 1 : colour.index(")")].removeprefix("srgb")
        parts = [float(x) for x in inside.replace(",", " ").replace("/", " ").split()[:3]]
        return [x * 255 for x in parts] if colour.startswith("color(srgb") else parts

    return contrast(channels(fg), channels(bg))


def ground(page: Any, selector: str) -> tuple[int, int, int]:
    """The first non-transparent background of `selector` or an ancestor, as `(r, g, b)`."""
    colour = js(
        page,
        f"(() => {{ let el = document.querySelector({json.dumps(selector)});"
        " while (el) { const c = getComputedStyle(el).backgroundColor;"
        " const parts = (c.match(/^rgba?\\((.+)\\)$/) || [null, ''])[1].split(',').map((s) => s.trim());"
        " if (parts.length === 3 || (parts.length === 4 && parseFloat(parts[3]) > 0)) return c;"
        " el = el.parentElement; } return 'rgb(0, 0, 0)'; })()",
    )
    return rgb(str(colour))


def canvas_contrasts(
    page: Any, selector: str, *, visible_only: bool = False, by_class: bool = False
) -> list[list[Any]]:
    """Measure `[label, ratio]` for every element matching `selector` by painting computed colours
    onto a 1x1 canvas so `color-mix()` values resolve to what the browser actually paints."""
    filter_expr = ".filter((el) => el.checkVisibility())" if visible_only else ""
    label_expr = "el.className" if by_class else "(el.id || el.className)"
    script = (
        "(() => {"
        ' const ink = document.createElement("canvas").getContext("2d", { willReadFrequently: true });'
        " const rgba = (colour) => {"
        "   ink.clearRect(0, 0, 1, 1); ink.fillStyle = colour; ink.fillRect(0, 0, 1, 1);"
        "   return [...ink.getImageData(0, 0, 1, 1).data]; };"
        " const behind = (el) => {"
        "   for (let at = el; at; at = at.parentElement) {"
        "     const [r, g, b, a] = rgba(getComputedStyle(at).backgroundColor);"
        "     if (a === 255) return [r, g, b]; }"
        "   return rgba(getComputedStyle(document.documentElement).backgroundColor).slice(0, 3); };"
        " const lum = (rgb) => {"
        "   const [r, g, b] = rgb.map((c) => c / 255)"
        "     .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));"
        "   return 0.2126 * r + 0.7152 * g + 0.0722 * b; };"
        f" const els = [...document.querySelectorAll({json.dumps(selector)})]{filter_expr};"
        " return els.map((el) => {"
        "   const [fg, bg] = [lum(rgba(getComputedStyle(el).color).slice(0, 3)), lum(behind(el))];"
        f'   return [{label_expr} + ":" + el.textContent.slice(0, 16),'
        "     (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05)]; }); })()"
    )
    return js(page, script)


# --- Drawer & Confirm / Passkey helpers ---

# The drawer's scrolling region: `.board-drawer` wraps it with overflow hidden and the
# reply footer outside it, so only this inner element carries a scrollTop.
DRAWER_SCROLL = ".drawer-scroll"


def open_activity_drawer(board_at: Any, view: dict[str, Any], part: str = "") -> tuple[Any, str]:
    """Open `view`'s drawer through the address, at `part` when named; answers `(page, root_id)`."""
    page, _ = board_at(f"task={view['uid']}" + (f"&part={part}" if part else ""))
    root = f"drawer-{view['short']}"
    shown(page, f"{root}-activity", f"{root} to open")
    return page, root


def open_confirm_dialog(board_at: Any, bead: str, verb: str) -> tuple[Any, dict[str, Any], str]:
    """Open `bead`'s drawer through the address and press its Cancel or Merge: answers
    `(page, view, opener_button_id)` once the confirm dialog is drawn."""
    view = next(v for v in tasks() if v["id"] == bead)
    page, _ = board_at(f"task={view['uid']}")
    button = f"drawer-{view['short']}-action-{verb}"
    shown(page, button, f"{button} to show")
    # A dialog an earlier step of the test left open goes first: the address alone closes none.
    js(page, "window.__board.dispatch({ type: 'closeDialog' }); 1")
    until(page, "document.querySelector('[role=dialog]') === null", "no dialog to be open", seconds=30)
    js(page, WINDOWS)
    page("click", f"#{button}")
    shown(page, f"confirm-{verb}", f"the {verb} dialog")
    return page, view, button


def dirty_working(seed: Any) -> tuple[str, str]:
    """The seed's Working task with an uncommitted file in its worktree: `(bead, worktree)`."""
    bead = seed.task("working")
    worktree = seed.repos[0].tracker.bd.beads[bead]["metadata"]["av_worktree"]
    seed.host.dirty[worktree] = ["notes.txt"]
    return bead, worktree


def register_owner() -> None:
    """Register the owner's passkey (the fixtures' test key) in the server's state directory."""
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""


def passkey_windows(page: Any) -> list[dict[str, Any]]:
    """Each passkey window the page asked for: its address and whether it is closed."""
    return js(page, "window.opened.map((win) => ({ address: win.address, closed: win.closed }))")


def use_passkey(page: Any, registers: bool = False) -> None:
    """Answer the challenge of the passkey window the dialog opened last as that window posts it —
    under localhost on the shell port, from its own origin — with the owner's assertion, or with a
    new passkey for a registration. The window then closes, as the real one does."""
    address = until(page, "window.opened.at(-1)?.address", "the dialog to open the passkey window", seconds=30)
    host = f"localhost:{core.page_port()}"
    ticket = address.removeprefix(f"http://{host}/passkey/")
    assert len(ticket) == 43, address
    made = make_fixtures.registration if registers else make_fixtures.assertion
    answer = made(ticket, origin=f"http://{host}")
    body = json.dumps({"assertion": None, "credential": answer} if registers else answer).encode()
    conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    headers = {
        "Host": host,
        "Content-Type": "application/json",
        "Origin": f"http://{host}",
        "Sec-Fetch-Site": "same-origin",
    }
    conn.request("POST", f"/passkey/{ticket}", body, headers)
    assert conn.getresponse().status == 200
    conn.close()
    js(page, "window.opened.at(-1).close(); 1")


# --- Card placement & seed stamping helpers ---


def card_column(page: Any, view: dict) -> bool:
    """The view's card sits in its own column."""
    return js(page, f"document.getElementById('card-{view['short']}')?.closest('.col')?.dataset.col ?? null") == view["column"]


def card_in(page: Any, card_id: str, column: str) -> bool:
    """The named card sits in the named column."""
    return js(page, f"document.getElementById('{card_id}')?.closest('.col')?.dataset.col ?? null") == column


def stamp_close(seed: Any, repo: int, bead: str, days: float) -> None:
    """Move a closed bead's close to `days` before the time the page reads."""
    seed.repos[repo].tracker.bd.beads[bead]["closed_at"] = (board_seed.NOW - timedelta(days=days)).isoformat()
    live.refresh(seed.repos[repo].project)  # as a watcher process leaves it
    board_stream.watched(seed.repos[repo].project)


def close_ago(seed: Any, repo: int, title: str, days: float) -> str:
    """A closed bead in the repo's tracker, its close stamped `days` before now."""
    bd = seed.repos[repo].tracker.bd
    bead = bd.create(title)
    assert bd.run(["bd", "close", bead, "--reason", "closed for the test"]) == 0
    stamp_close(seed, repo, bead, days)
    return bead


# --- Drawer actions & permission card helpers ---


def store_task(page: Any, uid: str, read: str = "task") -> Any:
    """The store's view of the task `uid`, or a value read of it: `task` names the view."""
    find = f"state.tasks.find((each) => each.uid === {json.dumps(uid)})"
    return js(page, f"((state) => ((task) => task && {read})({find}))(window.__board.getState())")


def view_of(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return next(view for view in tasks() if view["id"] == bead)


def refresh_repo(repo: Any) -> None:
    live.refresh(repo.project)
    board_stream.watched(repo.project)


def open_task(board_at: Any, bead: str, part: str = "") -> tuple[Any, dict[str, Any], str]:
    """Open `bead`'s drawer through the address: the page, the task's view and the drawer's id."""
    view = view_of(bead)
    page, _ = board_at(f"task={view['uid']}" + (f"&part={part}" if part else ""))
    drawer = f"drawer-{view['short']}"
    shown(page, f"{drawer}-actions", f"{drawer} to open")
    return page, view, drawer


def asking(seed: Any, title: str = "ABANDON the archive prune", **made: Any) -> str:
    """A task of the first repo whose agent asks a permission and holds its turn: its bead, once the
    agent waits. `made` makes the fake agent (its `tool`, its `options`)."""
    repo = seed.repos[0]
    bead = repo.tracker.bd.create(title)
    if made:
        seed.agents[bead] = FakeAgent(session=f"sess-{bead}", first_request=7001, **made)
    assert step(repo.project, "start", bead).done
    seed.until(f"{bead} asks", lambda: supervisor.held(repo.project).get(bead, {}).get("status") == "waiting")
    # The agent's change of status refreshes the board on its own thread: a second refresh here
    # would write the same file beside it.
    wait_for(lambda: view_of(bead)["request"], f"the board to show what {bead} asks")
    return bead


def toasts(page: Any) -> list[str]:
    return js(page, "[...document.querySelectorAll('#toasts .toast-said')].map((el) => el.textContent)")


def busy(page: Any, button: str) -> bool:
    return attr_of(page, button, "aria-busy") == "true"


def tip_of(page: Any, button: str) -> str:
    """The text of `button`'s tooltip, opened with the pointer."""
    page("hover", f"#{button}")
    until(
        page,
        f"document.getElementById({json.dumps(button + '-tip')})?.textContent",
        f"the tip of {button}",
        seconds=30,
    )
    said = text_of(page, f"{button}-tip")
    page("mouse", "move", "1", "1")
    gone(page, f"{button}-tip", f"the tip of {button} to close")
    return said


def focused(page: Any) -> str:
    return js(page, "document.activeElement?.id || document.activeElement?.tagName || 'none'")


SECOND_TOOL = {
    "toolCallId": "t3",
    "title": "Prune the archive",
    "kind": "execute",
    "rawInput": {"command": "git gc --prune=now"},
}


def second_request(seed: Any, bead: str) -> int:
    """A second request of the asking agent, open beside its first: its id."""
    fake, repo = seed.agents[bead], seed.repos[0]
    fake.tool = SECOND_TOOL
    second = fake._request(fake.process)
    seed.until(
        "the second request is open", lambda: second in client._TASKS[(client.project_key(repo.project), bead)].requests
    )
    return second

def fragment(page: Any) -> list[str]:
    """The pairs of the address's fragment."""
    return page("get", "url")["url"].partition("#")[2].split("&")


# --- Feed, focus and element reads ---


def feed_lines(page: Any, root: str, kind: str = "") -> list[str]:
    """The text of every line the feed of `root`'s activity part shows, of `kind` when named."""
    sel = f"#{root}-activity .feed-line" + (f'[data-kind="{kind}"]' if kind else "")
    return js(page, f"[...document.querySelectorAll({json.dumps(sel)})].map((el) => el.textContent)")


def in_feed(page: Any, root: str, text: str) -> bool:
    return any(text in line for line in feed_lines(page, root))


def feed_shows(root: str, text: str) -> str:
    """The expression that reads whether the feed shows `text`."""
    sel = f"#{root}-activity .feed-line"
    return f"[...document.querySelectorAll({json.dumps(sel)})].some((el) => el.textContent.includes({json.dumps(text)}))"


def focused_late(page: Any) -> str:
    """Where the focus rests two frames on: the library hands it on from the guards at a dialog's ends."""
    return js(
        page,
        "new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() =>"
        " done(document.activeElement?.id || document.activeElement?.tagName || 'none'))))",
    )


def ground_pair(page: Any, selector: str) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """The computed colour of `selector`'s text and of the first painted ancestor under it."""
    script = (
        "(() => { const el = document.querySelector(" + json.dumps(selector) + ");"
        " if (!el) return null;"
        " const fg = getComputedStyle(el).color;"
        " let node = el.parentElement, bg = '';"
        " while (node && (!(bg = getComputedStyle(node).backgroundColor) || bg === 'rgba(0, 0, 0, 0)'))"
        "   node = node.parentElement;"
        " return bg ? [fg, bg] : [fg, getComputedStyle(document.body).backgroundColor]; })()"
    )
    found = js(page, script)
    assert found is not None, f"no element matches {selector}"
    return rgb(found[0]), rgb(found[1])


def root_font(page: Any) -> float:
    """The root's computed font size in px: what the zoom scales and every rem size follows."""
    return float(js(page, "getComputedStyle(document.documentElement).fontSize").removesuffix("px"))


def pointed_at(page: Any, selector: str) -> bool:
    """Whether the topmost element at the selector's centre is it or one inside it: what a pointer's
    click there would hit. A popup can be mounted and placed and still be covered — this reads that."""
    return js(
        page,
        "(() => { const el = document.querySelector(" + json.dumps(selector) + ");"
        " if (!el) return false;"
        " const r = el.getBoundingClientRect();"
        " const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
        " return at !== null && (at === el || el.contains(at)); })()",
    )


def element_seen(page: Any, selector: str) -> bool:
    """Whether the element is in the page and drawn."""
    return js(page, f"document.querySelector({json.dumps(selector)})?.checkVisibility() === true")


def mark_element(page: Any, selector: str) -> None:
    """Leave a mark on the element as it is drawn now: an element drawn anew in its place has none."""
    js(page, f"document.querySelector({json.dumps(selector)}).avKept = 'marked'; 1")


def element_marked(page: Any, selector: str) -> bool:
    """Whether the element still carries the mark `mark_element` left."""
    return js(page, f"document.querySelector({json.dumps(selector)})?.avKept === 'marked'")


def times_shown(page: Any, words: str) -> int:
    """How many elements of the page show `words` as their own text: the innermost holding them."""
    return js(
        page,
        f"""(() => {{
          const words = {json.dumps(words)};
          const holds = [...document.querySelectorAll('body *')].filter((el) => el.textContent.includes(words));
          return holds.filter((el) => ![...el.children].some((child) => child.textContent.includes(words))).length;
        }})()""",
    )
