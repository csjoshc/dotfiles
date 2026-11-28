"""A first visit in a real Chrome driven by agent-browser: the assembled board as a newcomer meets
it — an empty board through quick-add, the hover Start and the drawer's activity to a first task
at work; the two dead ends a newcomer can hit, no agent installed and no passkey registered; what
a first visit shows by default and that loading the page asks the browser for nothing; and the
one-repo board that needs no choice.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import http.client
import json
import time

import pytest
from avlib import acp, act, core, passkey, pulls, views
from avlib.routes import board_events, board_repos
from browser_support import AGENT_BROWSER, make_fixtures, wait_for
from fake_acp import FakeAgent

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_events.looked])


@pytest.fixture(autouse=True)
def _activity_feed():
    """The live half of the feed: agent entries reach the board page through the one activity
    listener, which `server.serve` sets to `board_events.activity` and the `listeners` fixture —
    `server.listen` alone — leaves unset. These tests wire it as serve does."""
    acp.listen(board_events.activity)
    yield
    acp.listen(None)


@pytest.fixture()
def gh(seeded, monkeypatch):
    """gh's view of one pull request, answered from the seed's host in memory: open and mergeable at
    HEAD, the commit the seed's git leaves the pull's head at."""
    seed = seeded()
    said = {"mergeable": "MERGEABLE"}

    def view(project, number):
        [pull] = [pull for pull in seed.host.pulls if pull["number"] == number]
        shown = pull | {"title": "The seeded board's page", "baseRefName": "main", "headRefOid": HEAD}
        return json.dumps(shown | said)

    monkeypatch.setattr(pulls, "_view", view)
    return said


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _text(page, element_id: str) -> str:
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _attr(page, element_id: str, name: str):
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.getAttribute({json.dumps(name)}) ?? null")


def _state(page, read: str):
    """A value of the store's state, read through the hook the address asked for: `state` names it."""
    return _js(page, f"((state) => {read})(window.__board.getState())")


def _tasks() -> list[dict]:
    """Every task's view in board order, as the board's API answers it now."""
    return views.snapshot(board_repos.gather())["tasks"]


def _titled(title: str) -> dict | None:
    """The view of the task `title` names, or None while the board holds no such task."""
    return next((view for view in _tasks() if view["title"] == title), None)


def _column_of(page, view: dict) -> str | None:
    """The column the task's card sits in, as the page draws it, or None while no card shows."""
    return _js(
        page,
        f"document.getElementById('card-{view['short']}')?.closest('.col')?.dataset.col ?? null",
    )


def _toasts(page) -> list[str]:
    return _js(page, "[...document.querySelectorAll('#toasts .toast-said')].map((el) => el.textContent)")


def _tip(page, button: str) -> str:
    """The text of `button`'s tooltip, opened with the pointer."""
    page("hover", f"#{button}")
    said = wait_for(lambda: _text(page, f"{button}-tip"), f"the tip of {button}")
    page("mouse", "move", "1", "1")
    wait_for(lambda: not _in_page(page, f"{button}-tip"), f"the tip of {button} to close")
    return said


HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
# How long a dialog's Confirm takes no press after its content shows (ConfirmDialog.jsx's GUARD):
# a press inside it does nothing, so a test presses once it has passed.
GUARD = 0.6
# The passkey window, kept from opening: each one the page asks for is recorded with its address,
# and is open until the test closes it.
WINDOWS = (
    "window.opened = []; window.open = (address) => { const win = { address, closed: false,"
    " focus() {}, close() { this.closed = true; } }; window.opened.push(win); return win; }; 1"
)


def _windows(page) -> list[dict]:
    """Each passkey window the page asked for: its address, and whether it is closed."""
    return _js(page, "window.opened.map((win) => ({ address: win.address, closed: win.closed }))")


def _use_passkey(page, registers: bool = False) -> None:
    """Answer the challenge of the passkey window the dialog opened last as that window posts it —
    under localhost on the shell port, from its own origin — with the owner's assertion, or with a
    new passkey for a registration. The window then closes, as the real one does."""
    address = wait_for(lambda: (_windows(page) or [{}])[-1].get("address"), "the dialog to open the passkey window")
    host = f"localhost:{core.page_port()}"
    ticket = address.removeprefix(f"http://{host}/passkey/")
    assert len(ticket) == 43, address
    made = make_fixtures.registration if registers else make_fixtures.assertion
    answer = made(ticket, origin=f"http://{host}")
    body = json.dumps({"assertion": None, "credential": answer} if registers else answer).encode()
    conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    headers = {"Host": host, "Content-Type": "application/json", "Origin": f"http://{host}", "Sec-Fetch-Site": "same-origin"}
    conn.request("POST", f"/passkey/{ticket}", body, headers)
    assert conn.getresponse().status == 200
    conn.close()
    _js(page, "window.opened.at(-1).close(); 1")


