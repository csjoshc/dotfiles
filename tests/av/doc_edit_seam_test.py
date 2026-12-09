"""DOM events shared by the AV shell, doc editor, and riddle client."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.pure

SHELL = "\n".join(
    (Path(__file__).resolve().parents[2] / path).read_text()
    for path in (
        "av/client/shell.js",
        *(f"av/client/shell/{one.name}" for one in sorted(
            (Path(__file__).resolve().parents[2] / "av/client/shell").glob("*.js"))),
    )
)


def test_the_shell_names_the_shared_events():
    # What the shell sends a client: before a draw, after it, when the Comment toggle changes, and when
    # the header's help is pressed, for a page with help of its own.
    sent = set(re.findall(r'new CustomEvent\("(av:[\w-]+)"', SHELL))
    assert sent == {"av:beforedoc", "av:doc", "av:picking", "av:thread", "av:thoughts", "av:help"}
    # The shell consumes the edit toggle and watches doc events for layout changes.
    heard = re.findall(r'document\.addEventListener\("(av:[\w-]+)"', SHELL)
    assert set(heard) == {"av:edit", "av:doc"}
