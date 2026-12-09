"""Page templates: the shell, av's own page. It holds the panel, the comment box and the
stylesheet, beside a markdown doc's rendered text or the frame an HTML page runs in.
Nothing of an HTML page's markup is in the shell: the page is on another origin, in the frame.
Colors come from theme/palette.json (repo rule): Tokyo Night, its Night for dark and its Day for
light (colour_variables).

The client that drives the panel is av/client/shell.js. A page loads it from
/p/<signed>/client/ on the shell port, and that URL is how the client learns its
page's signed id. The signed id is the page's whole capability: every client call
goes to /p/<signed>/..., which can only touch that page's own thread."""

from __future__ import annotations

import json
import urllib.parse
from dataclasses import dataclass
from html import escape
from pathlib import Path

from avlib import doc_css, kinds, page_header
from avlib.page_passkey_script import PASSKEY_JS

_REPO = Path(__file__).resolve().parents[2]


def _palette() -> tuple[dict[str, str], dict[str, str]]:
    """Tokyo Night's Night and Day, from the one file that holds them. No colours are kept here for a
    file that cannot be read: a second palette is one that drifts."""
    data = json.loads((_REPO / "theme" / "palette.json").read_text())
    return data["tokyo_night"], data["tokyo_night_day"]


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
    palette = {"dark": dark, "light": light}[theme]
    return {ink: palette[role] for ink, role in _INKS.items()}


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
    # lighter weight and a smaller size as well, since Day's quiet colours sit at AA (theme/palette.json)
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
  --quiet-ink: {_QUIET_INK};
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
_MARKS = """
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
    return colour_variables(":host") + _MARKS


# The spacing, radius, type and line-height scale of every page the shell draws, in rem so the root's text size
# scales it. Set on the root, where a popup reads it too; no other style declares one (tests/av/styles_test.py).
SCALE = {
    "space-1": "0.25rem", "space-2": "0.5rem", "space-3": "0.75rem", "space-4": "1rem", "space-6": "1.5rem",
    "radius-1": "0.375rem", "radius-2": "0.5rem", "radius-3": "0.75rem", "radius-pill": "999px",
    "type-small": "0.75rem", "type-body": "0.875rem", "type-title": "1rem",
    "line-tight": "1.3", "line-body": "1.45",
}

# The ink of labels, times and a line of status: the palette's dim mixed with the text, at least 4.5:1 on
# every ground and alert tint in both themes (tests/av/palette_tokens_test.py).
_QUIET_INK = "color-mix(in srgb, var(--dim) 55%, var(--fg))"


def _css() -> str:
    scale = " ".join(f"--{name}: {value};" for name, value in SCALE.items())
    return f"""{colour_variables()}:root {{ {scale} }}
/* The shared controls of every page the shell draws: colours from the palette, sizes from the scale, and
   where one sits left to its page. A button is outlined, and filled with data-variant="primary". */
.av-button {{ box-sizing: border-box; flex: none; height: calc(var(--space-6) + var(--space-1)); padding: 0 var(--space-3);
  background: var(--bg); color: var(--fg); border: 1px solid var(--s0); border-radius: var(--radius-2); cursor: pointer;
  font: inherit; font-size: var(--type-small); font-weight: 500; line-height: 1; white-space: nowrap; }}
.av-button[data-variant="primary"] {{ background: var(--btn); border-color: var(--btn); color: var(--on-btn); }}
.av-button:hover:not(:disabled):not([aria-disabled="true"]) {{ filter: brightness(.94); }}
/* Pending: the page sets aria-busy="true", says so in words, as the label ("Sending…") and in its status line,
   which a screen reader reads out, and takes no press until it is over. Not disabled, so the keyboard's focus stays;
   a page that disables it too (the riddle bar's Send) keeps the cursor, which outweighs :disabled's below. */
.av-button[aria-busy="true"], .av-button[aria-busy="true"]:disabled {{ cursor: progress; }}
/* A field keeps one look under the pointer: the text cursor says it takes typing. */
.av-field {{ box-sizing: border-box; padding: var(--space-1) var(--space-2); background: var(--bg); color: var(--fg);
  border: 1px solid var(--s0); border-radius: var(--radius-2);
  font: inherit; font-size: var(--type-body); line-height: var(--line-body); }}
