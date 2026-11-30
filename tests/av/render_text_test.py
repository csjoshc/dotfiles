"""render.render_text: a string through cmark-gfm, its raw HTML escaped as a doc's is."""

import shutil

import pytest
from avlib import render


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="cmark-gfm not installed")
def test_render_text_escapes_raw_html():
    html = render.render_text("<script>alert(1)</script>\n\n**bold**\n\n[x](javascript:alert(1))\n")
    assert "<script>" not in html
    assert "javascript:" not in html
    assert "<!-- raw HTML omitted -->" in html
    assert "<strong>bold</strong>" in html
