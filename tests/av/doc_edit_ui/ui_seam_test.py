"""The shell's side of the seam in a real Chrome: before each draw of the doc it sends
`av:beforedoc`, with what it is about to draw and a way to keep a node in the page through the
draw; after the draw it marks the doc's root with the revision it drew, has whoever kept a node
put it in its place, and sends `av:doc`, carrying the `doc` event's payload as its detail, to a
client listening on `document`."""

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


# def test_the_shell_tells_a_draw_before_it_makes_it(doc, agent_writes, wait_for_rev, page):
#     written = doc.read_text()
#     # A comment drafted on the doc leaves a mark, so the first draw has a mark to redraw. Comment
#     # is turned off again: while it is on, the element under the pointer is marked as well.
#     comment_mode(page)
#     comment_on(page, ".av-doc p code", "which step?")
#     comment_mode(page, on=False)
#     wait_for(lambda: page("get", "count", ".av-marks .av-mark")["count"] == 1, "the draft's mark alone to show")
#     # What each event of the seam carried and what the doc showed as it fired. The changes of a
#     # draw are read from one observer, which gives them in the order they were made: the doc's
#     # children, the revision on its root, the layer the marks are drawn in.
#     page("eval", """(() => {
#       const root = document.querySelector(".av-doc")
#       const marks = document.querySelector(".av-marks")
#       const changes = new MutationObserver(() => {})
#       changes.observe(root, { childList: true, attributes: true, attributeFilter: ["data-rev"] })
#       changes.observe(marks, { childList: true })
#       const change = (record) => {
#         if (record.target === marks) return "marks"
#         if (record.type === "attributes") return "data-rev"
#         return `html: ${record.removedNodes.length} out, ${record.addedNodes.length} in`
#       }
#       const shows = () => ({ rev: root.dataset.rev, text: root.textContent, nodes: root.childNodes.length })
#       window.seam = []
#       document.addEventListener("av:beforedoc", (e) => {
#         changes.takeRecords()
#         window.seam.push({ event: e.type, shows: shows(), drawn: e.detail.drawn, keep: typeof e.detail.keep })
#       })
#       document.addEventListener("av:doc", (e) => {
#         // The same markup given to an element of the root's kind: what today's draw leaves there.
#         const plain = root.cloneNode(false)
#         plain.innerHTML = e.detail.html
#         window.seam.push({
#           event: e.type, shows: shows(), detail: e.detail, changes: changes.takeRecords().map(change),
#           plain: root.innerHTML === plain.innerHTML,
#         })
#       })
#       return true
#     })()""")
#     loaded = page("get", "attr", ".av-doc", "data-rev")["value"]
#
#     first = agent_writes(REVISED)
#     wait_for_rev(first)
#     second = agent_writes(written)
#     wait_for_rev(second)
#
#     seam = page("eval", "window.seam")["result"]
#     # One `av:beforedoc` before each draw and one `av:doc` after it.
#     assert [told["event"] for told in seam] == ["av:beforedoc", "av:doc", "av:beforedoc", "av:doc"]
#     for before, after, was, rev, text, word in (
#         (seam[0], seam[1], loaded, first, REVISED, "gamma"),
#         (seam[2], seam[3], first, second, written, "alpha"),
#     ):
#         # Before the draw the doc still shows the render it had, and the event hands over what is
#         # about to be drawn with the way to keep a node through it.
#         assert before["shows"]["rev"] == was
#         assert word not in before["shows"]["text"]
#         assert (before["drawn"]["rev"], before["drawn"]["text"]) == (rev, text)
#         assert before["keep"] == "function"
#         # With no node kept the draw is the plain one: the doc's children replaced whole and at
#         # once, then the revision written, and the doc showed both as `av:doc` fired.
#         swap = f"html: {before['shows']['nodes']} out, {after['shows']['nodes']} in"
#         assert after["changes"][:2] == [swap, "data-rev"]
#         assert after["plain"] is True
#         assert after["shows"]["rev"] == rev
#         assert word in after["shows"]["text"]
#         # `av:doc` carries the whole payload, the one the draw was told with.
#         assert after["detail"] == before["drawn"]
#         assert {"html", "rev", "text", "editable", "why"} <= set(after["detail"])
#     # The marks are redrawn after the revision is written and before `av:doc`: the first draw
#     # takes the mark of the text it replaced off the layer, and the second finds none.
#     assert seam[1]["changes"][2:] == ["marks"]
#     assert seam[3]["changes"][2:] == []


# What the doc holds as each `av:doc` is told, heard ahead of every listener on the document, the
# edit client's among them: its lists and its elements with source lines, counted beside those of
# the render the event carries; the lines of the block after the box, and whether that block is
# hidden behind it; and `plain`, whether the doc, but for the box and that hiding, is that render.
HEARD_FIRST = """(() => {
  const root = document.querySelector(".av-doc")
  const count = (within) => ({
    lists: within.querySelectorAll("ul").length, sourcepos: within.querySelectorAll("[data-sourcepos]").length,
  })
  window.heard = []
  window.addEventListener("av:doc", (e) => {
    const render = root.cloneNode(false)
    render.innerHTML = e.detail.html
    const shown = root.cloneNode(true)
    shown.querySelector("#av-edit-box")?.remove()
    for (const block of shown.querySelectorAll(".editing")) {
      block.classList.remove("editing")
      if (block.getAttribute("class") === "") block.removeAttribute("class")
    }
    const next = root.querySelector("#av-edit-box")?.nextElementSibling ?? null
    window.heard.push({
      rev: e.detail.rev, doc: count(root), render: count(render),
      boxes: root.querySelectorAll("#av-edit-box").length,
      before: next && [next.getAttribute("data-sourcepos"), next.classList.contains("editing")],
      plain: shown.innerHTML === render.innerHTML,
    })
  }, true)
  return true
})()"""