.av-button:focus-visible, .av-field:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
/* aria-disabled is the same look on a button that must keep its place in the Tab order. */
.av-button:disabled, .av-button[aria-disabled="true"], .av-field:disabled {{ opacity: .6; cursor: default; }}
/* A line of status: role="status" for progress and what went right, role="alert" for a refusal, which is
   data-state="error" and says in words what to do next: the red border is never its only sign. */
.av-status {{ margin: 0; padding: var(--space-2); border: 1px solid var(--s0); border-radius: var(--radius-2);
  color: {_QUIET_INK}; font-size: var(--type-small); line-height: var(--line-body); overflow-wrap: anywhere; }}
.av-status[data-state="error"] {{ border-color: var(--err); color: var(--fg); }}
/* A capability a page's URL grants, beside its kind: a doc page's URL writes its file. */
.av-capability {{ display: inline-flex; align-items: center; align-self: center; padding: 0 var(--space-2);
  border: 1px solid var(--s0); border-radius: var(--radius-pill); color: {_QUIET_INK};
  font-size: var(--type-small); font-weight: var(--quiet-weight); line-height: 1.5; }}
@media (pointer: coarse) {{
  .av-button {{ min-height: 2.75rem; }}
}}
{_MARKS}
/* The page is the one header across the top and, under it, what the page shows beside the panel. The text is
   1rem, so the text size the header sets (the root's font size) reaches a doc's text too. */
.av-body {{ background: var(--bg); color: var(--fg); font: 1rem/1.6 -apple-system, sans-serif;
  font-weight: var(--text-weight); margin: 0; display: grid; grid-template-columns: minmax(0, 1fr) auto;
  grid-template-rows: auto 1fr; min-height: 100vh; }}
/* Everything but the header stands on the row under it, side by side as the page's row was before the
   header: what a script adds to the body takes a column of its own beside the panel. A doc's column and a
   frame keep their whole width there: an auto margin, which centres a doc, or a frame's own width would
   else size them. */
.av-body > :not(#av-bar) {{ grid-row: 2; }}
.av-body > :is(.av-doc, .av-frame) {{ width: 100%; }}
/* What is under the header is the window less the header: the client measures it into --av-bar-h. */
.av-body > :not(#av-bar) {{ --av-below: calc(100vh - var(--av-bar-h, 2.75rem)); }}
{page_header.css(_QUIET_INK)}
/* The frame an HTML page runs in fills what the panel leaves. A page that sets no background shows the
   frame's own, so that is the browser's page colour, as it was when the page was the top window. */
.av-frame {{ flex: 1; min-width: 0; height: var(--av-below); border: 0; background: Canvas; }}
/* The one board's client fills the same space, in the shell's own document. */
#board-root {{ flex: 1; min-width: 0; height: var(--av-below); }}
{doc_css.DOC_CSS}
/* The panel keeps its text in px, as the board's text size leaves it alone (web/src/zoom.js); quiet text
   is never under 12px, whatever the light theme's quiet scale. */
#av-panel, #av-comment {{ --ink2: {_QUIET_INK};
  --ghost: color-mix(in srgb, var(--s0) 55%, transparent); }}
/* The width is the user's, set by dragging the panel's edge; with none kept it follows the window,
   30vw between 320 and 640px. The limits that leave panel and page each usable are here alone:
   the client sets the variable and reads the result. */
#av-panel {{ width: clamp(240px, var(--av-panel-width, clamp(320px, 30vw, 640px)), calc(100vw - 200px)); flex: none;
  background: var(--bg2); border-left: 1px solid var(--s0); font-size: 13px; line-height: 1.5;
  display: flex; flex-direction: column; height: var(--av-below); position: sticky; top: var(--av-bar-h, 2.75rem); }}
/* The panel's edge, wider than the line it shows so a pointer can take hold of it. The line is
   drawn over the panel's border while the edge is pointed at, dragged, or has the keyboard. */
