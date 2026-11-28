"""The layout of a riddle note's page: the frame and the built client's tags the server sends (pages.py), the
build's manifest and its files (routes/riddle_web.py, routes/shell.py), what the shell's client hands on and
leaves to the layout (av/client/shell.js, run by a real node against a stand-in page), and the build of both
entries. A dist is made by hand under tmp_path and named by AV_WEB_DIST; the one slow test runs the real build."""

import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path

import pytest
from avlib import core, edit, pages, render
from opened import open_page
from server_support import page

REPO = Path(__file__).resolve().parents[3]
SHELL = (REPO / "av/client/shell.js").read_text()
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="missing: node")
needs_cmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")

SIGNED = "1f0e.5ig"
# The layout's entry of a build's manifest, as Vite writes one, and the manifest of a build of both entries.
ENTRY = {"file": "assets/riddle-B1x.js", "css": ["assets/riddle-C2y.css"], "isEntry": True, "src": "src/riddle/main.jsx"}
MANIFEST = {"src/main.jsx": {"file": "assets/main-A0w.js", "isEntry": True}, "src/riddle/main.jsx": ENTRY}
NOT_BUILT = "The riddle layout is not built: run dt up av-runtime."
# The frame in document order: the setup bar, the note and the layer of its marks, then the other regions.
FRAME = [
    ("header", "rd-setup", "Setup"),
    ("main", "av-doc", None),
    ("div", "av-marks", None),
    ("aside", "rd-margin", "Thoughts"),
    ("div", "rd-marks", None),
    ("div", "rd-menu", None),
    ("footer", "rd-bar", "Message"),
]


class Page(HTMLParser):
    """A page's elements in document order, each (tag, attributes), and what each region of the layout holds:
    its text, with a `<tag>` for an element in it."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict]] = []
        self.held: dict[str, str] = {}
        self._region = ""
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if self._region:
            self.held[self._region] += f"<{tag}>"
        elif (dict(attrs).get("id") or "").startswith("rd-"):
            self._region = dict(attrs)["id"]
            self.held[self._region] = ""

    def handle_endtag(self, tag):
        self._region = ""

    def handle_data(self, data):
        if self._region:
            self.held[self._region] += data

    def named(self, name: str) -> list[dict]:
        return [attrs for tag, attrs in self.tags if tag == name]

    def frame(self) -> list[tuple[str, str, str | None]]:
        """The regions and the note, in document order: (tag, id or class, label)."""
        marked = [(tag, attrs.get("id") or attrs.get("class") or "", attrs.get("aria-label")) for tag, attrs in self.tags]
        return [one for one in marked if one[1].startswith("rd-") or one[1] in ("av-doc", "av-marks")]


def built(dist: Path, manifest: object = MANIFEST) -> Path:
    """A small dist made by hand, as a build leaves one: the manifest, the layout's two files and the stamp."""
    files = {
        ".vite/manifest.json": json.dumps(manifest),
        "assets/riddle-B1x.js": "console.log('riddle')\n",
        "assets/riddle-C2y.css": "#rd-margin { color: red }\n",
        "stamp": "0" * 64 + "\n",
    }
    for name, text in files.items():
        (dist / name).parent.mkdir(parents=True, exist_ok=True)
        (dist / name).write_text(text)
    return dist


def rules(sheet: str) -> list[tuple[str, str]]:
    """Each rule of a stylesheet as (selector, declarations), comments left out."""
    found = re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", sheet, flags=re.S))
    return [(selector.strip(), " ".join(declarations.split())) for selector, declarations in found]


def stylesheet(html: str) -> str:
    [sheet] = re.findall(r"<style>(.*?)</style>", html, flags=re.S)
    return sheet


