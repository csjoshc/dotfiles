"""Page templates and rendering dispatch. Pure except the cmark-gfm cases."""

import json
import re
from html import unescape
from html.parser import HTMLParser

import pytest
from avlib import act, pages, render
from avlib.board import state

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


# Tokyo Night under the names a page reads it by: each colour in Night (dark), then in Day (light).
TOKYO = {
    "--bg": ("#1a1b26", "#e1e2e7"), "--bg-sunk": ("#16161e", "#d5d6db"), "--bg-raised": ("#1f2335", "#e9e9ed"),
    "--bg-hi": ("#292e42", "#c4c8da"), "--line": ("#2f334d", "#c8cad6"), "--line-strong": ("#3b4261", "#a8aecb"),
    "--fg": ("#c0caf5", "#3359b2"), "--fg-soft": ("#a9b1d6", "#4c5a8a"), "--muted": ("#737aa2", "#4a5a95"),
    "--faint": ("#565f89", "#525b88"), "--blue": ("#7aa2f7", "#145abb"), "--cyan": ("#7dcfff", "#006587"),
    "--teal": ("#1abc9c", "#0d6957"), "--green": ("#9ece6a", "#4c6531"), "--yellow": ("#e0af68", "#735933"),
    "--orange": ("#ff9e64", "#914b00"), "--red": ("#f7768e", "#a83246"), "--magenta": ("#bb9af7", "#781eed"),
}


def themes(css: str) -> list[dict[str, str]]:
    """What the variables of a stylesheet of colour_variables come to, every var() followed: under its
    dark rule, then under each of its two light rules (the system's scheme, the panel's toggle), laid
    over the dark one as the cascade lays them on the one element all three name."""
    dark, *lights = (dict(re.findall(r"(--[\w-]+):\s*([^;}]+)", body)) for body in re.findall(r"\{([^{}]*)\}", css))

    def followed(variables: dict[str, str]) -> dict[str, str]:
        def value(name: str) -> str:
            named = re.fullmatch(r"var\((--[\w-]+)\)", variables[name])
            return value(named[1]) if named else variables[name]

        return {name: value(name) for name in variables}

    return [followed(dark), *(followed(dark | light) for light in lights)]


def test_pages_use_tokyo_night():
    dark, system_light, chosen_light = themes(pages.colour_variables())
    assert dark["--bg"] == "#1a1b26" and system_light["--bg"] == chosen_light["--bg"] == "#e1e2e7"
    # Light is one set of colours, whichever of the two rules brings it.
    assert system_light == chosen_light
    # A page written before Tokyo Night reads these names, and changes colour with no edit of its own.
    before = {"--bg2": "--bg-sunk", "--s0": "--line", "--s1": "--line-strong", "--dim": "--fg-soft", "--accent": "--blue",
              "--hi": "--magenta", "--ok": "--green", "--err": "--red", "--warn": "--yellow"}
    for at, theme in enumerate((dark, chosen_light)):
        assert {name: theme.get(name) for name in TOKYO} == {name: colours[at] for name, colours in TOKYO.items()}
        assert {name: theme.get(name) for name in before} == {name: TOKYO[now][at] for name, now in before.items()}
    # A filled button is the accent in dark. Day's blue is too pale under a label, so light fills with the text colour.
    assert (dark["--btn"], dark["--on-btn"]) == ("#7aa2f7", "#1a1b26")
    assert (chosen_light["--btn"], chosen_light["--on-btn"]) == ("#3359b2", "#e1e2e7")


def test_each_task_state_has_a_colour():
    colour = {
        "ready": "--blue", "starting": "--cyan", "waiting": "--faint", "held": "--faint", "working": "--teal",
        "needs_you": "--orange", "failed": "--red", "stopped": "--yellow", "in_review": "--magenta",
        "done": "--green", "cancelled": "--faint",
    }
    # A state the board gains fails here until it is given a colour. The states table lives in
    # board.state and no public name gives the set, so the test reads the table where it is kept.
    assert set(colour) == set(state._STATES)
    dark, system_light, chosen_light = themes(pages.colour_variables())
    for at, theme in ((0, dark), (1, system_light), (1, chosen_light)):
        assert {state: theme.get(f"--st-{state}") for state in colour} == {state: TOKYO[name][at] for state, name in colour.items()}


def test_the_marks_overlay_uses_the_same_palette():
    style = pages.colour_variables(":host")
    # The overlay is a shadow tree in a page that is not av's. Its variables are set on its host and the
    # theme is a condition of that host, so no rule reaches the page around it.
    assert [selector.strip() for selector in re.findall(r"([^{}]+)\{[^{}]*\}", style)] == [
        ":host", ':host(:not([data-av-theme="dark"]))', ':host([data-av-theme="light"])']
    assert ":root" not in style
    assert themes(style) == themes(pages.colour_variables())
    # The two colours a mark is drawn in.
    dark, _, light = themes(style)
    assert (dark["--accent"], dark["--hi"]) == ("#7aa2f7", "#bb9af7")
    assert (light["--accent"], light["--hi"]) == ("#145abb", "#781eed")
    assert pages.marks_style().startswith(style)


