"""Checks that need a real process (an external renderer) — unmarked, so they can't be pure."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from avlib import render

CLIENT = Path(__file__).resolve().parents[2] / "av/client"


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="cmark-gfm not installed")
def test_render_markdown(tmp_path):
    # red-first: exempt preservation; it held before blocks named their lines, and reads past the attribute now
    f = tmp_path / "t.md"
    f.write_text("# hi\n\n- a\n- b\n")
    html = render.render_markdown(f)
    assert ">hi</h1>" in html
    assert ">a</li>" in html


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="cmark-gfm not installed")
def test_front_matter_shows_as_a_block_of_yaml_not_a_heading(tmp_path):
    # red-first: exempt preservation; it held before blocks named their lines, and reads past the attribute now
    f = tmp_path / "t.md"
    f.write_text("---\ntags: [a, b]\n---\n# Title\n\ntext\n")
    html = render.render_markdown(f)
    assert '<code class="language-yaml">tags: [a, b]\n</code></pre>' in html
    assert "<hr" not in html and "<h2" not in html
    assert ">Title</h1>" in html



@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="cmark-gfm not installed")
def test_a_rule_that_does_not_open_the_file_is_a_rule(tmp_path):
    # red-first: exempt preservation; it held before blocks named their lines, and reads past the attribute now
    f = tmp_path / "t.md"
    f.write_text("intro\n\n---\n\nmore\n")
    assert "<hr " in render.render_markdown(f)



@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="cmark-gfm not installed")
def test_each_block_says_which_lines_of_the_file_it_is_from(tmp_path):
    f = tmp_path / "t.md"
    f.write_text("# hi\n\nfirst line\nsecond line\n\n- a\n- b\n")
    html = render.render_markdown(f)
    assert '<h1 data-sourcepos="1:1-1:4">hi</h1>' in html
    assert '<p data-sourcepos="3:1-4:11">first line\nsecond line</p>' in html
    assert '<li data-sourcepos="6:1-6:3">a</li>' in html



@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="cmark-gfm not installed")
def test_a_block_after_front_matter_keeps_the_line_it_has_in_the_file(tmp_path):
    f = tmp_path / "t.md"
    f.write_text("---\ntags: [a, b]\n---\n# Title\n\ntext\n")
    html = render.render_markdown(f)
    assert '<h1 data-sourcepos="4:1-4:7">Title</h1>' in html
    assert '<p data-sourcepos="6:1-6:4">text</p>' in html



@pytest.mark.skipif(not (shutil.which("cmark-gfm") and shutil.which("node")), reason="missing: cmark-gfm or node")
def test_the_client_reads_the_place_the_renderer_gives_each_block(tmp_path):
    """The two sides of one contract, with no browser between them: what cmark-gfm writes for a block goes to
    the function the page calls for it."""
    f = tmp_path / "t.md"
    f.write_text("---\ntags: [a]\n---\n# hi\n\nfirst line\nsecond line\n\n- a\n- b\n\nlast\n")
    places = re.findall(r'<(?:h1|p|li) data-sourcepos="([^"]+)"', render.render_markdown(f))
    driver = tmp_path / "driver.mjs"
    driver.write_text(
        f"import {{ sourceLines }} from {json.dumps(str(CLIENT / 'capture.js'))}\n"
        "console.log(JSON.stringify(JSON.parse(process.argv[2]).map((place) => sourceLines([place]))))\n"
    )
    # boundary reason: Node runs the client capture the test is about
    read = subprocess.run(["node", str(driver), json.dumps(places)], capture_output=True, text=True, timeout=30)
    assert read.returncode == 0, read.stderr
    # The heading, the two-line paragraph, the two items and the last paragraph, by their lines in the file.
    assert json.loads(read.stdout) == ["4", "6-7", "9", "10", "12"]
    # The attribute's name is a literal on both sides: the page finds a block by it.
    assert "[data-sourcepos]" in (CLIENT / "capture.js").read_text()



@pytest.mark.skipif(not shutil.which("node"), reason="Node.js not installed")
def test_every_client_file_parses():
    """No linter reads the client; a stray brace would end commenting on every page."""
    files = sorted(p for p in CLIENT.rglob("*") if p.is_file())
    assert files, f"no client file in {CLIENT}"
    for file in files:
        # boundary reason: Node parses each client file
        checked = subprocess.run(["node", "--check", str(file)], capture_output=True, text=True)
        assert checked.returncode == 0, checked.stderr



@pytest.mark.pure
def test_a_cmark_that_hangs_or_fails_is_a_clear_error_in_bounded_time(monkeypatch):
    """A hung cmark held every doc save's answer and the watch; a failing one raised CalledProcessError,
    which no caller that answers a renderer's RuntimeError caught."""
    monkeypatch.setattr(render.shutil, "which", lambda name: f"/bin/{name}")
    asked: list[float | None] = []

    def hangs(args, **kw):
        asked.append(kw.get("timeout"))
        raise subprocess.TimeoutExpired(args, kw["timeout"])

    monkeypatch.setattr(render.subprocess, "run", hangs)
    with pytest.raises(RuntimeError, match="cmark-gfm did not answer"):
        render.render_text("# hi\n")
    assert asked and asked[0] is not None

    def fails(args, **kw):
        return subprocess.CompletedProcess(args, 2, b"", b"bad extension\n")

    monkeypatch.setattr(render.subprocess, "run", fails)
    with pytest.raises(RuntimeError, match="cmark-gfm exited 2: bad extension"):
        render.render_text("# hi\n")

