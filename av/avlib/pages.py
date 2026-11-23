"""Page templates: the shell, av's own page. It holds the panel, the comment box and the
stylesheet, beside a markdown doc's rendered text or the frame an HTML page runs in.
Nothing of an HTML page's markup is in the shell: the page is on another origin, in the frame.
Colors come from theme/palette.json (repo rule); mocha for dark, latte under
prefers-color-scheme: light.

The client that drives the panel is av/client/shell.js. A page loads it from
/p/<signed>/client/ on the shell port, and that URL is how the client learns its
page's signed id. The signed id is the page's whole capability: every client call
goes to /p/<signed>/..., which can only touch that page's own thread."""

from __future__ import annotations

import json
import urllib.parse
from html import escape
from pathlib import Path

from avlib import kinds

_REPO = Path(__file__).resolve().parents[2]


def _palette() -> tuple[dict[str, str], dict[str, str]]:
    """Mocha and latte, from the one file that holds them. No colours are kept here for a file that
    cannot be read: a second palette is one that drifts."""
    data = json.loads((_REPO / "theme" / "palette.json").read_text())
    return data["catppuccin_mocha"], data["catppuccin_latte"]


# The palette's colour for each ink a note's drawing may name (riddle/drawing.py), by the role
# closest to the ink's name. They are the roles the shell's stylesheet gives its own variables
# (`colour_variables`), and one more for `faint`.
_INKS = {
    "ink": "text",  # the text colour, the pages' --fg
    "graphite": "subtext0",  # a dimmer text, the pages' --dim
    "faint": "overlay1",  # fainter than either text; no variable of the pages has it
    "rule": "surface1",  # the line of a doc's tables and rules, the pages' --s1
    "wash": "surface0",  # the surface under a doc's code, the pages' --s0
}


def inks(theme: str) -> dict[str, str]:
    """The five inks of a drawing as #rrggbb, in the palette's colours for `theme`: mocha for
    "dark" and latte for "light". A drawing is served as an image, which reads no variable of the
    page, so its colours are written into it. No other theme has inks: a KeyError."""
    dark, light = _palette()
    palette = {"dark": dark, "light": light}[theme]
    return {ink: palette[role] for ink, role in _INKS.items()}


def colour_variables(scope: str = ":root") -> str:
    """The palette as CSS variables, dark and light: the one place a page av writes gets its colours.
    The shell's stylesheet starts with it, and so does a page av writes for a frame (diff.py), where
    no stylesheet of the shell reaches. `scope` is the selector they are set on: a page's root, or
    the host of a shadow tree, whose variables stay out of the page around it."""
    d, l = _palette()
    # `data-av-theme` on the scope is the theme the user chose with the panel's toggle, the same for
    # every page (the server holds it); without it the system's setting decides. A shadow host takes
    # a condition as an argument.
    on = (lambda cond: f":host({cond})") if scope == ":host" else (lambda cond: f"{scope}{cond}")
    light = f"""--bg: {l["base"]}; --bg2: {l["mantle"]}; --s0: {l["surface0"]}; --s1: {l["surface1"]};
    --fg: {l["text"]}; --dim: {l["subtext0"]}; --accent: {l["blue"]}; --hi: {l["mauve"]};
    --ok: {l["green"]}; --err: {l["red"]}; --warn: {l["yellow"]};
    /* A button label on latte blue is 4.3:1 at best; the text colour as the fill is 7:1. */
    --btn: var(--fg); color-scheme: light;"""
    return f"""
{scope} {{
  --bg: {d["base"]}; --bg2: {d["mantle"]}; --s0: {d["surface0"]}; --s1: {d["surface1"]};
  --fg: {d["text"]}; --dim: {d["subtext0"]}; --accent: {d["blue"]}; --hi: {d["mauve"]};
  --ok: {d["green"]}; --err: {d["red"]}; --warn: {d["yellow"]};
  --btn: var(--accent); --on-btn: var(--bg); color-scheme: dark;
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
# tinted box over the target of each draft. The marks lie in a layer over the window that takes no
# clicks, so nothing of the page under it is changed. The shell draws them for a doc, and the bridge
# for a framed page.
_MARKS = """
.av-marks { position: fixed; inset: 0; overflow: hidden; pointer-events: none; z-index: 2147483646; }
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

