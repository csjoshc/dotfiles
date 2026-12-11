"""What a served page carries for the editor of a doc: a doc's page loads the edit client after the shell's
own script and marks the doc's root with the revision of the bytes it shows, and a page of any other kind
carries neither. The real listeners (the `servers` fixture in conftest.py) and real files under tmp_path; the
request helpers are in server_support.py. Not marked pure: a doc's page renders the doc, which starts
cmark-gfm."""

import json
from html.parser import HTMLParser

import pytest
from avlib import diff
from avlib.board import paths, repos
from opened import open_page
from server_support import open_app, own_host, page, tags


def served(signed: str, host: str | None = None) -> str:
    """The shell page a browser is answered at a page's address, asked under `host`: 127.0.0.1, where a
    markdown doc is, unless the test names another."""
    status, kind, body = page("GET", f"/p/{signed}/", host=host)
    assert (status, kind) == (200, "text/html; charset=utf-8")
    return body.decode()


def scripts(html: str) -> list[tuple[str | None, str | None]]:
    """(type, src) of each script of a page, in the order the page names them."""
    return [(tag.get("type"), tag.get("src")) for tag in tags(html, "script")]


def doc_root(html: str) -> tuple[dict, str]:
    """The doc's root as a page holds it: its attributes, and the words it shows, one space between them."""
    held: list[dict] = []
    words: list[str] = []

    class Root(HTMLParser):
        inside = False

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag == "main":
                held.append(dict(attrs))
                self.inside = True

        def handle_endtag(self, tag: str) -> None:
            if tag == "main":
                self.inside = False

        def handle_data(self, data: str) -> None:
            if self.inside:
                words.extend(data.split())

    Root().feed(html)
    [attributes] = held
    return attributes, " ".join(words)


def test_only_a_doc_page_loads_the_edit_client(servers, tmp_path, monkeypatch):
    work = tmp_path / "work"
    report = "<html><body><p>Sales rose.</p></body></html>"
    changes = diff.page_path(work / "repo", [])
    for folder in (work / "notes", work / "site", work / "app", changes.parent):
        folder.mkdir(parents=True)
    (work / "notes" / "plan.md").write_text("# Plan\n\nOne.\n")
    (work / "site" / "report.html").write_text(report)
    changes.write_text(report)

    signed = open_page(work / "notes" / "plan.md")
    # After the shell's own script, so the shell has run when the client starts.
    assert scripts(served(signed)) == [
        ("module", f"/p/{signed}/client/shell.js"),
        ("module", f"/p/{signed}/client/edit/main.js"),
    ]
    # The page's own client route answers it as a script a browser runs as a module.
    status, kind, module = page("GET", f"/p/{signed}/client/edit/main.js")
    assert (status, kind) == (200, "text/javascript") and module

    others = {
        "an HTML page": open_page(work / "site" / "report.html"),
        "a diff": open_page(changes),
        "an app": open_app(servers, work / "app")["id"],
    }
    for what, other in others.items():
        shell = served(other, own_host(other))
        assert scripts(shell) == [("module", f"/p/{other}/client/shell.js")], what
        assert "data-rev" not in shell, what

    dist = tmp_path / "web"
    manifest = dist / ".vite" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"src/main.jsx": {"file": "assets/index.js"}}))
    monkeypatch.setenv("AV_WEB_DIST", str(dist))
    repos.write_hub()
    hub = open_page(paths.hub_path())
    shell = served(hub, own_host(hub))
    assert 'id="board-root"' in shell and "/client/edit/" not in shell and "data-rev" not in shell


@pytest.mark.slow
def test_a_served_doc_carries_the_revision_of_the_bytes_it_shows(servers, tmp_path):
    doc = tmp_path / "plan.md"
    doc.write_bytes(b"# Plan\n\nOne.\n")
    signed = open_page(doc)
    # The SHA-256 of those bytes, in hex.
    one = "40c9f6da7ea56d0ae851a7114f073945adaf8903e44383452f4111abcdb86a5d"
    assert doc_root(served(signed)) == ({"class": "av-doc", "data-rev": one}, "Plan One.")

    # Of the bytes as they are on disk, CRLF line ends and all, and of the file as it is at each serve.
    doc.write_bytes(b"# Plan\r\n\r\nTwo.\r\n")
    two = "d941cd36c83bfc5d8944e1507104b20de828d9b80386fe772f132286ab17d05a"
    assert doc_root(served(signed)) == ({"class": "av-doc", "data-rev": two}, "Plan Two.")

    # A doc av reads no revision of (its path is a link now) is marked with an empty one, and its page
    # still loads the client, which is what says why it is not edited.
    kept = tmp_path / "kept.md"
    kept.write_bytes(b"# Plan\n\nKept.\n")
    doc.unlink()
    doc.symlink_to(kept)
    linked = served(signed)
    assert doc_root(linked) == ({"class": "av-doc", "data-rev": ""}, "Plan Kept.")
    assert scripts(linked)[-1] == ("module", f"/p/{signed}/client/edit/main.js")
