"""Pictures of the shell's header for a person to look at, taken by the shell's lane tests: none unless
`UI_SHELL_SHOTS` names a folder (not an AV_* name: the root conftest drops those). Each is saved as
`<UI_SHELL_SHOTS>/<theme>/<test>/<step>.png`, at 1280x800, in the theme `UI_SHELL_THEME` names (dark by default)."""

import os
from pathlib import Path


def start(page, test: str):
    """Sets the window to the pictures' size and theme unconditionally, and answers `shot(step)`
    (which writes a screenshot only when `UI_SHELL_SHOTS` names a folder)."""
    root = os.environ.get("UI_SHELL_SHOTS", "")
    theme = os.environ.get("UI_SHELL_THEME", "dark")
    page("set", "viewport", "1280", "800")
    page("set", "media", theme)

    def shot(step: str) -> None:
        if not root:
            return
        folder = Path(root) / theme / test
        folder.mkdir(parents=True, exist_ok=True)
        page("screenshot", str(folder / f"{step}.png"))

    return shot
