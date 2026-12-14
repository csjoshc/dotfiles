"""Page templates and rendering dispatch. Pure except the cmark-gfm cases."""

import json
import re
from dataclasses import replace
from html import unescape
from html.parser import HTMLParser

import pytest
from avlib import doc_css, kinds, pages, render
from avlib.board import state as board_state
from pages_support import shell_rules, themes

pytestmark = pytest.mark.pure


def test_kind_of():
    from pathlib import Path

    assert render.kind_of(Path("a.md")) == "doc"
    assert render.kind_of(Path("a.txt")) == "doc"
    assert render.kind_of(Path("a.html")) == "page"
    with pytest.raises(ValueError):
        render.kind_of(Path("a.py"))


def test_doc_page_has_signed_id_and_panel():
    html = pages.doc_page("t", "<p>hi</p>", "sig.ned", pages.ShellOpts())
    assert "/p/sig.ned/" in html
    assert "av-panel" in html
    assert "<p>hi</p>" in html



def test_doc_page_no_chat():
    html = pages.doc_page("t", "", "s.ig", pages.ShellOpts(chat=False))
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
    # red-first: exempt preservation; that the frame is empty was asserted by the test of the panel's merge
    # section, which is gone with the section.
    html = pages.framed_page("report.html", ADDRESS, "sig.ned", pages.ShellOpts())
    assert "/p/sig.ned/" in html
    assert '<aside id="av-panel">' in html
    [frame] = frames(html)
    # The frame is one element with nothing in it: the page it loads is another document, on another origin.
    assert re.findall(r"<iframe\b[^>]*>(.*?)</iframe>", html, re.DOTALL) == [""]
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



def _carried(html: str) -> dict:
    """What a page tells its client, read where the client reads it."""
    [data] = re.findall(r'data-av-kinds="([^"]*)"', html)
    return json.loads(unescape(data))


def test_a_page_tells_its_client_of_no_asks():
    # red-first: exempt preservation; these pages were told this much before: only the shell of a framed
    # board, which no page is any more, was told of steps as well.
    shells = {
        "a page": pages.framed_page("report.html", ADDRESS, "s.ig", pages.ShellOpts()),
        "an app": pages.framed_page("app", ADDRESS, "s.ig", pages.ShellOpts(app=True)),
        "a doc": pages.doc_page("t", "", "s.ig", pages.ShellOpts()),
    }
    for what, shell in shells.items():
        told = _carried(shell)
        assert set(told) == {"limits", "labels", "summaries"}, what
        assert "ask" not in told["labels"] and "ask" not in told["summaries"] and "ask" not in told["limits"]["args"], what



def test_a_riddle_note_page_tells_its_client_the_note_and_the_notes_av_keeps():
    # The client keys a note's drafts by its identity, and prunes the keys of notes not in the list.
    note, other = "/notes/plan.md", "/notes/other.md"
    told = _carried(pages.doc_page("t", "", "s.ig", pages.ShellOpts(riddle_note=True, note=note, notes=(note, other))))
    assert told["limits"]["note"] == note
    assert told["limits"]["notes"] == [note, other]
    # A page that is no riddle note carries neither, and its caps are the registry's.
    plain = _carried(pages.doc_page("t", "", "s.ig", pages.ShellOpts()))
    assert plain["limits"] == kinds.LIMITS


def test_a_framed_page_without_chat_hides_the_panel():
    html = pages.framed_page("report.html", ADDRESS, "s.ig", pages.ShellOpts(chat=False))
    # The stylesheet names the class on every page; the panel carries it only here.
    assert '<aside id="av-panel" class="av-hidden">' in html and len(frames(html)) == 1



def test_a_file_name_and_a_frame_address_are_text_in_the_shell():
    # A file is named by whoever wrote it. Its name is the page's title, and nothing of it is markup.
    name = '</title><script>alert(1)</script>"><b>.html'
    address = 'http://1f0e.localhost:7532/"><script>alert(2)</script>'
    for html in (pages.doc_page(name, "<p>hi</p>", "s.ig", pages.ShellOpts()), pages.framed_page(name, address, "s.ig", pages.ShellOpts())):
        assert "<script>alert" not in html and "<b>" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    [frame] = frames(pages.framed_page(name, address, "s.ig", pages.ShellOpts()))
    assert frame["data-src"] == address



