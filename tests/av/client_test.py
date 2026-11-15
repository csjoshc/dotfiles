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
import { cutPassage } from %s
console.log(JSON.stringify(cutPassage(...JSON.parse(process.argv[2]))))
"""
# The caps a page carries for a comment today.
CAPS = {"selection": 500, "prefix": 60, "suffix": 60}


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    """cut(text, start, end, caps) -> the passage cutPassage returns for them."""
    assert NODE
    driver = tmp_path_factory.mktemp("client") / "driver.mjs"
    driver.write_text(DRIVER % json.dumps(str(CAPTURE)))

    def run(*args):
        done = subprocess.run([NODE, str(driver), json.dumps(args)], capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    return run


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