def _merges(seed) -> list[list[str]]:
    """The merge calls that reached the seed's gh."""
    return [argv for argv in seed.host.ran if argv[:3] == ["gh", "pr", "merge"]]


# The script that stands in for the browser's Notification API, registered as a page init script so
# it is in place before the board's own scripts run: a recorder with `permission` "default", as a
# fresh profile holds it, counting the calls that ask for it.
_STUB = """
(() => {
  const shown = [];
  class FakeNotification extends EventTarget {
    constructor(title, options = {}) {
      super();
      this.title = String(title);
      this.body = String(options.body ?? "");
      this.tag = String(options.tag ?? "");
      this.onclick = null;
      this.closed = false;
      shown.push(this);
    }
    static requestPermission() {
      FakeNotification.requested += 1;
      return Promise.resolve(FakeNotification.permission);
    }
    close() { this.closed = true; }
    click() { this.onclick?.({ type: "click" }); }
  }
  FakeNotification.permission = "default";
  FakeNotification.requested = 0;
  window.__notifications = shown;
  window.Notification = FakeNotification;
})();
"""


def _notifications(page, tmp_path) -> None:
    """Register the recorder as this page's `Notification`, in place before the board's scripts run:
    the init script an open registers is replayed into every later navigation of the session."""
    stub = tmp_path / "notifications.js"
    stub.write_text(_STUB)
    page("--init-script", str(stub), "open", "about:blank")


# The board's columns, each view's `column` value, in the order they stand.
COLUMNS = ["todo", "working", "needs_you", "in_review", "done"]


def test_a_first_task_goes_from_nothing_to_working(board_at, subtests):
    page, seed = board_at(first_visit=True, repos=1, tasks=0)
    wait_for(lambda: _in_page(page, "lane-none-col-todo"), "the board to load")
    page.shot("empty-board")

    with subtests.test("an empty board invites a task"):
        heads = _js(
            page,
            "[...document.querySelectorAll('.col-head')].map((el) =>"
            " [el.dataset.col, el.querySelector('.col-count').textContent])",
        )
        assert heads == [[key, "0"] for key in COLUMNS], heads
        assert page("is", "visible", "#col-todo-quickadd-input")["visible"]

    with subtests.test("the first task appears"):
        page("fill", "#col-todo-quickadd-input", "Write the launch notes")
        page("press", "Enter")
        view = wait_for(lambda: _titled("Write the launch notes"), "the task on the board")
        wait_for(lambda: _in_page(page, f"card-{view['short']}"), "the card")
        page.shot("task-card")
        assert view["column"] == "todo"
        assert _column_of(page, view) == view["column"]

    with subtests.test("its summary offers Start"):
        page("hover", f"#card-{view['short']}")
        summary = f"summary-{view['short']}"
        wait_for(lambda: _in_page(page, summary), "the summary")
        page.shot("card-summary")
        said = _text(page, summary)
        assert view["id"] in said, said
        # What the summary says of the task having no description is checked apart, in the marked
        # test right after this one: it is the board's known gap, not this checkpoint's.
        start = f"card-{view['short']}-action-start"
        assert _in_page(page, start) and "Start" in _text(page, start)

    with subtests.test("one press starts it"):
        assert _column_of(page, view) == "todo" and _state(page, "state.dialog") is None
        _js(page, "window.avKept = 'kept'; 1")
        # A turn that ends at once lands the card in Needs you, not Working: the fake's held WAIT
        # turn, keyed on a word of the title the start's brief carries, keeps it at work.
        seed.agents[view["id"]] = FakeAgent(session=f"sess-{view['id']}", turns={"launch": FakeAgent._wait})
        page("click", f"#card-{view['short']}-action-start")
        wait_for(lambda: _column_of(page, view) == "working", "the card in Working")
        page.shot("task-working")
        view = wait_for(
            lambda: (found := _titled("Write the launch notes")) and found["agent"] and found,
            "the task's agent on the board",
        )
        assert view["agent"]["label"]
        page("mouse", "move", "1", "1")
        page("hover", f"#card-{view['short']}")
        wait_for(lambda: _in_page(page, f"summary-{view['short']}"), "the summary again")
        assert view["agent"]["label"] in _text(page, f"summary-{view['short']}")
        assert _state(page, "state.dialog") is None
        page("mouse", "move", "1", "1")
        wait_for(lambda: not _in_page(page, f"summary-{view['short']}"), "the summary to close")
        assert _js(page, "document.querySelectorAll('[role=dialog]').length") == 0
        assert _js(page, "document.documentElement.dataset.avPanel") == "folded"
        assert _js(page, "window.avKept") == "kept", "the page reloaded"

    with subtests.test("its drawer shows the agent at work"):
        wait_for(lambda: _in_page(page, f"card-{view['short']}"), "the card")
        page.shot("task-card")
        page("click", f"#card-{view['short']}")
        root = f"drawer-{view['short']}"
        wait_for(lambda: _in_page(page, f"{root}-activity"), "the drawer")
        wait_for(
            lambda: any(
                "running" in line
                for line in _js(
                    page,
                    f"[...document.querySelectorAll('#{root}-activity .feed-line')]"
                    ".map((el) => el.textContent)",
                )
            ),
            "the agent's first message",
        )