def _shell_rules() -> list[tuple[str, dict[str, str]]]:
    """Each rule of the shell's stylesheet, as (selector, its declarations). A rule inside a media
    query reads as the rule it is; comments are dropped."""
    [css] = re.findall(r"<style>(.*?)</style>", pages.doc_page("t", "", "s.ig"), re.DOTALL)
    rules = re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL))
    return [
        (" ".join(selector.split()), dict(re.findall(r"([\w-]+)\s*:\s*([^;]+?)\s*(?:;|$)", body)))
        for selector, body in rules
    ]


def test_the_shell_publishes_the_scale_on_the_root():
    # The table itself, written out: the names and values a page's styles are written against.
    scale = {
        "--space-1": "0.25rem", "--space-2": "0.5rem", "--space-3": "0.75rem", "--space-4": "1rem", "--space-6": "1.5rem",
        "--radius-1": "0.375rem", "--radius-2": "0.5rem", "--radius-3": "0.75rem", "--radius-pill": "999px",
        "--type-small": "0.75rem", "--type-body": "0.875rem", "--type-title": "1rem",
        "--line-tight": "1.3", "--line-body": "1.45",
    }
    # On the root itself, under no theme and no media query: a popup drawn outside a page's own element reads it too.
    on_root = [declared for selector, declared in _shell_rules() if selector == ":root"]
    assert {name: value for declared in on_root for name, value in declared.items() if name in scale} == scale
    # Each once: the stylesheet has one scale.
    everywhere = [name for _, declared in _shell_rules() for name in declared if name in scale]
    assert sorted(everywhere) == sorted(scale)
    # And held in one place in the code, where a check reads the names (styles_test.py).
    assert {f"--{name}": value for name, value in pages.SCALE.items()} == scale


def _panel_tags() -> list[tuple[str, dict]]:
    """Each element of a shell's panel, as (tag, attributes), in the order the page holds them."""
    found: list[tuple[str, dict]] = []

    class Tags(HTMLParser):
        def handle_starttag(self, tag, attrs):
            found.append((tag, dict(attrs)))

    Tags().feed(pages.doc_page("t", "", "s.ig").split("</style>")[1])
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
    rules = _shell_rules()
    matching = [(selector, declared) for selector, declared in rules if '.av-button[aria-disabled="true"]' in selector]
    assert len(matching) == 1
    selector, declared = matching[0]
    assert ":disabled" in selector
    assert declared["opacity"] == ".6" and declared["cursor"] == "default"
    [hover] = [s for s, _ in rules if s.startswith(".av-button:hover")]
    assert 'not([aria-disabled="true"])' in hover


def test_the_panels_head_wraps_only_where_it_holds_the_edit_toggle():
    """With Edit beside Comment the head's row can be too narrow for the status's words: they take
    the row under the buttons then, on one line, rather than wrapping inside themselves. A head
    that holds no Edit toggle keeps the row it has."""
    rules = _shell_rules()
    [head] = [declared for selector, declared in rules if selector == "#av-head"]
    assert "flex-wrap" not in head, "the head alone is the row it was"
    wrapped = [(selector, declared) for selector, declared in rules if "flex-wrap" in declared]
    heads = [selector for selector, _ in wrapped if "#av-head" in selector]
    assert heads and all(":has(#av-edit)" in selector for selector in heads)
    # The status asks for a width the two toggles do not leave it, so it takes the row below,
    # which a grow fills, and its words stand on one line.
    status = [declared for selector, declared in rules if selector == "#av-head:has(#av-edit) #av-status"]
    assert len(status) == 1 and status[0]["flex-basis"].endswith("em")


def test_no_rule_reaches_send_its_field_or_those_lines_by_id_except_to_place_them():
    # The look of each is the shared class's alone: a rule that names one by id would win over the class
    # and keep a size or a colour of its own. Where each sits in the panel is the panel's to say, and so is
    # how the message box grows with its text.
    place = {"flex", "min-width", "resize", "margin", "field-sizing", "min-height", "max-height"}
    by_id = re.compile(r"#av-(?:input|failed|note)\b|#av-form\b.*\bbutton\b")
    reaching = {selector: sorted(set(declared) - place) for selector, declared in _shell_rules() if by_id.search(selector)}
    assert {selector: extra for selector, extra in reaching.items() if extra} == {}
    assert reaching, "the rules that place them are still found"
