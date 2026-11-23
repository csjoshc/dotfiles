"""DOM events shared by the AV shell, doc editor, and riddle client."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.pure

SHELL = (Path(__file__).resolve().parents[2] / "av/client/shell.js").read_text()


def test_the_shell_names_the_shared_events():
    # What the shell sends a client: before a draw, after it, and when the Comment toggle changes.
    sent = set(re.findall(r'new CustomEvent\("(av:[\w-]+)"', SHELL))
    assert sent == {"av:beforedoc", "av:doc", "av:picking", "av:thread", "av:thoughts"}
    # The shell consumes the edit toggle and watches doc events for layout changes.
    heard = re.findall(r'document\.addEventListener\("(av:[\w-]+)"', SHELL)
    assert set(heard) == {"av:edit", "av:doc"}
