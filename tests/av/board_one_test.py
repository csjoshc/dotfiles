"""A per-repo board's page answers its GET with a 302 to the one board's page filtered to that repo
(routes/board_web.py), and the repo keys the filter names survive a listener restart. Pure,
in-process, through the `servers` listeners — no browser, no bd."""

import http.client
import json

import pytest
from avlib import core
from avlib.board import paths, repos
from fake_bd import answer_reads
from opened import open_page
from server_doubles_support import board_page
from server_support import own_host, page

pytestmark = pytest.mark.pure


def test_a_per_repo_board_redirects_to_the_one_board(servers, tmp_path, monkeypatch):
    """302 to the one board's own address, `#repo=` the page id of the repo's board page row — the
    key board.json names it by. With no page of the one board yet, this GET makes it first, as
    `av board --all` does: the hub's file written, then its page registered."""
    answer_reads(monkeypatch, lambda project, *args: None)
    signed = open_page(board_page(tmp_path / "proj"))
    conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    conn.request("GET", f"/p/{signed}/", headers={"Host": own_host(signed)})
    answer = conn.getresponse()
    assert answer.status == 302
    hub_page = repos.hub_page()
    assert hub_page is not None  # the GET made the one board's page, which the Location names
    hub_signed = core.sign(hub_page)
    assert answer.getheader("Location") == (
        f"http://{own_host(hub_signed)}/p/{hub_signed}/#repo={signed.partition('.')[0]}"
    )
    answer.read()
    # The page this GET made is the one board's one page: the same GET lands on the same address.
    conn.request("GET", f"/p/{signed}/", headers={"Host": own_host(signed)})
    again = conn.getresponse()
    assert (again.status, again.getheader("Location")) == (302, answer.getheader("Location"))
    again.read()


def test_repo_keys_survive_a_restart(servers, listeners, tmp_path, monkeypatch):
    # red-first: exempt preservation; a restart leaves the registry's rows untouched before and after
    # the change — what the ids now name, the redirect's filter, is the test above's to pin.
    """board.json names each repo by the page id of its board's page row. A restart of the listeners
    leaves the same rows in the registry, so the keys are the same before and after it."""
    answer_reads(monkeypatch, lambda project, *args: None)
    for name in ("one", "other"):
        open_page(board_page(tmp_path / name))
    hub = paths.hub_path()
    hub.parent.mkdir(parents=True, exist_ok=True)
    hub.write_text("<html><body><p>The one board.</p></body></html>")
    signed = open_page(hub)

    def keys() -> list:
        status, _, body = page("GET", f"/p/{signed}/board.json", host=own_host(signed))
        assert status == 200
        return sorted(row["key"] for row in json.loads(body)["repos"])

    before = keys()
    start, stop = listeners
    stop()
    start()
    assert keys() == before