@pytest.mark.pure
def test_a_riddle_page_has_the_layouts_frame_and_client():
    made = Page(pages.doc_page("launch.md", "<p>The new search</p>", SIGNED, riddle=True, client=ENTRY))

    [body] = made.named("body")
    assert body["class"].split() == ["av-body", "av-riddle"]
    # Every region is there once, in this order, and holds nothing: the layout's client draws into them.
    assert made.frame() == FRAME
    assert made.held == {"rd-setup": "", "rd-margin": "", "rd-marks": "", "rd-menu": "", "rd-bar": ""}
    assert [attrs.get("aria-hidden") for _, attrs in made.tags if attrs.get("id") == "rd-marks"] == ["true"]
    # The built client: its stylesheet and its module, under this page's own /web/. The module is ahead of
    # the shell's, so it runs first and listens before the shell opens the page's stream.
    assert made.named("link") == [{"rel": "stylesheet", "href": f"/p/{SIGNED}/web/assets/riddle-C2y.css"}]
    assert [(module["type"], module["src"]) for module in made.named("script")] == [
        ("module", f"/p/{SIGNED}/web/assets/riddle-B1x.js"),
        ("module", f"/p/{SIGNED}/client/shell.js"),
    ]
    # What the shell's client reads is all still in the document.
    ids = {attrs.get("id") for _, attrs in made.tags}
    assert {"av-panel", "av-comment", "av-pick", "av-status", "av-entries", "av-drafts", "av-form", "av-input"} <= ids


def test_a_plain_docs_page_has_none_of_the_layout():
    # red-first: exempt a plain doc's page already holds none of the layout; this holds it against this tree
    # alone, where it was held equal to pages.py of an older commit and so failed with any change to that page.
    calls: list[tuple[tuple, dict]] = [
        (("plan.md", "<h1>Plan</h1>\n", SIGNED), {}),
        (("<b>plan</b>.md", "", "s.ig"), {"chat": False}),
        (("plan.md", "<p>hi</p>", SIGNED, True, "dark"), {}),
        (("plan.md", "<p>hi</p>", SIGNED), {"theme": "light"}),
    ]
    # A doc that is said to be no riddle note. A client is the layout's alone: a plain doc's page has none of
    # it, built or not.
    plain: list[dict] = [{"riddle": False}, {"riddle": False, "client": None}, {"riddle": False, "client": ENTRY}]
    for args, more in calls:
        was = pages.doc_page(*args, **more)
        assert was.startswith("<!doctype html>") and args[1] in was
        assert [pages.doc_page(*args, **(more | layout)) == was for layout in plain] == [True] * 3
        # None of the layout's regions, and nothing of the built client.
        assert [one for one in Page(was).frame() if one[1].startswith("rd-")] == []
        assert "/web/" not in was


@pytest.mark.pure
def test_the_frame_quotes_what_it_is_given():
    signed = '1f"0e<x>/.5 ig'
    client = {"file": 'assets/ri"ddle <1>&#.js', "css": ["assets/a'b?.css"]}
    html = pages.doc_page("<b>launch</b> & co.md", "<p>hi</p>", signed, riddle=True, client=client)
    made = Page(html)

    # Each part of an address is percent-quoted, a name with its slashes kept: read back, it is the name given.
    [link], [module, _] = made.named("link"), made.named("script")
    assert link["href"] == "/p/1f%220e%3Cx%3E%2F.5%20ig/web/assets/a%27b%3F.css"
    assert module["src"] == "/p/1f%220e%3Cx%3E%2F.5%20ig/web/assets/ri%22ddle%20%3C1%3E%26%23.js"
    assert urllib.parse.unquote(module["src"]) == f"/p/{signed}/web/{client['file']}"
    # Nothing given became markup: the frame is the frame, and the title is text.
    assert made.frame() == FRAME and made.named("b") == []
    assert "<title>&lt;b&gt;launch&lt;/b&gt; &amp; co.md</title>" in html


@pytest.mark.pure
def test_with_no_built_client_the_note_still_reads():
    html = pages.doc_page("launch.md", "<p>The new search is faster.</p>", SIGNED, riddle=True)
    made = Page(html)

    assert made.named("link") == [] and "/web/" not in html
    assert [module["src"] for module in made.named("script")] == [f"/p/{SIGNED}/client/shell.js"]
    assert made.held == {"rd-setup": "", "rd-margin": NOT_BUILT, "rd-marks": "", "rd-menu": "", "rd-bar": ""}
    # The layout's frame around the note, whose text is in the page.
    [body] = made.named("body")
    assert body["class"].split() == ["av-body", "av-riddle"] and made.frame() == FRAME
    assert '<main class="av-doc"><p>The new search is faster.</p></main>' in html


