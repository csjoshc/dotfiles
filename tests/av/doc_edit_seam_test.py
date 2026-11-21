"""The seam between the shell and a doc page's edit client is four DOM events on `document`, each
named as a literal in av/client/shell.js. A fifth name would wire the client into something that
stays the shell's, and a typo on either side fails in silence in the browser. Pure: the client is
read as text."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.pure

SHELL = (Path(__file__).resolve().parents[2] / "av/client/shell.js").read_text()


def test_the_shell_names_the_four_events_of_the_seam():
    # What the shell sends a client: before a draw, after it, and when the Comment toggle changes.
    sent = set(re.findall(r'new CustomEvent\("(av:[\w-]+)"', SHELL))
    assert sent == {"av:beforedoc", "av:doc", "av:picking"}
    # What a client sends the shell: the one event it listens for on `document`.
    heard = re.findall(r'document\.addEventListener\("(av:[\w-]+)"', SHELL)
    assert heard == ["av:edit"]
    # The seam is these four and no more.
    assert set(re.findall(r'"(av:[\w-]+)"', SHELL)) == {"av:beforedoc", "av:doc", "av:picking", "av:edit"}
