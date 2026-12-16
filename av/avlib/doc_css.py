"""The CSS av writes: the palette's variables and the marks overlay, beside the shell's rules for a
markdown doc's rendered text, which `pages._css()` writes into its stylesheet. Held in a module of their
own so pages.py stays under its line limit.

The palette is Tokyo Night, Night and Day, as generated tokens embedded below (emitted from
theme/palette.json by utils/tools/palette_tokens.py); a page, a frame and a drawing all name
their colours through what this module writes, and it imports nothing of av.
"""

from __future__ import annotations

# --- generated palette tokens: begin ---
TOKYO_NIGHT: dict[str, str] = {
  "_readme": "av's pages in dark: Tokyo Night's Night. Only av/avlib/pages.py reads it: colour_variables gives each role to a page as a CSS variable, and inks writes a drawing's colours. muted and faint are lighter at Night's own hue so each reaches 4.5:1 on bg_hi; field_edge (3:1 on bg, bg_sunk, bg_raised), error_tint and info_tint are av's own (tests/repo/palette_contrast_test.py). Test roles carry a night. prefix.",
  "bg": "#1a1b26",
  "bg_sunk": "#16161e",
  "bg_raised": "#1f2335",
  "bg_hi": "#292e42",
  "line": "#2f334d",
  "line_strong": "#3b4261",
  "field_edge": "#606c9f",
  "error_tint": "#352632",
  "info_tint": "#262b3f",
  "fg": "#c0caf5",
  "fg_soft": "#a9b1d6",
  "muted": "#9ba0bc",
  "faint": "#8d95b8",
  "blue": "#7aa2f7",
  "cyan": "#7dcfff",
  "teal": "#1abc9c",
  "green": "#9ece6a",
  "yellow": "#e0af68",
  "orange": "#ff9e64",
  "red": "#f7768e",
  "magenta": "#bb9af7"
}
TOKYO_NIGHT_DAY: dict[str, str] = {
  "_readme": "av's pages in light: Tokyo Night Day, role for role, with each role a page uses as text darkened to 4.5:1 on bg and bg_sunk at the same hue (tests/repo/palette_contrast_test.py); Day's own run 2.3 to 4.0:1 on bg_sunk. fg is a neutral ink, not Day's blue, so blue on a page means a link; bg_hi is lighter than Day's so every text role reaches 4.5:1 on it. field_edge, error_tint and info_tint are av's own. Test roles carry a day. prefix.",
  "bg": "#e1e2e7",
  "bg_sunk": "#d5d6db",
  "bg_raised": "#e9e9ed",
  "bg_hi": "#d4d7e4",
  "line": "#c8cad6",
  "line_strong": "#a8aecb",
  "field_edge": "#6b75a6",
  "error_tint": "#f7dee3",
  "info_tint": "#dee9f7",
  "fg": "#363c49",
  "fg_soft": "#4c5a8a",
  "muted": "#4a5a95",
  "faint": "#525b88",
  "blue": "#145abb",
  "cyan": "#006587",
  "teal": "#0d6957",
  "green": "#4c6531",
  "yellow": "#735933",
  "orange": "#914b00",
  "red": "#a83246",
  "magenta": "#781eed"
}
# --- generated palette tokens: end ---


def _palette() -> tuple[dict[str, str], dict[str, str]]:
    """Tokyo Night's Night and Day, from the generated block above. No fallback colours are kept for
    a role the block lacks: a second-hand palette is one that drifts, so a missing role is a KeyError."""
    return dict(TOKYO_NIGHT), dict(TOKYO_NIGHT_DAY)


# The names pages read before Tokyo Night, each with the palette role it shows now.
_NAMED_BEFORE = {"bg2": "bg_sunk", "s0": "line", "s1": "line_strong", "dim": "fg_soft", "accent": "blue",
                 "hi": "magenta", "ok": "green", "err": "red", "warn": "yellow"}
# A task's state (board.task_state) and the variable that colours it, read as `--st-<state>`. The
# states nobody acts on share the faintest: waiting, held outside the board, cancelled.
_STATE_COLOURS = {"ready": "blue", "starting": "cyan", "waiting": "faint", "held": "faint", "working": "teal",
                  "needs_you": "orange", "failed": "red", "stopped": "yellow", "in_review": "magenta",
                  "done": "green", "cancelled": "faint"}
# The tokens a page's controls name, each the palette role it shows: blue is what can be clicked, red an
# error. The tints and a field's edge are roles of their own (theme/palette.json).
_TOKENS = {"link": "blue", "error": "red", "btn-primary": "blue", "btn-danger": "red"}


