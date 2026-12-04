"""The two pages the theme tests read. Their modules are imported inside the fixture: every file in this
directory loads this one, and test-impact reruns them when a file they loaded changes."""

import pytest


@pytest.fixture()
def two_pages(servers, tmp_path, monkeypatch):
    """A markdown doc and an HTML page, each open: (signed id, host) of the doc's shell and of the page's.
    They are on two origins, 127.0.0.1 and the page's own hostname."""
    from avlib import core, render
    from opened import open_page
    from server_support import own_host

    # contract: av/avlib/render.py, render_markdown(path) -> str: the body HTML cmark-gfm prints.
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>Plan</h1>\n")
    doc, report = tmp_path / "plan.md", tmp_path / "report.html"
    doc.write_text("# Plan\n")
    report.write_text("<p>Sales rose.</p>")
    signed = open_page(report)
    return (open_page(doc), f"{core.HOST}:{core.page_port()}"), (signed, own_host(signed))
