"""cmark-gfm rendering — unmarked: it starts a process, so it can't be pure."""

import shutil

import pytest
from avlib import render


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="cmark-gfm not installed")
def test_render_markdown(tmp_path):
    f = tmp_path / "t.md"
    f.write_text("# hi\n\n- a\n- b\n")
    html = render.render_markdown(f)
    assert "<h1>hi</h1>" in html
    assert "<li>a</li>" in html
