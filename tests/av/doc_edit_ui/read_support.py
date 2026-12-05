"""What the read-view tests share: putting a page into Edit, mounting the view on a store the
test drives, and the page reads (focus, box, classes, clicks) those tests make. No test lives here."""

import json
import urllib.parse
from typing import Any

from browser_support import until

FOCUSED = """(() => {
  const at = document.activeElement
  return at.id || (at.getAttribute("data-sourcepos") || at.localName).split(":")[0]
})()"""


UNDER_THE_LINK = """(() => {
  const doc = document.querySelector(".av-doc"), link = document.querySelector("#av-edit-link")
  const name = (element) => element.localName + "@" + (element.getAttribute("data-sourcepos") || "").split("-")[0]
  const lines = () => {
    const found = []
    const walk = document.createTreeWalker(doc, NodeFilter.SHOW_TEXT)
    for (let node = walk.nextNode(); node; node = walk.nextNode()) {
      if (!node.data.trim()) continue
      const range = document.createRange()
      range.selectNodeContents(node)
      for (const box of range.getClientRects()) found.push({ box, text: node.data.trim().slice(0, 20) })
    }
    return found
  }
  return [...doc.querySelectorAll("[tabindex='0']")].map((block) => {
    block.focus()
    block.scrollIntoView({ block: "center" })
    const box = link.getBoundingClientRect()
    const row = { block: name(block), shown: link.checkVisibility(), box: [box.left, box.top, box.right, box.bottom].map(Math.round),
      inWindow: box.left >= 0 && box.right <= innerWidth && box.top >= 0 && box.bottom <= innerHeight, over: [], under: [] }
    for (const line of lines()) {
      const wide = Math.min(box.right, line.box.right) - Math.max(box.left, line.box.left)
      const high = Math.min(box.bottom, line.box.bottom) - Math.max(box.top, line.box.top)
      if (wide > 0 && high > 0) row.over.push(line.text)
    }
    for (let x = box.left + 0.5; x < box.right; x += (box.width - 1) / 6) {
      for (let y = box.top + 0.5; y < box.bottom; y += (box.height - 1) / 12) {
        for (const element of document.elementsFromPoint(x, y)) {
          if (element !== doc && doc.contains(element) && !row.under.includes(name(element))) row.under.push(name(element))
        }
      }
    }
    return row
  })
})()"""


WORD_AT = """((selector, word) => {
  const walk = document.createTreeWalker(document.querySelector(selector), NodeFilter.SHOW_TEXT)
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const at = node.data.indexOf(word)
    if (at === -1) continue
    const range = document.createRange()
    range.setStart(node, at)
    range.setEnd(node, at + word.length)
    const box = range.getBoundingClientRect()
    return [box.left + box.width / 2, box.top + box.height / 2]
  }
  return null
})"""


BOX = """(() => {
  const box = document.querySelector("#av-edit-box"), field = document.querySelector("#av-edit-field")
  return box && { stands: box.dataset.stands, caret: [field.selectionStart, field.selectionEnd],
    typing: document.activeElement === field }
})()"""


AROUND = """(() => {
  const link = document.querySelector("#av-edit-link")
  const outlined = [...document.querySelectorAll(".av-doc [data-sourcepos]")]
    .filter((block) => getComputedStyle(block).outlineStyle !== "none")
    .map((block) => block.localName + "@" + block.getAttribute("data-sourcepos").split(":")[0])
  return { outlined, link: link.checkVisibility() ? link.getAttribute("href").split(":").pop() : null }
})()"""


LINKS_OF_HIDDEN_BLOCKS = """(() => {
  const link = document.querySelector("#av-edit-link")
  window.linkedHidden = []
  new MutationObserver(() => {
    const box = document.querySelector("#av-edit-box")
    if (box && link.checkVisibility() && box.dataset.stands === "on " + link.dataset.lines) {
      window.linkedHidden.push(link.dataset.lines)
    }
  }).observe(link, { attributes: true })
  return true
})()"""


NO_POPOVERS = """(() => {
  for (const name of ["popover", "showPopover", "hidePopover", "togglePopover"]) delete HTMLElement.prototype[name]
  const matches = Element.prototype.matches
  Element.prototype.matches = function (selector) {
    if (selector.includes(":popover-open")) throw new DOMException("':popover-open' is not a valid selector", "SyntaxError")
    return matches.call(this, selector)
  }
  return true
})()"""


