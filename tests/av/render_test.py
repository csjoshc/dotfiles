"""Checks that need a real process (an external renderer) — unmarked, so they can't be pure."""

import shutil
import subprocess
from pathlib import Path

import pytest
from avlib import render

CLIENT = Path(__file__).resolve().parents[2] / "av/client"


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="cmark-gfm not installed")
def test_render_markdown(tmp_path):
    f = tmp_path / "t.md"
    f.write_text("# hi\n\n- a\n- b\n")
    html = render.render_markdown(f)
    assert "<h1>hi</h1>" in html
    assert "<li>a</li>" in html


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")
def test_every_client_file_parses():
    """No linter reads the client; a stray brace would end commenting on every page."""
    files = sorted(p for p in CLIENT.rglob("*") if p.is_file())
    assert files, f"no client file in {CLIENT}"
    for file in files:
        checked = subprocess.run(["node", "--check", str(file)], capture_output=True, text=True)
        assert checked.returncode == 0, checked.stderr