#av-size {{ position: absolute; top: 0; bottom: 0; left: -4px; width: 7px; cursor: col-resize; touch-action: none; }}
#av-size:is(:hover, :focus-visible, .av-held) {{ outline: 0;
  background: linear-gradient(to right, transparent 3px, var(--accent) 3px 5px, transparent 5px); }}
#av-panel.av-hidden {{ display: none; }}
/* Folded, the panel is not drawn: the page gets the width, and the header's toggle brings it back. */
:root[data-av-panel="folded"] #av-panel {{ display: none; }}
/* The panel's first row, a place for each part, so none trades places with another: Comment, then Edit
   (the edit client adds it after Comment on a doc that can be edited), then the agent's state, at the
   row's end, one line cut where the row ends and said in full in its tooltip. */
#av-head {{ display: grid; grid-template-columns: auto auto minmax(0, 1fr); align-items: center; gap: var(--space-1);
  padding: 6px 8px; border-bottom: 1px solid var(--s0); }}
#av-pick {{ grid-area: 1 / 1; }}
#av-edit {{ grid-area: 1 / 2; }}
/* One badge on the fold button: the count of drafts waiting (after a dot for an answer), or a
   dot when the agent answered while the panel was folded. Its value says which is drawn. */
#av-fold {{ position: relative; }}
#av-fold[data-badge]:not([data-badge=""])::after {{ content: attr(data-badge); box-sizing: border-box;
  position: absolute; top: -5px; right: -5px; min-width: 15px; height: 15px; padding: 0 3px;
  border-radius: 999px; background: var(--accent); color: var(--bg); font-size: 10px; font-weight: 600;
  line-height: 15px; text-align: center; }}
#av-fold[data-badge=""]::after {{ content: ""; position: absolute; top: 3px; right: 3px; width: 7px;
  height: 7px; border-radius: 50%; background: var(--accent); }}
/* The mark is where a press leads: a sun while the page is dark, a moon while it is light. */
#av-theme .av-moon, :root[data-av-shown="light"] #av-theme .av-sun {{ display: none; }}
:root[data-av-shown="light"] #av-theme .av-moon {{ display: block; }}
/* The agent's state is a pill: a dot before the words, green while an agent is connected and faint while
   none is. The colour is the dot's alone: the words keep the ink. */
#av-status {{ grid-area: 1 / 3; justify-self: end; box-sizing: border-box; max-width: 100%; padding: 0 var(--space-2);
  border: 1px solid var(--s0); border-radius: var(--radius-pill); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  font-size: max(12px, calc(12px * var(--quiet-scale))); line-height: 1.6;
  color: var(--ink2); font-weight: var(--quiet-weight); cursor: default; }}
#av-status::before {{ content: ""; display: inline-block; width: 6px; height: 6px; margin-right: 6px;
  border-radius: 50%; background: var(--faint); vertical-align: 1px; }}
#av-status.av-on::before {{ background: var(--ok); }}
/* What the panel says before anything is in it: how to begin. */
#av-guide {{ margin: 0; color: var(--ink2); font-size: max(12px, calc(13px * var(--quiet-scale)));
  font-weight: var(--quiet-weight); padding: 12px 12px 0; }}
#av-guide:has(~ #av-entries:not(:empty)), #av-panel:has(#av-drafts:not([hidden])) #av-guide,
#av-unavailable:not([hidden]) + #av-guide {{ display: none; }}
/* One shape for every button with words that is not the shared one yet (.av-button, which Send is):
   outlined, and filled for the one that sends or adds. */
:is(#av-comment, #av-drafts) button, #av-pick {{ flex: none; height: 28px; padding: 0 10px;
  background: var(--bg); color: var(--fg); border: 1px solid var(--s0); border-radius: 8px; cursor: pointer;
  font: inherit; font-size: 12px; font-weight: 500; line-height: 1; white-space: nowrap; }}
#av-comment .av-add, #av-drafts .av-send-all {{
  background: var(--btn);
  border-color: var(--btn); color: var(--on-btn); }}
