"""What a board browser test waits on in the page instead of a fixed sleep: a button's first-moment
guard (av/web/src/components/guard.js) and a barrier after which "nothing happened" can be checked."""

import json
import time
from typing import Any

# Two frames: what a press set off has been drawn, and the effects that draw ran.
_FRAMES = "new Promise((drawn) => requestAnimationFrame(() => requestAnimationFrame(drawn)))"


def until(page: Any, ready: str, what: str, seconds: float = 10, fail: bool = True) -> Any:
    """Wait for the JS expression `ready` to turn true inside the page. One agent-browser process for
    the whole wait, where polling from here pays one per look (about 90ms each)."""
    script = (
        "new Promise((done) => {"
        f" const deadline = Date.now() + {int(seconds * 1000)};"
        " const look = () => {"
        f" let found = null; try {{ found = ({ready}); }} catch (error) {{ found = null; }}"
        " if (found) return done({ found });"
        " if (Date.now() > deadline) return done({ found: null });"
        " setTimeout(look, 25); };"
        " look(); })"
    )
    found = page("eval", script)["result"]["found"]
    if found is None:
        if fail:
            raise AssertionError(f"timed out waiting for {what}")
        return None
    return found


def armed(page, element_id: str) -> None:
    """Wait until the button is drawn and takes a press: its guard is over, nothing else holds it
    (aria-disabled) and nothing it sent is still out (aria-busy)."""
    read = (
        "(b => b !== null && !b.hasAttribute('aria-disabled') && !b.hasAttribute('aria-busy'))"
        f"(document.getElementById({element_id!r}))"
    )
    until(page, read, f"{element_id} to take a press")


def shown(page: Any, element_id: str, what: str = "", seconds: float = 30) -> None:
    """Wait until the page draws the element; `what` names it, or the id does."""
    until(
        page,
        f"document.getElementById({json.dumps(element_id)}) !== null",
        what or f"{element_id} to be drawn",
        seconds,
    )


def gone(page: Any, element_id: str, what: str = "", seconds: float = 30) -> None:
    """Wait until the page stops drawing the element."""
    until(
        page,
        f"document.getElementById({json.dumps(element_id)}) === null",
        what or f"{element_id} to go",
        seconds,
    )


def outlast(page) -> None:
    """Wait out the guard of a button that something else holds too, so a press shows that it still
    takes none. Nothing on the page tells the guard's end from the other hold, so this one waits the
    guard's length, the page's own from the test hook."""
    time.sleep(page("eval", "window.__board.guard")["result"] / 1000 + 0.2)


def settled(page) -> None:
    """A barrier before a check that a press did nothing: the page has drawn since, a round trip to
    its server started after that has come back, and the page has drawn again. A post the press
    started has reached the server by then, and what its answer draws is drawn."""
    page("eval", f"{_FRAMES}.then(() => fetch(location.href, {{ cache: 'no-store' }})).then(() => {_FRAMES}).then(() => 1)")