def test_a_page_loads_the_client_by_url():
    doc = pages.doc_page("t", "<p>hi</p>", "sig.ned", pages.ShellOpts())
    framed = pages.framed_page("t", ADDRESS, "oth.er", pages.ShellOpts())
    for html, signed in ((doc, "sig.ned"), (framed, "oth.er")):
        # One script element, loaded from under the page's own id, with no code of its own.
        [(attributes, code)] = re.findall(r"<script\b([^>]*)>(.*?)</script>", html, re.DOTALL)
        assert f'src="/p/{signed}/client/shell.js"' in attributes
        assert code == ""



def test_a_shell_carries_the_chosen_theme():
    def roots(html: str) -> list[dict]:
        found: list[dict] = []

        class Tags(HTMLParser):
            def handle_starttag(self, tag, attrs):
                if tag == "html":
                    found.append(dict(attrs))

        Tags().feed(html)
        return found

    def shells(opts: pages.ShellOpts | None = None) -> list[str]:
        # red-first: exempt preservation; the theme of a doc, a page and an app is carried as before: the
        # shell of a framed board, the fourth read here, is gone.
        opts = opts or pages.ShellOpts()
        framed = [pages.framed_page("report.html", ADDRESS, "s.ig", replace(opts, app=app)) for app in (False, True)]
        return [pages.doc_page("t", "<p>hi</p>", "s.ig", opts), *framed]

    # The palette's variables are set on the root, and read the choice there (colour_variables).
    assert ':root[data-av-theme="light"]' in doc_css.colour_variables() and ':root:not([data-av-theme="dark"])' in doc_css.colour_variables()
    for theme in ("light", "dark"):
        for html in shells(pages.ShellOpts(theme=theme)):
            assert roots(html) == [{"data-av-theme": theme}]
            # The page is otherwise the one served with no choice.
            assert html.replace(f'<html data-av-theme="{theme}">\n', "") in shells()
    # With no choice a shell says nothing of a theme, and the system's setting decides.
    for html in [*shells(), *shells(pages.ShellOpts(theme=""))]:
        assert "data-av-theme=" not in html.split("</style>")[1] and all("data-av-theme" not in root for root in roots(html))



# Tokyo Night under the names a page reads it by: each colour in Night (dark), then in Day (light).
TOKYO = {
    "--bg": ("#1a1b26", "#e1e2e7"), "--bg-sunk": ("#16161e", "#d5d6db"), "--bg-raised": ("#1f2335", "#e9e9ed"),
    "--bg-hi": ("#292e42", "#d4d7e4"), "--line": ("#2f334d", "#c8cad6"), "--line-strong": ("#3b4261", "#a8aecb"),
    "--fg": ("#c0caf5", "#363c49"), "--fg-soft": ("#a9b1d6", "#4c5a8a"), "--muted": ("#9ba0bc", "#4a5a95"),
    "--faint": ("#8d95b8", "#525b88"), "--blue": ("#7aa2f7", "#145abb"), "--cyan": ("#7dcfff", "#006587"),
    "--teal": ("#1abc9c", "#0d6957"), "--green": ("#9ece6a", "#4c6531"), "--yellow": ("#e0af68", "#735933"),
    "--orange": ("#ff9e64", "#914b00"), "--red": ("#f7768e", "#a83246"), "--magenta": ("#bb9af7", "#781eed"),
}


def test_pages_use_tokyo_night():
    dark, system_light, chosen_light = themes(doc_css.colour_variables())
    assert dark["--bg"] == "#1a1b26" and system_light["--bg"] == chosen_light["--bg"] == "#e1e2e7"
    # Light is one set of colours, whichever of the two rules brings it.
    assert system_light == chosen_light
    # A page written before Tokyo Night reads these names, and changes colour with no edit of its own.
    before = {"--bg2": "--bg-sunk", "--s0": "--line", "--s1": "--line-strong", "--dim": "--fg-soft", "--accent": "--blue",
              "--hi": "--magenta", "--ok": "--green", "--err": "--red", "--warn": "--yellow"}
    for at, theme in enumerate((dark, chosen_light)):
        assert {name: theme.get(name) for name in TOKYO} == {name: colours[at] for name, colours in TOKYO.items()}
        assert {name: theme.get(name) for name in before} == {name: TOKYO[now][at] for name, now in before.items()}
    # A filled button is the accent in both themes, its label the page's ground (tests/av/palette_tokens_test.py).
    assert (dark["--btn"], dark["--on-btn"]) == ("#7aa2f7", "#1a1b26")
    assert (chosen_light["--btn"], chosen_light["--on-btn"]) == ("#145abb", "#e1e2e7")



