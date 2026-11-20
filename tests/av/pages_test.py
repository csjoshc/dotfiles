"""Page templates and rendering dispatch. Pure except the cmark-gfm cases."""

import json
import re
from html import unescape
from html.parser import HTMLParser

import pytest
from avlib import act, pages, render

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


ADDRESS = "http://1f0e.localhost:7532/report.html"


def frames(html: str) -> list[dict]:
    """The attributes of each iframe of a page."""
    found: list[dict] = []

    class Tags(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag == "iframe":
                found.append(dict(attrs))

    Tags().feed(html)
    return found


def test_a_framed_page_has_the_panel_and_one_frame_that_cannot_move_the_top_window():
    html = pages.framed_page("report.html", ADDRESS, "sig.ned")
    assert "/p/sig.ned/" in html
    assert '<aside id="av-panel">' in html
    [frame] = frames(html)
    # The address is not in src: the shell starts the load itself, once it listens for the frame's messages.
    assert frame["data-src"] == ADDRESS and "src" not in frame
    # Everything a page could do as the top window, but navigate that window: no allow-top-navigation.
    # A popup the page opens is a plain tab of its own, not a window that keeps the frame's sandbox.
    assert sorted(frame["sandbox"].split()) == [
        "allow-downloads",
        "allow-forms",
        "allow-modals",
        "allow-popups",
        "allow-popups-to-escape-sandbox",
        "allow-same-origin",
        "allow-scripts",
    ]
    assert frame["referrerpolicy"] == "no-referrer"


def test_only_the_frame_of_a_board_says_it_holds_one():
    [frame] = frames(pages.framed_page("index.html", ADDRESS, "s.ig", steps=act.CLIENT))
    assert "data-board" in frame and "data-app" not in frame
    for other in (pages.framed_page("report.html", ADDRESS, "s.ig"), pages.framed_page("app", ADDRESS, "s.ig", app=True)):
        assert "data-board" not in frames(other)[0]


def _carried(html: str) -> dict:
    """What a page tells its client, read where the client reads it."""
    [data] = re.findall(r'data-av-kinds="([^"]*)"', html)
    return json.loads(unescape(data))


def test_a_page_tells_its_client_of_no_asks():
    shells = {
        "a board": pages.framed_page("index.html", ADDRESS, "s.ig", steps=act.CLIENT),
        "a page": pages.framed_page("report.html", ADDRESS, "s.ig"),
        "an app": pages.framed_page("app", ADDRESS, "s.ig", app=True),
        "a doc": pages.doc_page("t", "", "s.ig"),
    }
    for what, shell in shells.items():
        told = _carried(shell)
        assert set(told) - {"steps"} == {"limits", "labels", "summaries"}, what
        assert "ask" not in told["labels"] and "ask" not in told["summaries"] and "ask" not in told["limits"]["args"], what


def test_a_boards_client_is_told_the_steps_the_server_runs():
    on_board = _carried(pages.framed_page("index.html", ADDRESS, "s.ig", steps=act.CLIENT))
    # The three fixes and the task's actions, and the caps a press is cut to: the table itself, written out.
    assert on_board["steps"] == {
        "verbs": ["close", "reclaim", "release", "start", "trust_start", "stop", "resume", "try_again", "allow", "deny", "cancel", "reopen",
                  "terminal", "review"],
        "caps": {"verb": 16, "bead": 200, "detail": 2048, "request": 200},
    }
    # No other page is told of any step.
    others = (pages.framed_page("report.html", ADDRESS, "s.ig"), pages.framed_page("app", ADDRESS, "s.ig", app=True), pages.doc_page("t", "", "s.ig"))
    for other in others:
        assert "steps" not in _carried(other) and set(_carried(other)) < set(on_board)


def test_a_framed_page_without_chat_hides_the_panel():
    html = pages.framed_page("report.html", ADDRESS, "s.ig", chat=False)
    # The stylesheet names the class on every page; the panel carries it only here.
    assert '<aside id="av-panel" class="av-hidden">' in html and len(frames(html)) == 1


def test_a_file_name_and_a_frame_address_are_text_in_the_shell():
    # A file is named by whoever wrote it. Its name is the page's title, and nothing of it is markup.
    name = '</title><script>alert(1)</script>"><b>.html'
    address = 'http://1f0e.localhost:7532/"><script>alert(2)</script>'
    for html in (pages.doc_page(name, "<p>hi</p>", "s.ig"), pages.framed_page(name, address, "s.ig")):
        assert "<script>alert" not in html and "<b>" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    [frame] = frames(pages.framed_page(name, address, "s.ig"))
    assert frame["data-src"] == address


def test_a_page_loads_the_client_by_url():
    doc = pages.doc_page("t", "<p>hi</p>", "sig.ned")
    framed = pages.framed_page("t", ADDRESS, "oth.er")
    for html, signed in ((doc, "sig.ned"), (framed, "oth.er")):
        # One script element, loaded from under the page's own id, with no code of its own.
        [(attributes, code)] = re.findall(r"<script\b([^>]*)>(.*?)</script>", html, re.DOTALL)
        assert f'src="/p/{signed}/client/shell.js"' in attributes
        assert code == ""


def test_the_panel_holds_a_hidden_merge_confirm_outside_the_frame():
    html = pages.framed_page("index.html", ADDRESS, "s.ig", steps=act.CLIENT)
    # Each element with the ids of the elements it is in, and the tags of those.
    found: list[tuple[str, dict, list[str], list[str]]] = []

    class Tags(HTMLParser):
        open: list[tuple[str, str]] = []

        def handle_starttag(self, tag, attrs):
            self.handle_startendtag(tag, attrs)
            if tag != "meta":
                self.open.append((tag, dict(attrs).get("id") or ""))

        def handle_startendtag(self, tag, attrs):
            found.append((tag, dict(attrs), [i for _, i in self.open if i], [t for t, _ in self.open]))

        def handle_endtag(self, tag):
            if tag in [t for t, _ in self.open]:
                while self.open.pop()[0] != tag:
                    pass

    Tags().feed(html)
    [(_, section, inside, within)] = [e for e in found if e[1].get("id") == "av-merge"]
    # Hidden until a press on Merge, in the shell's own panel and in no frame.
    assert "hidden" in section and inside == ["av-panel"] and "iframe" not in within
    in_section = [(tag, held) for tag, held, ids, _ in found if "av-merge" in ids]
    buttons = [held["class"] for tag, held in in_section if tag == "button"]
    assert buttons == ["av-cancel", "av-confirm"]
    # A place for each thing the server read of the pull, and a line for what came of the merge.
    assert [held["data-pull"] for _, held in in_section if "data-pull" in held] == ["repo", "base", "number", "title", "state"]
    assert [held.get("role") for _, held in in_section if held.get("class") == "av-merge-said"] == ["status"]
    # The frame is one element with nothing in it: the page it loads is another document, on another origin.
    assert [tag for tag, _, _, tags in found if "iframe" in tags] == []
    # Every shell has the one panel, so the section is in each, and only a board's shell is told of a press.
    assert 'id="av-merge"' in pages.doc_page("t", "", "s.ig")


def test_a_shell_carries_the_chosen_theme():
    def roots(html: str) -> list[dict]:
        found: list[dict] = []

        class Tags(HTMLParser):
            def handle_starttag(self, tag, attrs):
                if tag == "html":
                    found.append(dict(attrs))

        Tags().feed(html)
        return found

    def shells(**named) -> list[str]:
        framed = [pages.framed_page("report.html", ADDRESS, "s.ig", **named, **more) for more in ({}, {"app": True}, {"steps": act.CLIENT})]
        return [pages.doc_page("t", "<p>hi</p>", "s.ig", **named), *framed]

    # The palette's variables are set on the root, and read the choice there (colour_variables).
    assert ':root[data-av-theme="light"]' in pages.colour_variables() and ':root:not([data-av-theme="dark"])' in pages.colour_variables()
    for theme in ("light", "dark"):
        for html in shells(theme=theme):
            assert roots(html) == [{"data-av-theme": theme}]
            # The page is otherwise the one served with no choice.
            assert html.replace(f'<html data-av-theme="{theme}">\n', "") in shells()
    # With no choice a shell says nothing of a theme, and the system's setting decides.
    for html in [*shells(), *shells(theme="")]:
        assert "data-av-theme=" not in html.split("</style>")[1] and all("data-av-theme" not in root for root in roots(html))
