"""The board's event names, held equal on the server and in the client: `views.EVENTS`, the names the
client's stream listens for (av/web/src/live.js), the cases of the client's reducer (state/store.js)
and what `deliver.publish` takes. Each is a literal on its own side, and a rename on one side alone
fails in silence in the browser. Pure: the client is read as text."""

import re
from pathlib import Path

import pytest
from avlib import deliver, views
from avlib.board import repos
from avlib.routes import board_stream
from board_support import _issue, _shape

pytestmark = pytest.mark.pure

SRC = Path(__file__).resolve().parents[2] / "av/web/src"
OWN = {"open", "error"}  # the stream's own events, which no server names


def test_new_epic_labelled_without_reload(tmp_path, monkeypatch):
    """A task's new epic lands on an open board: the epics event carries the lane, so the client draws
    it without a reload."""
    north = tmp_path / "north"
    north.mkdir()
    monkeypatch.setattr(repos, "registered", lambda: {north: "north"})
    monkeypatch.setattr(board_stream, "_LAST", {})
    monkeypatch.setattr(board_stream, "_EPICS", [])
    monkeypatch.setattr(board_stream, "_signed", lambda: "signed")
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(deliver, "publish", lambda signed, event, payload: sent.append((event, payload)))
    board_stream.looked(north, _shape([_issue("nn-1")]), lambda project: None)
    sent.clear()
    epic = _issue("nn-epic", title="Onboarding tour", issue_type="epic")
    child = _issue("nn-1", deps=[("nn-epic", "parent-child")])
    board_stream.looked(north, _shape([epic, child]), lambda project: None)

    [payload] = [payload for event, payload in sent if event == "epics"]
    assert [lane["title"] for lane in payload["epics"]] == ["Onboarding tour"]
    assert payload["revision"] > 0
    # Every event of that look carries its sequence, so a client can order what it hears.
    assert all(payload["revision"] for _, payload in sent)


def test_the_client_hears_every_board_event_and_no_other():
    live = (SRC / "live.js").read_text()
    # The one list the stream's listeners are made from: each name is its action in the store.
    [listed] = re.findall(r"\bEVENTS = \{([^}]*)\}", live)
    heard = re.findall(r"\w+", listed)
    assert sorted(heard) == sorted(views.EVENTS)
    # And no listener beside the list hears a name the server could send. The stream's own
    # listeners are the ones on `source`; the window's offline and online are the browser's,
    # no event the server could send.
    assert set(re.findall(r'\bsource\.addEventListener\("([\w-]+)"', live)) <= OWN

    handled = set(re.findall(r'\bcase "(\w+)":', (SRC / "state/store.js").read_text()))
    assert set(views.EVENTS) <= handled

    for name in views.EVENTS:
        deliver.publish("a page nobody has open", name, {})
    with pytest.raises(ValueError, match="no page listens for renamed"):
        deliver.publish("a page nobody has open", "renamed", {})