def test_each_task_state_has_a_colour():
    colour = {
        "ready": "--blue", "starting": "--cyan", "waiting": "--faint", "held": "--faint", "working": "--teal",
        "needs_you": "--orange", "failed": "--red", "stopped": "--yellow", "in_review": "--magenta",
        "done": "--green", "cancelled": "--faint",
    }
    # A state the board gains fails here until it is given a colour. The states table lives in
    # board.state and no public name gives the set, so the test reads the table where it is kept.
    assert set(colour) == set(board_state._STATES)
    dark, system_light, chosen_light = themes(doc_css.colour_variables())
    for at, theme in ((0, dark), (1, system_light), (1, chosen_light)):
        assert {state: theme.get(f"--st-{state}") for state in colour} == {state: TOKYO[name][at] for state, name in colour.items()}



def test_the_marks_overlay_uses_the_same_palette():
    style = doc_css.colour_variables(":host")
    # The overlay is a shadow tree in a page that is not av's. Its variables are set on its host and the
    # theme is a condition of that host, so no rule reaches the page around it.
    assert [selector.strip() for selector in re.findall(r"([^{}]+)\{[^{}]*\}", style)] == [
        ":host", ':host(:not([data-av-theme="dark"]))', ':host([data-av-theme="light"])']
    assert ":root" not in style
    assert themes(style) == themes(doc_css.colour_variables())
    # The two colours a mark is drawn in.
    dark, _, light = themes(style)
    assert (dark["--accent"], dark["--hi"]) == ("#7aa2f7", "#bb9af7")
    assert (light["--accent"], light["--hi"]) == ("#145abb", "#781eed")
    assert doc_css.marks_style().startswith(style)



def test_the_shell_publishes_the_scale_on_the_root():
    # The table itself, written out: the names and values a page's styles are written against.
    scale = {
        "--space-1": "0.25rem", "--space-2": "0.5rem", "--space-3": "0.75rem", "--space-4": "1rem", "--space-6": "1.5rem",
        "--radius-1": "0.375rem", "--radius-2": "0.5rem", "--radius-3": "0.75rem", "--radius-pill": "999px",
        "--type-small": "0.75rem", "--type-body": "0.875rem", "--type-title": "1rem",
        "--line-tight": "1.3", "--line-body": "1.45",
    }
    # On the root itself, under no theme and no media query: a popup drawn outside a page's own element reads it too.
    on_root = [declared for selector, declared in shell_rules() if selector == ":root"]
    assert {name: value for declared in on_root for name, value in declared.items() if name in scale} == scale
    # Each once: the stylesheet has one scale.
    everywhere = [name for _, declared in shell_rules() for name in declared if name in scale]
    assert sorted(everywhere) == sorted(scale)
    # And held in one place in the code, where a check reads the names (styles_test.py).
    assert {f"--{name}": value for name, value in pages.SCALE.items()} == scale



def _panel_tags() -> list[tuple[str, dict]]:
    """Each element of a shell's panel, as (tag, attributes), in the order the page holds them."""
    found: list[tuple[str, dict]] = []

    class Tags(HTMLParser):
        def handle_starttag(self, tag, attrs):
            found.append((tag, dict(attrs)))

    Tags().feed(pages.doc_page("t", "", "s.ig", pages.ShellOpts()).split("</style>")[1])
    return found


def test_send_its_field_and_the_lines_for_what_came_of_it_take_the_shared_classes():
    tags = _panel_tags()
    by_id = {held["id"]: held for _, held in tags if "id" in held}
    form = [tag for tag, _ in tags].index("form")
    assert tags[form][1]["id"] == "av-form"
    # The form holds the field and then Send, the one filled button of the shared kind.
    assert [tag for tag, _ in tags[form + 1 : form + 3]] == ["textarea", "button"]
    field, send = (held for _, held in tags[form + 1 : form + 3])
    assert (field["id"], field["class"]) == ("av-input", "av-field")
    assert (send["class"], send["data-variant"], send["type"]) == ("av-button", "primary", "submit")
    # A refusal is an alert that says so in its state as well as its words; what went right is a status.
    failed, note = by_id["av-failed"], by_id["av-note"]
    assert (failed["class"], failed["data-state"], failed["role"]) == ("av-status", "error", "alert")
    assert (note["class"], note["role"]) == ("av-status", "status") and "data-state" not in note



