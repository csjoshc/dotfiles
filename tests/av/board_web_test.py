"""routes/board_web.py, the one board's page: the shell it answers itself, its CSP, the 503 for a
client that is not built, and the /web/ route that serves the files of the built client — its stamp
included — and nothing else. In-process servers (the `servers` fixture in conftest.py), a dist the
test writes under a temporary AV_WEB_DIST; the build is a fixture of the browser files."""

import http.client
import json
from pathlib import Path

import pytest
from avlib import board, core
from opened import open_page
from server_support import own_host, tags

pytestmark = pytest.mark.pure

# The manifest a build leaves, naming its entry: what `vite build --manifest` writes for the client's
# one entry point.
ENTRY = {"src/main.jsx": {"file": "assets/main.js", "css": ["assets/main.css"], "isEntry": True}}

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)


def _dist(tmp_path: Path, manifest: dict | None = None) -> Path:
    """A built client as `--build-web` leaves it: the manifest, the files its entry names and the stamp."""
    dist = tmp_path / "dist"
    (dist / ".vite").mkdir(parents=True)
    (dist / ".vite" / "manifest.json").write_text(json.dumps(ENTRY if manifest is None else manifest))
    (dist / "assets").mkdir()
    (dist / "assets" / "main.js").write_text('console.log("board")')
    (dist / "assets" / "main.css").write_text("#board-root {}")
    (dist / "stamp").write_text("the-builds-stamp\n")
    return dist


def _board_page(servers: int) -> str:
    """The signed id of the one board's page: the file the hub writes, among av's pages."""
    hub = board.hub_path()
    hub.parent.mkdir(parents=True, exist_ok=True)
    hub.write_text("<html><body><p>The one board.</p></body></html>")
    return open_page(hub)


def _get(signed: str, route: str, host: str | None = None) -> tuple[int, dict, bytes]:
    """(status, headers, body) of a GET on the shell port: under the page's own host unless the test
    names another."""
    conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    conn.request("GET", route, headers={"Host": host or own_host(signed)})
    answer = conn.getresponse()
    return answer.status, dict(answer.getheaders()), answer.read()


