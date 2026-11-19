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


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="cmark-gfm not installed")
def test_front_matter_shows_as_a_block_of_yaml_not_a_heading(tmp_path):
    f = tmp_path / "t.md"
    f.write_text("---\ntags: [a, b]\n---\n# Title\n\ntext\n")
    html = render.render_markdown(f)
    assert '<pre><code class="language-yaml">tags: [a, b]\n</code></pre>' in html
    assert "<hr />" not in html and "<h2>" not in html
    assert "<h1>Title</h1>" in html


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="cmark-gfm not installed")
def test_a_rule_that_does_not_open_the_file_is_a_rule(tmp_path):
    f = tmp_path / "t.md"
    f.write_text("intro\n\n---\n\nmore\n")
    assert "<hr />" in render.render_markdown(f)


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")
def test_every_client_file_parses():
    """No linter reads the client; a stray brace would end commenting on every page."""
    files = sorted(p for p in CLIENT.rglob("*") if p.is_file())
    assert files, f"no client file in {CLIENT}"
    for file in files:
        checked = subprocess.run(["node", "--check", str(file)], capture_output=True, text=True)
        assert checked.returncode == 0, checked.stderr
