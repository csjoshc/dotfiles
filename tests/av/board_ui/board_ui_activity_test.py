"""The drawer's Activity feed and Reply box in a real Chrome driven by agent-browser: the feed lists
what the task's agent did, live and in place; the box under it sends text to that agent, keeps every
character it could not send, and says so in words.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
import threading

import pytest
from avlib import acp, board
from avlib.routes import board_stream
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    open_activity_drawer as _open,
)
from board_ui_support import (
    task_view as _view,
)
from board_waits import settled
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _activity_feed():
    """The live half of the feed: agent entries reach the board page through the one activity
    listener, which `server.serve` sets to `board_stream.activity` and the `listeners` fixture —
    `server.listen` alone — leaves unset. These tests wire it as serve does."""
    acp.listen(board_stream.activity)
    yield
    acp.listen(None)


def _refresh(repo) -> None:
    board.refresh(repo.project)
    board_stream.watched(repo.project)


def _lines(page, root: str, kind: str = "") -> list[str]:
    """The text of every line the feed of `root`'s activity part shows, of `kind` when named."""
    sel = f"#{root}-activity .feed-line" + (f'[data-kind="{kind}"]' if kind else "")
    return _js(page, f"[...document.querySelectorAll({json.dumps(sel)})].map((el) => el.textContent)")


def _in_feed(page, root: str, text: str) -> bool:
    return any(text in line for line in _lines(page, root))


def _fake(seed, view: dict):
    """The fake agent of `view`'s task."""
    return seed.agents[view["id"]]


def _call(call_id: str, title: str, status: str = "in_progress", kind: str = "read") -> dict:
    """One `session/update` of a tool call of the agent."""
    return {"sessionUpdate": "tool_call", "toolCallId": call_id, "kind": kind, "title": title, "status": status}


def _said_by_agent(page, root: str, fake, updates: list[dict], what: str) -> None:
    """Emit the agent's updates and wait for the page to show what they add to the feed."""
    for update in updates:
        fake.update(fake.process, update)
    wait_for(lambda: _in_feed(page, root, what), f"the feed to show {what}")


def _message(text: str) -> dict:
    """One `session/update` of a message chunk of the agent."""
    return {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}


def _fill_reply(page, root: str, text: str) -> str:
    """Fill the reply box of `root`'s drawer; answers its textarea's selector."""
    area = f"#{root}-reply .reply-text"
    wait_for(lambda: _js(page, f"!!document.querySelector({json.dumps(area)})"), "the reply box")
    page("fill", area, text)
    return area


def _click_send(page, root: str) -> None:
    """Scroll Send into view (a grown reply box can sit below the drawer's fold) and click it."""
    send = f"#{root}-reply .reply-send"
    page("scrollintoview", send)
    page("click", send)


def _scroll_feed_to_top(page, root: str) -> None:
    """Scroll the feed to its first entry and wait until its scroll event was processed."""
    box = f"#{root}-activity .feed-lines"
    _js(
        page,
        f"""(() => {{
          const box = document.querySelector({json.dumps(box)});
          window.avFeedScrolled = false;
          box.addEventListener("scroll", () => window.avFeedScrolled = true, {{once: true}});
          box.scrollTop = 0;
        }})()""",
    )
    wait_for(lambda: _js(page, "window.avFeedScrolled"), "the scroll up to land")


def test_the_feed_shows_messages_and_tools_live(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    # The turn the seed left mid-run is already in the feed the first task.json gave.
    wait_for(lambda: _in_feed(page, root, "running"), "the seeded entries to show")

    _said_by_agent(
        page,
        root,
        fake,
        [_call("t9", "Read the parser log", "in_progress"), _message("checking the parser output")],
        "checking the parser output",
    )
    assert _in_feed(page, root, "Read the parser log")
    wait_for(lambda: len(_lines(page, root, "tool")) == 2, "the feed's two tool lines")
    marked = _js(
        page,
        f"""(() => {{
          const lines = [...document.querySelectorAll('#{root}-activity .feed-line[data-kind="tool"]')];
          const line = lines.find((el) => el.textContent.includes("Read the parser log"));
          line.avKept = "marked";
          return line.querySelector(".feed-call").textContent;
        }})()""",
    )
    assert "in progress" in marked

    fake.update(fake.process, {"sessionUpdate": "tool_call_update", "toolCallId": "t9", "status": "completed"})
    wait_for(lambda: _in_feed(page, root, "completed"), "the call to end")
    kept = _js(
        page,
        f"""(() => {{
          const lines = [...document.querySelectorAll('#{root}-activity .feed-line[data-kind="tool"]')];
          const line = lines.find((el) => el.textContent.includes("Read the parser log"));
          return line.avKept + "|" + line.querySelector(".feed-call").textContent;
        }})()""",
    )
    # The same line's status turned completed in place: the element the test marked is that line.
    assert kept.startswith("marked") and "completed" in kept and len(_lines(page, root, "tool")) == 2
@pytest.mark.board_smoke
def test_send_keeps_focus_while_pending(board_at, seeded):
    """A pending Send is busy, not disabled: pressed by keyboard it keeps the focus it was pressed
    from, a second press sends nothing, and once the reply is through the field holds the focus."""
    seed = seeded()
    stopped = _view(seed, "stopped")
    fake = _fake(seed, stopped)
    # The restart a stopped task's reply makes holds the POST open until session/new is answered.
    fake.resume = False
    fake.load = False
    fake.hold_new = threading.Event()
    page, root = _open(board_at, stopped)
    send = f"#{root}-reply .reply-send"
    area = f"#{root}-reply .reply-text"
    _fill_reply(page, root, "go ahead with the trim")

    page("press", "Tab")  # from the field, real keys land the focus on Send
    wait_for(
        lambda: _js(page, f"document.activeElement === document.querySelector({json.dumps(send)})"),
        "Send to hold focus",
    )
    seen_before = len(fake.seen)
    page("press", "Enter")
    wait_for(
        lambda: any(method == "session/new" for method, _ in fake.seen[seen_before:]),
        "the first send to hold at session/new",
    )
    wait_for(
        lambda: _js(page, f"document.querySelector({json.dumps(send)}).ariaBusy") == "true",
        "Send to be busy",
    )
    assert _js(page, f"document.activeElement === document.querySelector({json.dumps(send)})"), "focus left Send"
    assert _js(page, f"document.querySelector({json.dumps(send)}).disabled") is False

    seen = len(fake.seen)
    page("press", "Enter")
    page("press", "Space")
    settled(page)
    assert fake.seen[seen:] == [], "a second press while the reply was out sent"

    fake.hold_new.set()
    wait_for(lambda: page("get", "value", area)["value"] == "", "the sent box to clear")
    wait_for(
        lambda: _js(page, f"document.activeElement === document.querySelector({json.dumps(area)})"),
        "the field to hold focus after the send",
    )
