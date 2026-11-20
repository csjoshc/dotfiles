"""The shell's side of the seam in a real Chrome: after each draw of the doc it marks the doc's
root with the revision it drew and sends `av:doc`, carrying the `doc` event's payload as its
detail, to a client listening on `document`."""

import shutil

import pytest

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]

# What an agent leaves in the file in place of the doc's first paragraph.
REVISED = (
    "---\ntitle: plan\n---\n# Plan\n\nShip the `gamma` step first,\nthen the rest.\n\nThen review the **beta** step.\n"
)


def test_the_shell_tells_of_each_draw_and_marks_the_doc_with_its_revision(doc, agent_writes, wait_for_rev, page):
    # What each `av:doc` carried, with the revision and the text the doc showed when it fired.
    page("eval", """(() => {
      window.draws = []
      document.addEventListener("av:doc", (e) => {
        const root = document.querySelector(".av-doc")
        window.draws.push({ detail: e.detail, rev: root.dataset.rev, shown: root.textContent })
      })
      return true
    })()""")

    rev = agent_writes(REVISED)
    wait_for_rev(rev)

    [draw] = page("eval", "window.draws")["result"]
    # The doc showed the new text, marked with its revision, before the event was sent.
    assert draw["rev"] == rev
    assert "gamma" in draw["shown"]
    assert draw["detail"]["rev"] == rev
    assert draw["detail"]["text"] == REVISED
    assert page("get", "attr", ".av-doc", "data-rev")["value"] == rev
