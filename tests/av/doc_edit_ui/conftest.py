"""The fixtures every browser test of a doc's editing shares.

The server, the page driver and the comment helpers come from `tests/av/browser_test.py`, imported
here until another plan moves them. Four fixtures are added:

- `doc`: the path of `plan.md` under the test's `tmp_path`, its page open in the test's browser.
  Its text is front matter on lines 1 to 3, a heading on line 4, a paragraph on lines 6 and 7 and
  a paragraph on line 9. It answers once the server's watcher follows the file, so no write a test
  then makes is missed.
- `agent_writes(text)`: writes `text`, as UTF-8 bytes, to the doc's file from outside the page, as
  an agent writes it, and answers the revision of the bytes it wrote.
- `on_disk()`: answers the bytes the doc's file holds now.
- `wait_for_rev(rev=None)`: waits, through `wait_for`, until the doc's root carries `rev` in
  `data-rev`; with no `rev`, the revision of the bytes on disk. It answers that revision.

A revision is the SHA-256 of the file's bytes, in hex. A browser test waits for the page by the
revision the page shows, never on a sleep. A test that needs another text writes it with
`agent_writes` and waits with `wait_for_rev`, or writes a file of its own under `tmp_path` and
opens it with `show` and `page`.
"""

import hashlib
import os
from pathlib import Path

import browser_test
import pytest
from browser_test import wait_for

# The fixtures (av_server, show, page) and helpers of browser_test, re-exported to this
# directory's tests until another plan moves them.
av_server = browser_test.av_server
comment_mode = browser_test.comment_mode
drag = browser_test.drag
page = browser_test.page
send_drafts = browser_test.send_drafts
show = browser_test.show

# The text of the doc on disk: the file of the comments-on-a-doc tests, so a test points at a
# block on lines 6 and 7 or one on line 9 without writing a file of its own.
TEXT = "---\ntitle: plan\n---\n# Plan\n\nShip the `alpha` step first,\nthen the rest.\n\nThen review the **beta** step.\n"


def _rev(path: Path) -> str:
    """The revision of the bytes `path` holds now."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture()
def doc(show, page, tmp_path):
    """The doc's path, its page open in the browser. It answers once the watcher follows the file:
    the watcher takes the first modification time it sees as its start, up to a second after the
    page is registered, and a change of the file's time alone then sends one `doc` event, which
    the shell draws and tells of as `av:doc`. A write made after this fixture answers is never
    missed."""
    path = tmp_path / "plan.md"
    path.write_text(TEXT)
    page("open", show(path))
    # The page carries `data-rev` from its load, so only a draw tells that the watcher has started.
    page("eval", """(() => {
      window.docFollowed = false
      document.addEventListener("av:doc", () => { window.docFollowed = true }, { once: true })
      return true
    })()""")

    def followed():
        # One more mtime: no event is sent until the watcher's first pass has seen the file.
        os.utime(path, None)
        return page("eval", "window.docFollowed")["result"]

    wait_for(followed, "the shell to tell of its first draw of the doc")
    return path


@pytest.fixture()
def agent_writes(doc):
    """`agent_writes(text)` writes `text`, as UTF-8 bytes, to the doc's file and answers the
    revision of the bytes it wrote."""

    def write(text):
        doc.write_bytes(text.encode())
        return _rev(doc)

    return write


@pytest.fixture()
def on_disk(doc):
    """`on_disk()` answers the bytes the doc's file holds now."""
    return doc.read_bytes


@pytest.fixture()
def wait_for_rev(doc, page):
    """`wait_for_rev(rev=None)` waits until the doc's root carries `rev` in `data-rev` — with no
    `rev`, the revision of the bytes on disk — and answers that revision."""

    def wait(rev=None):
        wanted = rev or _rev(doc)
        wait_for(
            lambda: page("get", "attr", ".av-doc", "data-rev")["value"] == wanted,
            f"the doc's root to carry revision {wanted[:12]}",
        )
        return wanted

    return wait
