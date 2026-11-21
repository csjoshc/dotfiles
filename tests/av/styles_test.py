"""The styles of av's pages take their colours and their scale from the shell, and write none of their own.

The palette (pages.colour_variables, from theme/palette.json) is the one place a colour is written, and
the shell's stylesheet the one place the spacing, radius and type scale is (pages.SCALE). Every other
style names them as variables. Four things are refused in the files SOURCES finds: a literal colour,
a variable nothing declares, a second declaration of a variable of the scale, and a read of the scale
by a page that does not carry it.

The files are found by directory, so a new module of av/avlib that emits a page, a new client module
(av/client/edit/) or a new file of a web feature (av/web/src/) is checked with no edit here. Each is
read as text, whatever it is written in: a stylesheet, or a script, a component or a template that
holds styles in a string or sets them on an element. That is also why the palette's own emitter
passes: it holds no colour, only where to read one.

Each rule is a function of the files' text, so the tests run it on scratch files as well as on av's.
"""

import re
from pathlib import Path

import pytest
from avlib import pages

pytestmark = pytest.mark.pure

ROOT = Path(__file__).resolve().parents[2]
# Where the styles of av's pages are written: every module of the server (the ones that emit a page hold its
# stylesheet as a string), every file of the client, and every file of the web features: a stylesheet, or a
# component with a style of its own.
SOURCES = ("av/avlib/**/*.py", "av/client/**/*", "av/web/src/**/*")
# A colour a file may write all the same, with why. An entry no file uses any more fails.
ALLOWED = {
    ("av/avlib/pages.py", "rgba(0,0,0,.22)"): "the comment box's shadow: black at an alpha, which no role of the palette is",
    ("av/avlib/board/assets.py", "rgba(0, 0, 0, .22)"): "the shadow of the board's open menu: the same black at an alpha",
}
# The scale is on the root of the shell's page, and of no other. These hold the styles drawn there: the module
# that writes the shell's stylesheet, the scripts its page loads and the web features it mounts. Any other
# module of av/avlib writes a page of its own (the diff page, the board's), which carries the palette alone.
SHELL = ("av/avlib/pages.py", "av/client/", "av/web/src/")
# A script of the client that runs in another page than the shell's, with which: no scale reaches it either.
FRAMED = {
    "av/client/board.js": "the board's own page inlines it (board/assets.py)",
    "av/client/bridge.js": "it runs in the page a frame holds, which reads no stylesheet of the shell",
}

