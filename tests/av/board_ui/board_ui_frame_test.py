"""The board client's frame in a real Chrome driven by agent-browser: every element id a feature's
test presses is in the page, each stub does the one thing its id promises, and the slots — the
overlays, the action routes, the test hook — work before any feature fills them.
Written to hold on the stubs and on the finished components alike: a place is reached through the
address or through one of these ids, and a card is hovered before its button is pressed.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json

from board_ui_support import (
    dispatch as _dispatch,
)
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    missing as _missing,
)
from board_ui_support import (
    task_view as _view,
)
from board_ui_support import (
    tasks as _tasks,
)
from board_waits import until
from browser_support import wait_for

# The header's and the filter bar's ids, there on every view.
ALWAYS = (
    "app-header",
    "view-switch-board",
    "view-switch-list",
    "view-switch-graph",
    "header-new-task",
    "av-help",
    "header-needs-you",
    "header-notify",
    "header-attention",
    "filter-bar",
    "filter-input",
)
# The drawer's parts, in the order it draws them.
PARTS = ("head", "actions", "permission", "description", "ticket", "fields", "activity", "reply", "history")
# Each dialog's name in the store, and the root of the component the frame mounts for it.
OVERLAYS = {
    "new-task": "new-task-dialog",
    "cancel": "confirm-cancel",
    "merge": "confirm-merge",
    "help": "help-overlay",
    "attention": "attention-panel",
}


# A violation of the page's Content-Security-Policy never shows in the console agent-browser reads:
# the page itself keeps every report Chrome made, the ones buffered since it loaded included.
CSP_REPORTS = """(() => {
  const reports = [];
  const take = (list) => list.forEach((r) => reports.push(
    [r.type, r.body.effectiveDirective, r.body.blockedURL].join(" | ")));
  const observer = new ReportingObserver(take, { types: ["csp-violation"], buffered: true });
  observer.observe();
  take(observer.takeRecords());
  return new Promise((done) => setTimeout(() => done(JSON.stringify(reports)), 100));
})()"""


def _shown(page, kind: str, tasks: list[dict]) -> set[str]:
    """The ids of the elements of one kind — card, row or node — the page draws for `tasks`."""
    known = {f"{kind}-{view['short']}" for view in tasks}
    drawn = _js(
        page,
        f"[...document.querySelectorAll('[id^=\"{kind}-\"]')].filter((el) => el.checkVisibility()).map((el) => el.id)",
    )
    return known & set(drawn)


def _press_on_card(page, view: dict, verb: str) -> None:
    """Press a card's own button: the card is hovered first, since a finished card shows it only then."""
    page("hover", f"#card-{view['short']}")
    button = f"card-{view['short']}-action-{verb}"
    until(page, f"document.getElementById({json.dumps(button)}) !== null", f"{button} to show")
    page("click", f"#{button}")


def _open_drawer(board_at, page, view: dict) -> str:
    """Open a task's drawer through the address; answers the drawer's element id."""
    board_at(f"task={view['uid']}")
    drawer = f"drawer-{view['short']}"
    until(page, f"document.getElementById({json.dumps(drawer)}) !== null", f"{drawer} to open")
    return drawer


def test_the_frame_draws_every_id_a_feature_test_presses(board_at):
    page, seed = board_at()
    ready, asking = _view(seed, "ready"), _view(seed, "needs_you")
    working, review = _view(seed, "working"), _view(seed, "in_review")
    [ticketed] = [view for view in _tasks() if view["ticket"]]

    def opens(press: str, root: str) -> None:
        """A press on one of the frame's ids opens the overlay with that root."""
        page("click", f"#{press}")
        until(page, f"document.getElementById({json.dumps(root)}) !== null", f"{press} to open {root}")
        _dispatch(page, {"type": "closeDialog"})
        until(page, f"document.getElementById({json.dumps(root)}) === null", f"{root} to go")

    # The header and the filter bar, and a card with the button of its primary action.
    wait_for(lambda: _in_page(page, f"card-{ready['short']}"), "the board to load")
    assert _missing(page, ALWAYS) == []
    assert ready["primary"] == "start"
    page("hover", f"#card-{ready['short']}")
    wait_for(lambda: _in_page(page, f"card-{ready['short']}-action-start"), "the card's primary button")

    # A row and a node, each in its view.
    for view, kind in (("list", "row"), ("graph", "node")):
        board_at(f"view={view}")
        wait_for(lambda drawn=f"{kind}-{ready['short']}": _in_page(page, drawn), f"the {view}'s {kind}")
        assert _missing(page, ALWAYS) == []

    # A drawer with its parts and one button for each action of its task. The permission part is
    # there for a task whose agent asks, and the ticket part for the task that has a ticket file.
    drawer = _open_drawer(board_at, page, asking)
    parts = [part for part in PARTS if part != "ticket"]
    wait_for(lambda: not _missing(page, [f"{drawer}-{part}" for part in parts]), "the drawer's parts")
    order = _js(page, f"[...document.querySelectorAll('[id^=\"{drawer}-\"]')].map((el) => el.id)")
    empty = set(
        _js(page, f"[...document.querySelectorAll('#{drawer} .drawer-empties [id^=\"{drawer}-\"]')].map((el) => el.id)")
    )
    expected = [f"{drawer}-{part}" for part in parts if f"{drawer}-{part}" not in empty] + [
        f"{drawer}-{part}" for part in parts if f"{drawer}-{part}" in empty
    ]
    assert [found for found in order if found in {f"{drawer}-{part}" for part in parts}] == expected
    assert {"allow", "deny", "cancel"} <= {action["verb"] for action in asking["actions"]}
    for action in asking["actions"]:
        assert _in_page(page, f"{drawer}-action-{action['verb']}"), action["verb"]
    drawer = _open_drawer(board_at, page, ticketed)
    until(page, f"document.getElementById({json.dumps(f'{drawer}-ticket')}) !== null", "the ticket part")

    # The five overlay roots, each opened from the id that owns it.
    opens("header-new-task", OVERLAYS["new-task"])
    opens("av-help", OVERLAYS["help"])
    opens("header-attention", OVERLAYS["attention"])
    opens(f"{_open_drawer(board_at, page, working)}-action-cancel", OVERLAYS["cancel"])
    opens(f"{_open_drawer(board_at, page, review)}-action-merge", OVERLAYS["merge"])

    # A tool's tip is drawn when the tool is pointed at; and nothing the frame drew, from the load
    # to here, broke the page's policy.
    page("hover", "#header-needs-you")
    tip = "document.querySelector('.tool-tip')?.textContent === document.getElementById('header-needs-you').ariaDescription"
    until(page, tip, "the tool's tip")
    assert json.loads(_js(page, CSP_REPORTS)) == []

    # A refusal the store holds shows as text in the toasts.
    _dispatch(page, {"type": "settled", "uid": ready["uid"], "verb": "start", "said": "Refused for the test", "done": False})
    until(
        page,
        "document.getElementById('toasts')?.textContent.includes('Refused for the test')",
        "the toast",
    )