/* Filled while a click on the page points at an element, outlined while clicks are the page's own. */
#av-pick[aria-pressed="true"] {{ background: var(--btn); border-color: var(--btn); color: var(--on-btn); }}
:is(#av-comment, #av-drafts) button:hover:not(:disabled), #av-pick:hover {{ filter: brightness(.94); }}
:is(#av-panel, #av-comment) button:not(.av-button):disabled {{ opacity: .6; cursor: default; }}
#av-unavailable {{ margin: 0; padding: 8px 12px; font-size: max(12px, calc(12px * var(--quiet-scale))); color: var(--ink2);
  font-weight: var(--quiet-weight); border-bottom: 1px solid var(--s0); }}
/* What waits for a pull harness's next turn: the hook taking a request is not the agent reading it. */
#av-held {{ margin: 0; padding: 8px 12px; font-size: max(12px, calc(12px * var(--quiet-scale))); color: var(--ink2);
  font-weight: var(--quiet-weight); border-bottom: 1px solid var(--s0); }}
#av-entries {{ flex: 1; overflow-y: auto; padding: 12px; }}
.av-e {{ font-size: 13px; overflow-wrap: anywhere; }}
.av-e + .av-e {{ margin-top: 14px; }}
.av-e .av-meta {{ display: flex; flex-wrap: wrap; align-items: center; gap: 2px 6px; margin-bottom: 2px;
  color: var(--ink2); font-size: max(12px, calc(12px * var(--quiet-scale))); font-weight: var(--quiet-weight); }}
.av-e.av-phase .av-text {{ white-space: pre-wrap; }}
.av-e .av-sel {{ margin: 4px 0; padding: 4px 8px; background: var(--ghost); border-radius: 6px;
  font-size: 12px; }}
/* A request's state is its word; the colour is a dot beside it, never the text's. */
.av-e .av-tag {{ display: inline-flex; align-items: center; gap: 4px; padding: 0 6px; border: 1px solid var(--s0);
  border-radius: 999px; color: var(--ink2); font-size: max(12px, calc(12px * var(--quiet-scale))); line-height: 1.5;
  font-weight: var(--quiet-weight); }}
.av-e .av-tag:empty {{ display: none; }}
.av-e .av-tag::before {{ content: ""; width: 6px; height: 6px; border-radius: 50%; background: var(--dot, var(--ink2)); }}
.av-e .av-tag.av-working {{ --dot: var(--accent); }}
.av-e .av-tag.av-done {{ --dot: var(--ok); }}
.av-e .av-tag.av-error, .av-e .av-tag.av-interrupted {{ --dot: var(--err); }}
.av-e .av-tag.av-needs-reply {{ --dot: var(--hi); }}
#av-form {{ display: flex; align-items: flex-end; gap: 6px; padding: 8px; border-top: 1px solid var(--s0); }}
#av-comment textarea {{ box-sizing: border-box; background: var(--bg); color: var(--fg);
  border: 1px solid var(--s0); border-radius: 8px; padding: 6px 8px; font: inherit; font-size: 13px; line-height: 1.4; }}
/* Send and its field are the shared button and field: the form says where they sit, and no more. */
#av-input {{ flex: 1; min-width: 0; resize: none; }}
/* The two boxes a message or a comment is typed in grow with the text, from two rows to 40% of
   the window's height, and shrink as it goes; past the cap the text scrolls inside the box.
   Two rows are two lines and the box's own padding and border, which for a message are the shared field's. */
#av-input, #av-comment textarea {{ field-sizing: content; min-height: calc(2lh + 14px); max-height: 40vh; }}
#av-input {{ min-height: calc(2lh + 2 * var(--space-1) + 2px); }}
/* Lifted by its shadow in light and by a lighter ground in dark, where a shadow does not show. */
#av-comment {{ position: fixed; z-index: 2147483647; display: none; width: 280px; padding: 8px;
  background: var(--s0); background: light-dark(var(--bg), var(--s0)); color: var(--fg); border-radius: 10px;
  box-shadow: 0 8px 24px rgba(0,0,0,.22); font-size: 13px; line-height: 1.5; }}
/* What the comment is about, on one line and cut where the box ends: a long passage leaves the box
   its size, and the buttons in the window. */
#av-comment .av-about {{ margin-bottom: 6px; color: var(--ink2); font-size: max(12px, calc(12px * var(--quiet-scale)));
  font-weight: var(--quiet-weight); white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; }}
