"""Page templates and rendering dispatch. Pure except the cmark-gfm cases."""

import re

import pytest
from avlib import pages, render

pytestmark = pytest.mark.pure


def test_kind_of():
    from pathlib import Path

    assert render.kind_of(Path("a.md")) == "doc"
    assert render.kind_of(Path("a.txt")) == "doc"
    assert render.kind_of(Path("a.html")) == "page"
    with pytest.raises(ValueError):
        render.kind_of(Path("a.py"))


def test_doc_page_has_signed_id_and_panel():
    html = pages.doc_page("t", "<p>hi</p>", "sig.ned")
    assert "/p/sig.ned/" in html
    assert "av-panel" in html
    assert "<p>hi</p>" in html


def test_doc_page_no_chat():
    html = pages.doc_page("t", "", "s.ig", chat=False)
    assert "av-hidden" in html


def test_wrap_user_page_injects_before_body_close():
    html = "<html><body><h1>mine</h1></body></html>"
    out = pages.wrap_user_page(html, "s.ig")
    assert out.index("<h1>mine</h1>") < out.index("av-panel") < out.index("</body>")
    assert "av-float" in out  # user pages get the floating panel


def test_wrap_user_page_without_body_tag():
    out = pages.wrap_user_page("<p>fragment</p>", "s.ig")
    assert "av-panel" in out


def test_a_page_loads_the_client_by_url():
    doc = pages.doc_page("t", "<p>hi</p>", "sig.ned")
    wrapped = pages.wrap_user_page("<html><body><h1>mine</h1></body></html>", "oth.er")
    for html, signed in ((doc, "sig.ned"), (wrapped, "oth.er")):
        # One script element, loaded from under the page's own id, with no code of its own.
        [(attributes, code)] = re.findall(r"<script\b([^>]*)>(.*?)</script>", html, re.DOTALL)
        assert f'src="/p/{signed}/client/shell.js"' in attributes
        assert code == ""
