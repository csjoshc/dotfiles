"""Pages opened through the API, as `av page` and `av doc` open them, for the test files that ask a
listener for one. Not in conftest.py: that loads no av code (conftest_test.py)."""

import http.client
import json

from avlib import core


def open_page(subject) -> str:
    """The signed id of a page opened for the file `subject`."""
    c = http.client.HTTPConnection(core.HOST, core.api_port(), timeout=5)
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {core.token()}"}
    c.request("POST", "/api/show", json.dumps({"path": str(subject)}), headers)
    return json.loads(c.getresponse().read())["id"]


def page_of(subject) -> str:
    """The page id of a page opened for `subject`: the part of its signed id before the dot."""
    return open_page(subject).partition(".")[0]


def frame_host(page_id) -> str:
    """The Host header a browser sends for a page's content."""
    return f"{page_id}.localhost:{core.content_port()}"