#av-comment textarea {{ width: 100%; }}
#av-comment .av-row {{ display: flex; gap: 6px; margin-top: 8px; justify-content: flex-end; }}
/* Only the list scrolls: the line for what went wrong and Send stay in view below it, however long it is. */
#av-drafts {{ border-top: 1px solid var(--s0); padding: 10px 12px; max-height: 40vh;
  display: flex; flex-direction: column; }}
#av-drafts[hidden] {{ display: none; }}
#av-drafts h2 {{ margin: 0 0 6px; font-size: 12px; font-weight: 600; }}
#av-drafts ul {{ list-style: none; margin: 0; padding: 0; overflow-y: auto; }}
#av-drafts li {{ display: flex; gap: 8px; align-items: flex-start; padding: 6px 0;
  border-bottom: 1px solid var(--s0); }}
#av-drafts li > div {{ flex: 1; min-width: 0; overflow-wrap: anywhere; }}
#av-drafts .av-quote {{ color: var(--ink2); font-size: max(12px, calc(12px * var(--quiet-scale))); font-weight: var(--quiet-weight); }}
#av-drafts .av-drop {{ height: 24px; padding: 0 8px; }}
#av-drafts .av-send-all {{ width: 100%; margin-top: 8px; }}
/* The line for what went wrong and, below it, the one for what is under way (Sending…) are the shared
   line of status (.av-status), the first in its error state: here is only where they sit. */
