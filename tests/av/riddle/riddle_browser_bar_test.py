"""The message bar of a riddle note's page in a real Chrome: the one field, the drafts that wait and
Send. The other views are not drawn here, so what they would do is sent to the page's store, and what
a turn filed is read from the note's thoughts file."""

import json
import urllib.request

import pytest
from journey_support import held as sent_said
from riddle_browser_support import AGENT_BROWSER, NOTE

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

FIELD = "#rd-field"
ADD = "#rd-bar .rd-bar-add"
SEND = '#rd-bar [data-variant="primary"]'
UNTARGET = '#rd-bar [aria-label="Back to the whole note"]'
ROWS = '#rd-bar ul[aria-label="Drafts"] li'
GONE = f"{ROWS}[data-gone]"
BUTTONS = "#rd-bar button"

QUOTE = "p50 latency dropped from 180 ms to 120 ms"
LINE = next(number for number, line in enumerate(NOTE.splitlines(), 1) if QUOTE in line)
PASSAGE = {"kind": "passage", "quote": QUOTE, "prefix": "", "suffix": "", "lines": str(LINE)}
# A draft as a card's Reply would make it, to a thought the note does not hold.
TO_NO_THOUGHT = {"id": "0123456789abcdef01234567", "call": "reply", "text": "And then?", "thought": 99}
# av's sentences, word for word as words.js makes them. No agent has a test's note open.
UNANSWERED = "No answer came. Your drafts are kept: send again, and nothing is filed twice."

RIDDLE_SPOKE = 'riddlePage.store.get().thoughts.some((thought) => thought.messages.some((said) => said.by === "riddle"))'
# The page's requests go through window.fetch as it is when they are made, so a test can stand in it.
# Each turn posted is noted by the ids of its calls.
NOTE_TURNS = """(() => {
  const real = window.realFetch ?? window.fetch;
  window.realFetch = real;
  window.turns = [];
  window.fetch = (address, sent) => {
    if (String(address).endsWith("/turn")) window.turns.push(JSON.parse(sent.body).calls.map((call) => call.id));
    return real(address, sent);
  };
  return true;
})()"""
NO_ANSWER = '(window.fetch = () => Promise.reject(new TypeError("down")), true)'
# The turn reaches the server, and its answer reaches the page only when the test calls `release`.
HOLD_ANSWER = """(() => {
  const real = window.fetch;
  window.fetch = (address, sent) => {
    const asked = real(address, sent);
    return String(address).endsWith("/turn") ? new Promise((go) => { window.release = () => go(asked); }) : asked;
  };
  return true;
})()"""
HEAR_KEYS = '(window.heard = [], document.addEventListener("keydown", (event) => window.heard.push(event.key)), true)'
# How many of the field's lines show at once, by the height its text takes and the height it has.
LINES_SHOWN = """(() => {
  const field = document.querySelector("#rd-field");
  const style = getComputedStyle(field);
  const padding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
  const line = (field.scrollHeight - padding) / field.value.split("\\n").length;
  return (field.clientHeight - padding) / line;
})()"""
# The page goes away inside the pause that follows a key: what the storage holds of the field then.
KEPT_AS_THE_PAGE_GOES = """(() => {
  const field = document.querySelector("#rd-field");
  field.value = "Typed late";
  field.dispatchEvent(new Event("input", { bubbles: true }));
  window.dispatchEvent(new Event("pagehide"));
  return JSON.parse(localStorage.getItem(riddlePage.key)).text;
})()"""
# The bar's layout at the window's width, with the page scrolled to its end: the parts of the bar
# that reach past the window, whether the page is wider than it, whether the root was told the bar's
# height, whether the note's last paragraph is clear of the bar, and where the chip is by the field.
LAID_OUT = """(() => {
  const bar = document.querySelector("#rd-bar");
  const box = bar.getBoundingClientRect();
  const root = getComputedStyle(document.documentElement);
  const past = (part) => { const at = part.getBoundingClientRect(); return at.left < -0.5 || at.right > innerWidth + 0.5; };
  scrollTo(0, document.documentElement.scrollHeight);
  const last = [...document.querySelectorAll(".av-doc p")].at(-1).getBoundingClientRect();
  const chip = document.querySelector(".rd-bar-chip").getBoundingClientRect();
  const field = document.querySelector("#rd-field").getBoundingClientRect();
  return {
    past: [...bar.querySelectorAll("*")].filter(past).map((part) => part.className),
    pageFits: document.documentElement.scrollWidth <= innerWidth,
    told: Math.abs(parseFloat(root.getPropertyValue("--rd-bar")) - box.height) < 1,
    padded: Math.abs(parseFloat(root.scrollPaddingBottom) - box.height) < 1,
    clear: last.bottom <= box.top,
    leavesTheNote: box.height < innerHeight / 2,
    chip: chip.bottom <= field.top ? "above" : chip.right <= field.left ? "beside" : "over",
  };
})()"""
SOUND = {"past": [], "pageFits": True, "told": True, "padded": True, "clear": True, "leavesTheNote": True}


