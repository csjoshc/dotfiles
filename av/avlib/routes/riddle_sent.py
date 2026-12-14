"""What a riddle note's page is sent of it: the layout it is drawn in, and its thoughts with each
drawing as the addresses of its images, never the drawing itself."""

from __future__ import annotations

from typing import Any

from avlib import doc_css
from avlib.riddle import drawing, setup
from avlib.routes import common


def layout(raw: bytes) -> str:
    """How a page lays a note of these bytes out: `riddle` when its front matter has a `riddle:` key."""
    return "riddle" if setup.is_riddle(raw) else "plain"


def steps(frames: list[drawing.Frame]) -> dict[int, drawing.Frame]:
    """Each frame of a drawing under the number its address names it by: its step, from 1. The one
    frame of a drawing with no step is 0, and it is the only frame with no caption: a step must
    have one (`drawing.check`)."""
    return dict(enumerate(frames, 1 if frames[0].caption else 0))


def _addressed(message: dict[str, Any], thought: int, at: int) -> dict[str, Any]:
    """The message at the place `at` of that thought, as a page is sent it. A drawing it carries is
    its steps: for each one its caption and, by theme, the address of its image (`riddle_read`). An
    address goes on from the page's own, so it holds no page id, and both themes are sent: a page
    that switches asks for the other one's images. Any other message is answered as it is."""
    sketch = message.get("sketch")
    if sketch is None or sketch["kind"] != "drawing":
        return message
    # A caption is the same in any inks, and a drawing's frames are made once (`drawing.frames`).
    frames = steps(drawing.frames(sketch["svg"], doc_css.inks("dark")))
    images = f"drawing/{thought}/{at}"
    shown = [
        {"caption": frame.caption, "src": {theme: f"{images}/{step}.{theme}.svg" for theme in common.THEMES}}
        for step, frame in frames.items()
    ]
    return {**message, "sketch": {"kind": "drawing", "steps": shown}}


def sent(shown: dict[str, Any]) -> dict[str, Any]:
    """What `show` answers, as a page is sent it: the same, with each drawing as the addresses of
    its images, and every other kind of sketch as it is. Everything this module sends a page passes
    here. `shown` itself is not changed: `thought` answers the agent's command with it, drawing
    and all."""
    thoughts = [
        {**one, "messages": [_addressed(message, one["id"], at) for at, message in enumerate(one["messages"])]}
        for one in shown["thoughts"]
    ]
    return {**shown, "thoughts": thoughts}
