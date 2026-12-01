"""The board client's frame in a real Chrome driven by agent-browser: every element id a feature's
test presses is in the page, each stub does the one thing its id promises, and the slots — the
overlays, the action routes, the test hook — work before any feature fills them.
Written to hold on the stubs and on the finished components alike: a place is reached through the
address or through one of these ids, and a card is hovered before its button is pressed.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json

from avlib import board, registry, views
from avlib.board import joined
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


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _state(page, read: str):
    """A value of the store's state, read through the hook the address asked for: `state` names it."""
    return _js(page, f"((state) => {read})(window.__board.getState())")


def _dispatch(page, action: dict) -> None:
    _js(page, f"window.__board.dispatch({json.dumps(action)})")


def _tasks() -> list[dict]:
    """Every task's view in board order, as the board's API answers it now."""
    return views.snapshot(joined.gather())["tasks"]


def _view(seed, state: str) -> dict:
    """The view of the seeded task in `state`."""
    bead = seed.task(state)
    return next(view for view in _tasks() if view["id"] == bead)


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
    wait_for(lambda: _in_page(page, button), f"{button} to show")
    page("click", f"#{button}")


def _open_drawer(board_at, page, view: dict) -> str:
    """Open a task's drawer through the address; answers the drawer's element id."""
    board_at(f"task={view['uid']}")
    drawer = f"drawer-{view['short']}"
    wait_for(lambda: _in_page(page, drawer), f"{drawer} to open")
    return drawer


def test_the_frame_draws_every_id_a_feature_test_presses(board_at):
    page, seed = board_at()
    ready, asking = _view(seed, "ready"), _view(seed, "needs_you")
    working, review = _view(seed, "working"), _view(seed, "in_review")
    [ticketed] = [view for view in _tasks() if view["ticket"]]

    def opens(press: str, root: str) -> None:
        """A press on one of the frame's ids opens the overlay with that root."""
        page("click", f"#{press}")
        wait_for(lambda: _in_page(page, root), f"{press} to open {root}")
        _dispatch(page, {"type": "closeDialog"})
        wait_for(lambda: not _in_page(page, root), f"{root} to go")

    # The header and the filter bar, and a card with the button of its primary action.
    wait_for(lambda: _in_page(page, f"card-{ready['short']}"), "the board to load")
    assert [each for each in ALWAYS if not _in_page(page, each)] == []
    assert ready["primary"] == "start"
    page("hover", f"#card-{ready['short']}")
    wait_for(lambda: _in_page(page, f"card-{ready['short']}-action-start"), "the card's primary button")

    # A row and a node, each in its view.
    for view, kind in (("list", "row"), ("graph", "node")):
        board_at(f"view={view}")
        wait_for(lambda drawn=f"{kind}-{ready['short']}": _in_page(page, drawn), f"the {view}'s {kind}")
        assert [each for each in ALWAYS if not _in_page(page, each)] == []

    # A drawer with its parts and one button for each action of its task. The permission part is
    # there for a task whose agent asks, and the ticket part for the task that has a ticket file.
    drawer = _open_drawer(board_at, page, asking)
    parts = [part for part in PARTS if part != "ticket"]
    wait_for(lambda: all(_in_page(page, f"{drawer}-{part}") for part in parts), "the drawer's parts")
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
    wait_for(lambda: _in_page(page, f"{drawer}-ticket"), "the ticket part")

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
    wait_for(lambda: _js(page, tip), "the tool's tip")
    assert json.loads(_js(page, CSP_REPORTS)) == []

    # A refusal the store holds shows as text in the toasts.
    _dispatch(page, {"type": "settled", "uid": ready["uid"], "verb": "start", "said": "Refused for the test", "done": False})
    wait_for(lambda: "Refused for the test" in _js(page, "document.getElementById('toasts')?.textContent ?? ''"), "the toast")


def test_each_dialog_name_mounts_its_overlay(board_at):
    page, seed = board_at()
    about = {"cancel": _view(seed, "working")["uid"], "merge": _view(seed, "in_review")["uid"]}
    wait_for(lambda: _in_page(page, "app-header"), "the board to load")
    for name, root in OVERLAYS.items():
        _dispatch(page, {"type": "openDialog", "name": name, "uid": about.get(name)})
        wait_for(lambda root=root: _in_page(page, root), f"{root} to mount for {name}")
        assert [other for other in OVERLAYS.values() if other != root and _in_page(page, other)] == []
        _dispatch(page, {"type": "closeDialog"})
        wait_for(lambda: not any(_in_page(page, each) for each in OVERLAYS.values()), f"{root} to go")


