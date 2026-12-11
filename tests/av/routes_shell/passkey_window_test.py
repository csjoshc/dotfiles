"""routes/shell.py, the passkey window: a challenge answered only under localhost, once, by its own
script, and the passkey a board registers through it. In-process servers, no subprocess."""

import json
import sys
from pathlib import Path

import pytest

# This file names the webauthn fixtures itself: run alone (not in a batch whose earlier files put
# the path here), importing make_fixtures first would fail before server_support gets its turn.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "webauthn"))
import make_fixtures
from avlib import core, passkey
from avlib.board import paths
from opened import open_page
from server_doubles_support import Gh, board_page
from server_support import own_host, page, send, window

pytestmark = pytest.mark.pure


def _hub_and_repo(tmp_path) -> tuple[str, str]:
    """The one board's signed id and the key a post on it names its repo by."""
    path = paths.hub_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("<html><body><p>The one board.</p></body></html>")
    return open_page(path), open_page(board_page(tmp_path / "proj")).partition(".")[0]


def test_the_passkey_window_answers_under_localhost_alone(servers, tmp_path, monkeypatch):
    Gh(monkeypatch)
    signed, repo = _hub_and_repo(tmp_path)
    ticket = json.loads(page("POST", f"/p/{signed}/pull", {"repo": repo, "bead": "p-1"}, own_host(signed))[2])[
        "passkey"
    ]["ticket"]
    status, content_type, body = window("GET", ticket)
    assert (status, content_type) == (200, "text/html; charset=utf-8")
    # It says which merge a touch confirms, and carries the options its script asks the browser with.
    assert b"Merge pull request #7 of o/r at 5f2c1e0" in body and ticket.encode() in body
    # Only its own script posts the answer.
    for header in (
        {"Origin": f"http://{own_host(signed)}"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Content-Type": "text/plain"},
    ):
        assert window("POST", ticket, {"id": "x"}, header)[0] == 403
    # The same routes under another host, and other routes under localhost, answer nothing.
    assert send(core.page_port(), "GET", f"/passkey/{ticket}", own_host(signed), {})[0] == 403
    assert send(core.page_port(), "GET", f"/p/{signed}/", f"localhost:{core.page_port()}", {})[0] == 404
    assert window("GET", "nope")[0] == 404
    # One answer per challenge; once answered, its page is gone.
    assert window("POST", ticket, {"id": "x"})[0] == 200
    assert window("POST", ticket, {"id": "y"})[0] == 400 and window("GET", ticket)[0] == 404


def test_a_passkey_is_registered_from_the_window_for_the_panels_challenge(servers, tmp_path, monkeypatch):
    Gh(monkeypatch)
    passkey.store_path().unlink()
    signed, repo = _hub_and_repo(tmp_path)
    step = json.loads(page("POST", f"/p/{signed}/pull", {"repo": repo, "bead": "p-1"}, own_host(signed))[2])["passkey"]
    assert step["registered"] is False and passkey.bound(step["register"]) == ("register", None)
    answer = {"credential": make_fixtures.registration(step["register"], origin=passkey.origin()), "assertion": None}
    assert window("POST", step["register"], answer)[0] == 200
    status, _, body = page(
        "POST", f"/p/{signed}/register", {"repo": repo, "ticket": step["register"]}, own_host(signed)
    )
    assert (status, json.loads(body)) == (200, {"done": True, "said": "Passkey registered."})
    assert passkey.registered()
    # A browser that cannot use a passkey here says so through the window, and the panel is told.
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert window("POST", ticket, {"error": "SecurityError: no"})[0] == 200
    said = json.loads(page("POST", f"/p/{signed}/register", {"repo": repo, "ticket": ticket}, own_host(signed))[2])[
        "said"
    ]
    assert said == "No passkey was registered: this browser cannot use a passkey here (SecurityError: no)."
    # Registration is a board's: another page's shell is refused.
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n")
    assert page("POST", f"/p/{open_page(doc)}/register", {"ticket": ticket})[0] == 400


def _merge_window_html(tmp_path, monkeypatch) -> str:
    """The passkey window for a merge, served as routes/shell.py serves it."""
    Gh(monkeypatch)
    signed, repo = _hub_and_repo(tmp_path)
    step = json.loads(page("POST", f"/p/{signed}/pull", {"repo": repo, "bead": "p-1"}, own_host(signed))[2])["passkey"]
    status, _, body = window("GET", step["ticket"])
    assert status == 200
    return body.decode()


def _script(html: str) -> str:
    """The window's inline module script."""
    return html.split('<script type="module">', 1)[1].split("</script>", 1)[0]


def test_missing_getpublickey_human_sentence(servers, tmp_path, monkeypatch):
    """A browser without the WebAuthn API is told the Chrome floor in words before any ceremony:
    the guard reads getPublicKey(), and the ceremony runs only when the API is there."""
    script = _script(_merge_window_html(tmp_path, monkeypatch))
    usable = script.split("const usable =", 1)[1].split(";", 1)[0]
    assert "PublicKeyCredential" in usable and "getPublicKey" in usable
    # Nothing is asked where it cannot be answered: the button is off, the sentence says why, and
    # the dialog is told rather than left waiting the challenge out.
    assert "if (usable) run();" in script and "else {" in script
    assert 'answer({ error: "this browser cannot use a passkey here" })' in script
    assert "This browser cannot use a passkey here, so none was asked for." in script
    assert "needs Chrome" in script


def test_chrome_requirement_labelled_up_front(servers, tmp_path, monkeypatch):
    """The Merge window labels the Chrome floor above its button, before the ceremony starts, and
    keeps the label alone in a browser that can use a passkey."""
    html = _merge_window_html(tmp_path, monkeypatch)
    # The label is put after the status line, which stands above the button: it reads first.
    assert html.index('id="said"') < html.index('id="go"')
    script = _script(html)
    assert 'label.textContent = usable ? floor :' in script
    assert script.index("said.after(label)") < script.index("if (usable) run()")

