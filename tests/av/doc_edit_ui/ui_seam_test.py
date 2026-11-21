"""The shell's side of the seam in a real Chrome: before each draw of the doc it sends
`av:beforedoc`, with what it is about to draw and a way to keep a node in the page through the
draw; after the draw it marks the doc's root with the revision it drew and sends `av:doc`, carrying
the `doc` event's payload as its detail, to a client listening on `document`."""

import shutil

import pytest
from browser_test import comment_mode, comment_on, wait_for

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


def test_the_shell_tells_a_draw_before_it_makes_it(doc, agent_writes, wait_for_rev, page):
    written = doc.read_text()
    # A comment drafted on the doc leaves a mark, so the first draw has a mark to redraw. Comment
    # is turned off again: while it is on, the element under the pointer is marked as well.
    comment_mode(page)
    comment_on(page, ".av-doc code", "which step?")
    comment_mode(page, on=False)
    wait_for(lambda: page("get", "count", ".av-marks .av-mark")["count"] == 1, "the draft's mark alone to show")
    # What each event of the seam carried and what the doc showed as it fired. The changes of a
    # draw are read from one observer, which gives them in the order they were made: the doc's
    # children, the revision on its root, the layer the marks are drawn in.
    page("eval", """(() => {
      const root = document.querySelector(".av-doc")
      const marks = document.querySelector(".av-marks")
      const changes = new MutationObserver(() => {})
      changes.observe(root, { childList: true, attributes: true, attributeFilter: ["data-rev"] })
      changes.observe(marks, { childList: true })
      const change = (record) => {
        if (record.target === marks) return "marks"
        if (record.type === "attributes") return "data-rev"
        return `html: ${record.removedNodes.length} out, ${record.addedNodes.length} in`
      }
      const shows = () => ({ rev: root.dataset.rev, text: root.textContent, nodes: root.childNodes.length })
      window.seam = []
      document.addEventListener("av:beforedoc", (e) => {
        changes.takeRecords()
        window.seam.push({ event: e.type, shows: shows(), drawn: e.detail.drawn, keep: typeof e.detail.keep })
      })
      document.addEventListener("av:doc", (e) => {
        // The same markup given to an element of the root's kind: what today's draw leaves there.
        const plain = root.cloneNode(false)
        plain.innerHTML = e.detail.html
        window.seam.push({
          event: e.type, shows: shows(), detail: e.detail, changes: changes.takeRecords().map(change),
          plain: root.innerHTML === plain.innerHTML,
        })
      })
      return true
    })()""")
    loaded = page("get", "attr", ".av-doc", "data-rev")["value"]

    first = agent_writes(REVISED)
    wait_for_rev(first)
    second = agent_writes(written)
    wait_for_rev(second)

    seam = page("eval", "window.seam")["result"]
    # One `av:beforedoc` before each draw and one `av:doc` after it.
    assert [told["event"] for told in seam] == ["av:beforedoc", "av:doc", "av:beforedoc", "av:doc"]
    for before, after, was, rev, text, word in (
        (seam[0], seam[1], loaded, first, REVISED, "gamma"),
        (seam[2], seam[3], first, second, written, "alpha"),
    ):
        # Before the draw the doc still shows the render it had, and the event hands over what is
        # about to be drawn with the way to keep a node through it.
        assert before["shows"]["rev"] == was
        assert word not in before["shows"]["text"]
        assert (before["drawn"]["rev"], before["drawn"]["text"]) == (rev, text)
        assert before["keep"] == "function"
        # With no node kept the draw is the plain one: the doc's children replaced whole and at
        # once, then the revision written, and the doc showed both as `av:doc` fired.
        swap = f"html: {before['shows']['nodes']} out, {after['shows']['nodes']} in"
        assert after["changes"][:2] == [swap, "data-rev"]
        assert after["plain"] is True
        assert after["shows"]["rev"] == rev
        assert word in after["shows"]["text"]
        # `av:doc` carries the whole payload, the one the draw was told with.
        assert after["detail"] == before["drawn"]
        assert {"html", "rev", "text", "editable", "why"} <= set(after["detail"])
    # The marks are redrawn after the revision is written and before `av:doc`: the first draw
    # takes the mark of the text it replaced off the layer, and the second finds none.
    assert seam[1]["changes"][2:] == ["marks"]
    assert seam[3]["changes"][2:] == []