def opened(riddle, width=1280, height=900):
    riddle.open(width, height)
    riddle.wait("riddlePage.store.get().setup !== null", "the note's thoughts to be read")


def held(riddle, name):
    """One value of the page's store."""
    return riddle.js(f"riddlePage.store.get().{name}")


def tell(riddle, action):
    """An action another view would send."""
    riddle.js(f"(riddlePage.store.send({json.dumps(action)}), true)")


def one(riddle, selector, read):
    """What `read`, an expression on `part`, answers for the element of a selector."""
    return riddle.js(f"((part) => {read})(document.querySelector({json.dumps(selector)}))")


def each(riddle, selector, read):
    """What `read`, an expression on `part`, answers for every element of a selector."""
    return riddle.js(f"[...document.querySelectorAll({json.dumps(selector)})].map((part) => {read})")


def add(riddle, text):
    riddle.page("fill", FIELD, text)
    riddle.page("click", ADD)


def typed(riddle):
    return one(riddle, FIELD, "part.value")


def listed(riddle):
    """What each draft's row says."""
    return each(riddle, ROWS, "part.firstChild.textContent")


def line(riddle, role):
    """The words of the bar's alert or status line, "" when it is not shown."""
    return "".join(each(riddle, f'#rd-bar [role="{role}"]', "part.textContent"))


def filed(riddle):
    """Every message the thoughts file holds, with the quote of its thought."""
    thoughts = riddle.stored()["thoughts"]
    return [{**said, "quote": thought["quote"]} for thought in thoughts for said in thought["messages"]]


def sent(riddle, count):
    """Waits for a turn's answer and checks the page says that many were filed."""
    said = sent_said(count)
    riddle.wait(f"riddlePage.store.get().status === {json.dumps(said)}", f"the turn of {count} to be answered")
    assert line(riddle, "status") == said
    assert held(riddle, "sending") is False


def focused(riddle):
    return riddle.js("document.activeElement.id")


def test_two_drafts_go_as_one_turn(riddle):
    opened(riddle)
    riddle.js(NOTE_TURNS)
    add(riddle, "Is the beta's traffic like production's?")
    assert typed(riddle) == ""
    add(riddle, "Who decides on Friday?")
    assert listed(riddle) == ["Chat Is the beta's traffic like production's?", "Chat Who decides on Friday?"]
    assert one(riddle, SEND, "part.textContent") == "Send 2"
    ids = held(riddle, "drafts.map((draft) => draft.id)")

    riddle.page("click", SEND)
    sent(riddle, 2)
    assert riddle.js("window.turns") == [ids]
    waiting = [(said["by"], said["waiting"], said["request"]) for said in filed(riddle)]
    assert waiting == [("you", True, ids[0]), ("you", True, ids[1])]
    assert listed(riddle) == [] and held(riddle, "drafts") == []
    assert one(riddle, SEND, "part.textContent") == "Send"


def test_a_question_typed_on_a_passage_is_sent_without_add(riddle):
    opened(riddle)
    tell(riddle, {"type": "target", "target": PASSAGE})
    assert one(riddle, "#rd-bar-about", "part.textContent") == f"On: “{QUOTE}”"
    riddle.page("fill", FIELD, "Was that measured under load?")
    riddle.page("click", SEND)
    sent(riddle, 1)
    asked = [(said["quote"], said["by"], said["text"]) for said in filed(riddle)]
    assert asked == [(QUOTE, "you", "Was that measured under load?")]
    assert riddle.stored()["thoughts"][0]["lines"] == str(LINE)
    # The next message is on the whole note again.
    assert one(riddle, "#rd-bar-about", "part.textContent") == "On: the whole note"
    assert typed(riddle) == ""



def test_a_double_press_of_send_files_each_message_once(riddle):
    opened(riddle)
    riddle.js(NOTE_TURNS)
    add(riddle, "First")
    riddle.page("fill", FIELD, "Second")
    one(riddle, SEND, "(part.click(), part.click(), true)")
    sent(riddle, 2)
    assert len(riddle.js("window.turns")) == 1
    assert [said["text"] for said in filed(riddle)] == ["First", "Second"]



