"""One whole session of a riddle note, with a stand-in for the agent: the owner asks on the page in a real
Chrome, the bound session is sent the delivery, a scripted agent reads it as the riddle skill says and answers
by running the `av thought` command, and the answer shows on the page. No model runs: the stand-in's reading
of the delivery is a few patterns, and its answer is fixed."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from browser_support import until
from riddle_browser_support import AGENT_BROWSER, DRAWING, NOTE, wait_for

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

AV = Path(__file__).resolve().parents[3] / "av/av.py"
WORDS = "the inverted index answers a two-word query"


def av(*args):
    """The agent's own command, as a process, against the test's server."""
    return subprocess.run([sys.executable, str(AV), *args], capture_output=True, text=True, timeout=30)


def line_of(pattern, text):
    """What the one group of `pattern` holds in the delivery's line that matches it."""
    found = re.search(pattern, text, re.M)
    assert found, f"no line of the delivery matches {pattern}: {text}"
    return found.group(1)


def test_a_bound_agent_is_sent_the_call_and_answers_it_with_av_thought(built, av_server, show, page, inbox, tmp_path):
    note = tmp_path / "search.md"
    note.write_text(NOTE)
    session, received = inbox
    js = lambda expression: page("eval", expression)["result"]  # noqa: E731

    page("set", "viewport", "1280", "900")
    page("open", show(note, **session))
    until(page, '!!document.querySelector("#rd-root")', "the riddle layout", seconds=30)
    until(page, "riddlePage.store.get().agentConnected === true", "the page to know an agent is bound", seconds=30)
    assert "next turn" in js('document.querySelector("#rd-setup").innerText')

    # The owner selects a passage, asks, and sends.
    assert js(f"""(() => {{
      const walk = document.createTreeWalker(document.querySelector(".av-doc"), NodeFilter.SHOW_TEXT)
      for (let node = walk.nextNode(); node; node = walk.nextNode()) {{
        const at = node.data.indexOf({json.dumps(WORDS)})
        if (at < 0) continue
        const range = document.createRange()
        range.setStart(node, at)
        range.setEnd(node, at + {len(WORDS)})
        getSelection().removeAllRanges()
        getSelection().addRange(range)
        node.parentElement.dispatchEvent(new MouseEvent("mouseup", {{ bubbles: true }}))
        return true
      }}
      return false
    }})()""")
    until(page, 'document.querySelectorAll("#rd-menu [role=toolbar] button").length === 3', "the menu", seconds=30)
    page("click", "#rd-menu [role=toolbar] button:nth-of-type(2)")  # Ask
    page("type", "#rd-field", "How does it answer two words at once?")
    page("click", '#rd-bar button[data-variant="primary"]')
    until(
        page,
        'document.querySelector(".rd-card")?.innerText.includes("Waiting for riddle")',
        "the waiting card",
        seconds=30,
    )
    assert "riddle answers at its next turn" in js('document.querySelector("#rd-bar").innerText')

    # The session is sent one delivery. The stand-in reads it as the skill says: the note line, the request's
    # id and call as data, the passage, and the owner's words after `comment:`.
    delivered = wait_for(received, "the delivery to reach the session")
    assert len(delivered) == 1
    text = delivered[0]
    assert "This is a riddle note: answer with the riddle skill, through av thought." in text.splitlines()[2]
    request = line_of(r"^Request ([0-9a-f]{24}): a riddle call$", text)
    assert re.search(r'^  call: "ask"$', text, re.M)
    assert WORDS in line_of(r"^  passage: (.*)$", text)
    assert re.search(r"^  comment: How does it answer two words at once\?$", text, re.M)

    # The agent resumes as the skill says, then answers with one command that names the request.
    shown = av("thought", "show", str(note))
    assert shown.returncode == 0 and json.loads(shown.stdout)["thoughts"][0]["waiting"] is True
    answer, drawing = tmp_path / "answer.json", tmp_path / "index.svg"
    answer.write_text(json.dumps({"text": "It looks each word up, then keeps the notes on both lists."}))
    drawing.write_text(DRAWING)
    said = av("thought", "say", str(note), str(answer), "--svg", str(drawing), "--request", request)
    assert (said.returncode, said.stdout.strip()) == (0, "stored in thought 1"), said.stdout + said.stderr

    # The page shows the answer and the drawing with no reload, and nothing waits. The drawing is
    # read in the thread pane the cell opens, not in the collapsed cell.
    until(
        page,
        'document.querySelector(".rd-card .rd-last").textContent.includes("keeps the notes on both lists")',
        "the answer on the page",
        seconds=30,
    )
    card = js('document.querySelector(".rd-card").textContent')
    assert "Waiting for riddle" not in card
    js('document.querySelector(".rd-card .rd-cell-open").click()')
    until(
        page,
        '[...document.querySelectorAll("#rd-thread-pane img")].some((img) => img.naturalWidth > 0)',
        "the drawing",
        seconds=30,
    )
    assert "Each word has a list of notes." in js('document.querySelector("#rd-thread-pane").innerText')
    stored = json.loads(note.with_name("search.md.riddle.json").read_text())["thoughts"][0]["messages"]
    assert [(m["by"], m.get("agent"), bool(m.get("waiting"))) for m in stored] == [("you", None, False), ("riddle", "claude", False)]

    # Sent again by a forgetful agent, it is stored once; nothing more is delivered, and the request is closed.
    again = av("thought", "say", str(note), str(answer), "--request", request)
    assert (again.returncode, again.stdout.strip()) == (0, "already stored")
    pending = av("message", "pending", str(note))
    assert pending.returncode == 0 and request not in pending.stdout
    assert received() == []