CONTRAST = """(() => {
  const style = getComputedStyle(document.querySelector("#av-edit-link"))
  const light = (colour) => {
    const [r, g, b] = colour.match(/[\\d.]+/g).slice(0, 3).map((part) => {
      const share = part / 255
      return share <= 0.03928 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4
    })
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
  }
  const [more, less] = [light(style.color), light(style.backgroundColor)].sort((a, b) => b - a)
  return { ratio: (more + 0.05) / (less + 0.05), ground: style.backgroundColor }
})()"""


AT_TOP_RIGHT = """((selector) => {
  const link = document.querySelector("#av-edit-link").getBoundingClientRect()
  const block = document.querySelector(selector).getBoundingClientRect()
  const past = link.left - block.right
  return 0 <= past && past <= 12 && Math.abs(link.top - block.top) <= 2
})"""


def result(page: Any, script: str) -> Any:
    return page("eval", script)["result"]


def focused(page: Any) -> Any:
    return result(page, FOCUSED)


def edit_on(page: Any, wait_for_rev: Any, rev: Any = None) -> str:
    """Turn Edit on as a reload restores it, and answer the key the client stores this page under.
    The value is what persist.js writes for a page with Edit on and no box; the key ends in the
    page's signed id, which is the part of its address after /p/. `rev` is the revision the page
    shows when it is not the doc's own."""
    key = "av-edit:" + urllib.parse.urlsplit(page("get", "url")["url"]).path.split("/")[2]
    stored = json.dumps({"mode": {"name": "edit"}, "block": None})
    page("eval", f"sessionStorage.setItem({json.dumps(key)}, {json.dumps(stored)})")
    page("reload")
    wait_for_rev(rev)
    until(
        page,
        "document.querySelector('.av-doc')?.classList.contains('can-edit') === true",
        "the doc to carry the class that says Edit is on",
        seconds=30,
    )
    return key


def own_store(page: Any, wait_for_rev: Any, doc: Any) -> None:
    """Mount the view on a store the test drives, with Edit on: the page's own client is kept from
    loading, and the store, the seam and the view are the modules the page serves. The test then
    sends the store's own actions, so a save's notice needs no box and no server."""
    page("network", "route", "**/client/edit/main.js", "--abort")
    page("reload")
    wait_for_rev()
    arrival = (
        f"path: {json.dumps(str(doc))}, text: {json.dumps(doc.read_text())}, rev, editable: true, why: null, drawn: rev"
    )
    result(
        page,
        f"""(() => {{
          window.mounted = false
          ;(async () => {{
            const base = location.pathname.replace(/\\/$/, "") + "/client/edit/"
            const {{ createStore }} = await import(base + "state/store.js")
            const seam = await import(base + "effects/seam.js")
            const view = await import(base + "views/read.js")
            const store = createStore()
            const rev = document.querySelector(".av-doc").dataset.rev
            seam.start(store, {{ document }})
            store.dispatch(store.actions.fileArrived({{ {arrival} }}))
            store.dispatch(store.actions.modeChosen(true))
            view.mount(store, {{ document }})
            window.editStore = store
            window.mounted = true
          }})().catch((error) => {{ window.mounted = String(error) }})
          return true
        }})()""",
    )
    until(page, "window.mounted === true", "the view to mount on the test's store", seconds=30)


def send(page: Any, *actions: Any) -> None:
    """Send the test's store each of `actions`, written as a call of one of its creators."""
    sent = "; ".join(f"store.dispatch(store.actions.{action})" for action in actions)
    result(page, f"(() => {{ const store = window.editStore; {sent}; return true }})()")


def classes(page: Any, selector: str) -> list[str]:
    return (page("get", "attr", selector, "class")["value"] or "").split()


def centre(page: Any, selector: str) -> tuple[float, float]:
    """The middle of an element, as a point of the window."""
    box = page("get", "box", selector)
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def click_at(page: Any, x: float, y: float) -> None:
    """Press the mouse at a point of the window and release it there."""
    page("mouse", "move", str(x), str(y))
    page("mouse", "down")
    page("mouse", "up")


def click_word(page: Any, selector: str, word: str) -> None:
    """A real click on `word` where it stands in the element `selector` names."""
    click_at(page, *result(page, f"{WORD_AT}({json.dumps(selector)}, {json.dumps(word)})"))


def at_top_right(block: str) -> str:
    return f"{AT_TOP_RIGHT}({json.dumps(block)})"


def link_at_top_right(page: Any, block: str) -> Any:
    return result(page, at_top_right(block))
