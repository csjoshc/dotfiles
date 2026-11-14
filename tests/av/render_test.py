"""Checks that need a real process (an external renderer, a pane's own) — unmarked, so they can't be pure."""

import shlex
import shutil
import subprocess
import sys
import time

import pytest
from avlib import pages, render

import av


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


def test_a_pane_counts_as_open_until_its_renderer_exits(tmp_path):
    """The lock has to outlive the exec into the renderer and go when that process does, however it ends."""
    lock, started = tmp_path / "plan.lock", tmp_path / "started"
    renderer = ["sh", "-c", f"touch {shlex.quote(str(started))}; exec sleep 30"]
    pane = subprocess.Popen([sys.executable, av.__file__, "pane", str(lock), *renderer])
    try:
        deadline = time.monotonic() + 5
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert started.exists() and av.pane_open(lock)
    finally:
        pane.kill()
        pane.wait()
    assert not av.pane_open(lock)