# The ink of labels, times and a line of status: the palette's dim is 4.1:1 on the panel in light,
# and 5:1 mixed with the text.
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
.av-button:hover:not(:disabled) {{ filter: brightness(.94); }}
/* Pending: the page sets aria-busy="true", says so in words, as the label ("Sending…") and in its status line,
   which a screen reader reads out, and takes no press until it is over. Not disabled, so the keyboard's focus stays. */
.av-button[aria-busy="true"] {{ cursor: progress; }}
/* A field keeps one look under the pointer: the text cursor says it takes typing. */
.av-field {{ box-sizing: border-box; padding: var(--space-1) var(--space-2); background: var(--bg); color: var(--fg);
  border: 1px solid var(--s0); border-radius: var(--radius-2);
  font: inherit; font-size: var(--type-body); line-height: var(--line-body); }}
.av-button:focus-visible, .av-field:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
.av-button:disabled, .av-field:disabled {{ opacity: .6; cursor: default; }}
/* A line of status: role="status" for progress and what went right, role="alert" for a refusal, which is
   data-state="error" and says in words what to do next: the red border is never its only sign. */
.av-status {{ margin: 0; padding: var(--space-2); border: 1px solid var(--s0); border-radius: var(--radius-2);
  color: {_QUIET_INK}; font-size: var(--type-small); line-height: var(--line-body); overflow-wrap: anywhere; }}
.av-status[data-state="error"] {{ border-color: var(--err); color: var(--fg); }}
@media (pointer: coarse) {{
  .av-button {{ min-height: 2.75rem; }}
}}
{_MARKS}
.av-body {{ background: var(--bg); color: var(--fg); font: 16px/1.6 -apple-system, sans-serif;
  margin: 0; display: flex; }}
/* The frame an HTML page runs in fills what the panel leaves. A page that sets no background shows the
   frame's own, so that is the browser's page colour, as it was when the page was the top window. */
.av-frame {{ flex: 1; min-width: 0; height: 100vh; border: 0; background: Canvas; }}
/* Doc rules: sizes and spacing as in GitHub's rendered markdown, colours from the palette. */
.av-doc {{ box-sizing: border-box; max-width: 980px; margin: 0 auto; padding: 45px 45px 6rem; flex: 1; min-width: 0;
  line-height: 1.5; overflow-wrap: break-word; }}
.av-doc > :first-child {{ margin-top: 0; }}
.av-doc :is(h1, h2, h3, h4, h5, h6) {{ margin: 24px 0 16px; font-weight: 600; line-height: 1.25; }}
.av-doc h1 {{ font-size: 2em; }}
.av-doc h2 {{ font-size: 1.5em; }}
.av-doc h3 {{ font-size: 1.25em; }}
.av-doc h4 {{ font-size: 1em; }}
.av-doc h5 {{ font-size: .875em; }}
.av-doc h6 {{ font-size: .85em; }}
.av-doc :is(h1, h2) {{ padding-bottom: .3em; border-bottom: 1px solid var(--s1); }}
.av-doc :is(p, ul, ol, table, pre) {{ margin-top: 0; margin-bottom: 16px; }}
.av-doc :is(ul, ol) {{ padding-left: 2em; }}
.av-doc :is(ul, ol) :is(ul, ol) {{ margin-bottom: 0; }}
.av-doc li + li {{ margin-top: .25em; }}
.av-doc li > p {{ margin-top: 16px; }}
.av-doc li:has(> input[type="checkbox"]) {{ list-style: none; }}
.av-doc li > input[type="checkbox"] {{ appearance: none; width: 1em; height: 1em; margin: 0 .2em .25em -1.4em;
  vertical-align: middle; border: 1px solid var(--dim); border-radius: 3px; }}
/* The browser's own checkbox is not in palette colours, so the box is drawn here.
   A ticked one is filled, and the tick is a hole cut in the fill. */
.av-doc li > input[type="checkbox"]:checked {{ background: var(--accent); border-color: var(--accent);
  clip-path: polygon(evenodd, 0 0, 100% 0, 100% 100%, 0 100%, 0 0,
    20% 52%, 42% 74%, 82% 26%, 72% 18%, 42% 54%, 30% 42%, 20% 52%); }}