# def test_av_doc_sees_the_kept_node_in_place(doc, page, agent_writes, wait_for_rev):
#     wait_for_rev(agent_writes(listed(0, 0)))
#     open_box(page, wait_for_rev, "7", ITEM)
#     page("keyboard", "type", "ab")
#     page("eval", HEARD_FIRST)
#
#     # Three draws around the box: a word changes below the list, a paragraph comes in above it, so
#     # the box's item moves two lines down, and a word changes again.
#     draws = [(0, 1), (1, 2), (1, 3)]
#     revs = [wait_for_rev(agent_writes(listed(notes, step))) for notes, step in draws]
#
#     heard = page("eval", "window.heard")["result"]
#     assert [told["rev"] for told in heard] == revs
#     for told, rev, (notes, _) in zip(heard, revs, draws, strict=True):
#         # The doc holds the render's two lists and its elements with source lines, no more: nothing
#         # is left of the lists the box stood in, and the one box stands before its own item.
#         counts = {"lists": 2, "sourcepos": 9 + notes}
#         line = 7 + 2 * notes
#         assert told == {
#             "rev": rev, "doc": counts, "render": counts, "boxes": 1, "before": [f"{line}:3-{line}:15", True], "plain": True,
#         }
#     # What was typed is still in the box's field.
#     assert page("get", "value", "#av-edit-field")["value"] == "ab" + ITEM


# def test_a_keeper_that_throws_stops_no_draw(doc, agent_writes, wait_for_rev, page):
#     # A comment drafted on the doc leaves a mark on text the draw replaces: the front matter's,
#     # its disclosure opened, which no keeper below keeps.
#     page("eval", "(() => { document.querySelector('.av-front').open = true; return true })()")
#     comment_mode(page)
#     comment_on(page, ".av-front code", "which step?")
#     comment_mode(page, on=False)
#     wait_for(lambda: page("get", "count", ".av-marks .av-mark")["count"] == 1, "the draft's mark alone to show")
#     # Three listeners keep a node each. The first one's way of placing it throws, the second's
#     # does not, and the third gives none. Each of the first two says what the doc showed as it was
#     # asked, and so does a listener of `av:doc`, with which of the kept nodes are in the page.
#     page("eval", """(() => {
#       const root = document.querySelector(".av-doc")
#       const kept = [root.querySelector("h1"), root.querySelector("p"), root.querySelector("p:last-of-type")]
#       const shows = (who) => ({
#         who, rev: root.dataset.rev, text: root.textContent, marks: document.querySelectorAll(".av-marks .av-mark").length,
#         kept: kept.map((node) => node.isConnected),
#       })
#       window.told = { errors: [], asked: [] }
#       window.addEventListener("error", (e) => { window.told.errors.push(e.message) })
#       document.addEventListener("av:beforedoc", (e) => {
#         e.detail.keep(kept[0], () => {
#           window.told.asked.push(shows("first keeper"))
#           throw new Error("the first keeper broke")
#         })
#       })
#       document.addEventListener("av:beforedoc", (e) => {
#         e.detail.keep(kept[1], () => { window.told.asked.push(shows("second keeper")) })
#       })
#       document.addEventListener("av:beforedoc", (e) => { e.detail.keep(kept[2]) })
#       document.addEventListener("av:doc", () => { window.told.asked.push(shows("av:doc")) })
#       return true
#     })()""")
#
#     rev = agent_writes(REVISED)
#     wait_for_rev(rev)
#
#     told = page("eval", "window.told")["result"]
#     # Each keeper that gave a way is asked once, in the order they kept, and then the one `av:doc` is told.
#     assert [asked["who"] for asked in told["asked"]] == ["first keeper", "second keeper", "av:doc"]
#     first, second, drawn = told["asked"]
#     # The keepers are asked once the draw is made and its revision written, before the marks are
#     # restored: the mark of the text the draw replaced is still on its layer.
#     for asked in (first, second):
#         assert (asked["rev"], "gamma" in asked["text"], asked["marks"]) == (rev, True, 1)
#     # The throw stopped nothing: the marks are restored, that mark gone with its text, as `av:doc`
#     # is told, and all three nodes are still in the page.
#     assert (drawn["rev"], "gamma" in drawn["text"], drawn["marks"]) == (rev, True, 0)
#     assert drawn["kept"] == [True, True, True]
#     # And it is reported once, as an error no script caught is.
#     assert len(told["errors"]) == 1, told["errors"]
#     assert "the first keeper broke" in told["errors"][0]
