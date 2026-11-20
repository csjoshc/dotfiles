"""The styles of av's pages take their colours and their scale from the shell, and write none of their own.

The palette (pages.colour_variables, from theme/palette.json) is the one place a colour is written, and
the shell's stylesheet the one place the spacing, radius and type scale is (pages.SCALE). Every other
style names them as variables. Three things are refused in the files SOURCES finds: a literal colour,
a variable nothing declares, and a second declaration of a variable of the scale.

The files are found by directory, so a new client module (av/client/edit/) or a new stylesheet of a
web feature (av/web/src/) is checked with no edit here. Each is read as text, whatever it is written
in: a stylesheet, or a script or a template that holds styles in a string. That is also why the
palette's own emitter passes: it holds no colour, only where to read one.
"""

import re
from pathlib import Path

import pytest
from avlib import pages

pytestmark = pytest.mark.pure

ROOT = Path(__file__).resolve().parents[2]
# Where the styles of av's pages are written: the shell and the diff page, every file of the client
# the shell loads, and the stylesheets of the web features.
SOURCES = (
    "av/avlib/diff.py",
    "av/avlib/pages.py",
    "av/client/**/*",
    "av/web/src/**/*.css",
)
# A colour a file may write all the same, with why. An entry no file uses any more fails.
ALLOWED = {
    ("av/avlib/pages.py", "rgba(0,0,0,.22)"): "the comment box's shadow: black at an alpha, which no role of the palette is",
}

# A colour by its digits. An id or a private name spelled like one (#bead, #add) reads as one too:
# the scan does not know a selector from a value in a script's string.
HEX = re.compile(r"(?<![\w&#.-])#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})(?![\w(-])")
# A colour by its channels. color-mix() and light-dark() are not here: they take colours, and a
# variable is what they are given.
CHANNELS = re.compile(r"(?<![\w.-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\([^)]*\)")
# A colour by its name counts only as the value of something painted (a declaration, an inline style, a
# drawing's attribute): elsewhere it is a word like any other, as in white-space or a class named tan.
PAINTED = re.compile(
    r"""(?<![\w-])(?:--[\w-]+|[\w-]*(?:color|background|border|outline|shadow|fill|stroke|decoration|caret|accent|column-rule)[\w-]*)"""
    r"""["']?\s*(?::\s*(?P<declared>[^;{}]*)|=\s*(?P<set>[^;{}\n]*))""",
    re.IGNORECASE,
)
# Every colour CSS names. `transparent` and `currentColor` are no colour of their own, and a system
# colour (Canvas) is the browser's.
NAMES = """aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown
burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod
darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon
darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey
dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey
honeydew hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral
lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue
lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine
mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise
mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered
orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple
rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue
slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow
yellowgreen"""
NAMED = re.compile(rf"(?<![\w-])(?:{'|'.join(NAMES.split())})(?![\w(-])", re.IGNORECASE)
# A variable read, and a variable given a value: by a declaration, or by a script on an element's style.
READ = re.compile(r"var\(\s*(--[\w-]+)")
DECLARED = re.compile(r"""(?<![\w-])(--[\w-]+)["']?\s*:|setProperty\(\s*["'`](--[\w-]+)""")


def colours(text: str) -> list[str]:
    """Each literal colour `text` writes, as it writes it."""
    named = [name for painted in PAINTED.finditer(text) for name in NAMED.findall(painted["declared"] or painted["set"] or "")]
    return HEX.findall(text) + CHANNELS.findall(text) + named


def read(text: str) -> set[str]:
    return set(READ.findall(text))


def declared(text: str) -> set[str]:
    return {by_rule or by_script for by_rule, by_script in DECLARED.findall(text)}


def sources() -> dict[str, str]:
    """The text of each file that holds styles of an av page, by its path from the repo's root."""
    found = {}
    for path in sorted(path for pattern in SOURCES for path in ROOT.glob(pattern) if path.is_file()):
        try:
            found[path.relative_to(ROOT).as_posix()] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:  # an image beside a client module holds no style
            continue
    return found