def test_a_draft_and_the_typed_text_survive_a_reload_and_a_send_clears_them(riddle):
    opened(riddle)
    add(riddle, "Kept as a draft")
    riddle.page("fill", FIELD, "Still being typed")
    kept = 'JSON.parse(localStorage.getItem(riddlePage.key) ?? "{}").text === "Still being typed"'
    riddle.wait(kept, "the typed text to be kept")

    riddle.page("reload")
    riddle.wait('!!document.querySelector("#rd-field")', "the bar to be drawn again")
    assert listed(riddle) == ["Chat Kept as a draft"]
    assert typed(riddle) == "Still being typed"
    assert riddle.js(KEPT_AS_THE_PAGE_GOES) == "Typed late"

    riddle.page("click", SEND)
    sent(riddle, 2)
    riddle.wait("localStorage.getItem(riddlePage.key) === null", "the storage to hold neither")
    assert [said["text"] for said in filed(riddle)] == ["Kept as a draft", "Typed late"]



def test_slash_goes_to_the_field_and_ctrl_enter_sends(riddle):
    opened(riddle)
    assert focused(riddle) != "rd-field"
    riddle.page("press", "/")
    assert focused(riddle) == "rd-field"
    assert typed(riddle) == ""
    # In the field it is a character like any other.
    riddle.page("keyboard", "type", "a/b")
    assert typed(riddle) == "a/b"
    riddle.page("press", "Control+Enter")
    sent(riddle, 1)
    assert [said["text"] for said in filed(riddle)] == ["a/b"]



def test_the_field_grows_to_five_lines_and_keeps_its_keys_and_its_target(riddle):
    opened(riddle)
    tell(riddle, {"type": "target", "target": PASSAGE})
    of_one_line = one(riddle, FIELD, "part.offsetHeight")
    riddle.page("focus", FIELD)
    riddle.js(HEAR_KEYS)
    riddle.page("keyboard", "type", "c")
    riddle.page("press", "Enter")
    riddle.page("keyboard", "type", "d")
    assert typed(riddle) == "c\nd"
    assert one(riddle, FIELD, "part.offsetHeight") > of_one_line
    riddle.page("press", "Escape")
    assert riddle.js("window.heard") == ["Escape"]

    # Neither Esc nor Add changes what the next message is about.
    assert held(riddle, "target.kind") == "passage"
    riddle.page("click", ADD)
    assert listed(riddle) == ["Ask c d"]
    assert held(riddle, "target.kind") == "passage"
    assert one(riddle, FIELD, "part.offsetHeight") == of_one_line and focused(riddle) == "rd-field"

    riddle.page("fill", FIELD, "\n".join(f"line {number}" for number in range(1, 13)))
    assert 4 <= riddle.js(LINES_SHOWN) <= 6

    riddle.page("click", UNTARGET)
    assert held(riddle, "target") == {"kind": "note"}
    assert each(riddle, UNTARGET, "part.tagName") == []
    assert focused(riddle) == "rd-field"



def test_a_refusal_keeps_the_drafts(riddle):
    opened(riddle)
    # The page holds a thought the note does not, so a reply to it passes the page and the server refuses it.
    thought: dict[str, object] = {"id": 99, "quote": None, "lines": "", "state": "open", "messages": [], "here": True, "waiting": False}
    tell(riddle, {"type": "thoughts", "thoughts": [thought], "rev": "another"})
    tell(riddle, {"type": "draft", "draft": TO_NO_THOUGHT, "limit": 50})
    assert listed(riddle) == ["Reply And then?"]
    riddle.page("click", SEND)
    riddle.wait('riddlePage.store.get().alert !== ""', "the refusal to be said")
    assert "99" in held(riddle, "alert")
    assert line(riddle, "alert") == held(riddle, "alert")
    assert held(riddle, "sending") is False
    assert listed(riddle) == ["Reply And then?"]
    assert filed(riddle) == []



def test_a_draft_whose_thought_is_gone_stays_out_of_the_turn(riddle):
    opened(riddle)
    riddle.js(NOTE_TURNS)
    tell(riddle, {"type": "draft", "draft": TO_NO_THOUGHT, "limit": 50})
    assert one(riddle, GONE, "[...part.children].map((said) => said.textContent)")[:2] == [
        "Reply And then?", "its thought is gone",
    ]
    assert one(riddle, f"{GONE} .rd-bar-text", "getComputedStyle(part).textDecorationLine") == "line-through"
    assert one(riddle, SEND, "part.textContent") == "Send"
    # Send has nothing to send, and says nothing.
    riddle.page("click", SEND)
    assert riddle.js("window.turns") == [] and held(riddle, "sending") is False

    add(riddle, "This one goes")
    riddle.page("click", SEND)
    sent(riddle, 1)
    assert [len(turn) for turn in riddle.js("window.turns")] == [1]
    assert [said["text"] for said in filed(riddle)] == ["This one goes"]
    assert listed(riddle) == ["Reply And then?"]
    riddle.page("click", f"{GONE} button[aria-label='Remove draft']")
    assert listed(riddle) == [] and focused(riddle) == "rd-field"



