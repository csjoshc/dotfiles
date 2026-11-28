"""The joined board's board.json: what its client reads for each task. In-process servers, no subprocess."""

import json

import pytest
from avlib import board
from opened import open_page
from server_support import board_page, own_host, page

pytestmark = pytest.mark.pure


def test_a_numeric_permission_request_id_reaches_the_drawer_as_the_string_act_step_takes(servers, tmp_path, monkeypatch):
    # acp keeps the agent's JSON-RPC id as sent, and agents number them (tests/av/fake_acp.py does);
    # act.step refuses an Allow or a Deny whose request is not a string.
    project = tmp_path / "north"
    open_page(board_page(project))
    request = {"id": 7, "title": "Run ls", "shown": "ls", "allow": "once", "deny": "no"}
    data = {"issues": [{"id": "same", "title": "north task"}], "agents": {"same": {"request": request}}}
    monkeypatch.setattr(board, "collect", lambda project: ("seed", data))
    hub = board.hub_path()
    hub.parent.mkdir(parents=True, exist_ok=True)
    hub.write_text("<html>hub</html>")
    signed = open_page(hub)
    status, _, body = page("GET", f"/p/{signed}/joined/board.json", host=own_host(signed))
    assert status == 200, body
    assert json.loads(body)["tasks"][0]["pending"]["id"] == "7"