def got(path: str) -> tuple[int, dict[str, str], bytes]:
    """(status, headers but the date, body) of a GET on the shell port, under the host a doc's page is at."""
    asked = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    asked.request("GET", path)
    answer = asked.getresponse()
    return answer.status, {name: value for name, value in answer.getheaders() if name != "Date"}, answer.read()


@pytest.mark.pure
def test_the_layouts_entry_is_read_from_the_builds_manifest(servers, tmp_path, monkeypatch):
    from avlib.routes import riddle_web

    # contract: av/avlib/render.py, render_markdown(path) -> str: the body HTML cmark-gfm prints.
    # cmark-gfm is a process, which a pure test may not start.
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>Search rewrite</h1>\n")
    board_alone = {"src/main.jsx": {"file": "assets/main-A0w.js", "isEntry": True}}
    # A build that emits no stylesheet for the layout writes no `css`: that entry is whole.
    no_css = {"file": "assets/riddle-B1x.js", "isEntry": True}
    # The layout's entry with one field of a kind no build writes: a `file` that is no text, a `css` that is
    # no list of texts.
    odd: dict[str, dict[str, object]] = {
        "a file that is a number": {"file": 7},
        "a css that is a number": {"css": 7},
        "a css that is null": {"css": None},
        "a css that is true": {"css": True},
        "a css that is a text": {"css": "assets/riddle-C2y.css"},
        "a css that holds a number": {"css": ["assets/riddle-C2y.css", 7]},
    }
    dists = {
        "both entries": built(tmp_path / "both"),
        "an entry with no css": built(tmp_path / "plain", board_alone | {"src/riddle/main.jsx": no_css}),
        "no such entry": built(tmp_path / "lacks", board_alone),
        "an entry with no file": built(tmp_path / "fileless", board_alone | {"src/riddle/main.jsx": {"isEntry": True}}),
        "a manifest that is a list": built(tmp_path / "list", ["src/riddle/main.jsx"]),
        "a manifest that is no JSON": built(tmp_path / "broken"),
        "no manifest": built(tmp_path / "bare"),
        "no dist": tmp_path / "none",
    }
    dists |= {what: built(tmp_path / what, board_alone | {"src/riddle/main.jsx": ENTRY | field}) for what, field in odd.items()}
    (dists["a manifest that is no JSON"] / ".vite/manifest.json").write_text("<!doctype html>")
    (dists["no manifest"] / ".vite/manifest.json").unlink()

    def read(dist: Path) -> dict | None:
        monkeypatch.setenv("AV_WEB_DIST", str(dist))
        return riddle_web.entry()

    assert riddle_web.ENTRY == "src/riddle/main.jsx"
    whole = {"both entries": ENTRY, "an entry with no css": no_css}
    assert {what: read(dist) for what, dist in dists.items()} == dict.fromkeys(dists) | whole

    # A note's page is answered with each of them: a manifest av did not expect leaves the note to be read.
    note = tmp_path / "note.md"
    note.write_text("---\nriddle:\n  goal: Decide by Friday\n---\n\n# Search rewrite\n")
    signed = open_page(note)
    for what, dist in dists.items():
        monkeypatch.setenv("AV_WEB_DIST", str(dist))
        status, _, body = got(f"/p/{signed}/")
        assert (status, b"<h1>Search rewrite</h1>" in body) == (200, True), what


# Manifests no build writes, as the text of the file: the layout's entry with a name that holds half a
# character, which no address can carry, and JSON nested deeper than a parser goes.
UNEXPECTED = {
    "a file's name of half a character": json.dumps({"src/riddle/main.jsx": ENTRY | {"file": "assets/\ud800.js"}}),
    "a stylesheet's name of half a character": json.dumps({"src/riddle/main.jsx": ENTRY | {"css": ["assets/\udfff.css"]}}),
    "nested too deep": "[" * 200_000 + "]" * 200_000,
}


