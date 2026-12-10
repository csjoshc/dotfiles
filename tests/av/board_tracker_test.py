"""AV's signed board routes against disposable real Beads trackers."""

import http.client
import json
import os
import shutil
import subprocess
import time

import pytest
from avlib import core
from avlib.board import paths, repos
from opened import open_page
from server_doubles_support import board_page
from server_support import as_the_shell, own_host, page


@pytest.mark.e2e
@pytest.mark.skipif(not shutil.which("bd"), reason="missing: bd")
def test_creating_from_one_board_writes_only_to_its_real_tracker(servers, tmp_path, monkeypatch):
    for name in os.environ.copy():
        if name.startswith(("BEADS_", "BD_", "DOLT_")):
            monkeypatch.delenv(name)

    def tracker(name):
        root = tmp_path / name
        root.mkdir()
        subprocess.run(["git", "init", "-q", "."], cwd=root, check=True)
        subprocess.run(
            ["bd", "init", "--skip-agents", "--skip-hooks", "--prefix", name],
            cwd=root, check=True, capture_output=True, text=True, timeout=120,
        )
        return root

    def issues(root):
        result = subprocess.run(
            ["bd", "export"], cwd=root, check=True, capture_output=True, text=True, timeout=120
        )
        return [
            row for line in result.stdout.splitlines() if line.strip()
            if (row := json.loads(line)).get("_type", "issue") == "issue"
        ]

    north, south = tracker("north"), tracker("south")
    north_board, south_board = board_page(north), board_page(south)
    repo = open_page(north_board).partition(".")[0]
    open_page(south_board)
    hub = paths.hub_path()
    hub.parent.mkdir(parents=True, exist_ok=True)
    hub.write_text("<html><body><p>The one board.</p></body></html>")
    signed = open_page(hub)
    title = "Explain the parser errors"
    details = "As a maintainer, I want the board to retain the full story."
    host = own_host(signed)

    conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=60)
    try:
        conn.request(
            "POST", f"/p/{signed}/create", json.dumps({"repo": repo, "title": title, "details": details}),
            {"Host": host, **as_the_shell(host)},
        )
        response = conn.getresponse()
        body = response.read()
        assert response.status == 200, body
    finally:
        conn.close()

    made = json.loads(body)
    assert made["done"] is True, made
    [bead] = issues(north)
    assert (bead["id"], bead["title"], bead["description"], bead["status"]) == (made["bead"], title, details, "open")
    assert issues(south) == []
    # The task shows on the one board, under the repo it was made in: a per-repo page holds only the
    # record that registers its row (`board.write_hub`).
    key = repo  # the per-repo page id is the repo's key on the one board
    hub = open_page(repos.write_hub())
    # The snapshot is the collect of each repo's last refresh, and the change the create makes arrives
    # as the page's event: wait for it as an open page would rather than at the moment of the post.
    deadline = time.monotonic() + 30
    while True:
        try:
            status, _, shown = page("GET", f"/p/{hub}/board.json", host=own_host(hub))
        except TimeoutError:
            # board.json answers from each repo's export, which a busy machine can take longer than one
            # request's socket timeout; a page would simply keep waiting, and the deadline still ends it.
            if time.monotonic() > deadline:
                raise
            continue
        assert status == 200, shown
        tasks = json.loads(shown)["tasks"]
        mine = [(task["repo"], task["title"]) for task in tasks if task["id"] == made["bead"]]
        if mine or time.monotonic() > deadline:
            break
        time.sleep(0.05)
    assert mine == [(key, title)]
    assert [task for task in tasks if task["repo"] != key and task["title"] == title] == []