def test_no_answer_keeps_the_drafts_and_a_second_send_files_them_once(riddle):
    opened(riddle)
    riddle.js(NOTE_TURNS)
    add(riddle, "Will this arrive?")
    ids = held(riddle, "drafts.map((draft) => draft.id)")
    riddle.js(NO_ANSWER)
    riddle.page("click", SEND)
    riddle.wait('riddlePage.store.get().alert !== ""', "the page to say no answer came")
    assert line(riddle, "alert") == UNANSWERED
    assert listed(riddle) == ["Chat Will this arrive?"] and held(riddle, "sending") is False
    assert filed(riddle) == []

    riddle.js(NOTE_TURNS)
    riddle.page("click", SEND)
    sent(riddle, 1)
    assert riddle.js("window.turns") == [ids]
    assert [(said["text"], said["request"]) for said in filed(riddle)] == [("Will this arrive?", ids[0])]
    assert listed(riddle) == [] and line(riddle, "alert") == ""



def test_a_late_answer_keeps_what_came_after_it(riddle):
    opened(riddle)
    riddle.js(HOLD_ANSWER)
    add(riddle, "First")
    add(riddle, "Second")
    riddle.page("click", SEND)
    riddle.wait("typeof window.release === 'function'", "the turn to be posted")
    under_way = one(riddle, SEND, "[part.disabled, part.getAttribute('aria-busy'), part.textContent, getComputedStyle(part).cursor]")
    # Disabled, it keeps the pending button's cursor (pages.py).
    assert under_way == [True, "true", "Sending…", "progress"]

    # The field is the owner's while the turn is under way, and the agent may speak meanwhile.
    add(riddle, "Third, typed while the turn was out")
    assert riddle.say({"text": "The beta ran on a tenth of production's traffic."})["ok"] is True
    riddle.wait(RIDDLE_SPOKE, "the agent's thought to reach the page")

    riddle.js("(window.release(), true)")
    sent(riddle, 2)
    assert listed(riddle) == ["Chat Third, typed while the turn was out"]
    assert riddle.js(RIDDLE_SPOKE) is True
    assert focused(riddle) == "rd-field"
    assert [said["text"] for said in filed(riddle) if said["by"] == "you"] == ["First", "Second"]



def test_nothing_is_wider_than_the_window_or_under_the_bar(riddle):
    opened(riddle, 375, 800)
    for number in range(1, 7):
        add(riddle, f"Draft {number} with enough words in it to be longer than a narrow window is wide")
    tell(riddle, {"type": "target", "target": PASSAGE})
    riddle.page("fill", FIELD, "A question long enough to wrap onto a second line of the field, and then some more words")
    riddle.wait('document.documentElement.style.getPropertyValue("--rd-bar") !== ""', "the bar to be measured")

    assert riddle.js(LAID_OUT) == {**SOUND, "chip": "above"}
    # More drafts than three rows: the list scrolls, and the bar grows no taller for them.
    assert one(riddle, 'ul[aria-label="Drafts"]', "part.scrollHeight > part.clientHeight") is True

    riddle.page("set", "viewport", "1280", "900")
    riddle.wait("innerWidth === 1280", "the window to be wide")
    assert riddle.js(LAID_OUT) == {**SOUND, "chip": "beside"}



def test_the_bar_is_made_of_the_shared_controls(riddle):
    opened(riddle)
    add(riddle, "One draft")
    riddle.js(NO_ANSWER)
    riddle.page("click", SEND)
    riddle.wait('riddlePage.store.get().alert !== ""', "an alert to show beside the status")
    tell(riddle, {"type": "say", "status": "A status"})
    tell(riddle, {"type": "target", "target": PASSAGE})

    assert each(riddle, '#rd-bar [data-variant="primary"]', "[part.tagName, part.textContent]") == [["BUTTON", "Send 1"]]
    assert each(riddle, BUTTONS, "part.getAttribute('aria-label') ?? part.textContent") == [
        "Back to the whole note", "Add", "Send 1", "Remove draft",
    ]
    assert set(each(riddle, BUTTONS, "part.type === 'button' && part.classList.contains('av-button')")) == {True}
    sizes = each(riddle, BUTTONS, "[part.getBoundingClientRect().width, part.getBoundingClientRect().height]")
    assert all(width >= 24 and height >= 24 for width, height in sizes), sizes
    assert each(riddle, "#rd-bar textarea, #rd-bar input", "[part.id, part.className.split(' ')[0], part.ariaLabel]") == [
        ["rd-field", "av-field", "Message"],
    ]
    assert each(riddle, "#rd-bar .av-status", "[part.getAttribute('role'), part.textContent]") == [
        ["alert", UNANSWERED], ["status", "A status"],
    ]