@pytest.mark.pure
@pytest.mark.parametrize("what", UNEXPECTED)
def test_a_manifest_no_build_wrote_never_ends_a_notes_page(what, servers, tmp_path, monkeypatch):
    from avlib.routes import riddle_web
    # cmark-gfm is a process, which a pure test may not start.
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>Search rewrite</h1>\n")
    dist = built(tmp_path / "dist")
    (dist / ".vite/manifest.json").write_text(UNEXPECTED[what])
    monkeypatch.setenv("AV_WEB_DIST", str(dist))
    (note := tmp_path / "note.md").write_text("---\nriddle:\n  goal: Decide by Friday\n---\n\n# Search rewrite\n")

    status, _, body = got(f"/p/{open_page(note)}/")
    # The note reads in the layout's frame with no client, as with no build: the margin says how to build one.
    made = Page(body.decode())
    assert (status, made.frame()) == (200, FRAME) and b"<h1>Search rewrite</h1>" in body
    assert made.held["rd-margin"] == NOT_BUILT and made.named("link") == [] and b"/web/" not in body
    # None is an entry: a name no address carries, and the deep one whether this Python's parser gives up on it or reads it, as a list.
    assert riddle_web.entry() is None


@needs_cmark
def test_the_server_sends_the_layout_for_a_riddle_note_alone(servers, tmp_path, monkeypatch):
    monkeypatch.setenv("AV_WEB_DIST", str(built(tmp_path / "dist")))
    note, plain, outside = (tmp_path / name for name in ("note.md", "plain.md", "outside.md"))
    note.write_text("---\nriddle:\n  goal: Decide by Friday\n---\n\n# Search rewrite\n")
    plain.write_text("# Search rewrite\n")
    # The key's text at the start of a line, below a front matter that has no such key.
    outside.write_text("---\ntitle: Search\n---\n\nriddle:\n  goal: Decide by Friday\n\n# Search rewrite\n")

    def served(doc: Path) -> tuple[str, str]:
        signed = open_page(doc)
        status, kind, body = page("GET", f"/p/{signed}/")
        assert (status, kind) == (200, "text/html; charset=utf-8")
        return signed, body.decode()

    signed, html = served(note)
    made = Page(html)
    assert made.named("body")[0]["class"].split() == ["av-body", "av-riddle"] and made.frame() == FRAME
    assert made.named("link") == [{"rel": "stylesheet", "href": f"/p/{signed}/web/assets/riddle-C2y.css"}]
    assert [module["src"] for module in made.named("script")] == [
        f"/p/{signed}/web/assets/riddle-B1x.js",
        f"/p/{signed}/client/shell.js",
    ]
    assert made.held["rd-margin"] == "" and ">Search rewrite</h1>" in html

    # Any other doc is served the page a doc always had: no class, no region, no tag of the layout.
    for doc in (plain, outside):
        signed, html = served(doc)
        # A doc's page carries the revision it drew, for doc editing.
        assert html == pages.doc_page(doc.name, render.render_markdown(doc), signed, rev=edit.read(doc)["rev"])
        # A region's name starts a word: the shell's #board-root holds the letters too.
        assert "av-riddle" not in html and not re.search(r"\brd-", html) and "/web/" not in html

    # With no client built, the note's page says so in the margin and loads nothing of the layout.
    monkeypatch.setenv("AV_WEB_DIST", str(tmp_path / "none"))
    signed, html = served(note)
    assert Page(html).held["rd-margin"] == NOT_BUILT and "/web/" not in html and ">Search rewrite</h1>" in html