def shell_stylesheet() -> str:
    """The stylesheet a shell page carries: what every page the shell draws, and its popups, inherit."""
    [css] = re.findall(r"<style>(.*?)</style>", pages.doc_page("t", "", "s.ig"), re.DOTALL)
    return css


def test_the_scan_finds_a_colour_however_it_is_written():
    # red-first: exempt it checks this file's own scan, on samples; no code of av changes what it finds.
    written = {
        ".edit-save { color: #fff; }": ["#fff"],
        ".edit-save { border: 1px solid #1e1e2eCC }": ["#1e1e2eCC"],
        ".riddle-pop { box-shadow: 0 1px 2px rgba(0, 0, 0, .2) }": ["rgba(0, 0, 0, .2)"],
        ".riddle-pop { background: oklch(60% 0.1 250) }": ["oklch(60% 0.1 250)"],
        ".riddle-pop { background: linear-gradient(to right,\n  white, var(--bg)) }": ["white"],
        "box.style.backgroundColor = 'black'": ["black"],
        'const icon = `<path stroke="tomato" d="M0 0h8"/>`': ["tomato"],
        "<Save style={{ borderColor: 'Red' }} />": ["Red"],
    }
    assert {text: colours(text) for text in written} == written
    # What is no colour of a style's own: a variable, a mix of variables, a keyword, the browser's
    # own colour, and a word that only looks like one.
    clean = [
        ".edit-save { color: var(--on-btn); background: color-mix(in srgb, var(--hi) 35%, transparent) }",
        ".edit-box { fill: currentColor; background: Canvas; white-space: nowrap; outline: 2px solid var(--accent) }",
        ".edit-box { background: light-dark(var(--bg), var(--s0)); --dot: var(--red-ish) }",
        'document.querySelector("#av-form button").closest("#av-panel")',
        "class Box { #add(block) { return this.#add(block) } }",
        "const angle = Math.tan(turn); const tone = kind === 'red' ? 1 : 0",
    ]
    assert {text: colours(text) for text in clean if colours(text)} == {}


def test_no_style_of_an_av_page_writes_a_colour():
    # red-first: exempt preservation: the styles on this branch already name every colour but ALLOWED's as a variable.
    found = {(path, colour) for path, text in sources().items() for colour in colours(text)}
    assert sorted(found - set(ALLOWED)) == [], "name the colour as a variable of the palette (pages.colour_variables)"
    assert sorted(set(ALLOWED) - found) == [], "drop the entries no file uses any more"


def test_every_variable_a_style_reads_is_declared():
    # red-first: exempt preservation: every variable read on this branch is declared; the samples check this file's own scan.
    assert read(".edit-box { padding: var(--space-2) var( --edit-gap, 4px ); color: var(--fg) }") == {"--space-2", "--edit-gap", "--fg"}
    set_three_ways = ':root { --edit-gap: 4px }\nbox.style.setProperty("--edit-top", top)\n<Box style={{ "--edit-left": left }} />'
    assert declared(set_three_ways) == {"--edit-gap", "--edit-top", "--edit-left"}
    texts = sources()
    # What the shell gives every page, and what any file sets for itself or for another: the panel's
    # width is read by the stylesheet and set by the client.
    known = declared(shell_stylesheet()).union(*map(declared, texts.values()))
    unknown = {path: sorted(read(text) - known) for path, text in texts.items()}
    assert {path: names for path, names in unknown.items() if names} == {}, "a variable nothing declares has no value"


def test_the_scale_is_declared_by_the_shell_and_by_no_other_style():
    scale = {f"--{name}" for name in pages.SCALE}
    assert scale <= declared(shell_stylesheet()), "the shell's stylesheet publishes every variable of the scale"
    # pages.py holds the scale as a table, and writes it out once: no rule of any file names one of
    # its variables to give it a value.
    again = {path: sorted(scale & declared(text)) for path, text in sources().items()}
    assert {path: names for path, names in again.items() if names} == {}, "the scale is the shell's: read it, do not set it"
    # A file is found by where it is, so a feature's first file is checked with no edit here.
    found = set(sources())
    assert {"av/avlib/pages.py", "av/avlib/diff.py", "av/client/shell.js", "av/client/capture.js"} <= found