def test_the_stub_actions_route_to_dialogs_and_drawer_parts(board_at):
    page, seed = board_at()
    working, asking = _view(seed, "working"), _view(seed, "needs_you")
    assert asking["primary"] == "answer"
    drawer = _open_drawer(board_at, page, working)

    page("click", f"#{drawer}-action-cancel")
    wait_for(lambda: _state(page, "state.dialog"), "Cancel to open its dialog")
    assert _state(page, "state.dialog") == {"name": "cancel", "uid": working["uid"]}
    _dispatch(page, {"type": "closeDialog"})
    wait_for(lambda: not _in_page(page, "confirm-cancel"), "the dialog to go")

    page("click", f"#{drawer}-action-reply")
    wait_for(lambda: _state(page, "state.drawer?.part") == "reply", "Reply to open the drawer at its part")
    assert _state(page, "state.drawer") == {"uid": working["uid"], "part": "reply"}

    _press_on_card(page, asking, "answer")
    wait_for(lambda: _state(page, "state.drawer?.uid") == asking["uid"], "Answer to open the asking task")
    assert _state(page, "state.drawer") == {"uid": asking["uid"], "part": "permission"}


def test_the_stub_views_show_the_filtered_tasks(board_at):
    page, seed = board_at()
    tasks = _tasks()
    # Told from the trackers, not from the client: the tasks whose id or title holds the word.
    beads = {
        bead
        for repo in seed.repos
        for bead, held in repo.tracker.bd.beads.items()
        if "claim" in f"{bead} {held['title']}".lower()
    }
    filtered = [view for view in tasks if view["id"] in beads]
    assert 0 < len(filtered) < len(tasks)
    wait_for(lambda: _in_page(page, f"card-{filtered[0]['short']}"), "the board to load")

    page("fill", "#filter-input", "claim")
    for press, kind in ((None, "card"), ("view-switch-list", "row"), ("view-switch-graph", "node")):
        if press:
            page("click", f"#{press}")
        expected = {f"{kind}-{view['short']}" for view in filtered}
        wait_for(lambda kind=kind, expected=expected: _shown(page, kind, tasks) == expected, f"the filtered {kind}s")
        assert page("get", "value", "#filter-input")["value"] == "claim"


def test_the_test_hook_exists_only_when_asked(board_at, page):
    board_at()
    wait_for(lambda: _in_page(page, "app-header"), "the board to load")
    assert _js(page, "[typeof window.__board.getState, typeof window.__board.dispatch]") == ["function", "function"]
    _dispatch(page, {"type": "setView", "view": "list"})
    wait_for(lambda: "view=list" in page("get", "url")["url"], "the address to follow the state")
    assert "test=1" in page("get", "url")["url"].partition("#")[2].split("&")

    # The same board at an address that does not ask: a load of its own, never a move within the page.
    plain = page("get", "url")["url"].partition("#")[0] + "#group=none"
    page("open", "about:blank")
    page("open", plain)
    wait_for(lambda: _in_page(page, "app-header"), "the board to load again")
    assert _js(page, "window.__board === undefined")
    assert "test" not in page("get", "url")["url"].partition("#")[2]


def test_the_frame_gives_the_selectors_the_repos(board_at, seeded):
    seed = seeded()
    north, south = seed.repos
    # The second repo's board is opened again, under a page id that says nothing of its name: only
    # the snapshot's list of repos joins that key to the name typed.
    registry.save_page("second-opening", str(board.page_path(south.project)))
    page, _ = board_at()
    tasks = _tasks()
    theirs = {f"card-{view['short']}" for view in tasks if view["repo"] == "second-opening"}
    others = {f"card-{view['short']}" for view in tasks} - theirs
    assert theirs and others and south.name == "south"
    review = _view(seed, "in_review")
    assert f"card-{review['short']}" in theirs
    wait_for(lambda: _shown(page, "card", tasks) & others, "the board to load")

    page("fill", "#filter-input", "repo:south")
    wait_for(lambda: not _shown(page, "card", tasks) & others, "the other repo's cards to go")
    shown = _shown(page, "card", tasks)
    assert f"card-{review['short']}" in shown and shown <= theirs