@pytest.mark.pure
def test_a_docs_page_is_served_the_built_clients_files(servers, tmp_path, monkeypatch):
    dist = built(tmp_path / "dist")
    monkeypatch.setenv("AV_WEB_DIST", str(dist))
    (tmp_path / "outside.js").write_text("not of the dist\n")
    (dist / "assets" / ".kept.js").write_text("a dot-file\n")
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n")
    signed = open_page(doc)

    # A file of the plain client, as it was answered before: the file's bytes, its type, and no script of an
    # SVG among them runs.
    status, headers, body = got(f"/p/{signed}/client/shell.js")
    assert (status, body) == (200, (REPO / "av/client/shell.js").read_bytes())
    assert (headers["Content-Type"], headers["Content-Security-Policy"]) == ("text/javascript", "sandbox")
    # A file of the built one is answered the same way.
    assert got(f"/p/{signed}/web/assets/riddle-B1x.js") == (200, headers, b"console.log('riddle')\n")
    status, styled, body = got(f"/p/{signed}/web/assets/riddle-C2y.css")
    assert (status, body) == (200, b"#rd-margin { color: red }\n")
    assert styled == headers | {"Content-Type": "text/css"}

    # A path that leaves the dist, a dot-file, a missing file and the folder itself are not found, each of
    # them a file or a folder that is there to be read.
    assert (dist / ".vite/manifest.json").is_file() and (dist / "assets").is_dir()
    refused = [
        "web/../outside.js",
        "web/%2e%2e/outside.js",
        "web/assets/../../outside.js",
        "web/.vite/manifest.json",
        "web/assets/.kept.js",
        "web/assets/none.js",
        "web/assets",
        "web/",
        "web",
        "client/../runtime.py",
        "client/",
    ]
    for path in refused:
        assert got(f"/p/{signed}/{path}")[::2] == (404, b"not found"), path


@pytest.mark.pure
def test_the_side_panel_is_not_shown_on_a_riddle_page():
    plain = stylesheet(pages.doc_page("launch.md", "", SIGNED))
    sheet = stylesheet(pages.doc_page("launch.md", "", SIGNED, riddle=True))

    # The shell's stylesheet and what a riddle note's page adds to it, each rule for such a page alone.
    assert sheet.startswith(plain) and ".av-riddle" not in plain
    added = rules(sheet.removeprefix(plain))
    assert added and all(selector.startswith(".av-riddle") for selector, _ in added)
    # One rule hides both. !important: the client opens the comment box by its style attribute, which no
    # plain rule is above.
    [(selector, declarations)] = [rule for rule in added if "#av-" in rule[0]]
    assert selector.startswith(".av-riddle ") and set(re.findall(r"#[\w-]+", selector)) == {"#av-panel", "#av-comment"}
    assert declarations == "display: none !important;"
    # The body is no row there: a region beside the note would take its width from the note's column.
    assert (".av-riddle", "display: block;") in added