/* In a loose list cmark-gfm puts the box before the item's paragraph, not inside it. */
.av-doc li > input[type="checkbox"] + p {{ display: inline; }}
.av-doc pre {{ background: var(--bg2); padding: 16px; border-radius: 6px; overflow: auto; line-height: 1.45; }}
.av-doc code {{ font-family: ui-monospace, monospace; font-size: 85%; }}
.av-doc :not(pre) > code {{ background: var(--s0); padding: .2em .4em; border-radius: 6px; }}
.av-doc blockquote {{ margin: 0 0 16px; padding: 0 1em; border-left: .25em solid var(--s1); color: var(--dim); }}
.av-doc blockquote > :last-child {{ margin-bottom: 0; }}
.av-doc img {{ max-width: 100%; }}
.av-doc table {{ display: block; width: max-content; max-width: 100%; overflow: auto; border-collapse: collapse; }}
.av-doc th, .av-doc td {{ border: 1px solid var(--s1); padding: 6px 13px; }}
.av-doc th {{ font-weight: 600; }}
.av-doc tr:nth-child(2n) {{ background: var(--bg2); }}
.av-doc a {{ color: var(--accent); }}
.av-doc .footnotes {{ font-size: 12px; border-top: 1px solid var(--s1); }}
.av-doc .footnotes ol {{ padding-left: 16px; }}
#av-panel, #av-comment {{ --ink2: {_QUIET_INK};
  --ghost: color-mix(in srgb, var(--s0) 55%, transparent); }}
/* The width is the user's, set by dragging the panel's edge. The limits that leave panel and page
   each usable are here alone: the client sets the variable and reads the result. */
#av-panel {{ width: clamp(240px, var(--av-panel-width, 320px), calc(100vw - 200px)); flex: none;
  background: var(--bg2); border-left: 1px solid var(--s0); font-size: 13px; line-height: 1.5;
  display: flex; flex-direction: column; height: 100vh; position: sticky; top: 0; }}
/* The panel's edge, wider than the line it shows so a pointer can take hold of it. The line is
   drawn over the panel's border while the edge is pointed at, dragged, or has the keyboard. */
#av-size {{ position: absolute; top: 0; bottom: 0; left: -4px; width: 7px; cursor: col-resize; touch-action: none; }}
#av-size:is(:hover, :focus-visible, .av-held) {{ outline: 0;
  background: linear-gradient(to right, transparent 3px, var(--accent) 3px 5px, transparent 5px); }}
#av-panel.av-hidden {{ display: none; }}
/* Folded, the panel is a rail that holds the fold button alone: the page gets the width. */
:root[data-av-panel="folded"] #av-panel {{ width: auto; }}
:root[data-av-panel="folded"] #av-panel > :not(#av-head),
:root[data-av-panel="folded"] #av-head > :not(#av-fold) {{ display: none; }}
:root[data-av-panel="folded"] #av-head {{ border-bottom: 0; }}
/* The panel's first row: fold button, theme toggle, the session's state, Comment toggle. */
#av-head {{ display: flex; align-items: center; gap: 2px; padding: 6px 8px; border-bottom: 1px solid var(--s0); }}
#av-fold, #av-theme {{ display: grid; place-items: center; flex: none; width: 28px; height: 28px; padding: 0;
  background: none; color: var(--ink2); border: 0; border-radius: 8px; cursor: pointer; }}
#av-fold:hover, #av-theme:hover {{ background: var(--ghost); color: var(--fg); }}
/* A dot on the fold button: the agent answered while the panel was folded. */
#av-fold {{ position: relative; }}
#av-fold.av-unread::after {{ content: ""; position: absolute; top: 3px; right: 3px; width: 7px; height: 7px;
  border-radius: 50%; background: var(--accent); }}
#av-fold svg, #av-theme svg {{ width: 16px; height: 16px; }}
/* The mark is where a press leads: a sun while the page is dark, a moon while it is light. */
#av-theme .av-moon, :root[data-av-shown="light"] #av-theme .av-sun {{ display: none; }}
:root[data-av-shown="light"] #av-theme .av-moon {{ display: block; }}
/* Connected is a dot before the words: the palette's green is under 3:1 as text
   on the panel in light. */
#av-status {{ flex: 1; min-width: 0; padding: 0 6px; font-size: 12px; line-height: 1.35; color: var(--ink2); }}
#av-status.av-on::before {{ content: ""; display: inline-block; width: 6px; height: 6px; margin-right: 6px;
  border-radius: 50%; background: var(--ok); vertical-align: 1px; }}
/* One shape for every button with words that is not the shared one yet (.av-button, which Send is):
   outlined, and filled for the one that sends, adds or confirms. */
:is(#av-comment, #av-drafts, #av-merge, #av-start-task, #av-cancel-task, #av-reply-task, #av-new-task, #av-passkey) button, #av-pick {{ flex: none; height: 28px; padding: 0 10px;
  background: var(--bg); color: var(--fg); border: 1px solid var(--s0); border-radius: 8px; cursor: pointer;
  font: inherit; font-size: 12px; font-weight: 500; line-height: 1; white-space: nowrap; }}