# A colour by its digits. An id, a private name or a number spelled like one (#bead, #add, #529) reads as
# one too, in a module that holds no style as well: the scan does not know a selector from a value.
HEX = re.compile(r"(?<![\w&#.-])#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})(?![\w(-])")
# A colour by its channels. color-mix() and light-dark() are not here: they take colours, and a
# variable is what they are given.
CHANNELS = re.compile(r"(?<![\w.-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\([^)]*\)")
# A colour by its name counts only as the value of something painted: elsewhere it is a word like any other,
# as in white-space or a class named tan. The value is what a declaration, an inline style or a drawing's
# attribute gives it (`color: red`), what a script sets it to (`style.color = "red"`, `style["color"] = "red"`),
# or what a script hands over after its name (`setProperty("color", "red")`, `setAttribute("fill", "red")`).
PAINTED = re.compile(
    r"""(?<![\w-])(?:--[\w-]+|[\w-]*(?:color|background|border|outline|shadow|fill|stroke|decoration|caret|accent|column-rule)[\w-]*)"""
    r"""(?:["']?\s*:\s*(?P<declared>[^;{}]*)|["'`]?\]?\s*=\s*(?P<set>[^;{}\n]*)|["'`]\s*,\s*(?P<given>[^;{}\n)]*))""",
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
    values = (painted["declared"] or painted["set"] or painted["given"] or "" for painted in PAINTED.finditer(text))
    named = [name for value in values for name in NAMED.findall(value)]
    return HEX.findall(text) + CHANNELS.findall(text) + named


def read(text: str) -> set[str]:
    return set(READ.findall(text))


def declared(text: str) -> set[str]:
    return {by_rule or by_script for by_rule, by_script in DECLARED.findall(text)}


def sources(root: Path = ROOT) -> dict[str, str]:
    """The text of each file under `root` that holds styles of an av page, by its path from there."""
    found = {}
    for path in sorted(path for pattern in SOURCES for path in root.glob(pattern) if path.is_file()):
        try:
            found[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:  # an image beside a client module holds no style
            continue
    return found


def stylesheet(page: str) -> str:
    [css] = re.findall(r"<style>(.*?)</style>", page, re.DOTALL)
    return css


def shell_stylesheet() -> str:
    """The stylesheet a shell page carries: what every page the shell draws, and its popups, inherit."""
    return stylesheet(pages.doc_page("t", "", "s.ig"))


def scale() -> set[str]:
    return {f"--{name}" for name in pages.SCALE}


def said(found: set[tuple[str, str]], does: str) -> list[str]:
    """A line for each (file, name) found: the file, what it does, and the name it does it to."""
    return [f"{path}: {does.format(name)}" for path, name in sorted(found)]


def literal_colours(texts: dict[str, str]) -> set[tuple[str, str]]:
    return {(path, colour) for path, text in texts.items() for colour in colours(text)}


# The rules. Each takes the text of the files by path, and says what it refuses in them, a line each.
def colours_written(texts: dict[str, str]) -> list[str]:
    return said(literal_colours(texts) - set(ALLOWED), "writes the colour {}")


def variables_undeclared(texts: dict[str, str]) -> list[str]:
    # What the shell gives every page, and what any file sets for itself or for another: the panel's
    # width is read by the stylesheet and set by the client.
    known = declared(shell_stylesheet()).union(*map(declared, texts.values()))
    unknown = {(path, name) for path, text in texts.items() for name in read(text) - known}
    return said(unknown, "reads {}, which nothing declares")


def scale_declared_again(texts: dict[str, str]) -> list[str]:
    # pages.py holds the scale as a table, and writes it out once: no rule of any file names one of
    # its variables to give it a value.
    again = {(path, name) for path, text in texts.items() for name in scale() & declared(text)}
    return said(again, "declares {} of the scale, which is the shell's to declare")


def scale_out_of_reach(texts: dict[str, str]) -> list[str]:
    apart = {path: text for path, text in texts.items() if not path.startswith(SHELL) or path in FRAMED}
    reads = {(path, name) for path, text in apart.items() for name in scale() & read(text)}
    return said(reads, "reads {} of the scale, which its page does not carry")


RULES = (colours_written, variables_undeclared, scale_declared_again, scale_out_of_reach)


def offences(texts: dict[str, str]) -> list[str]:
    """Everything the check refuses in `texts`."""
    return sorted(line for rule in RULES for line in rule(texts))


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
        'box.style["border-color"] = "navy"': ["navy"],
        'box.style.setProperty("color", "red")': ["red"],
        "box.style.setProperty('--edit-tone', dark ? `white` : `black`, 'important')": ["white", "black"],
        'icon.setAttribute("fill", "teal")': ["teal"],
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
        'box.style.setProperty("color", "var(--fg)"); box.style.setProperty("--edit-top", top)',
        'row.setAttribute("title", "white space"); row.style.setProperty("width", "tan")',
    ]
    assert {text: colours(text) for text in clean if colours(text)} == {}


# One file for each thing the check refuses, where a feature would write it, with what the check says of it.
REFUSED = {
    # A colour in the inline style of a component of a web feature.
    "av/web/src/riddle/Popup.tsx": ('export const Popup = () => <p style={{ color: "#b00020" }}>No</p>', "writes the colour #b00020"),
    "av/web/src/ui/Save.jsx": ("export const Save = () => <button style={{ borderColor: 'Red' }} />", "writes the colour Red"),
    # A colour a script of the client sets on an element.
    "av/client/edit/views.js": ('box.style.setProperty("color", "red")', "writes the colour red"),
    "av/client/edit/dom.js": ('box.style.color = "tomato"', "writes the colour tomato"),
    # A colour in a module of av/avlib that emits a stylesheet, however deep it lies.
    "av/avlib/riddle/sheet.py": ('_CSS = ".riddle-pop { box-shadow: 0 1px 2px rgba(0, 0, 0, .3); }"', "writes the colour rgba(0, 0, 0, .3)"),
    # The scale, read by the stylesheet of a page that is not the shell's, and by a script that runs in one.
    "av/avlib/diff.py": ('_CSS = "summary { padding: var(--space-2); }"', "reads --space-2 of the scale, which its page does not carry"),
    "av/client/bridge.js": ('mark.style.borderRadius = "var(--radius-1)"', "reads --radius-1 of the scale, which its page does not carry"),
    # A variable with no value, and the scale given one a second time.
    "av/web/src/riddle/riddle.css": (".riddle-pop { gap: var(--riddle-gap); }", "reads --riddle-gap, which nothing declares"),
    "av/web/src/board.css": (":root { --radius-1: 4px; }", "declares --radius-1 of the scale, which is the shell's to declare"),
}


def test_each_offence_is_refused_by_its_file_and_by_what_it_does(tmp_path):
    # red-first: exempt it checks this file's own rules, on scratch files; no code of av changes what they find.
    for path, (text, _) in REFUSED.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    assert offences(sources(tmp_path)) == sorted(f"{path}: {does}" for path, (_, does) in REFUSED.items())


def test_no_style_of_an_av_page_writes_a_colour():
    # red-first: exempt preservation: the styles on this branch already name every colour but ALLOWED's as a variable.
    texts = sources()
    assert colours_written(texts) == [], "name the colour as a variable of the palette (pages.colour_variables)"
    assert sorted(set(ALLOWED) - literal_colours(texts)) == [], "drop the entries no file uses any more"


def test_every_variable_a_style_reads_is_declared():
    # red-first: exempt preservation: every variable read on this branch is declared; the samples check this file's own scan.
    assert read(".edit-box { padding: var(--space-2) var( --edit-gap, 4px ); color: var(--fg) }") == {"--space-2", "--edit-gap", "--fg"}
    set_three_ways = ':root { --edit-gap: 4px }\nbox.style.setProperty("--edit-top", top)\n<Box style={{ "--edit-left": left }} />'
    assert declared(set_three_ways) == {"--edit-gap", "--edit-top", "--edit-left"}
    assert variables_undeclared(sources()) == [], "a variable nothing declares has no value"


def test_the_scale_is_declared_by_the_shell_and_by_no_other_style():
    # red-first: exempt preservation: the shell alone declared the scale before this file read every module.
    assert scale() <= declared(shell_stylesheet()), "the shell's stylesheet publishes every variable of the scale"
    assert scale_declared_again(sources()) == [], "the scale is the shell's: read it, do not set it"
    # A file is found by where it is, so a feature's first file is checked with no edit here.
    found = set(sources())
    assert {"av/avlib/pages.py", "av/avlib/diff.py", "av/avlib/board/assets.py"} <= found
    assert {"av/client/shell.js", "av/client/capture.js"} <= found


def test_the_scale_is_read_only_where_the_shell_carries_it():
    # red-first: exempt preservation: no page but the shell's reads the scale on this branch.
    assert scale_out_of_reach(sources()) == [], "the scale is on the shell's root alone: this page has no value for it"
    # pages.py writes the shell's stylesheet, where the scale is, and two for elsewhere, which the rule
    # cannot tell from it by their file.
    elsewhere = {
        "the marks a framed page draws": pages.marks_style(),
        "the passkey window": stylesheet(pages.passkey_page("register", None, {})),
    }
    assert {where: sorted(scale() & read(css)) for where, css in elsewhere.items()} == dict.fromkeys(elsewhere, [])