#av-failed, #av-note {{ margin: var(--space-2) var(--space-3); }}
:is(#av-panel, #av-comment) :is(button, textarea):not(.av-button, .av-field):focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
@media (pointer: coarse) {{
  :is(#av-panel, #av-comment) button:not(.av-button) {{ min-height: 44px; }}
  .av-icon {{ min-width: 44px; }}
}}
/* A phone's width, whatever the pointer: the header's presses are a finger's size too. */
@media (max-width: 37.5rem) {{
  .av-icon {{ min-width: 44px; min-height: 44px; }}
  #av-bar {{ flex-wrap: wrap; }}
}}
"""



_PANEL_HTML = """
<aside id="av-panel"{hidden}>
  <div id="av-size" role="separator" aria-orientation="vertical" aria-label="Panel width" tabindex="0"></div>
  <div id="av-head">
    <div id="av-status" title="Finding out whether an agent has this page open">connecting…</div>
    <button id="av-pick" type="button" aria-pressed="false" title="Point at an element to comment on (c)">Comment</button>
  </div>
  <p id="av-unavailable" role="status" hidden>Comments are unavailable on this page.</p>
  <p id="av-guide">{guide}</p>
  <p id="av-held" role="status" hidden>Held until the agent's next turn: it takes what you send when its turn starts.</p>
  <div id="av-entries"></div>
  <section id="av-drafts" hidden>
    <h2>Drafted comments</h2>
    <ul></ul>
    <button class="av-send-all" type="button">Send comments</button>
  </section>
  <p id="av-failed" class="av-status" data-state="error" role="alert" hidden></p>
  <p id="av-note" class="av-status" role="status" hidden></p>
  <form id="av-form">
    <textarea id="av-input" class="av-field" rows="2" placeholder="Message the agent…"></textarea>
    <button class="av-button" data-variant="primary" type="submit">Send</button>
  </form>
</aside>
<div id="av-comment">
  <div class="av-about"></div>
  <textarea rows="3" placeholder="Comment on the selection…"></textarea>
  <div class="av-row">
    <button class="av-cancel" type="button">Cancel</button>
    <button class="av-now" type="button">Send now</button>
    <button class="av-add" type="button">Add comment</button>
  </div>
</div>
"""


# What the empty panel says: how to begin, and where what is sent goes. A doc that can be edited says Edit too.
_GUIDE = "Press Comment, then point at the page to comment; comments go to the agent."
_GUIDE_EDIT = "Press Comment and select text to comment, or press Edit to change a block; comments go to the agent."
# The label a doc page carries while its URL can write the file: the capability is the URL's, so the page
# says it, not only the Edit control it lets through.
_WRITE_LABEL = '<span class="av-capability" title="This page\'s URL can write this file">write</span>'


def _client(signed_id: str, note: str = "", notes: tuple[str, ...] = ()) -> str:
    """The script tag for the client. A module, so it runs once the panel is parsed and
    can read the URL it was loaded from. The tag also carries what the client must know about
    requests, which only the kinds registry defines: the caps, the panel's labels, and the
    arguments that sum up what a request points at. A riddle note's page is told the note it is
    on, and the notes av keeps, so its drafts are keyed by note and the keys of notes that are
    gone can be pruned."""
    src = f"/p/{urllib.parse.quote(signed_id, safe='')}/client/shell.js"
    limits = kinds.LIMITS | ({"note": note} if note else {}) | ({"notes": list(notes)} if notes else {})
    data = escape(json.dumps({"limits": limits, "labels": kinds.LABELS, "summaries": kinds.SUMMARIES}))
    return f'<script type="module" src="{src}" data-av-kinds="{data}"></script>'


# What the frame of an HTML page may do: all a page could do as the top window, but navigate that window.
# No allow-top-navigation, so a page cannot put itself where the shell is. A popup a page opens keeps
# the frame's flags without allow-popups-to-escape-sandbox, so a shell a modified click opens is a
# second sandbox in its tab; with it the popup is a plain tab, which a page's link to an outside
# address means too.
_SANDBOX = (
    "allow-scripts allow-same-origin allow-forms allow-modals allow-downloads "
    "allow-popups allow-popups-to-escape-sandbox"
)


# What a riddle note's page adds to the shell's stylesheet; every other rule of the layout is the built
# client's. The body is a block there, not the row it is on other pages, so the regions follow each other
# down the page in the document's order: in a row the thoughts' region takes its width from the note, and
# with no client built its one sentence left the note 159 px of a 600 px window. The panel and the comment
# box stay in the document, since the client reads their elements, and are not shown: the layout has its
# own bar for a message and its own menu for a selection. !important, because the client opens the comment
# box by its style attribute when a reload brings back a comment that was being typed, and no plain rule is
# above that.
_RIDDLE_CSS = """.av-riddle { display: block; }
.av-riddle :is(#av-panel, #av-comment) { display: none !important; }
/* The setup bar is the header's page zone: the header is the bar that stays at the top, so the region
   draws no bar of its own. It fills the zone's height, so its box is the header's. */
.av-riddle #av-bar #rd-setup { position: static; flex: 1; align-self: stretch; display: flex; align-items: center;
  min-width: 0; background: none; border: 0; }
/* Under a desktop's width the header is the setup bar it was: the page's name and the text size give way
   to the note's values and controls. */
@media (max-width: 1023.98px) {
  .av-riddle :is(#av-where, #av-text) { display: none; }
  .av-riddle #av-bar { flex-wrap: nowrap; }
}
"""
_NOT_BUILT = "The riddle layout is not built: run dt up av-runtime."


def _built(signed_id: str, client: dict) -> str:
    """The tags that load the built client's layout: a stylesheet link for each name under `css` of its entry
    in the build's manifest, and one module script for its `file`, each under the page's /web/
    (routes/riddle_web.py). The page id is quoted as the shell's own tag quotes it. A name is quoted with its
    slashes kept: a built file loads the ones beside it by addresses relative to its own."""
    web = f"/p/{urllib.parse.quote(signed_id, safe='')}/web/"
    links = "".join(f'<link rel="stylesheet" href="{web}{urllib.parse.quote(name)}">\n' for name in client.get("css", []))
    return f'{links}<script type="module" src="{web}{urllib.parse.quote(client["file"])}"></script>\n'


@dataclass(frozen=True)
class ShellOpts:
    """What a page's shell is drawn with, in one record: the defaults are the ones each page
    function had before. `rev`, `app`, `client` and `riddle_note` are read by doc_page and
    framed_page alone; `_shell` reads the rest, where `riddle` is the built client's tags."""

    chat: bool = True
    theme: str = ""
    folded: bool = False
    head: str = ""
    riddle: str | None = None
    kind: str = "Doc"
    tools: str = ""
    guide: str = ""  # what the empty panel says to begin with; "" is _GUIDE
    rev: str | None = None  # doc_page: the rendered revision, lets the plain page edit it
    app: bool = False  # framed_page: the frame holds an app
    client: dict | None = None  # doc_page: a riddle note's built-client entry
    riddle_note: bool = False  # doc_page: the doc is a riddle note, with the layout's frame
    note: str = ""  # doc_page: a riddle note's identity, which its drafts are keyed by
    notes: tuple[str, ...] = ()  # doc_page: the note identities av keeps, for the draft-key prune


def _shell(title: str, subject_html: str, signed_id: str, opts: ShellOpts) -> str:
    """The shell page around what it shows. The title is a file's name or an app's URL: text, never markup.
    Every page opens with the Comment toggle off: reading, selecting to copy and clicking are the
    page's own until `c` or the toggle says a comment is meant.
    `opts.theme` is the choice the server holds for every page, light or dark, or "" for none. It is on the
    root, where the palette reads it (colour_variables), so the page is in it from its first paint and
    the client finds it there. `opts.folded` marks the root the same way for the panel, which starts as a
    rail until the client reads the mark; `opts.head` is further markup for the head (a page's own
    stylesheet or script), already safe as markup.
    A riddle note supplies its built client tags through `opts.riddle`.
    `opts.kind` and the title name the page in the header; `opts.tools` is markup for its page zone, already
    safe. A page with no panel shows no panel toggle, and a framed page no text size: its text is the
    frame's. `opts.guide` is what the empty panel says to begin with (GUIDE by default)."""
    guide = opts.guide or _GUIDE
    panel = _PANEL_HTML.format(hidden="" if opts.chat else ' class="av-hidden"', guide=escape(guide))
    bar = page_header.BAR_HTML.format(
        kind=escape(opts.kind), title=f'<span id="av-title">{escape(title)}</span>' if opts.kind != "Board" else "", tools=opts.tools,
        text=" hidden" if opts.kind in ("Page", "App") else "",
        fold=" hidden" if not opts.chat or opts.riddle is not None else "",
    )
    attrs = f' data-av-theme="{escape(opts.theme)}"' if opts.theme else ""
    attrs += ' data-av-panel="folded"' if opts.folded else ""
    root = f"<html{attrs}>\n" if attrs else ""
    style, tags, body = (_css(), "", "av-body") if opts.riddle is None else (_css() + _RIDDLE_CSS, opts.riddle, "av-body av-riddle")
    return f"""<!doctype html>
{root}<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
{opts.head}<style>{style}</style>
{tags}<body class="{body}">
{bar}{subject_html}
{panel}{page_header.HELP_HTML}
{_client(signed_id, opts.note, opts.notes)}
"""


def doc_page(title: str, body_html: str, signed_id: str, opts: ShellOpts) -> str:
    """The shell of a markdown doc, with the doc's rendered text in it and the layer its marks are drawn in.

    `opts.chat` and `opts.theme` go to the shell as on any page. `opts.riddle_note` says the doc is a riddle
    note, whose page has the layout's frame: five empty regions around the note, for the setup bar, the
    thoughts, the marks of their passages, the menu and the message bar. The shell's client rewrites the
    note's own region on every `doc` event, so nothing of the layout is in it. `opts.client` is the layout's
    entry of the build's manifest, which names the files that draw into the regions, or None when no client
    is built. `opts.rev` lets the plain page edit the rendered revision."""
    if not opts.riddle_note:
        marked = "" if opts.rev is None else f' data-rev="{escape(opts.rev)}"'
        subject = f'<main class="av-doc"{marked}>{body_html}</main><div class="av-marks"></div>'
        shell = _shell(
            title, subject, signed_id,
            ShellOpts(chat=opts.chat, theme=opts.theme, guide=_GUIDE if opts.rev is None else _GUIDE_EDIT,
                      tools="" if opts.rev is None else _WRITE_LABEL),
        )
        if opts.rev is None:
            return shell
        src = f"/p/{urllib.parse.quote(signed_id, safe='')}/client/edit/main.js"
        return f'{shell}<script type="module" src="{src}"></script>\n'
    subject = f'<main class="av-doc">{body_html}</main><div class="av-marks"></div>'
    frame = f"""{subject}
<aside id="rd-margin" aria-label="Thoughts">{"" if opts.client else _NOT_BUILT}</aside>
<div id="rd-marks" aria-hidden="true"></div>
<div id="rd-menu"></div>
<footer id="rd-bar" aria-label="Message"></footer>"""
    # The setup bar is the riddle note's page zone in the one header.
    return _shell(
        title, frame, signed_id,
        ShellOpts(
            chat=opts.chat, theme=opts.theme, riddle=_built(signed_id, opts.client) if opts.client else "",
            kind="Riddle", tools='<div id="rd-setup" aria-label="Setup"></div>', note=opts.note, notes=opts.notes,
        ),
    )


def framed_page(title: str, address: str, signed_id: str, opts: ShellOpts) -> str:
    """The shell of an HTML page or an app, with it in one frame. `address` is the page on the content port.
    It is in data-src, not src: the client starts the load once it listens, so it misses nothing the
    frame says. No referrer goes with the load: the shell's address holds the signed id.
    An app's frame (`opts.app`) says it holds an app, whose comments keep the route they were made on.
    No frame holds a board: the board's client runs in the shell's own document (board_page)."""
    frame = (
        f'<iframe class="av-frame" title="{escape(title)}" sandbox="{_SANDBOX}" referrerpolicy="no-referrer" '
        f'data-src="{escape(address)}"{" data-app" if opts.app else ""}></iframe>'
    )
    return _shell(
        title, frame, signed_id,
        ShellOpts(chat=opts.chat, theme=opts.theme, kind="App" if opts.app else "Page"),
    )


def board_page(signed_id: str, theme: str, entry: dict, chat: bool = True) -> str:
    """The one board's page: the built client runs in the shell document itself, in `#board-root`,
    where a framed page's frame stands — so `c` and the Comment toggle point at its elements as a
    doc's. `entry` is the client's entry of the dist's Vite manifest: its `file`, and its `css` when
    the build emits one, each served from the page's /web/ route. The panel starts folded: the board
    fills the page until the rail's button opens it; with `chat` off it is hidden, as on any shell."""
    base = f"/p/{urllib.parse.quote(signed_id, safe='')}/web"
    head = "".join(
        f'<link rel="stylesheet" href="{base}/{escape(urllib.parse.quote(name, safe="/"))}">\n'
        for name in entry.get("css", [])
    )
    head += f'<script type="module" src="{base}/{escape(urllib.parse.quote(entry["file"], safe="/"))}"></script>\n'
    subject = '<div id="board-root"></div><div class="av-marks"></div>'
    return _shell("Board", subject, signed_id, ShellOpts(chat=chat, theme=theme, folded=True, head=head, kind="Board"))


def passkey_page(purpose: str, binding: tuple | None, options: dict) -> str:
    """The passkey window: what the passkey confirms, in words, and the script that asks for it. Served
    top-level on http://localhost:<shell port>, the origin the RP ID allows (passkey.py). A merge's binding
    is (repo, number, head): the window says which merge a touch confirms, so a prompt no Confirm of the
    owner's opened is one they can recognise and refuse."""
    if purpose == "merge" and binding:
        repo, number, head = binding
        what = f"Merge pull request #{number} of {repo} at {str(head)[:7]}"
    else:
        what = "Register a passkey for av: it confirms each merge from a board, and no agent can use it"
    data = escape(json.dumps({"purpose": purpose, "options": options}))
    return f"""<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>av: {escape(what)}</title>
<style>{colour_variables()}
body {{ background: var(--bg); color: var(--fg); font: 14px/1.5 -apple-system, sans-serif;
  font-weight: var(--text-weight); margin: 24px; }}
h1 {{ font-size: 16px; font-weight: 600; margin: 0 0 12px; overflow-wrap: anywhere; }}
button {{ height: 28px; padding: 0 12px; border: 0; border-radius: 8px; background: var(--btn); color: var(--on-btn, var(--bg)); font: inherit; }}
</style>
<body data-av-passkey="{data}">
<h1>{escape(what)}</h1>
<p id="said" role="status"></p>
<button id="go" type="button">Use passkey</button>
<script type="module">{PASSKEY_JS}</script>
"""