#av-comment .av-add, #av-drafts .av-send-all, :is(#av-merge, #av-start-task, #av-cancel-task, #av-reply-task, #av-new-task, #av-passkey) .av-confirm {{
  background: var(--btn);
  border-color: var(--btn); color: var(--on-btn); }}
/* Filled while a click on the page points at an element, outlined while clicks are the page's own. */
#av-pick[aria-pressed="true"] {{ background: var(--btn); border-color: var(--btn); color: var(--on-btn); }}
:is(#av-comment, #av-drafts, #av-merge, #av-start-task, #av-cancel-task, #av-reply-task, #av-new-task, #av-passkey) button:hover:not(:disabled), #av-pick:hover {{ filter: brightness(.94); }}
:is(#av-panel, #av-comment) button:not(.av-button):disabled {{ opacity: .6; cursor: default; }}
#av-unavailable {{ margin: 0; padding: 8px 12px; font-size: 12px; color: var(--ink2); border-bottom: 1px solid var(--s0); }}
#av-entries {{ flex: 1; overflow-y: auto; padding: 12px; }}
.av-e {{ font-size: 13px; overflow-wrap: anywhere; }}
.av-e + .av-e {{ margin-top: 14px; }}
.av-e .av-meta {{ display: flex; flex-wrap: wrap; align-items: center; gap: 2px 6px; margin-bottom: 2px;
  color: var(--ink2); font-size: 12px; }}
.av-e.av-phase .av-text {{ white-space: pre-wrap; }}
.av-e .av-sel {{ margin: 4px 0; padding: 4px 8px; background: var(--ghost); border-radius: 6px;
  font-size: 12px; }}
/* A request's state is its word; the colour is a dot beside it, never the text's. */
.av-e .av-tag {{ display: inline-flex; align-items: center; gap: 4px; padding: 0 6px; border: 1px solid var(--s0);
  border-radius: 999px; color: var(--ink2); font-size: 11px; line-height: 1.5; }}
.av-e .av-tag:empty {{ display: none; }}
.av-e .av-tag::before {{ content: ""; width: 6px; height: 6px; border-radius: 50%; background: var(--dot, var(--ink2)); }}
.av-e .av-tag.av-working {{ --dot: var(--accent); }}
.av-e .av-tag.av-done {{ --dot: var(--ok); }}
.av-e .av-tag.av-error, .av-e .av-tag.av-interrupted {{ --dot: var(--err); }}
.av-e .av-tag.av-needs-reply {{ --dot: var(--hi); }}
#av-form {{ display: flex; align-items: flex-end; gap: 6px; padding: 8px; border-top: 1px solid var(--s0); }}
#av-comment textarea, #av-reply-task textarea, #av-new-task :is(input, textarea) {{ box-sizing: border-box; background: var(--bg); color: var(--fg);
  border: 1px solid var(--s0); border-radius: 8px; padding: 6px 8px; font: inherit; font-size: 13px; line-height: 1.4; }}
/* Send and its field are the shared button and field: the form says where they sit, and no more. */
#av-input {{ flex: 1; min-width: 0; resize: none; }}
/* Lifted by its shadow in light and by a lighter ground in dark, where a shadow does not show. */
#av-comment {{ position: fixed; z-index: 2147483647; display: none; width: 280px; padding: 8px;
  background: var(--s0); background: light-dark(var(--bg), var(--s0)); color: var(--fg); border-radius: 10px;
  box-shadow: 0 8px 24px rgba(0,0,0,.22); font-size: 13px; line-height: 1.5; }}
/* What the comment is about, on one line and cut where the box ends: a long passage leaves the box
   its size, and the buttons in the window. */
#av-comment .av-about {{ margin-bottom: 6px; color: var(--ink2); font-size: 12px; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; }}
#av-comment textarea {{ width: 100%; }}
#av-comment .av-row {{ display: flex; gap: 6px; margin-top: 8px; justify-content: flex-end; }}
/* Only the list scrolls: the line for what went wrong and Send stay in view below it, however long it is. */
#av-drafts {{ border-top: 1px solid var(--s0); padding: 10px 12px; max-height: 40vh;
  display: flex; flex-direction: column; }}
