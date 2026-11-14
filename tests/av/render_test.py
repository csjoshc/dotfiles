"""Rendering checks that need an external tool — unmarked: they start a process, so they can't be pure."""

import shutil
import subprocess

import pytest
from avlib import pages, render


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="cmark-gfm not installed")
def test_render_markdown(tmp_path):
    f = tmp_path / "t.md"
    f.write_text("# hi\n\n- a\n- b\n")
    html = render.render_markdown(f)
    assert "<h1>hi</h1>" in html
    assert "<li>a</li>" in html


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")
def test_page_client_script_parses(tmp_path):
    """The client is one raw string no linter reads; a stray brace would end commenting on every page."""
    # red-first: exempt it guards the script's syntax, which is valid before and after this change
    script = tmp_path / "client.js"
    script.write_text('const AV_ID = "x";\n' + pages._CLIENT_JS)
    checked = subprocess.run(["node", "--check", str(script)], capture_output=True, text=True)
    assert checked.returncode == 0, checked.stderr
