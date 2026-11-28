"""Pictures of a browser test's page, for a person to look at: none are taken unless `AV_SHOTS` names a folder.

`taker(request, command, settings)` answers `shot(step)` for the test's agent-browser `command`. Set, each
call saves `<AV_SHOTS>/<test-file-stem>/<test-name>/<NN>-<step>.png` and adds a line to `<AV_SHOTS>/shots.tsv`:
the file, the test, the step, the page's width and colour scheme as the page reports them, and the picture.
Unset, it is a function that does nothing. `AV_SHOTS_SIZE` (`1280x800`) and `AV_SHOTS_THEME` (`dark`) set the
browser's viewport and colour scheme when the page starts; a test that sets its own keeps its own, and a
helper that sets one its test did not choose asks `viewport` for it.

`settings` holds those three variables as tests/av/conftest.py read them on loading: the root conftest
drops every AV_* of the caller before a fixture runs (tests/caller_env.txt).
"""

import itertools
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

# The page's width and whether it is drawn dark, read beside each picture: a test may have changed either.
_LOOK = '[innerWidth, matchMedia("(prefers-color-scheme: dark)").matches]'


def viewport(settings: Mapping[str, str], width: int, height: int) -> tuple[str, str]:
    """The viewport a helper opens a page at when its test names none: `AV_SHOTS_SIZE` under `AV_SHOTS`,
    else the helper's own."""
    size = settings.get("AV_SHOTS_SIZE", "") if settings.get("AV_SHOTS") else ""
    wide, _, high = size.partition("x")
    return (wide, high) if size else (str(width), str(height))


def _nothing(step: str) -> None:
    return None


class Driven:
    """A browser test's agent-browser command, called as the command is, with `shot(step)` and
    `viewport(width, height)` beside it."""

    def __init__(self, command: Callable[..., Any], shot: Callable[[str], None] = _nothing, settings: Mapping[str, str] | None = None):
        self.command, self.shot, self.settings = command, shot, settings or {}

    def __call__(self, *args: str) -> Any:
        return self.command(*args)

    def viewport(self, width: int, height: int) -> tuple[str, str]:
        return viewport(self.settings, width, height)


def taker(request: Any, command: Callable[..., Any], settings: Mapping[str, str]) -> Callable[[str], None]:
    root = settings.get("AV_SHOTS", "")
    if not root:
        return _nothing
    if settings.get("AV_SHOTS_SIZE"):
        command("set", "viewport", *viewport(settings, 0, 0))
    if settings.get("AV_SHOTS_THEME"):
        command("set", "media", settings["AV_SHOTS_THEME"])
    stem = Path(str(request.node.path)).stem
    name = re.sub(r"[^\w.-]+", "-", request.node.name).strip("-")
    folder = Path(root) / stem / name
    count = itertools.count(1)

    def shot(step: str) -> None:
        png = folder / f"{next(count):02d}-{step}.png"
        folder.mkdir(parents=True, exist_ok=True)
        command("screenshot", str(png))
        width, dark = command("eval", _LOOK)["result"]
        line = "\t".join([stem, name, step, str(width), "dark" if dark else "light", str(png)])
        with open(Path(root) / "shots.tsv", "a", encoding="utf-8") as kept:
            kept.write(line + "\n")

    return shot
