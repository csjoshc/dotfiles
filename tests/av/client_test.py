"""The client's plain functions, run by a real node: a short driver imports the file the page
loads, calls the function with the arguments the test passes and prints what it returned."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

CAPTURE = Path(__file__).resolve().parents[2] / "av/client/capture.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="missing: node")

DRIVER = """
import * as capture from %s
const [name, calls] = JSON.parse(process.argv[2])
console.log(JSON.stringify(calls.map((args) => capture[name](...args) ?? null)))
"""
# The caps a page carries for a comment today.
CAPS = {"selection": 500, "prefix": 60, "suffix": 60}


@pytest.fixture(scope="module")
def answers(tmp_path_factory):
    """answers(name, calls) -> what the function of that name returns for each call's arguments, in one node
    process; None for a call it returns nothing for."""
    assert NODE
    driver = tmp_path_factory.mktemp("client") / "driver.mjs"
    driver.write_text(DRIVER % json.dumps(str(CAPTURE)))

    def run(name, calls):
        done = subprocess.run([NODE, str(driver), json.dumps([name, calls])], capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    return run


@pytest.fixture(scope="module")
def cut(answers):
    """cut(text, start, end, caps) -> the passage cutPassage returns for them."""
    return lambda *args: answers("cutPassage", [args])[0]


def test_a_passage_is_cut_with_its_context(cut):
    # Each side is exactly as long as its cap and no two of its four-character groups are alike, so
    # a context that starts or stops one character off does not equal it.
    before = "".join(f"<{n:02}>" for n in range(15))
    after = "".join(f"[{n:02}]" for n in range(15))
    assert (len(before), len(after)) == (60, 60)
    lead, passage = "Text the context must leave out. ", "the passage itself"
    text = lead + before + passage + after + " More text it must leave out."
    start = len(lead + before)
    assert cut(text, start, start + len(passage), CAPS) == {"exact": passage, "prefix": before, "suffix": after}


def test_context_stops_at_the_ends_of_the_document(cut):
    # "words" has 8 characters before it and "final" has 7 after it: fewer than the cap. The text is
    # longer than the two caps together, so context read from the other end would not be empty.
    after_words = "".join(f"<{n:02}>" for n in range(15))
    before_final = "".join(f"[{n:02}]" for n in range(15))
    text = "Opening " + "words" + after_words + before_final + "final" + " close."
    end = len(text)
    assert cut(text, 8, 13, CAPS) == {"exact": "words", "prefix": "Opening ", "suffix": after_words}
    assert cut(text, end - 12, end - 7, CAPS) == {"exact": "final", "prefix": before_final, "suffix": " close."}
    # At the very edge there is nothing on that side.
    assert cut(text, 0, 7, CAPS)["prefix"] == ""
    assert cut(text, end - 6, end, CAPS)["suffix"] == ""


def test_a_passage_over_the_cap_is_cut_and_the_text_after_starts_at_its_end(cut):
    # Three different caps, so a cap applied to the wrong part gives a different length.
    caps = {"selection": 10, "prefix": 4, "suffix": 6}
    text = "aaaa bbbb cccc dddd eeee ffff gggg hhhh"
    # From the first b to the last f is 24 characters. Text after the cut would be "dddd e".
    assert cut(text, 5, 29, caps) == {"exact": "bbbb cccc ", "prefix": "aaa ", "suffix": " gggg "}


def test_a_repeated_passage_is_cut_at_its_own_offsets(cut):
    # red-first: exempt preservation; the cut has gone by offsets since it became a plain function. This pins
    # it while the offsets change where they come from: a cut that looked for the words would answer with
    # the first appearance's context.
    text = "First the marker is set. Later the marker is moved."
    second = text.rindex("marker")
    assert second > text.index("marker")
    assert cut(text, second, second + len("marker"), CAPS) == {
        "exact": "marker",
        "prefix": "First the marker is set. Later the ",
        "suffix": " is moved.",
    }


# What the bridge sends for a selection: the passage as cutPassage returns it.
PASSAGE = {"exact": "the passage", "prefix": "before ", "suffix": " after"}
SELECTED = {"type": "selected", "passage": PASSAGE}


def selected(**passage) -> dict:
    """A `selected` message whose passage differs from PASSAGE in the fields named; None leaves one out."""
    merged = {**PASSAGE, **passage}
    return {"type": "selected", "passage": {name: value for name, value in merged.items() if value is not None}}


def test_a_bridge_message_of_the_wrong_shape_or_over_a_cap_is_dropped(answers):
    at_the_caps = selected(exact="e" * 500, prefix="p" * 60, suffix="s" * 60)
    passed = {
        "ready": ({"type": "ready"}, {"type": "ready"}),
        "escape": ({"type": "escape"}, {"type": "escape"}),
        "selected": (SELECTED, SELECTED),
        "a passage and its context at their caps": (at_the_caps, at_the_caps),
        "a passage with nothing before or after it": (selected(prefix="", suffix=""), selected(prefix="", suffix="")),
        # Only the fields of the shape come through: a page cannot hand the shell anything else.
        "selected with more than its shape": (
            {**selected(html="<b>bold</b>"), "text": "a comment the page wrote", "send": True},
            SELECTED,
        ),
        "ready with more than its shape": ({"type": "ready", "passage": PASSAGE}, {"type": "ready"}),
    }
    dropped = {
        "an unknown type": {"type": "send"},
        # A type the bridge does not send: the shell takes no element yet.
        "a picked element": {"type": "picked", "target": {"selector": "#save", "tag": "button", "text": "Save"}},
        "the shell's own message": {"type": "init", "limits": {}, "mode": "interact"},
        "no type": {"passage": PASSAGE},
        "a type that is not a string": {"type": ["selected"], "passage": PASSAGE},
        "a message that is a string": "ready",
        "a message that is a list": ["ready"],
        "a message that is a number": 5,
        "no message": None,
        "no passage": {"type": "selected"},
        "a passage that is a string": {"type": "selected", "passage": "the passage"},
        "a passage that is a list": {"type": "selected", "passage": ["the passage", "before ", " after"]},
        "a passage that is null": {"type": "selected", "passage": None},
        "no exact": selected(exact=None),
        "no prefix": selected(prefix=None),
        "no suffix": selected(suffix=None),
        "an exact that is a number": selected(exact=5),
        "an exact that is a list": selected(exact=["the passage"]),
        # It has a length under the cap, and is no string.
        "an exact that is an object with a length": selected(exact={"length": 3}),
        "a prefix that is a number": selected(prefix=0),
        "a suffix that is an object": selected(suffix={"text": " after"}),
        "a passage of white space": selected(exact=" \n\t"),
        "an empty passage": selected(exact=""),
        "a passage over its cap": selected(exact="e" * 501),
        "a prefix over its cap": selected(prefix="p" * 61),
        "a suffix over its cap": selected(suffix="s" * 61),
    }
    sent = [message for message, _ in passed.values()] + list(dropped.values())
    checked = answers("bridgeMessage", [[message, CAPS] for message in sent])
    assert dict(zip(passed, checked, strict=False)) == {what: message for what, (_, message) in passed.items()}
    assert dict(zip(dropped, checked[len(passed) :], strict=True)) == dict.fromkeys(dropped)


def test_messages_to_the_frame_name_its_origin_and_hold_no_address_or_thread_content(answers):
    page_id = "5f0e9c2a7b1d4e6f8a3c0b9d"
    frame = f"http://{page_id}.localhost:7532"
    limits = {"text": 10_000, "requests": 50, "args": {"chat": {}, "comment": CAPS}}
    # Every message the shell builds for its frame. `init` is the only one so far.
    built = {"init": answers("initMessage", [[frame, limits]])[0]}
    for name, sent in built.items():
        # Posted to the frame's own origin, so never to "*": a frame that has gone elsewhere gets nothing.
        assert sent["origin"] == frame, name
        written = json.dumps(sent["message"])
        for held in ("://", "localhost", page_id, "/p/"):
            assert held not in written, (name, held)
    # What the bridge needs to cut a passage and nothing else: no address, no id, nothing of the thread.
    assert built["init"]["message"] == {"type": "init", "limits": limits, "mode": "interact"}