# A page as the shell's listeners find it, in node: an event stream and a document that record, and a
# stand-in for everything else the listeners name. `code` is the lines of shell.js under test. A case is a page
# (`riddle`: its body has av-riddle) and what happens on it, in order: an event of the stream, a key, a click on
# the Comment toggle. Prints for each case what the document was handed, how often the page was loaded again,
# the doc's text, and the toggle's state after each step.
DRIVER = """
import { pickKey } from %s;
globalThis.Element = class {};  // pickKey asks whether a key's target is one
const [code, cases] = JSON.parse(process.argv[2]);
const names = ["es", "document", "location", "pickKey", "entriesEl", "reqs", "shown", "statuses", "statusEl",
  "addEntry", "answered", "refreshTags", "mark", "hide", "hovered", "frame"];
const run = ({ riddle, does }) => {
  const stream = {}, got = { thread: [], doc: [], reloads: 0, pressed: [] };
  const text = { innerHTML: "as it was" };
  const toggle = Object.assign(new EventTarget(), {
    pressed: "false", getAttribute() { return this.pressed; }, setAttribute(_, value) { this.pressed = value; },
  });
  const document = Object.assign(new EventTarget(), {
    body: { classList: { contains: (name) => riddle && name === "av-riddle" } },
    querySelector: (selector) => ({ ".av-doc": text, "#av-pick": toggle })[selector],
  });
  for (const name of ["thread", "doc"]) document.addEventListener(`av:${name}`, (event) => got[name].push(event.detail));
  const stood = {
    es: { addEventListener: (name, listener) => { stream[name] = listener; } },
    document, location: { reload: () => { got.reloads += 1; } }, pickKey,
    entriesEl: {}, reqs: new Map(), shown: 0, statuses: {}, statusEl: { classList: { toggle() {} } },
    addEntry() {}, answered() {}, refreshTags() {}, mark() {}, hide() {}, hovered: null, frame: null,
  };
  new Function(...names, code)(...names.map((name) => stood[name]));
  for (const [what, value] of does) {
    if (what === "key") document.dispatchEvent(Object.assign(new Event("keydown"), { key: value }));
    else if (what === "click") toggle.dispatchEvent(new Event("click"));
    else stream[what]({ data: JSON.stringify(value) });
    got.pressed.push(toggle.pressed);
  }
  return { ...got, text: text.innerHTML };
};
console.log(JSON.stringify(cases.map(run)));
"""
# Where the shell's client reads that its page is a riddle note's, and the places a hook is in: the stream's
# listeners for `thread` and `doc`, what the shell itself does with a doc event it handed on, and the toggle.
RIDDLE_PAGE = r'^const \w+ = document\.body\.classList\.contains\("av-riddle"\);$'
THREAD = r'^es\.addEventListener\("thread",.*?^\}\);$'
# How the doc listener puts a new render in place: a function of its own since doc editing kept nodes across a draw.
REDRAW = r'^const redraw = \(doc, html, kept\) => \{$.*?^\};$'
DOC = r'^es\.addEventListener\("doc",.*?^\}\);$'
# The doc listener draws the new render with this, since doc editing can keep a node of the old one.
REDRAW = r'^const redraw = \(doc, html, kept\) => \{$.*?^\};$'
HANDED_ON = r'^document\.addEventListener\("av:doc",.*?^\}\);$'
TOGGLE = r'^const toggle = document\.querySelector\("#av-pick"\);$.*?^document\.addEventListener\("keydown",.*?^\}\);$'


