"""The board live test's state read (tests/av/live/board_e2e_live.py, Board.state), against a stand-in shell.

The live test itself runs only under tests/live.sh with a real agent; this checks, with no agent, that its
waits can see a task's state whether or not the shell serves the one board's board.json yet.
"""

import http.server
import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "live"))

import board_e2e_live  # noqa: E402

CHIP = '<span class="orch-mark orch-badge" data-state="working" title="Working">'
PAGE = f'<article class="orch-detail" id="b-e2e-1"><p class="orch-facts">{CHIP}</p></article>'


def shell(port: int, answer: dict | None) -> http.server.HTTPServer:
    """A stand-in shell on port: board.json answers `answer`, or 404 when it is None."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = json.dumps(answer).encode() if answer is not None else b"not found"
            self.send_response(200 if answer is not None else 404)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.HTTPServer((board_e2e_live.core.HOST, port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def board(tmp_path):
    b = board_e2e_live.Board(tmp_path)
    b.page = tmp_path / "board.html"
    b.page.write_text(PAGE)
    b.hub_signed, b.hub_host = "hub.sig", f"hub.localhost:{b.port + 1}"
    return b


@pytest.mark.pure
def test_the_page_chip_is_read_while_board_json_is_not_served(board):
    server = shell(board.port + 1, None)
    try:
        assert board.state("e2e-1") == "working"
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.slow
@pytest.mark.pure
def test_board_json_is_read_once_the_shell_serves_it(board):
    server = shell(board.port + 1, {"tasks": [{"id": "e2e-1", "state": "needs_you"}]})
    try:
        assert board.state("e2e-1") == "needs_you"
    finally:
        server.shutdown()
        server.server_close()