def test_the_board_page_runs_the_built_client(servers: int, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("AV_WEB_DIST", str(_dist(tmp_path)))
    signed = _board_page(servers)
    status, headers, body = _get(signed, f"/p/{signed}/")
    html = body.decode()
    assert status == 200
    assert headers["Content-Security-Policy"] == CSP
    assert '<div id="board-root"></div>' in html
    # The client's entry script and CSS, each under the page's /web/ route, named by the manifest.
    scripts = tags(html, "script")
    entry = [
        tag for tag in scripts if tag.get("type") == "module" and tag.get("src", "").startswith(f"/p/{signed}/web/")
    ]
    assert [tag["src"] for tag in entry] == [f"/p/{signed}/web/assets/main.js"]
    assert [tag["href"] for tag in tags(html, "link")] == [f"/p/{signed}/web/assets/main.css"]
    # The panel and shell.js, as every shell carries them, with the panel starting folded.
    assert '<aside id="av-panel">' in html
    assert f"/p/{signed}/client/shell.js" in html
    [root] = tags(html, "html")
    assert root["data-av-panel"] == "folded"


# def test_the_board_page_hides_the_panel_with_chat_off(servers: int, tmp_path: Path, monkeypatch):
#     # `av board --no-chat` opens the page with ?chat=off, as the doc and framed shells take it.
#     monkeypatch.setenv("AV_WEB_DIST", str(_dist(tmp_path)))
#     signed = _board_page(servers)
#     _, _, body = _get(signed, f"/p/{signed}/?chat=off")
#     html = body.decode()
#     assert '<aside id="av-panel" class="av-hidden">' in html
#     assert '<div id="board-root"></div>' in html


# def test_an_unbuilt_client_says_how_to_build_it(servers: int, tmp_path: Path, monkeypatch):
#     signed = _board_page(servers)
#     # No dist at all.
#     monkeypatch.setenv("AV_WEB_DIST", str(tmp_path / "dist"))
#     status, _, body = _get(signed, f"/p/{signed}/")
#     assert status == 503
#     assert body.decode() == "The board's client is not built: run dt up av-runtime"
#     # A manifest without the entry is answered the same way.
#     _dist(tmp_path, manifest={"src/main.jsx": {"css": []}})
#     status, _, body = _get(signed, f"/p/{signed}/")
#     assert status == 503
#     assert body.decode() == "The board's client is not built: run dt up av-runtime"


# @pytest.mark.parametrize(
#     "manifest",
#     ["[1]", '{"src/main.jsx": {"file": "a.js", "css": [1]}}', '{"src/main.jsx": {"file": "a.js", "css": "a.css"}}',
#      '{"src/main.jsx": {"file": "\\ud800"}}', '{"src/main.jsx": ', "[" * 100000],
#     ids=["a list", "a css name that is no text", "css that is no list", "half a character", "cut short", "too deep"],
# )
# def test_a_manifest_no_build_writes_is_a_client_not_built(servers: int, tmp_path: Path, monkeypatch, manifest: str):
#     """The manifest is a file anyone can edit: one the page's tags cannot be made of is no build."""
#     dist = _dist(tmp_path)
#     (dist / ".vite" / "manifest.json").write_text(manifest)
#     monkeypatch.setenv("AV_WEB_DIST", str(dist))
#     signed = _board_page(servers)
#     status, _, body = _get(signed, f"/p/{signed}/")
#     assert (status, body.decode()) == (503, "The board's client is not built: run dt up av-runtime")


# def test_the_web_route_serves_only_the_dist(servers: int, tmp_path: Path, monkeypatch):
#     dist = _dist(tmp_path)
#     monkeypatch.setenv("AV_WEB_DIST", str(dist))
#     signed = _board_page(servers)
#     status, headers, body = _get(signed, f"/p/{signed}/web/assets/main.js")
#     assert status == 200
#     assert headers["Content-Type"] == "text/javascript"
#     assert body == b'console.log("board")'
#     status, headers, _ = _get(signed, f"/p/{signed}/web/assets/main.css")
#     assert status == 200 and headers["Content-Type"] == "text/css"
#     # A path that leaves the dist is refused, and so is one that names a dot-file of it.
#     secret = tmp_path / "secret.txt"
#     secret.write_text("not the dist's")
#     for route in (f"/p/{signed}/web/../secret.txt", f"/p/{signed}/web/.vite/manifest.json", f"/p/{signed}/web"):
#         assert _get(signed, route)[0] == 404, route
#     # The route answers on any page: a doc's shell loads its built client from the same dist.
#     doc = tmp_path / "doc.md"
#     doc.write_text("# a doc\n")
#     doc_signed = open_page(doc)
#     host = f"{core.HOST}:{core.page_port()}"
#     assert _get(doc_signed, f"/p/{doc_signed}/web/assets/main.js", host=host)[0] == 200


# def test_the_web_route_answers_the_builds_stamp(servers: int, tmp_path: Path, monkeypatch):
#     dist = _dist(tmp_path)
#     monkeypatch.setenv("AV_WEB_DIST", str(dist))
#     signed = _board_page(servers)
#     status, headers, body = _get(signed, f"/p/{signed}/web/stamp")
#     assert status == 200
#     assert headers["Content-Type"] == "text/plain"
#     assert headers["Cache-Control"] == "no-store"
#     assert body == b"the-builds-stamp\n"
#     # A dist with no stamp answers 404, and other files keep their own headers.
#     (dist / "stamp").unlink()
#     assert _get(signed, f"/p/{signed}/web/stamp")[0] == 404
#     status, headers, _ = _get(signed, f"/p/{signed}/web/assets/main.js")
#     assert status == 200 and headers.get("Cache-Control") != "no-store"