def test_foreign_and_newer_offer_download_and_start_fresh(riddle):
    opened(riddle)
    # Something in the file before it is refused, and a draft that is the page's, not the file's.
    riddle.say({"text": "A thought filed before the file was refused."})
    add(riddle, "A draft that must survive")
    assert riddle.stored()["thoughts"]

    refused_seen: list[str] = []
    for kind, refused in (
        ("foreign", "{not json\n"),
        ("newer", json.dumps({"version": 2, "thoughts": []}) + "\n"),
    ):
        riddle.kept.write_text(refused)
        # The live path, as the page is open: the shell hands on a doc event whose thoughts could not
        # be read, with the refusal's kind. No reload. (The server's event is tested where it is made.)
        detail = {"thoughts": None, "said": f"{riddle.kept.name} could not be read", "kind": kind}
        riddle.js(f"document.dispatchEvent(new CustomEvent('av:doc', {{detail: {json.dumps(detail)}}})), true")
        riddle.wait(f'riddlePage.store.get().unreadKind === "{kind}"', f"the {kind} refusal to reach the open page")

        # The bar offers the refused file as a download, and it serves the file as it is.
        assert one(riddle, '#rd-bar a[download]', 'part.getAttribute("href")').endswith("/thoughts-file")
        with urllib.request.urlopen(f"{riddle.url.rstrip('/')}/thoughts-file", timeout=5) as answer:
            assert answer.read().decode() == refused
        # Start fresh sets the refused file aside, and the draft the page held is still there.
        riddle.js('([...document.querySelectorAll("#rd-bar button")].find((button) => button.textContent === "Start fresh")).click(), true')
        riddle.wait('riddlePage.store.get().unreadKind === ""', "the fresh file to be taken")

        backups = list(riddle.note.parent.glob("*.riddle.json.*.backup"))
        # Every refused file is kept: two backups of one second are told apart by a suffix, and
        # neither start-fresh replaces the backup a refused file before it left.
        refused_seen.append(refused)
        assert sorted(one.read_text() for one in backups) == sorted(refused_seen)
        assert riddle.stored() == {"version": 1, "thoughts": []}
        assert listed(riddle) == ["Chat A draft that must survive"]


def test_a_draft_and_a_text_kept_over_avs_cap_do_not_come_back_whole(riddle):
    opened(riddle)
    # What an older page, or a hand, could have left in storage: a draft and a text one character over the cap.
    riddle.js("""(() => {
      const over = "x".repeat(riddlePage.limits.text + 1);
      const draft = (digit, text) => ({ id: digit.repeat(24), call: "chat", text });
      riddlePage.store.send({ type: "drafts", drafts: [draft("0", over), draft("1", "Kept")] });
      const field = document.querySelector("#rd-field");
      field.value = over;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      return true;
    })()""")
    riddle.wait('JSON.parse(localStorage.getItem(riddlePage.key) ?? "{}").text?.length === riddlePage.limits.text + 1', "the long text to be kept")

    riddle.page("reload")
    riddle.wait('!!document.querySelector("#rd-field") && !!window.riddlePage', "the bar to be drawn again")
    assert listed(riddle) == ["Chat Kept"]
    assert len(typed(riddle)) == riddle.js("riddlePage.limits.text")



def test_a_send_receipt_leaves_live_presence_to_the_thread(riddle):
    opened(riddle)
    riddle.js(HOLD_ANSWER)
    add(riddle, "Will this arrive?")
    riddle.page("click", SEND)
    riddle.wait('document.querySelectorAll(".rd-card").length === 1', "the filed turn to reach the page")
    riddle.js('document.dispatchEvent(new CustomEvent("av:thread", {detail: {agentConnected: true}}))')
    riddle.js("(window.release(), true)")
    riddle.wait("!riddlePage.store.get().sending", "the turn receipt")
    assert line(riddle, "status") == "Sent 1. riddle answers at its next turn."
    assert riddle.js('document.querySelector(".rd-setup-answers").textContent') == "Answers: at the agent's next turn"

