"""The drawer's Activity feed and Reply box in a real Chrome driven by agent-browser: the feed lists
what the task's agent did, live and in place; the box under it sends text to that agent, keeps every
character it could not send, and says so in words.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
import re
import threading
import time

import pytest
from avlib import acp, views
from avlib.routes import board_events, board_repos
from browser_support import AGENT_BROWSER, wait_for

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


@pytest.fixture(autouse=True)
def _activity_feed():
    """The live half of the feed: agent entries reach the board page through the one activity
    listener, which `server.serve` sets to `board_events.activity` and the `listeners` fixture —
    `server.listen` alone — leaves unset. These tests wire it as serve does."""
    acp.listen(board_events.activity)
    yield
    acp.listen(None)


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _dispatch(page, action: dict) -> None:
    _js(page, f"window.__board.dispatch({json.dumps(action)})")


def _tasks() -> list[dict]:
    """Every task's view in board order, as the board's API answers it now."""
    return views.snapshot(board_repos.gather())["tasks"]


def _view(seed, state: str) -> dict:
    """The view of the seeded task in `state`."""
    bead = seed.task(state)
    return next(view for view in _tasks() if view["id"] == bead)


def _open(board_at, view: dict, part: str = "") -> tuple:
    """Open the board with `view`'s drawer through the address, at `part` when named;
    answers (page, the drawer's root id)."""
    page, _ = board_at(f"task={view['uid']}" + (f"&part={part}" if part else ""))
    root = f"drawer-{view['short']}"
    wait_for(lambda: _in_page(page, f"{root}-activity"), f"{root} to open")
    return page, root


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
        page, root, fake,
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


def test_reply_reaches_the_agent(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    text = "the parser tests look right"
    area = _fill_reply(page, root, text)

    page("press", "Meta+Enter")
    # The seed's WAIT turn holds its prompt until released; the reply's prompt is next in line, its
    # text after `comment:` in the message the thread sends (threads.outgoing).
    fake.release()
    wait_for(
        lambda: fake.prompts() and f"comment: {text}" in fake.prompts()[-1],
        "the agent to hear the reply",
    )
    assert page("get", "value", area)["value"] == ""
    wait_for(lambda: any(text in line for line in _lines(page, root, "you")), "the feed to show the reply as yours")


def test_the_feed_does_not_jump_while_reading(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    _said_by_agent(page, root, fake, [_call(f"x{i}", f"Check log {i}") for i in range(30)], "Check log 29")
    box = f"#{root}-activity .feed-lines"
    assert _js(page, f"document.querySelector({json.dumps(box)}).scrollHeight > "
                     f"document.querySelector({json.dumps(box)}).clientHeight"), "the feed overflows"

    _scroll_feed_to_top(page, root)
    fake.update(fake.process, _call("x99", "Check log 99"))
    wait_for(lambda: _js(page, "!!document.querySelector('.feed-new')"), "New activity to show")
    assert _js(page, f"document.querySelector({json.dumps(box)}).scrollTop") == 0


def test_new_activity_jumps_to_the_newest(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    _said_by_agent(page, root, fake, [_call(f"y{i}", f"Watch port {i}") for i in range(30)], "Watch port 29")
    box = f"#{root}-activity .feed-lines"
    _scroll_feed_to_top(page, root)
    fake.update(fake.process, _message("newest word"))
    wait_for(lambda: _js(page, "!!document.querySelector('.feed-new')"), "New activity to show")

    page("click", ".feed-new")
    bottomed = f"""(() => {{
      const box = document.querySelector({json.dumps(box)});
      return box.scrollTop + box.clientHeight >= box.scrollHeight - 2;
    }})()"""
    wait_for(lambda: _js(page, bottomed), "the feed to land on the newest entry")
    assert _in_feed(page, root, "newest word")
    assert not _js(page, "!!document.querySelector('.feed-new')")


def test_an_empty_feed_says_so(board_at, seeded):
    seed = seeded()
    ready = _view(seed, "ready")
    page, root = _open(board_at, ready)
    wait_for(
        lambda: "No activity yet" in (_js(page, f"document.querySelector('#{root}-activity .feed-empty')?.textContent") or ""),
        "the empty note",
    )
    empty = _js(page, f"document.querySelector('#{root}-activity .feed-empty').textContent")
    since = _js(page, f"document.querySelector('#{root}-activity .feed-since').textContent")
    assert "No activity yet" in empty
    assert "since the agent started on this server" in since


def test_a_tool_line_unfolds_on_a_press(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    title = "Read the whole parser log including every stack frame the last run printed to stderr"
    _said_by_agent(page, root, fake, [_call("z1", title)], title[:20])
    # The feed holds a shorter call of the seed's too: the long line is the one its title names.
    call = f"""[...document.querySelectorAll('#{root}-activity .feed-call')]
      .find((el) => el.textContent.includes({json.dumps(title)}))"""
    folded = _js(page, f"{call}.scrollWidth > {call}.clientWidth")
    assert folded, "the long title starts cut to one line"

    _js(page, f"{call}.click()")
    wait_for(lambda: _js(page, f"{call}.getAttribute('aria-expanded')") == "true", "the tool line to unfold")
    height = _js(page, f"{call}.getBoundingClientRect().height")
    assert title in _js(page, f"{call}.textContent") and height > 20

    _js(page, f"{call}.click()")
    wait_for(lambda: _js(page, f"{call}.getAttribute('aria-expanded')") != "true", "the tool line to fold again")


def test_agent_text_never_runs(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    payload = '<img src="missing" onerror="window.avRan = true">'
    fake.update(fake.process, _message(payload))
    wait_for(lambda: _in_feed(page, root, 'src="missing"'), "the message to show as text")
    assert _js(page, "window.avRan === undefined")
    assert not _js(page, f"!!document.querySelector('#{root}-activity img')")


def test_an_entry_heard_twice_shows_once(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    # task.json carried the tool call the turn left mid-run.
    wait_for(lambda: len(_lines(page, root, "tool")) == 1, "the seeded tool line")
    assert _in_feed(page, root, "Run the tests again")

    fake.update(fake.process, {"sessionUpdate": "tool_call_update", "toolCallId": "t1", "title": "Run the tests a third time"})
    wait_for(lambda: _in_feed(page, root, "Run the tests a third time"), "the update to land in place")
    assert len(_lines(page, root, "tool")) == 1


def test_enter_adds_a_line_and_send_sends(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    before = len(fake.prompts())
    area = _fill_reply(page, root, "first line")
    page("press", "Enter")
    page("keyboard", "type", "second line")

    assert page("get", "value", area)["value"] == "first line\nsecond line"
    assert len(fake.prompts()) == before, "a plain Enter sent nothing"
    page("click", f"#{root}-reply .reply-send")
    fake.release()  # the held turn ends; the reply's prompt is next in line
    # A second line goes deeper than `comment:`: a page's own lines never read as a request's.
    wait_for(
        lambda: fake.prompts()
        and "comment: first line" in fake.prompts()[-1]
        and "    second line" in fake.prompts()[-1],
        "the reply to reach the agent",
    )


def test_a_double_send_sends_once(board_at, seeded):
    seed = seeded()
    stopped = _view(seed, "stopped")
    fake = _fake(seed, stopped)
    # The restart a stopped task's reply makes holds the POST open until session/new is answered.
    fake.resume = False
    fake.load = False
    fake.hold_new = threading.Event()
    page, root = _open(board_at, stopped)
    text = "go ahead with the trim"
    _fill_reply(page, root, text)
    send = f"#{root}-reply .reply-send"
    # The seed's own start already spoke session/new; the reply's restart is the next one.
    seen_before = len(fake.seen)

    page("click", send)
    wait_for(
        lambda: [method for method, _ in fake.seen[seen_before:] if method == "session/new"],
        "the send to hold at session/new",
    )
    busy = _js(page, f"document.querySelector({json.dumps(send)}).textContent + '|' + document.querySelector({json.dumps(send)}).ariaBusy")
    assert "Sending" in busy or "true" in busy
    # A second send while the first is out: Send is busy, not disabled (a disabled button drops the
    # keyboard's focus), so the keys and the press are what could still send — and both are ignored.
    assert _js(page, f"document.querySelector({json.dumps(send)}).disabled") is False
    page("focus", f"#{root}-reply .reply-text")
    page("press", "Meta+Enter")
    page("click", send)
    fake.hold_new.set()
    wait_for(
        lambda: any(f"comment: {text}" in said for said in fake.prompts()),
        "the reply to reach the agent",
    )
    assert [said for said in fake.prompts() if f"comment: {text}" in said] == fake.prompts()[-1:]


def test_an_empty_reply_is_not_sent(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    before = len(fake.prompts())
    send = f"#{root}-reply .reply-send"
    wait_for(lambda: _js(page, f"document.querySelector({json.dumps(send)})?.disabled === true"), "Send to start off")

    area = _fill_reply(page, root, "   ")
    assert _js(page, f"document.querySelector({json.dumps(send)}).disabled") is True
    page("press", "Meta+Enter")
    time.sleep(0.3)
    assert len(fake.prompts()) == before
    assert page("get", "value", area)["value"] == "   "


def test_a_reply_waits_for_an_ime(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    before = len(fake.prompts())
    area = _fill_reply(page, root, "half composed")
    _js(
        page,
        f"""document.querySelector({json.dumps(area)}).dispatchEvent(
          new KeyboardEvent("keydown", {{key: "Enter", metaKey: true, isComposing: true, bubbles: true, cancelable: true}}))""",
    )
    time.sleep(0.3)
    assert len(fake.prompts()) == before
    assert page("get", "value", area)["value"] == "half composed"


def test_the_reply_box_grows_and_shrinks(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    page("set", "viewport", "1280", "900")
    working = _view(seed, "working")
    _dispatch(page, {"type": "openDrawer", "uid": working["uid"]})
    root = f"drawer-{working['short']}"
    wait_for(lambda: _in_page(page, f"{root}-reply"), f"{root} to open")
    area = f"#{root}-reply .reply-text"
    first = _js(page, f"document.querySelector({json.dumps(area)}).clientHeight")

    page("fill", area, "\n".join(f"line {i} of thirty" for i in range(30)))
    grown = f"""(() => {{
      const box = document.querySelector({json.dumps(area)});
      const drawer = box.closest('.board-drawer');
      return [box.clientHeight, drawer.clientHeight, box.scrollHeight];
    }})()"""
    wait_for(lambda: abs(_js(page, grown)[0] - _js(page, grown)[1] * 0.4) <= 2, "the box to grow to 40% of the drawer")
    height, drawer, scrolled = _js(page, grown)
    assert scrolled > height, "the text scrolls inside the box"

    page("click", f"#{root}-reply .reply-send")
    _fake(seed, working).release()  # the held turn ends; the reply's prompt is next in line
    wait_for(lambda: page("get", "value", area)["value"] == "", "the sent box to clear")
    wait_for(
        lambda: abs(_js(page, f"document.querySelector({json.dumps(area)}).clientHeight") - first) <= 2,
        "the box to shrink back",
    )
    fake = _fake(seed, working)
    assert fake.prompts() and "line 0 of thirty" in fake.prompts()[-1]


def test_a_reply_over_the_cap_says_so(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    page, root = _open(board_at, working)
    text = "x" * 10_005
    area = _fill_reply(page, root, text)
    over = f"#{root}-reply .reply-over"
    wait_for(lambda: _js(page, f"!!document.querySelector({json.dumps(over)})"), "the over-cap note")
    said = _js(page, f"document.querySelector({json.dumps(over)}).textContent")
    assert "5" in said and "10,000" in said
    assert _js(page, f"document.querySelector('#{root}-reply .reply-send').disabled") is True
    # Nothing was dropped without a word: every typed character is still there.
    assert len(page("get", "value", area)["value"]) == 10_005


def test_a_reply_draft_survives_closing_the_drawer(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    page, root = _open(board_at, working)
    area = _fill_reply(page, root, "a draft to keep")
    _dispatch(page, {"type": "closeDrawer"})
    wait_for(lambda: not _in_page(page, root), "the drawer to close")
    _dispatch(page, {"type": "openDrawer", "uid": working["uid"]})
    wait_for(lambda: _in_page(page, f"{root}-reply"), "the drawer to open again")
    assert page("get", "value", area)["value"] == "a draft to keep"


def test_a_pending_reply_survives_reopening_the_drawer(board_at, seeded):
    seed = seeded()
    stopped = _view(seed, "stopped")
    fake = _fake(seed, stopped)
    fake.resume = False
    fake.load = False
    fake.hold_new = threading.Event()
    page, root = _open(board_at, stopped)
    send = f"#{root}-reply .reply-send"
    area = _fill_reply(page, root, "send this once")
    try:
        page("click", send)
        wait_for(lambda: page("get", "attr", send, "aria-busy")["value"] == "true", "the reply to be pending")
        _dispatch(page, {"type": "closeDrawer"})
        wait_for(lambda: not _in_page(page, root), "the drawer to close")
        _dispatch(page, {"type": "openDrawer", "uid": stopped["uid"]})
        wait_for(lambda: _in_page(page, f"{root}-reply"), "the drawer to reopen")
        assert page("get", "attr", send, "aria-busy")["value"] == "true"
        page("click", send)
    finally:
        fake.hold_new.set()
    wait_for(lambda: page("get", "value", area)["value"] == "", "the submitted text to clear")
    assert sum("send this once" in prompt for prompt in fake.prompts()) == 1


def test_an_unreachable_server_keeps_the_reply(board_at, seeded, listeners):
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    text = "try this while you are away"
    area = _fill_reply(page, root, text)
    _, stop = listeners
    stop()
    try:
        page("click", f"#{root}-reply .reply-send")
        wait_for(lambda: _js(page, f"!!document.querySelector('#{root}-reply .reply-said')"), "the send to be refused")
        said = _js(page, f"document.querySelector('#{root}-reply .reply-said').textContent")
        assert "not answer" in said or "reached" in said or "could not" in said
        assert page("get", "value", area)["value"] == text
        assert _js(page, f"document.querySelector('#{root}-reply .reply-send').disabled") is False
    finally:
        listeners[0]()
    # Pressed again on a server that answers, the kept text goes — after the seed's held turn ends.
    page("click", f"#{root}-reply .reply-send")
    fake.release()
    wait_for(
        lambda: any(f"comment: {text}" in said for said in fake.prompts()),
        "the reply to reach the agent once the server is back",
    )


def test_a_refused_reply_keeps_the_text(board_at, seeded):
    seed = seeded()
    stopped = _view(seed, "stopped")
    fake = _fake(seed, stopped)
    # The restart a stopped task's reply makes fails: the server answers {done: false, said}.
    fake.resume = False
    fake.load = False
    fake.needs_login = True
    page, root = _open(board_at, stopped)
    text = "carry on from where you stopped"
    _fill_reply(page, root, text)

    page("click", f"#{root}-reply .reply-send")
    wait_for(lambda: _js(page, f"!!document.querySelector('#{root}-reply .reply-said')"), "the refusal to show")
    said = _js(page, f"document.querySelector('#{root}-reply .reply-said').textContent")
    assert said and "Nothing sent" in said
    area = f"#{root}-reply .reply-text"
    assert page("get", "value", area)["value"] == text


def test_reply_is_disabled_where_the_state_offers_none(board_at, seeded):
    seed = seeded()
    done = _view(seed, "done")
    assert not any(action["verb"] == "reply" for action in done["actions"])
    page, root = _open(board_at, done)
    wait_for(lambda: _js(page, f"document.querySelector('#{root}-reply .reply-text')?.readOnly === true"),
             "the reply box to be off")
    assert _js(page, f"document.querySelector('#{root}-reply .reply-text').getAttribute('aria-disabled')") == "true"
    assert _js(page, f"document.querySelector('#{root}-reply .reply-send').disabled") is True

    page("hover", f"#{root}-reply .reply-off-area")
    tip = wait_for(lambda: _js(page, "document.querySelector('.tool-tip')?.textContent"), "the reason's tip")
    assert "Done" in tip and "reply" in tip.lower()


def test_opening_at_reply_focuses_the_box(board_at, seeded):
    seed = seeded()
    working = _view(seed, "working")
    page, _ = board_at(f"task={working['uid']}&part=reply")
    area = f"#drawer-{working['short']}-reply .reply-text"
    wait_for(lambda: _js(page, f"document.activeElement === document.querySelector({json.dumps(area)})"),
             "the reply box to hold focus")


def test_the_feed_offers_and_follows_past_two_hundred(board_at, seeded):
    """The store keeps the last two hundred live entries of a task, so the count stops changing
    there; the feed still offers "New activity" to an owner reading above the newest, and still
    follows it while the owner reads at the bottom."""
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    wait_for(lambda: _in_feed(page, root, "running"), "the seeded entries")
    box = f"#{root}-activity .feed-lines"
    _said_by_agent(page, root, fake, [_call(f"c{i}", f"Check log {i}") for i in range(205)], "Check log 204")

    _scroll_feed_to_top(page, root)
    fake.update(fake.process, _call("late1", "A late call"))
    wait_for(lambda: _in_feed(page, root, "A late call"), "the late call")
    wait_for(lambda: _js(page, "!!document.querySelector('.feed-new')"), "New activity past the cap")
    assert _js(page, f"document.querySelector({json.dumps(box)}).scrollTop") == 0

    page("click", ".feed-new")
    bottomed = f"""(() => {{
      const box = document.querySelector({json.dumps(box)});
      return box.scrollTop + box.clientHeight >= box.scrollHeight - 2;
    }})()"""
    wait_for(lambda: _js(page, bottomed), "the feed to land on the newest entry")
    fake.update(fake.process, _call("late2", "One more at the bottom"))
    wait_for(lambda: _in_feed(page, root, "One more at the bottom"), "the next entry")
    wait_for(lambda: _js(page, bottomed), "the feed to follow the newest entry")
    assert not _js(page, "!!document.querySelector('.feed-new')")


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
    # The seed's own start already spoke session/new; the reply's restart is the next one.
    before = len(fake.seen)
    page("press", "Enter")
    wait_for(
        lambda: _js(page, f"document.querySelector({json.dumps(send)}).ariaBusy") == "true",
        "Send to be busy",
    )
    assert _js(page, f"document.activeElement === document.querySelector({json.dumps(send)})"), "focus left Send"
    assert _js(page, f"document.querySelector({json.dumps(send)}).disabled") is False
    # Send is busy as soon as it is pressed, before the restart reaches the agent: what the first send
    # says arrives until its session/new, which is held. Only past that is a message a second send's.
    wait_for(
        lambda: [method for method, _ in fake.seen[before:] if method == "session/new"],
        "the send to hold at session/new",
    )

    seen = len(fake.seen)
    page("press", "Enter")
    page("press", "Space")
    time.sleep(0.4)
    assert fake.seen[seen:] == [], "a second press while the reply was out sent"

    fake.hold_new.set()
    wait_for(lambda: page("get", "value", area)["value"] == "", "the sent box to clear")
    wait_for(
        lambda: _js(page, f"document.activeElement === document.querySelector({json.dumps(area)})"),
        "the field to hold focus after the send",
    )


def test_new_activity_leaves_focus_in_the_feed(board_at, seeded):
    """"New activity" pressed by keyboard jumps the feed to the newest entry and lands the focus in
    the feed, never on the page."""
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    _said_by_agent(page, root, fake, [_call(f"y{i}", f"Watch port {i}") for i in range(30)], "Watch port 29")
    box = f"#{root}-activity .feed-lines"
    _scroll_feed_to_top(page, root)
    fake.update(fake.process, _message("newest word"))
    wait_for(lambda: _js(page, "!!document.querySelector('.feed-new')"), "New activity to show")

    page("focus", ".feed-new")
    page("press", "Enter")
    wait_for(lambda: not _js(page, "!!document.querySelector('.feed-new')"), "the button to go")
    wait_for(
        lambda: _js(
            page,
            f"document.activeElement !== document.body "
            f"&& document.querySelector({json.dumps(box)}).contains(document.activeElement)",
        ),
        "the focus to land in the feed",
    )
    assert _in_feed(page, root, "newest word")


def test_the_reply_is_a_form_of_shared_controls(board_at, seeded):
    """The reply is a `form` whose field is `.av-field` and whose Send is `.av-button` in the primary
    variant; the page's policy allows no inline handler, so the form's own submit reaches the box's
    script — a `requestSubmit` sends like a press."""
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    area = f"#{root}-reply .reply-text"
    send = f"#{root}-reply .reply-send"
    wait_for(lambda: _js(page, f"!!document.querySelector({json.dumps(area)})"), "the reply box")
    shape = _js(
        page,
        f"""(() => {{ const t = document.querySelector({json.dumps(area)});
          const b = document.querySelector({json.dumps(send)});
          return {{form: !!t.closest("form") && t.closest("form") === b.closest("form"),
                   field: t.classList.contains("av-field"), button: b.classList.contains("av-button"),
                   variant: b.dataset.variant ?? null, type: b.type}}; }})()""",
    )
    assert shape == {"form": True, "field": True, "button": True, "variant": "primary", "type": "submit"}

    _fill_reply(page, root, "sent by the form")
    _js(page, f"document.querySelector({json.dumps(area)}).closest('form').requestSubmit()")
    fake.release()  # the held turn ends; the reply's prompt is next in line
    wait_for(
        lambda: any("comment: sent by the form" in said for said in fake.prompts()),
        "the form's submit to send the reply",
    )


def test_a_key_code_229_sends_nothing(board_at, seeded):
    """An input method can report a composing key as code 229 with `isComposing` unset: it sends
    nothing either."""
    seed = seeded()
    working = _view(seed, "working")
    fake = _fake(seed, working)
    page, root = _open(board_at, working)
    before = len(fake.prompts())
    area = _fill_reply(page, root, "half composed")
    _js(
        page,
        f"""document.querySelector({json.dumps(area)}).dispatchEvent(
          new KeyboardEvent("keydown", {{key: "Enter", keyCode: 229, which: 229, metaKey: true, bubbles: true, cancelable: true}}))""",
    )
    time.sleep(0.3)
    assert len(fake.prompts()) == before
    assert page("get", "value", area)["value"] == "half composed"


def _rgb(colour: str) -> tuple[int, int, int]:
    """A computed style's `rgb(...)` as (r, g, b)."""
    found = re.fullmatch(r"rgb\((\d+), (\d+), (\d+)\)", colour)
    assert found is not None, colour
    red, green, blue = found.groups()
    return (int(red), int(green), int(blue))


def _colour(page, script: str) -> tuple[int, int, int]:
    """The `rgb(...)` the computed-style read answers, as (r, g, b)."""
    return _rgb(str(_js(page, script)))


def _contrast(fg: tuple[int, int, int], bg: tuple[int, int, int]) -> float:
    """The WCAG contrast ratio of two colours."""

    def lum(rgb) -> float:
        channels = [c / 255 for c in rgb]
        channels = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    lighter, darker = sorted((lum(fg), lum(bg)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def test_the_placeholder_reads_and_the_off_reason_is_tied(board_at, seeded):
    """The field's placeholder meets 4.5:1 in both themes from a declared token, and a box that
    cannot send says why in words the field's `aria-describedby` names and the owner can see."""
    seed = seeded()
    working = _view(seed, "working")
    page, root = _open(board_at, working)
    area = f"#{root}-reply .reply-text"
    wait_for(lambda: _js(page, f"!!document.querySelector({json.dumps(area)})"), "the reply box")
    low = []
    for theme in ("dark", "light"):
        page("set", "media", theme)
        ink = _colour(page, f"getComputedStyle(document.querySelector({json.dumps(area)}), '::placeholder').color")
        ground = _colour(page, f"getComputedStyle(document.querySelector({json.dumps(area)})).backgroundColor")
        if _contrast(ink, ground) < 4.5:
            low.append(f"{theme} {_contrast(ink, ground):.2f}")
    assert low == [], low

    done = _view(seed, "done")
    _dispatch(page, {"type": "openDrawer", "uid": done["uid"]})
    root = f"drawer-{done['short']}"
    wait_for(
        lambda: _js(page, f"document.querySelector('#{root}-reply .reply-text')?.readOnly === true"),
        "the box to be off",
    )
    tied = _js(page, f"document.querySelector('#{root}-reply .reply-text').getAttribute('aria-describedby')")
    assert tied, "the field names no words for why it cannot send"
    why = _js(
        page,
        f"""{json.dumps(tied)}.split(/\\s+/).map((id) => {{
          const el = document.getElementById(id);
          return el && el.getClientRects().length ? el.textContent : ""; }}).join(" ")""",
    )
    assert "Done" in why and "reply" in why.lower(), (tied, why)


def test_a_reply_out_finishes_for_its_own_task(board_at, seeded):
    """A reply still out when the owner steps to another task lands for the task it was sent to:
    that task's field is cleared of the sent text, and no draft is left on the task stepped to."""
    seed = seeded()
    stopped = _view(seed, "stopped")
    fake = _fake(seed, stopped)
    # The restart a stopped task's reply makes holds the POST open until session/new is answered.
    fake.resume = False
    fake.load = False
    fake.hold_new = threading.Event()
    page, root = _open(board_at, stopped)
    area = f"#{root}-reply .reply-text"
    _fill_reply(page, root, "finish while I look away")
    page("click", f"#{root}-reply .reply-send")
    wait_for(
        lambda: _js(page, f"document.querySelector('#{root}-reply .reply-send').ariaBusy") == "true",
        "the send to be out",
    )

    other = _view(seed, "working")
    _dispatch(page, {"type": "openDrawer", "uid": other["uid"]})
    new_root = f"drawer-{other['short']}"
    wait_for(lambda: _in_page(page, f"{new_root}-reply"), "the other task's drawer")
    new_area = f"#{new_root}-reply .reply-text"

    fake.hold_new.set()
    wait_for(
        lambda: any("comment: finish while I look away" in said for said in fake.prompts()),
        "the reply to reach the first task's agent",
    )
    assert page("get", "value", new_area)["value"] == "", "a draft was left on the task stepped to"

    _dispatch(page, {"type": "openDrawer", "uid": stopped["uid"]})
    wait_for(lambda: _in_page(page, f"{root}-reply"), "the first task's drawer again")
    # The answer lands a breath after the prompt is seen; the sent text is no draft to come back to.
    wait_for(
        lambda: page("get", "value", area)["value"] == "",
        "the sent task's field to be cleared",
        seconds=5,
    )