@pytest.mark.xfail(
    strict=True,
    reason="gap: a hovered card's summary says nothing when the task has no description",
)
def test_a_first_task_summary_says_there_is_no_description(board_at):
    """The summary's checkpoint of the first task, held apart: a subtest cannot carry a strict
    expected failure (a mark covers every subtest of its test), so the wording the summary owes a
    task with no description is asked for here, where the mark can name the board's gap."""
    page, _ = board_at(first_visit=True, repos=1, tasks=0)
    wait_for(lambda: _in_page(page, "lane-none-col-todo"), "the board to load")
    page.shot("empty-board")
    page("fill", "#col-todo-quickadd-input", "Write the launch notes")
    page("press", "Enter")
    view = wait_for(lambda: _titled("Write the launch notes"), "the task on the board")
    wait_for(lambda: _in_page(page, f"card-{view['short']}"), "the card")
    page.shot("task-card")
    page("hover", f"#card-{view['short']}")
    summary = f"summary-{view['short']}"
    wait_for(lambda: _in_page(page, summary), "the summary")
    page.shot("card-summary")
    said = _text(page, summary).lower()
    assert "no description" in said, said


def test_no_agent_installed_says_why_start_is_off(board_at, seeded):
    seed = seeded(repos=1, tasks=0)
    for row in seed.host.rows.values():
        row.why = f"{row.name} is not installed"
    page, _ = board_at()

    # A task is still created with no agent installed.
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "the board to load")
    page("fill", "#col-todo-quickadd-input", "Tidy the labels")
    page("press", "Enter")
    view = wait_for(lambda: _titled("Tidy the labels"), "the task on the board")
    wait_for(lambda: _in_page(page, f"card-{view['short']}"), "the card")
    page.shot("task-card")
    bead = view["id"]
    assert bead in seed.repos[0].tracker.bd.beads

    # Its drawer shows Start off, with the reason.
    page("click", f"#card-{view['short']}")
    start = f"drawer-{view['short']}-action-start"
    wait_for(lambda: _attr(page, start, "aria-disabled") == "true", "Start to be off")
    page.shot("start-off")
    said = _tip(page, start)
    assert "No agent is installed" in said
    assert all(f"{name} is not installed" in said for name in seed.host.rows), said
    assert _attr(page, start, "aria-description") == said

    # A press on the card's own Start starts nothing and says why.
    page("hover", f"#card-{view['short']}")
    wait_for(lambda: _in_page(page, f"card-{view['short']}-action-start"), "the card's Start")
    page("click", f"#card-{view['short']}-action-start")
    refusal = wait_for(lambda: _toasts(page), "the refusal's toast")
    page.shot("refusal-toast")
    assert refusal == ["Nothing started: codex cannot start here: codex is not installed."], refusal
    assert _state(page, f"state.tasks.find((t) => t.uid === {json.dumps(view['uid'])})?.state") == "ready"
    assert bead not in seed.agents, "an agent was started"
    assert seed.repos[0].tracker.bd.beads[bead]["status"] == "open"


