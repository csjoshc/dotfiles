"""routes/shell.py, the theme: a choice made on one page served to every page, forgotten on request, kept
across a restart, and refused when it is not the shell's own post. In-process servers, no subprocess."""

import pytest
from avlib import core, deliver
from avlib.routes import common
from fake_bd import answer_reads
from opened import open_page
from server_doubles_support import board_page
from server_support import call, own_host, page
from shell_support import choose, served_theme

pytestmark = pytest.mark.pure


def test_a_theme_chosen_on_one_page_is_served_to_every_page(two_pages, listeners, tmp_path, monkeypatch):
    # contract: av/avlib/tracker.py, read(project, *args) -> str | None: the redirect the board's
    # page answers makes the one board, whose write reads each repo's tracker; none answers here.
    answer_reads(monkeypatch, lambda project, *args: None)
    doc, report = two_pages
    assert [served_theme(shell) for shell in two_pages] == ["", ""]
    assert choose(doc, "light") == 200
    assert [served_theme(shell) for shell in two_pages] == ["light", "light"]
    # A page opened after the choice has it too: another framed page, a board's own page being a
    # redirect to the one board now and no shell to serve a theme in.
    later = tmp_path / "later.html"
    later.write_text("<p>Later.</p>")
    signed_later = open_page(later)
    assert served_theme((signed_later, own_host(signed_later))) == "light"
    signed = open_page(board_page(tmp_path / "proj"))
    assert page("GET", f"/p/{signed}/", host=own_host(signed))[0] == 302
    # The shell of an HTML page chooses for the doc as well, and the last choice is the one.
    assert choose(report, "dark") == 200
    assert [served_theme(shell) for shell in two_pages] == ["dark", "dark"]
    # The choice is the server's, kept in its state: it is still served once the listeners are back.
    start, stop = listeners
    stop()
    start()
    assert [served_theme(shell) for shell in two_pages] == ["dark", "dark"]


def test_theme_broadcast_over_sse(two_pages):
    doc, report = two_pages
    queues = {signed: deliver.subscribe(signed) for signed, _ in (doc, report)}
    try:
        assert choose(doc, "light") == 200
        for signed in queues:
            assert queues[signed].get_nowait() == ("theme", {"theme": "light"})
        # Forgetting the choice is published too, so every open page goes back to the system's.
        assert choose(report, "") == 200
        for signed in queues:
            assert queues[signed].get_nowait() == ("theme", {"theme": ""})
    finally:
        for signed, q in queues.items():
            deliver.unsubscribe(signed, q)


def test_a_forgotten_theme_choice_leaves_pages_on_the_systems(two_pages):
    doc, report = two_pages
    assert choose(report, "dark") == 200 and served_theme(doc) == "dark"
    assert choose(doc, "") == 200
    assert [served_theme(shell) for shell in two_pages] == ["", ""]
    # Forgetting when nothing is chosen is no error.
    assert choose(doc, "") == 200 and served_theme(report) == ""


def test_a_post_that_is_not_the_shells_own_changes_no_theme(two_pages):
    assert choose(two_pages[0], "dark") == 200
    for shell in two_pages:
        host = shell[1]
        name = host.partition(":")[0]
        not_from_the_shell = {
            "no Origin": {"Origin": None},
            "the origin of another site": {"Origin": "http://evil.example"},
            # Where the page's own frame is: what a script of the page itself would send.
            "the shell's host with the content port": {"Origin": f"http://{name}:{core.content_port()}"},
            "no Sec-Fetch-Site": {"Sec-Fetch-Site": None},
            "a same-site post": {"Sec-Fetch-Site": "same-site"},
            "a cross-site post": {"Sec-Fetch-Site": "cross-site"},
            "plain text": {"Content-Type": "text/plain"},
            "a form's fields": {"Content-Type": "application/x-www-form-urlencoded"},
            "no content type": {"Content-Type": None},
        }
        for what, header in not_from_the_shell.items():
            for theme in ("light", ""):
                assert choose(shell, theme, header) == 403, (what, host)
        assert [served_theme(each) for each in two_pages] == ["dark", "dark"], host
    # No route of the API takes a theme.
    for route in ("/api/theme", f"/p/{two_pages[0][0]}/theme", "/theme"):
        assert call(core.api_port(), route, {"theme": "light"})[0] in (403, 404), route
    assert served_theme(two_pages[0]) == "dark"


@pytest.mark.parametrize(
    "theme",
    [
        "sepia",
        "Light",
        "dark ",
        " ",
        1,
        0,
        None,
        True,
        ["light"],
        {"light": 1},
        '"><script>alert(1)</script>',
        "light\ndark",
    ],
)
def test_a_theme_that_is_neither_light_nor_dark_is_refused(two_pages, theme):
    doc, report = two_pages
    assert choose(doc, "light") == 200
    for shell in two_pages:
        assert choose(shell, theme) == 400
    # So is a post that names no theme, and one that is no object.
    assert page("POST", f"/p/{doc[0]}/theme", {}, doc[1])[0] == 400
    assert page("POST", f"/p/{doc[0]}/theme", ["light"], doc[1])[0] == 400
    assert [served_theme(shell) for shell in two_pages] == ["light", "light"]


@pytest.mark.parametrize(
    "held", ["sepia", "", "light dark", '"><script>alert(1)</script>', "LIGHT", b"\xff\xfe\x00", "a directory"]
)
def test_a_theme_file_that_holds_anything_else_reads_as_no_choice(two_pages, held):
    doc, report = two_pages
    assert choose(doc, "light") == 200 and common.theme_path().read_text().strip() == "light"
    if held == "a directory":
        common.theme_path().unlink()
        common.theme_path().mkdir()
    else:
        common.theme_path().write_bytes(held if isinstance(held, bytes) else held.encode())
    for shell in two_pages:
        signed, host = shell
        assert served_theme(shell) == ""
        assert b"alert(1)" not in page("GET", f"/p/{signed}/", host=host)[2]