def test_an_aria_disabled_button_takes_the_disabled_look():
    """A button that cannot be used but must keep the keyboard's focus carries `aria-disabled`, and
    the rule that dims `disabled` dims it too — one rule, so a copy cannot drift. The hover's
    brighten leaves it alone."""
    rules = shell_rules()
    matching = [(selector, declared) for selector, declared in rules if '.av-button[aria-disabled="true"]' in selector]
    assert len(matching) == 1
    selector, declared = matching[0]
    assert ":disabled" in selector
    assert declared["opacity"] == ".6" and declared["cursor"] == "default"
    [hover] = [s for s, _ in rules if s.startswith(".av-button:hover")]
    assert 'not([aria-disabled="true"])' in hover



def test_the_panels_head_gives_comment_edit_and_the_state_a_place_each():
    """Comment, Edit and the agent's state each keep a place of the head's one row, whether the edit
    client added Edit or not, so none moves when another comes or goes; the state is a pill on one line,
    cut where the row ends."""
    rules = dict(shell_rules())
    assert rules["#av-head"]["display"] == "grid" and "flex-wrap" not in rules["#av-head"]
    places = {name: rules[f"#av-{name}"]["grid-area"] for name in ("pick", "edit", "status")}
    assert places == {"pick": "1 / 1", "edit": "1 / 2", "status": "1 / 3"}
    status = rules["#av-status"]
    assert (status["white-space"], status["text-overflow"], status["border-radius"]) == ("nowrap", "ellipsis", "var(--radius-pill)")
    assert not any("#av-head:has" in selector for selector in rules)



def test_no_rule_reaches_send_its_field_or_those_lines_by_id_except_to_place_them():
    # The look of each is the shared class's alone: a rule that names one by id would win over the class
    # and keep a size or a colour of its own. Where each sits in the panel is the panel's to say, and so is
    # how the message box grows with its text.
    place = {"flex", "min-width", "resize", "margin", "field-sizing", "min-height", "max-height"}
    by_id = re.compile(r"#av-(?:input|failed|note)\b|#av-form\b.*\bbutton\b")
    reaching = {selector: sorted(set(declared) - place) for selector, declared in shell_rules() if by_id.search(selector)}
    assert {selector: extra for selector, extra in reaching.items() if extra} == {}
    assert reaching, "the rules that place them are still found"



def _start_tags(html: str, tag: str) -> list[dict]:
    """The attributes of each `tag` element, in order."""
    found: list[dict] = []

    class Tags(HTMLParser):
        def handle_starttag(self, name, attrs):
            if name == tag:
                found.append(dict(attrs))

    Tags().feed(html)
    return found


def _by_id(html: str, ids: set[str]) -> dict[str, dict]:
    """The attributes of the elements whose id is in `ids`."""
    held: dict[str, dict] = {}
    for tag in ("aside", "button", "div", "section"):
        for attrs in _start_tags(html, tag):
            if attrs.get("id") in ids:
                held[attrs["id"]] = attrs
    return held


def test_page_state_not_server_global():
    """The server draws no panel state: the width, the fold and the drafts are the client's, kept
    in the tab's storage under the page id (client/shell/panel.js). The browser's two-tab test is
    the primary proof that the tabs do not move each other; this proves the server sends no state
    at all, on the root or in the panel."""
    dark = pages.doc_page("t", "", "s.ig", pages.ShellOpts(theme="dark"))
    light = pages.doc_page("t", "", "s.ig", pages.ShellOpts(theme="light"))
    # The root carries the user's theme and nothing of a panel: a fold or a width set here would
    # reach every tab of the page.
    assert _start_tags(dark, "html") == [{"data-av-theme": "dark"}]
    assert _start_tags(light, "html") == [{"data-av-theme": "light"}]
    # Two renders of one page differ in the theme alone: the panel's markup is the same, so none
    # of it came from the server's state.
    ids = {"av-panel", "av-fold", "av-size", "av-drafts"}
    panel = _by_id(dark, ids)
    assert panel == _by_id(light, ids)
    # No width, style or badge is written into any of them; a badge is the client's alone.
    assert panel["av-panel"] == {"id": "av-panel"}
    assert not any("style" in attrs or "data-badge" in attrs for attrs in panel.values())
    # The width is the user's variable, with the stylesheet's default when the tab kept none.
    assert "var(--av-panel-width, clamp(320px, 30vw, 640px))" in dark