# The palette's colour for each ink a note's drawing may name (riddle/drawing.py), by the role
# closest to the ink's name: the roles behind the shell's own variables (`colour_variables`).
_INKS = {
    "ink": "fg",  # the text colour, the pages' --fg
    "graphite": "fg_soft",  # a dimmer text, the pages' --dim
    "faint": "faint",  # fainter than either text, the pages' --faint
    "rule": "line_strong",  # the line of a doc's tables and rules, the pages' --s1
    "wash": "line",  # the surface under a doc's code, the pages' --s0
}


def inks(theme: str) -> dict[str, str]:
    """The five inks of a drawing as #rrggbb, in the palette's colours for `theme`: Night for
    "dark" and Day for "light", as the pages are. A drawing is served as an image, which reads no variable of the
    page, so its colours are written into it. No other theme has inks: a KeyError."""
    dark, light = _palette()
    chosen = {"dark": dark, "light": light}[theme]
    return {ink: chosen[role] for ink, role in _INKS.items()}


# The ink of labels, times and a line of status: the palette's dim mixed with the text, at least 4.5:1 on
# every ground and alert tint in both themes (tests/av/palette_tokens_test.py).
QUIET_INK = "color-mix(in srgb, var(--dim) 55%, var(--fg))"


def colour_variables(scope: str = ":root") -> str:
    """The palette as CSS variables, dark and light: the one place a page av writes gets its colours.
    The shell's stylesheet starts with it, and so does a page av writes for a frame (diff.py), where
    no stylesheet of the shell reaches. `scope` is the selector they are set on: a page's root, or
    the host of a shadow tree, whose variables stay out of the page around it.
    Each role of the palette is a variable under its own name (`bg_sunk` is `--bg-sunk`)."""
    night, day = _palette()
    # `data-av-theme` on the scope is the theme the user chose with the panel's toggle, the same for
    # every page (the server holds it); without it the system's setting decides. A shadow host takes
    # a condition as an argument.
    on = (lambda cond: f":host({cond})") if scope == ":host" else (lambda cond: f"{scope}{cond}")

    def colours(theme: dict[str, str]) -> str:
        own = {role.replace("_", "-"): colour for role, colour in theme.items() if not role.startswith("_")}
        before = {name: theme[role] for name, role in (_NAMED_BEFORE | _TOKENS).items()}
        return " ".join(f"--{name}: {colour};" for name, colour in (own | before).items())

    # A state names a variable, not a colour, so the one rule holds in both themes.
    states = " ".join(f"--st-{state}: var(--{colour});" for state, colour in _STATE_COLOURS.items())
    # How secondary text is told from body text: in Night by its paler colour, and in Day by a
    # lighter weight and a smaller size as well, since Day's quiet colours sit at AA (the generated tokens)
    # and can be no paler. Night's scale is 1 and its quiet weight the body's,
    # so every page in dark draws as it did.
    light = f"""{colours(day)}
    --text-weight: 400; --quiet-weight: 300; --quiet-scale: 0.9; --strong-weight: 600;
    color-scheme: light;"""
    return f"""
{scope} {{
  {colours(night)}
  {states}
  --text-weight: 400; --quiet-weight: var(--text-weight); --quiet-scale: 1; --strong-weight: 600;
  /* A solid button's label is the page's ground on the accent: 6.8:1 in Night, 5.1:1 in Day. */
  --btn: var(--btn-primary); --on-btn: var(--bg); color-scheme: dark;
  /* The quiet ink by name, for a rule outside this module (doc_css). */
  --quiet-ink: {QUIET_INK};
}}
@media (prefers-color-scheme: light) {{
  {on(':not([data-av-theme="dark"])')} {{
    {light}
  }}
}}
{on('[data-av-theme="light"]')} {{
    {light}
}}
"""


# How what the user points at is marked: an outline around the element a click would point at, and a
# tinted box over the target of each draft. The marks lie in the browser's top layer and take no
# clicks, so dialogs cannot cover them and nothing of the page under them is changed.
MARKS = """
:host { box-sizing: border-box; display: block; position: fixed; inset: 0; width: 100vw; height: 100vh;
  max-width: none; max-height: none; margin: 0; padding: 0; border: 0; overflow: visible;
  background: transparent; pointer-events: none; }
:host::backdrop { background: transparent; pointer-events: none; }
/* Fixed: in the shell the layer has no popover host, and a scroll must move the page, not the marks. */
.av-marks { position: fixed; inset: 0; overflow: hidden; pointer-events: none; }
.av-mark { position: absolute; box-sizing: border-box; border-radius: 3px; }
.av-hover { outline: 2px solid var(--accent); }
.av-draft { background: color-mix(in srgb, var(--hi) 35%, transparent); outline: 2px solid var(--hi); }
"""