def test_a_first_merge_registers_a_passkey_then_merges(board_at, seeded, gh):
    seed = seeded()
    assert not passkey.registered(), "a first visit holds a passkey already"
    bead = seed.task("in_review")
    view = next(v for v in _tasks() if v["id"] == bead)
    page, _ = board_at(f"task={view['uid']}")
    button = f"drawer-{view['short']}-action-merge"
    wait_for(lambda: _in_page(page, button), "the drawer's Merge")
    _js(page, WINDOWS)

    page("click", f"#{button}")
    wait_for(lambda: _in_page(page, "confirm-merge-register"), "Register a passkey")
    page.shot("register-passkey")
    assert "none is registered" in _text(page, "confirm-merge-said")
    assert not _in_page(page, "confirm-merge-go")

    time.sleep(GUARD + 0.2)
    page("click", "#confirm-merge-register")
    _use_passkey(page, registers=True)
    wait_for(lambda: _in_page(page, "confirm-merge-go"), "Confirm merge once a passkey is registered")
    page.shot("confirm-merge")
    assert passkey.registered() and _text(page, "confirm-merge-said") == "Passkey registered."
    assert _merges(seed) == []

    time.sleep(GUARD + 0.2)
    page("click", "#confirm-merge-go")
    wait_for(lambda: len(_windows(page)) == 2, "the passkey window for the merge")
    _use_passkey(page)
    wait_for(
        lambda: _state(page, f"state.tasks.find((t) => t.uid === {json.dumps(view['uid'])})?.state") == "done",
        "the task to show Done",
    )
    assert _merges(seed) == [["gh", "pr", "merge", str(view["pr"]["number"]), "--merge", "--match-head-commit", HEAD]]


def test_a_first_visit_asks_for_nothing_and_shows_the_defaults(board_at, page, tmp_path, subtests):
    _notifications(page, tmp_path)
    page, seed = board_at(first_visit=True)
    wait_for(lambda: _in_page(page, "app-header"), "the header")
    wait_for(lambda: _state(page, "state.repos.length") == len(seed.repos), "the board's repos")
    wait_for(lambda: _state(page, "state.tasks.length") == len(_tasks()), "the board's tasks")
    page.shot("first-visit-defaults")

    with subtests.test("asks for nothing"):
        assert _js(page, "window.Notification.requested") == 0, "the page asked for a permission"
        assert _js(page, "window.__notifications.length") == 0
        assert _js(page, "document.querySelectorAll('[role=dialog]').length") == 0
        assert _state(page, "state.dialog") is None

    with subtests.test("shows the defaults"):
        assert _attr(page, "view-switch-board", "aria-pressed") == "true"
        assert _attr(page, "view-switch-list", "aria-pressed") == "false"
        assert _attr(page, "view-switch-graph", "aria-pressed") == "false"
        assert _attr(page, "group-switch-epic", "aria-pressed") == "true"
        assert _attr(page, "group-switch-none", "aria-pressed") == "false"
        assert _text(page, "filter-repo") == "All repos"
        assert page("get", "value", "#filter-input")["value"] == ""
        assert _state(page, "state.filters") == {
            "state": "",
            "repo": "",
            "epic": "",
            "agent": "",
            "time": "",
        }
        folded = _js(
            page,
            "[...document.querySelectorAll('.col[data-col=\"done\"]')]"
            ".every((el) => el.classList.contains('folded'))",
        )
        assert folded, "a Done column is not folded"
        assert _js(page, "document.documentElement.dataset.avPanel") == "folded"
        assert "Alerts off" in _text(page, "header-notify")


def test_one_repo_needs_no_choice(board_at, seeded):
    seed = seeded(repos=1, tasks=1)
    [repo] = seed.repos
    page, _ = board_at(repos=1, tasks=1)
    wait_for(lambda: _in_page(page, "app-header"), "the board")
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")

    assert _attr(page, "col-todo-quickadd-input", "aria-label") == f"Add a task to {repo.name}"

    # The dialog's repo reads the one repo, and the select lists only it.
    wait_for(lambda: _js(page, "window.__board.getState().repos.length > 0"), "the board's repos")
    page("click", "#header-new-task")
    wait_for(lambda: _in_page(page, "new-task-title"), "the dialog")
    page.shot("new-task-dialog")
    options = "[...document.getElementById('new-task-repo').options].map((o) => o.value)"
    wait_for(lambda: _js(page, options) == [repo.key], "the repo select to list only the repo")
    assert page("get", "value", "#new-task-repo")["value"] == repo.key
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")

    # And the filter's repo select names the same one repo and no other.
    page("click", "#filter-repo")
    items = lambda: _js(
        page,
        "[...document.querySelectorAll('#filter-repo-menu .filter-option')].map((el) => el.textContent)",
    )
    wait_for(lambda: items(), "the repo menu")
    page.shot("repo-menu")
    shown = items()
    assert shown == ["All repos", f"{repo.name} (1)"], shown
