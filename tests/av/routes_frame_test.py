"""routes/frame.py, the content listener, and what a page's frame is given: the client files a page loads, an
HTML page's directory at the address its shell frames it from, and the frame of an app. In-process servers (the
`servers` fixture in conftest.py), no subprocess; the request helpers are in server_support.py."""

import urllib.parse
from pathlib import Path

import pytest
from avlib import core
from avlib.routes import common
from opened import open_page
from server_support import APP, open_app, own_host, page, send, tags

pytestmark = pytest.mark.pure

CLIENT = Path(__file__).resolve().parents[2] / "av/client"


def test_a_client_file_is_served_as_a_script(servers, tmp_path):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    status, content_type, body = page("GET", f"/p/{open_page(subject)}/client/shell.js")
    assert (status, content_type) == (200, "text/javascript")
    assert body == (CLIENT / "shell.js").read_bytes()


def test_a_path_outside_the_client_directory_is_refused(servers, tmp_path, monkeypatch):
    # red-first: exempt preservation; the handlers read CLIENT in routes.common now, so the test replaces it there.
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    client = tmp_path / "av" / "client"
    client.mkdir(parents=True)
    for name in ("client/shell.js", "client/.hidden.js", "client/.git/config.js", "private.js"):
        (client.parent / name).parent.mkdir(exist_ok=True)
        (client.parent / name).write_text("// served only from inside the client directory")
    monkeypatch.setattr(common, "CLIENT", client)
    signed = open_page(subject)
    # a server that refused every client path would pass the rest of this test, so take one first
    assert page("GET", f"/p/{signed}/client/shell.js")[0] == 200
    for path in (
        "../private.js",
        "%2e%2e/private.js",
        "..%2fprivate.js",
        "%2e%2e%2fprivate.js",
        "x/../../private.js",
        ".hidden.js",
        ".git/config.js",
        "%2ehidden.js",
        "",
        ".",
        "missing.js",
    ):
        assert page("GET", f"/p/{signed}/client/{path}")[0] == 404, path
    assert page("GET", f"/p/{signed}/client")[0] == 404



def test_the_shell_of_an_html_page_frames_it_from_the_content_port(servers, tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    # A name a URL cannot hold as it is.
    report = site / "third quarter #3.html"
    report.write_text('<html><body><h1 id="headline">Sales rose.</h1><script>var chartCode = 1</script></body></html>')
    signed = open_page(report)
    status, content_type, body = page("GET", f"/p/{signed}/", host=own_host(signed))
    assert (status, content_type) == (200, "text/html; charset=utf-8")
    shell = body.decode()
    for its_own in ("Sales rose.", "headline", "chartCode"):
        assert its_own not in shell, "the shell holds nothing of the page's markup"
    [frame] = tags(shell, "iframe")
    host = f"{signed.partition('.')[0]}.localhost:{core.content_port()}"
    # The shell loads the frame from data-src once it listens for the frame's first message.
    assert frame["data-src"] == f"http://{host}/third%20quarter%20%233.html"
    # At that address the content port serves the page's file.
    at_the_address = send(core.content_port(), "GET", "/third%20quarter%20%233.html", host, {})
    assert at_the_address[0] == 200 and b"Sales rose." in at_the_address[2]



def test_a_revoked_page_is_refused_by_the_content_port_too(servers, tmp_path):
    # The page id is inside the revoked URL, so the frame host must not keep serving it.
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<html><body>hi</body></html>")
    signed = open_page(site / "index.html")
    host = f"{signed.partition('.')[0]}.localhost:{core.content_port()}"
    assert send(core.content_port(), "GET", "/index.html", host, {})[0] == 200
    core.revoke(signed)
    assert send(core.content_port(), "GET", "/index.html", host, {})[0] == 403


def test_the_shell_of_an_app_frames_it_from_the_content_port(servers, tmp_path):
    opened = open_app(servers, tmp_path, f"{APP}/settings?tab=2&q=a%20b#billing")
    signed = opened["id"]
    url = urllib.parse.urlsplit(opened["url"])
    assert (url.scheme, url.netloc, url.path) == ("http", own_host(signed), f"/p/{signed}/")
    frame_host = f"{signed.partition('.')[0]}.localhost:{core.content_port()}"

    def frame(path) -> dict:
        status, content_type, body = page("GET", path, host=own_host(signed))
        assert (status, content_type) == (200, "text/html; charset=utf-8"), path
        [found] = tags(body.decode(), "iframe")
        return found

    # At the URL the API gave, the frame opens where the app was opened, to the letter.
    for shell in (f"{url.path}?{url.query}", f"{url.path}?{url.query}&chat=off"):
        assert frame(shell)["data-src"] == f"http://{frame_host}/settings?tab=2&q=a%20b#billing"
    # The app is named by its one URL, not by a file name.
    assert frame(f"{url.path}?{url.query}")["title"] == "http://localhost:5173"
    # A page opened at the app's first page says nothing of where, and frames that page.
    assert urllib.parse.urlsplit(open_app(servers, tmp_path)["url"]).query == ""
    assert frame(f"/p/{signed}/")["data-src"] == f"http://{frame_host}/"
    # Whatever a URL says of where the frame opens, the frame is on the page's own frame host.
    for where in ("//example.com/x", "@example.com/", "example.com", "http://example.com/", ".example.com/", ""):
        src = frame(f"/p/{signed}/?route={urllib.parse.quote(where, safe='')}")["data-src"]
        assert urllib.parse.urlsplit(src).netloc == frame_host, where

