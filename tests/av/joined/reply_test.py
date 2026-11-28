import pytest
from avlib import act

pytestmark = pytest.mark.e2e


def test_reply_reaches_selected_repository(joined_page, monkeypatch):
    # red-first: exempt preservation; the reply behaves as before, the test now waits for the drawer it fills.
    page, url, data = joined_page
    calls = []
    def send(project, bead, text, changed):
        calls.append((project, bead, text))
        return {"done": True, "said": "Sent"}

    monkeypatch.setattr(act, "reply", send)
    page("open", url + "/joined/")
    page("find", "role", "button", "click", "--name", "north task")
    # The drawer opens on the hash change the click makes, after the click returns.
    page("wait", "textarea")
    page("fill", "textarea", "Please continue")
    page("find", "role", "button", "click", "--name", "Send reply")
    page("wait", "--text", "Sent")
    assert calls == [(next(iter(data)), "same", "Please continue")]