@pytest.fixture()
def shell(tmp_path):
    """shell(patterns, cases) -> what each case's page was left with, by one node process that runs the lines
    of shell.js the patterns find, in the file's order."""

    def run(patterns: list[str], cases: list[dict]) -> list[dict]:
        code = "\n".join(lines for pattern in patterns for lines in re.findall(pattern, SHELL, flags=re.M | re.S))
        driver = tmp_path / "driver.mjs"
        driver.write_text(DRIVER % json.dumps((REPO / "av/client/capture.js").as_uri()))
        assert NODE
        done = subprocess.run([NODE, str(driver), json.dumps([code, cases])], capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    return run


@needs_node
def test_the_shell_hands_the_thread_event_on(shell):
    first = {"entries": [], "requests": {}, "agentConnected": False, "agentPulls": False, "replay": True}
    later = {"entries": [], "requests": {}, "agentConnected": True, "agentPulls": True}
    on_riddle, on_plain = shell([THREAD], [{"riddle": riddle, "does": [["thread", first], ["thread", later]]} for riddle in (True, False)])
    # Each snapshot as it came, on any page: what listens decides what it is to it.
    assert on_riddle["thread"] == on_plain["thread"] == [first, later]


@needs_node
def test_the_comment_toggle_stays_off_on_a_riddle_page(shell):
    presses = [[["key", "c"]], [["click", None]], [["key", "c"], ["click", None]], [["click", None], ["key", "Escape"]]]
    cases = [{"riddle": riddle, "does": does} for riddle in (True, False) for does in presses]
    states = [left["pressed"] for left in shell([RIDDLE_PAGE, TOGGLE], cases)]

    assert states[:4] == [["false"], ["false"], ["false", "false"], ["false", "false"]]
    # On any other page each turns picking on, a second press turns it off, and so does Esc: as it was.
    assert states[4:] == [["true"], ["true"], ["true", "false"], ["true", "false"]]


@needs_node
def test_a_changed_layout_reloads_the_page(shell):
    def sent(layout: str | None) -> dict:
        return {"html": "<p>The note now</p>"} | ({"layout": layout} if layout else {})

    cases = [(False, "riddle"), (True, "plain"), (False, "plain"), (True, "riddle"), (False, None), (True, None)]
    pages_left = [{"riddle": riddle, "does": [["doc", sent(layout)]]} for riddle, layout in cases]
    left = shell([RIDDLE_PAGE, REDRAW, DOC, HANDED_ON], pages_left)

    # The other layout is the server's to send: the page is loaded again, once.
    assert [one["reloads"] for one in left] == [1, 1, 0, 0, 0, 0]
    # The page's own layout, or none named: the doc's text is set and the event handed on, as it was.
    for one, (_, layout) in zip(left[2:], cases[2:], strict=True):
        assert (one["text"], one["doc"]) == ("<p>The note now</p>", [sent(layout)]), layout


@pytest.mark.pure
def test_a_docs_page_is_served_the_layouts_files_alone(servers, tmp_path, monkeypatch):
    # The board's entry shares the dist: a doc's /web/ serves what the layout's entry reaches, and no more.
    shared = {"file": "assets/react-D3z.js", "css": ["assets/react-E4y.css"], "assets": ["assets/font-F5x.woff2"]}
    lazy = {"file": "assets/lazy-G6w.js"}
    layout = {**ENTRY, "imports": ["_react.js"], "dynamicImports": ["src/riddle/lazy.jsx"]}
    manifest = {**MANIFEST, "src/riddle/main.jsx": layout, "_react.js": shared, "src/riddle/lazy.jsx": lazy}
    dist = built(tmp_path / "dist", manifest)
    for name in ("main-A0w.js", "react-D3z.js", "react-E4y.css", "font-F5x.woff2", "lazy-G6w.js"):
        (dist / "assets" / name).write_text(name)
    monkeypatch.setenv("AV_WEB_DIST", str(dist))
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n")
    signed = open_page(doc)
    for name in ("riddle-B1x.js", "riddle-C2y.css", "react-D3z.js", "react-E4y.css", "font-F5x.woff2", "lazy-G6w.js"):
        assert got(f"/p/{signed}/web/assets/{name}")[0] == 200, name
    assert got(f"/p/{signed}/web/assets/main-A0w.js")[::2] == (404, b"not found")
    assert got(f"/p/{signed}/web/stamp")[::2] == (404, b"not found")


@pytest.mark.slow
def test_the_build_holds_the_layouts_entry(tmp_path, monkeypatch):
    import pwd

    # HOME is a fresh folder in every test: the packages are under the one `dt up av-runtime` installed them in.
    home = pwd.getpwuid(os.getuid()).pw_dir
    if not (Path(home) / ".local/share/av/web/node_modules/vite").is_dir():
        pytest.skip("missing: the client's packages (dt up av-runtime)")
    dist = tmp_path / "built"
    done = subprocess.run(
        [sys.executable, "-B", str(REPO / "av/runtime.py"), "--build-web", str(dist)],
        env={**os.environ, "HOME": home}, capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr

    manifest = json.loads((dist / ".vite" / "manifest.json").read_text())
    entries = {name: entry for name, entry in manifest.items() if entry.get("isEntry")}
    assert sorted(entries) == ["src/main.jsx", "src/riddle/main.jsx"]
    assert all((dist / entry["file"]).is_file() for entry in entries.values())
    # The store's code is in the layout's entry and not in the board's: an action that state.js alone names.
    board, layout = ((dist / entries[name]["file"]).read_text() for name in sorted(entries))
    assert "press-refused" in layout and "press-refused" not in board
    # And the server finds that entry and its file in a real build as it does in one made by hand.
    from avlib.routes import riddle_web

    monkeypatch.setenv("AV_WEB_DIST", str(dist))
    assert riddle_web.entry() == entries["src/riddle/main.jsx"]
    assert riddle_web.file(entries["src/riddle/main.jsx"]["file"]) == (dist / entries["src/riddle/main.jsx"]["file"]).resolve()