def marks_style() -> str:
    """The stylesheet of the overlay the bridge draws in a framed page: the palette and the rules of
    the marks. The content port sends it with the bridge tag, since a frame is on another origin and
    reads no stylesheet of the shell. The overlay is a shadow tree, so the colours are set on its host."""
    return colour_variables(":host") + MARKS

DOC_CSS = """/* Doc rules: sizes and spacing as in GitHub's rendered markdown, colours from colour_variables. */
.av-doc { box-sizing: border-box; max-width: 980px; margin: 0 auto; padding: 45px 45px 6rem; flex: 1; min-width: 0;
  line-height: 1.5; overflow-wrap: break-word; }
.av-doc > :first-child { margin-top: 0; }
.av-doc :is(h1, h2, h3, h4, h5, h6) { margin: 24px 0 16px; font-weight: 600; line-height: 1.25; }
.av-doc h1 { font-size: 2em; }
.av-doc h2 { font-size: 1.5em; }
.av-doc h3 { font-size: 1.25em; }
.av-doc h4 { font-size: 1em; }
.av-doc h5 { font-size: .875em; }
.av-doc h6 { font-size: .85em; }
.av-doc :is(h1, h2) { padding-bottom: .3em; border-bottom: 1px solid var(--s1); }
.av-doc :is(p, ul, ol, table, pre) { margin-top: 0; margin-bottom: 16px; }
.av-doc :is(ul, ol) { padding-left: 2em; }
.av-doc :is(ul, ol) :is(ul, ol) { margin-bottom: 0; }
.av-doc li + li { margin-top: .25em; }
.av-doc li > p { margin-top: 16px; }
.av-doc li:has(> input[type="checkbox"]) { list-style: none; }
.av-doc li > input[type="checkbox"] { appearance: none; width: 1em; height: 1em; margin: 0 .2em .25em -1.4em;
  vertical-align: middle; border: 1px solid var(--dim); border-radius: 3px; }
/* The browser's own checkbox is not in palette colours, so the box is drawn here.
   A ticked one is filled, and the tick is a hole cut in the fill. */
.av-doc li > input[type="checkbox"]:checked { background: var(--accent); border-color: var(--accent);
  clip-path: polygon(evenodd, 0 0, 100% 0, 100% 100%, 0 100%, 0 0,
    20% 52%, 42% 74%, 82% 26%, 72% 18%, 42% 54%, 30% 42%, 20% 52%); }
/* In a loose list cmark-gfm puts the box before the item's paragraph, not inside it. */
.av-doc li > input[type="checkbox"] + p { display: inline; }
.av-doc pre { background: var(--bg2); padding: 16px; border-radius: 6px; overflow: auto; line-height: 1.45; }
.av-doc code { font-family: ui-monospace, monospace; font-size: 85%; }
.av-doc :not(pre) > code { background: var(--s0); padding: .2em .4em; border-radius: 6px; }
.av-doc blockquote { margin: 0 0 16px; padding: 0 1em; border-left: .25em solid var(--s1); color: var(--dim);
  font-weight: var(--quiet-weight); font-size: calc(1em * var(--quiet-scale)); }
.av-doc blockquote > :last-child { margin-bottom: 0; }
.av-doc img { max-width: 100%; }
.av-doc table { display: block; width: max-content; max-width: 100%; overflow: auto; border-collapse: collapse; }
.av-doc th, .av-doc td { border: 1px solid var(--s1); padding: 6px 13px; }
.av-doc th { font-weight: 600; }
.av-doc tr:nth-child(2n) { background: var(--bg2); }
/* Blue is a link, with a line under it for whoever cannot tell the hue; a heading is told by weight alone. */
.av-doc a { color: var(--link); text-decoration-line: underline; text-underline-offset: .2em; }
/* Front matter folds under a small disclosure (render.py), ringed like the shell's controls on focus. */
.av-front > summary { font-size: var(--type-small); color: var(--quiet-ink); cursor: pointer; margin-bottom: 16px; min-height: 1.5rem; }
.av-front > summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.av-doc .footnotes { font-size: 12px; border-top: 1px solid var(--s1); }
.av-doc .footnotes ol { padding-left: 16px; }"""
