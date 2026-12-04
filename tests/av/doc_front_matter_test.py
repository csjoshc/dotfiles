"""Front matter on a doc or a riddle note's page: folded away under a small disclosure, so the
page opens on the doc's own words, and still the block of yaml that keeps its lines when opened."""

import shutil

import pytest
from avlib import render

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")

FOLD = '<details class="av-front"><summary data-av-chrome>Front matter</summary>\n'


def test_front_matter_is_folded_under_a_disclosure_that_keeps_its_lines():
    html = render.render_bytes(b"---\ntitle: plan\n---\n# Plan\n\ntext\n")
    assert html.startswith(FOLD + '<pre data-sourcepos="1:1-3:3"><code class="language-yaml">title: plan\n</code></pre>\n</details>\n')
    assert '<h1 data-sourcepos="4:1-4:6">Plan</h1>' in html


@pytest.mark.slow
def test_a_doc_with_no_front_matter_has_no_disclosure():
    assert "<details" not in render.render_bytes(b"# Plan\n\n---\n\ntext\n")


@pytest.mark.slow
def test_a_bead_text_is_never_folded():
    assert "<details" not in render.render_text("---\ntitle: plan\n---\n")