#av-drafts[hidden] {{ display: none; }}
#av-drafts h2, :is(#av-merge, #av-start-task, #av-cancel-task, #av-reply-task, #av-new-task, #av-passkey) h2 {{ margin: 0 0 6px; font-size: 12px; font-weight: 600; }}
#av-drafts ul {{ list-style: none; margin: 0; padding: 0; overflow-y: auto; }}
#av-drafts li {{ display: flex; gap: 8px; align-items: flex-start; padding: 6px 0;
  border-bottom: 1px solid var(--s0); }}
#av-drafts li > div {{ flex: 1; min-width: 0; overflow-wrap: anywhere; }}
#av-drafts .av-quote {{ color: var(--ink2); font-size: 12px; }}
#av-drafts .av-drop {{ height: 24px; padding: 0 8px; }}
#av-drafts .av-send-all {{ width: 100%; margin-top: 8px; }}
/* The one pull request a press on a board's Merge is about, and the Confirm that merges it; the same
   shape for the harness a Start picks, for what a Cancel will do, for the text a Reply sends and for the
   title, details and harness of a New task. */
:is(#av-merge, #av-start-task, #av-cancel-task, #av-reply-task, #av-new-task, #av-passkey) {{ border-top: 1px solid var(--s0); padding: 10px 12px; }}
#av-merge[hidden], #av-start-task[hidden], #av-cancel-task[hidden], #av-reply-task[hidden], #av-new-task[hidden], #av-passkey[hidden] {{ display: none; }}
:is(#av-merge, #av-start-task, #av-cancel-task, #av-reply-task, #av-new-task) [hidden] {{ display: none; }}
:is(#av-start-task, #av-new-task) select {{ width: 100%; height: 28px; font: inherit; font-size: 12px; color: var(--fg);
  background: var(--bg); border: 1px solid var(--s0); border-radius: 8px; }}
#av-reply-task textarea, #av-new-task :is(input, textarea) {{ width: 100%; }}
:is(#av-reply-task, #av-new-task) textarea {{ resize: vertical; }}
#av-new-task label {{ display: block; margin: 6px 0 2px; color: var(--ink2); }}
#av-cancel-task ul {{ margin: 0; padding-left: 18px; }}
#av-cancel-task li {{ overflow-wrap: anywhere; }}
#av-passkey p {{ margin: 0; overflow-wrap: anywhere; }}
:is(#av-start-task, #av-cancel-task, #av-reply-task, #av-new-task, #av-passkey) .av-said {{ margin: 8px 0 0; overflow-wrap: anywhere; }}
:is(#av-start-task, #av-cancel-task, #av-reply-task, #av-new-task, #av-passkey) .av-row {{ display: flex; gap: 6px; margin-top: 8px; justify-content: flex-start; }}
#av-merge dl {{ display: grid; grid-template-columns: max-content 1fr; gap: 4px 12px; margin: 0; }}
#av-merge dt {{ color: var(--ink2); }}
#av-merge dd {{ margin: 0; min-width: 0; overflow-wrap: anywhere; }}
#av-merge .av-merge-said {{ margin: 8px 0 0; overflow-wrap: anywhere; }}
/* From the left, so Cancel, which reads Close once a merge is answered, stays where it is when Confirm
   comes and goes beside it: a click meant for Close never lands on a Confirm for another pull. */
#av-merge .av-row {{ display: flex; gap: 6px; margin-top: 8px; justify-content: flex-start; }}
/* The line for what went wrong and, below it, the one for what went right (Copied.) are the shared
   line of status (.av-status), the first in its error state: here is only where they sit. */
#av-failed, #av-note {{ margin: var(--space-2) var(--space-3); }}
:is(#av-panel, #av-comment) :is(button, textarea, input, select):not(.av-button, .av-field):focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
@media (pointer: coarse) {{
  :is(#av-panel, #av-comment) button:not(.av-button) {{ min-height: 44px; }}
  #av-fold, #av-theme {{ min-width: 44px; }}
}}
"""


_PANEL_HTML = """
<aside id="av-panel"{hidden}>
  <div id="av-size" role="separator" aria-orientation="vertical" aria-label="Panel width" tabindex="0"></div>
  <div id="av-head">
    <button id="av-fold" type="button" aria-expanded="true" aria-label="Hide the panel" title="Hide or show the panel">
      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><rect x="1.75" y="2.75" width="12.5" height="10.5" rx="1.5"/><path d="M10 2.75v10.5"/></svg>
    </button>
    <button id="av-theme" type="button" aria-label="Switch theme" title="Switch between light and dark">
      <svg class="av-sun" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="8" r="2.8"/><path d="M8 1.5v1.6M8 12.9v1.6M1.5 8h1.6M12.9 8h1.6M3.4 3.4l1.1 1.1M11.5 11.5l1.1 1.1M3.4 12.6l1.1-1.1M11.5 4.5l1.1-1.1"/></svg>
      <svg class="av-moon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><path d="M13.5 9.6A5.8 5.8 0 0 1 6.4 2.5a5.8 5.8 0 1 0 7.1 7.1z"/></svg>
    </button>
    <div id="av-status">connecting…</div>
    <button id="av-pick" type="button" aria-pressed="false" title="Point at an element to comment on (c)">Comment</button>
  </div>
  <p id="av-unavailable" role="status" hidden>Comments are unavailable on this page.</p>
  <div id="av-entries"></div>
  <section id="av-drafts" hidden>
    <h2>Drafted comments</h2>
    <ul></ul>
    <button class="av-send-all" type="button">Send comments</button>
  </section>
  <section id="av-merge" aria-labelledby="av-merge-title" hidden>
    <h2 id="av-merge-title">Merge pull request</h2>
    <dl>
      <dt>Repo</dt><dd data-pull="repo"></dd>
      <dt>Base</dt><dd data-pull="base"></dd>
      <dt>Number</dt><dd data-pull="number"></dd>
      <dt>Title</dt><dd data-pull="title"></dd>
      <dt>State</dt><dd data-pull="state"></dd>
    </dl>
    <p class="av-merge-said" role="status"></p>
    <div class="av-row">
      <button class="av-cancel" type="button">Cancel</button>
      <button class="av-confirm" type="button" hidden>Confirm merge</button>
    </div>
  </section>
  <section id="av-passkey" aria-labelledby="av-passkey-title" hidden>
    <h2 id="av-passkey-title">Register a passkey</h2>
    <p>A merge needs your passkey (Touch ID, Windows Hello or your phone), so no agent can merge for you.
      Register one once in this browser: a small window opens on localhost for it.</p>
    <p class="av-said" role="status"></p>
    <div class="av-row">
      <button class="av-close" type="button">Close</button>
      <button class="av-confirm" type="button">Register a passkey</button>
    </div>
  </section>
  <section id="av-start-task" aria-labelledby="av-start-title" hidden>
    <h2 id="av-start-title">Start task</h2>
    <label for="av-harness">Agent</label>
    <select id="av-harness"></select>
    <p class="av-said" role="status"></p>
    <div class="av-row">
      <button class="av-close" type="button">Close</button>
      <button class="av-confirm" type="button" hidden>Start</button>
    </div>
  </section>
  <section id="av-cancel-task" aria-labelledby="av-cancel-title" hidden>
    <h2 id="av-cancel-title">Cancel task</h2>
    <ul class="av-plan"></ul>
    <p class="av-said" role="status"></p>
    <div class="av-row">
      <button class="av-close" type="button">Close</button>
      <button class="av-confirm" type="button" hidden>Confirm cancel</button>
    </div>
  </section>
  <section id="av-reply-task" aria-labelledby="av-reply-title" hidden>
    <h2 id="av-reply-title">Reply to the task's agent</h2>
    <textarea rows="3" aria-labelledby="av-reply-title" placeholder="Your message to the agent…"></textarea>
    <p class="av-said" role="status"></p>
    <div class="av-row">
      <button class="av-close" type="button">Close</button>
      <button class="av-confirm" type="button">Send</button>
    </div>
  </section>
  <section id="av-new-task" aria-labelledby="av-new-title" hidden>
    <h2 id="av-new-title">New task</h2>
    <label for="av-new-name">Title</label>
    <input id="av-new-name" type="text" autocomplete="off">
    <label for="av-new-details">Details</label>
    <textarea id="av-new-details" rows="4" placeholder="What the agent should do, and how to tell it is done…"></textarea>
    <label for="av-new-harness">Agent</label>
    <select id="av-new-harness"></select>
    <p class="av-said" role="status"></p>
    <div class="av-row">
      <button class="av-close" type="button">Close</button>
      <button class="av-confirm" type="button">Create</button>
    </div>
  </section>
  <p id="av-failed" class="av-status" data-state="error" role="alert" hidden></p>
  <p id="av-note" class="av-status" role="status" hidden></p>
  <form id="av-form" onsubmit="return false">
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


def _client(signed_id: str, steps: dict | None = None) -> str:
    """The script tag for the client. A module, so it runs once the panel is parsed and
    can read the URL it was loaded from. The tag also carries what the client must know about
    requests, which only the kinds registry defines: the caps, the panel's labels, and the
    arguments that sum up what a request points at.
    A board's page carries `steps` too: the verbs the server runs on a press and the caps of a press,
    as act/__init__.py defines them and the server hands them over."""
    src = f"/p/{urllib.parse.quote(signed_id, safe='')}/client/shell.js"
    carried = {"limits": kinds.LIMITS, "labels": kinds.LABELS, "summaries": kinds.SUMMARIES}
    data = escape(json.dumps(carried | ({"steps": steps} if steps else {})))
    return f'<script type="module" src="{src}" data-av-kinds="{data}"></script>'


# What the frame of an HTML page may do: all a page could do as the top window, but navigate that window.
# No allow-top-navigation, so a page cannot put itself where the shell is. A popup a page opens keeps
# the frame's flags without allow-popups-to-escape-sandbox, so a shell a modified click opens is a
# second sandbox in its tab; with it the popup is a plain tab, which a board's pull-request link to an
# outside address means too.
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
"""
# What the thoughts' region says on a riddle note's page when no client is built to draw them.
_NOT_BUILT = "The riddle layout is not built: run dt up av-runtime."


def _built(signed_id: str, client: dict) -> str:
    """The tags that load the built client's layout: a stylesheet link for each name under `css` of its entry
    in the build's manifest, and one module script for its `file`, each under the page's /web/
    (routes/riddle_web.py). The page id is quoted as the shell's own tag quotes it. A name is quoted with its
    slashes kept: a built file loads the ones beside it by addresses relative to its own."""
    web = f"/p/{urllib.parse.quote(signed_id, safe='')}/web/"
    links = "".join(f'<link rel="stylesheet" href="{web}{urllib.parse.quote(name)}">\n' for name in client.get("css", []))
    return f'{links}<script type="module" src="{web}{urllib.parse.quote(client["file"])}"></script>\n'


def _shell(
    title: str, subject_html: str, signed_id: str, chat: bool, steps: dict | None = None, theme: str = "",
    riddle: str | None = None,
) -> str:
    """The shell page around what it shows. The title is a file's name or an app's URL: text, never markup.
    Every page opens with the Comment toggle off: reading, selecting to copy and clicking are the
    page's own until `c` or the toggle says a comment is meant.
    `theme` is the choice the server holds for every page, light or dark, or "" for none. It is on the
    root, where the palette reads it (colour_variables), so the page is in it from its first paint and
    the client finds it there.
    `riddle` is given for a riddle note's page alone: the tags of the layout's built client, "" with none
    built. They are in the head: the layout's styles are there at the first paint, and its module runs
    ahead of the shell's client, so it listens before that opens the page's event stream."""
    panel = _PANEL_HTML.format(hidden="" if chat else ' class="av-hidden"')
    root = f'<html data-av-theme="{escape(theme)}">\n' if theme else ""
    style, tags, body = (_css(), "", "av-body") if riddle is None else (_css() + _RIDDLE_CSS, riddle, "av-body av-riddle")
    return f"""<!doctype html>
{root}<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>{style}</style>
{tags}<body class="{body}">
{subject_html}
{panel}
{_client(signed_id, steps)}
"""


def doc_page(
    title: str, body_html: str, signed_id: str, chat: bool = True, theme: str = "", riddle: bool = False,
    client: dict | None = None,
) -> str:
    """The shell of a markdown doc, with the doc's rendered text in it and the layer its marks are drawn in.

    `riddle` says the doc is a riddle note, whose page has the layout's frame: five empty regions around the
    note, for the setup bar, the thoughts, the marks of their passages, the menu and the message bar. The
    shell's client rewrites the note's own region on every `doc` event, so nothing of the layout is in it.
    `client` is the layout's entry of the build's manifest, which names the files that draw into the
    regions, or None when no client is built: the thoughts' region then says so, and the note still reads."""
    subject = f'<main class="av-doc">{body_html}</main><div class="av-marks"></div>'
    if not riddle:
        return _shell(title, subject, signed_id, chat, theme=theme)
    frame = f"""<header id="rd-setup" aria-label="Setup"></header>
{subject}
<aside id="rd-margin" aria-label="Thoughts">{"" if client else _NOT_BUILT}</aside>
<div id="rd-marks" aria-hidden="true"></div>
<div id="rd-menu"></div>
<footer id="rd-bar" aria-label="Message"></footer>"""
    return _shell(title, frame, signed_id, chat, theme=theme, riddle=_built(signed_id, client) if client else "")


def framed_page(
    title: str, address: str, signed_id: str, chat: bool = True, app: bool = False, steps: dict | None = None, theme: str = ""
) -> str:
    """The shell of an HTML page or an app, with it in one frame. `address` is the page on the content port.
    It is in data-src, not src: the client starts the load once it listens, so it misses nothing the
    frame says. No referrer goes with the load: the shell's address holds the signed id.
    An app's frame says it holds an app, whose comments keep the route they were made on. A board's says
    it holds a board: the one page whose buttons run a step or open the panel's merge. The server decides which page
    that is, and gives `steps` for it and no other: what act/__init__.py tells a board's client."""
    frame = (
        f'<iframe class="av-frame" title="{escape(title)}" sandbox="{_SANDBOX}" referrerpolicy="no-referrer" '
        f'data-src="{escape(address)}"{" data-app" if app else ""}{" data-board" if steps else ""}></iframe>'
    )
    return _shell(title, frame, signed_id, chat, steps, theme)


# The passkey window's script: it runs the WebAuthn ceremony its challenge is for, once on load and again on
# the button, and posts the browser's answer to the address it is at. A browser that cannot use a passkey
# here posts why, so the board's panel says it instead of waiting the challenge out; a cancelled prompt
# posts nothing and can be tried again while the challenge is good.
_PASSKEY_JS = """
const { purpose, options } = JSON.parse(document.body.dataset.avPasskey);
const said = document.querySelector("#said");
const go = document.querySelector("#go");
const b64 = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\\+/g, "-").replace(/\\//g, "_").replace(/=+$/, "");
const unb64 = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const ids = (list) => list.map((c) => ({ ...c, id: unb64(c.id) }));
const asserted = async (o) => {
  const c = await navigator.credentials.get({ publicKey: { ...o, challenge: unb64(o.challenge), allowCredentials: ids(o.allowCredentials) } });
  const r = c.response;
  return { id: b64(c.rawId), clientDataJSON: b64(r.clientDataJSON), authenticatorData: b64(r.authenticatorData),
    signature: b64(r.signature), userHandle: r.userHandle ? b64(r.userHandle) : null };
};
const created = async (o) => {
  const c = await navigator.credentials.create({ publicKey: { ...o, challenge: unb64(o.challenge),
    user: { ...o.user, id: unb64(o.user.id) }, excludeCredentials: ids(o.excludeCredentials) } });
  const r = c.response;
  return { id: b64(c.rawId), clientDataJSON: b64(r.clientDataJSON), authenticatorData: b64(r.getAuthenticatorData()),
    publicKey: b64(r.getPublicKey()), publicKeyAlgorithm: r.getPublicKeyAlgorithm() };
};
const answer = async (body) => {
  const r = await fetch(location.pathname, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error((await r.text()).trim() || `the server answered ${r.status}`);
};
const run = async () => {
  go.disabled = true;
  said.textContent = "Waiting for your passkey…";
  let made;
  try {
    made = purpose === "register"
      ? { assertion: options.enrol ? await asserted(options.enrol) : null, credential: await created(options.publicKey) }
      : await asserted(options);
  } catch (e) {
    if (e.name === "NotAllowedError" || e.name === "AbortError") {
      said.textContent = "No passkey was used. Try again, or close this window.";
      go.disabled = false;
      return;
    }
    made = { error: `${e.name}: ${e.message}` };
  }
  try {
    await answer(made);
    said.textContent = made.error ? `This browser cannot use a passkey here (${made.error}).` : "Done: the board says what came of it.";
    if (!made.error) setTimeout(() => window.close(), 1500);
  } catch (e) {
    said.textContent = `The answer was not taken: ${e.message}`;
  }
};
go.addEventListener("click", run);
run();
"""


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
body {{ background: var(--bg); color: var(--fg); font: 14px/1.5 -apple-system, sans-serif; margin: 24px; }}
h1 {{ font-size: 16px; font-weight: 600; margin: 0 0 12px; overflow-wrap: anywhere; }}
button {{ height: 28px; padding: 0 12px; border: 0; border-radius: 8px; background: var(--btn); color: var(--on-btn, var(--bg)); font: inherit; }}
</style>
<body data-av-passkey="{data}">
<h1>{escape(what)}</h1>
<p id="said" role="status"></p>
<button id="go" type="button">Use passkey</button>
<script type="module">{_PASSKEY_JS}</script>
"""
