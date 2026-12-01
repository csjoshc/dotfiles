"""A fault of av's own while a riddle note's page is made (routes/shell.py): it leaves as itself, and is
not answered as a page with no client. riddle_layout_test.py has the manifests no build wrote, which are
no fault of av's: each is no entry (routes/riddle_web.py), and the note's page is made with no client."""

import pytest
from avlib import pages, render
from avlib.routes import shell
from riddle_layout_test import ENTRY, SIGNED, Page, built


@pytest.mark.pure
def test_a_fault_of_avs_own_in_page_making_is_not_answered_as_a_layout_that_is_not_built(tmp_path, monkeypatch):
    # cmark-gfm is a process, which a pure test may not start.
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>Search rewrite</h1>\n")
    monkeypatch.setenv("AV_WEB_DIST", str(built(tmp_path / "dist")))  # a good build
    (note := tmp_path / "note.md").write_text("---\nriddle:\n  goal: Decide by Friday\n---\n\n# Search rewrite\n")
    # The page is made with the build's client: the margin says nothing of a build.
    made = Page(shell._doc(note, SIGNED, True))
    assert made.held["rd-margin"] == "" and [link["href"] for link in made.named("link")] == [f"/p/{SIGNED}/web/{ENTRY['css'][0]}"]

    def broken(signed_id: str, client: dict) -> str:
        raise KeyError("a bug of av's own in the tags")

    monkeypatch.setattr(pages, "_built", broken)
    # The route answers it as it answers any error of its own. "Not built" would send the owner to build a
    # client that is built, and nothing would say what failed.
    with pytest.raises(KeyError, match="a bug of av's own in the tags"):
        shell._doc(note, SIGNED, True)
