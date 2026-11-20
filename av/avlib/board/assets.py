"""What a board page inlines, so the page is one file that needs nothing beside it: the stylesheet
(`_CSS`), the page's script (`_JS`, av/client/board.js as read at import), and the script that words
a time as "3h ago" (`_ago_js`). It imports no other board module.
"""

from __future__ import annotations

from pathlib import Path

from avlib import sweep

# Words each `_ago` time as "3h ago". Its own script: the board and the hub both run it. QUIET_SECONDS and QUIET_DAYS are
# `sweep.STALE`, filled in by `_ago_js`: the mark and the sweep's release have one threshold.
_AGO_JS = r"""
const UNITS = [["d", 86400], ["h", 3600], ["m", 60]];
const ago = () => {
  for (const t of document.querySelectorAll("time.ago")) {
    const s = (Date.now() - Date.parse(t.dateTime)) / 1000;
    const [unit, size] = UNITS.find(([, size]) => s >= size) ?? ["m", 60];
    t.textContent = s < 60 ? "just now" : Math.floor(s / size) + unit + " ago";
    t.title = new Date(t.dateTime).toLocaleString();
    // Held, and not moved for as long as the sweep waits: the next refresh releases the claim.
    const stale = t.hasAttribute("data-running") && s >= QUIET_SECONDS;
    // The mark before the time, which says so in words too.
    if (t.previousElementSibling?.classList.contains("orch-stale")) t.previousElementSibling.hidden = !stale;
    if (stale) t.title += " · held, no update in QUIET_DAYS days or more";
  }
};
"""


def _ago_js() -> str:
    quiet = sweep.STALE
    return _AGO_JS.replace("QUIET_SECONDS", str(int(quiet.total_seconds()))).replace("QUIET_DAYS", str(quiet.days))


# Inlined at render: the page is one file that needs nothing beside it.
_JS = (Path(__file__).resolve().parents[2] / "client" / "board.js").read_text()

# The board's layout: tabs of views, a list of tasks or their dependency graph on a dotted canvas, and
# a side panel of the chosen task. Every colour is a palette variable or a mix of two; the shapes are
# the shell panel's (pages.py): one button shape, filled for the one action that matters.
_CSS = """
:root {
  --base: var(--bg2); --surface: var(--bg); --canvas: color-mix(in srgb, var(--bg) 55%, var(--bg2));
  --node: var(--bg); --hover: color-mix(in srgb, var(--s0) 45%, transparent);
  --selected: color-mix(in srgb, var(--s0) 75%, var(--bg));
  --line: var(--s0); --line-strong: var(--s1); --ink: var(--fg);
  /* The palette's dim is under 4.5:1 on the surface in light; mixed with the text it is 5:1. */
  --muted-ink: color-mix(in srgb, var(--dim) 55%, var(--fg));
  --edge: color-mix(in srgb, var(--dim) 70%, var(--bg)); --dot-grid: var(--s0);
  --done: color-mix(in srgb, var(--ok) 72%, var(--fg)); --running: color-mix(in srgb, var(--accent) 78%, var(--fg));
  --blocked: color-mix(in srgb, var(--err) 76%, var(--fg)); --stale: color-mix(in srgb, var(--warn) 60%, var(--fg));
  /* Ready is the text's own colour: most open tasks are ready, so the marks that stand out are the others. */
  --ready: var(--fg); --queued: var(--muted-ink);
  --mono-font: ui-monospace, "SF Mono", Menlo, monospace; --radius: 10px; --control: 8px; --panel-padding: 16px;
}
*, *::before, *::after { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; background: var(--base); color: var(--ink); font: 400 14px/1.45 system-ui, -apple-system, sans-serif; }
h1, h2, h3, p, ul, dl, dd { margin: 0; }
h1, h2, h3 { font-weight: 600; }
h1 { font-size: 18px; line-height: 1.3; letter-spacing: -.01em; }
a, button, summary { font: inherit; color: inherit; }
button, summary { cursor: pointer; }
:is(a, button, summary):focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
code, kbd, .orch-mono { font: 500 12px/1.4 var(--mono-font); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
kbd { display: inline-grid; place-items: center; min-width: 20px; height: 20px; padding: 0 4px; border-radius: 4px;
  background: var(--hover); color: var(--muted-ink); }
.orch-muted { color: var(--muted-ink); }
.orch-small { font-size: 12px; }
.orch-icon { flex: none; width: 16px; height: 16px; }
.orch-sr { position: absolute; width: 1px; height: 1px; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.orch-main { max-width: 1400px; margin: 0 auto; padding: 20px 20px 32px; }
.orch-mast { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 32px; margin-bottom: 8px; }
.orch-tools { display: flex; align-items: center; gap: 4px; }
/* List or graph: the pressed one is the lighter of the two. */
.orch-display { display: inline-flex; padding: 3px; border-radius: var(--control); background: var(--hover); }
.orch-display button { height: 26px; padding: 0 10px; border: 0; border-radius: 6px; background: transparent;
  color: var(--muted-ink); font-size: 13px; font-weight: 500; }
.orch-display button[aria-pressed="true"] { background: var(--surface); color: var(--ink); }
.orch-nav { display: flex; align-items: stretch; gap: 0 16px; margin: 0 0 12px; overflow-x: auto;
  scrollbar-width: none; box-shadow: inset 0 -1px var(--line); }
.orch-run { display: inline-flex; flex: none; align-items: center; gap: 6px; min-height: 36px; padding: 0 4px;
  text-decoration: none; color: var(--muted-ink); border-bottom: 2px solid transparent; white-space: nowrap; font-weight: 500; }
.orch-run code { color: var(--muted-ink); }
.orch-run-title { max-width: 24ch; overflow: hidden; text-overflow: ellipsis; }
.orch-count { color: var(--muted-ink); font-weight: 400; }
.orch-run:hover { color: var(--ink); }
.orch-run[aria-current="page"] { border-bottom-color: var(--ink); color: var(--ink); }
/* A month page: the way back to the board stays in sight while the months scroll. */
.orch-months { display: flex; gap: 16px; margin: 0 0 12px; box-shadow: inset 0 -1px var(--line); }
.orch-months .orch-nav { flex: 1; min-width: 0; margin: 0; box-shadow: none; }
.orch-layout { display: grid; grid-template-columns: minmax(0, 1fr) clamp(300px, 34%, 420px); align-items: start; gap: 16px; }
.orch-stack, .orch-view { min-width: 0; }
.orch-panel, .orch-detail { min-width: 0; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }
.orch-rows { display: grid; gap: 1px; list-style: none; padding: 6px; }
.orch-row { display: flex; align-items: center; gap: 8px; min-width: 0; border-radius: var(--control); }
.orch-row:hover { background: var(--hover); }
.orch-row.orch-current { background: var(--selected); }
.orch-row-task { display: flex; flex: 1; align-items: flex-start; gap: 8px; min-width: 0;
  padding: 8px 10px 8px calc(10px + var(--indent, 0) * 24px); background: transparent; border: 0;
  border-radius: inherit; text-align: left; line-height: 20px; }
.orch-row-task:focus-visible { outline-offset: -2px; }
.orch-row-task .orch-badge { margin-left: auto; }
.orch-row-task code { flex: none; min-width: var(--id-w, 3ch); color: var(--muted-ink); line-height: 20px; white-space: nowrap; }
.orch-row-title { min-width: 0; overflow-wrap: anywhere; }
.orch-current .orch-row-title { font-weight: 500; }
.orch-row > .orch-copy { flex: none; margin-right: 6px; }
.orch-side-note { display: inline-flex; flex: none; align-items: center; gap: 4px; margin-right: 10px;
  color: var(--muted-ink); font-size: 12px; white-space: nowrap; }
/* A finding: its task, what is wrong under it, and the fix at the row's end. */
.orch-finding > div { flex: 1; min-width: 0; }
.orch-what { padding: 0 10px 8px calc(42px + var(--id-w, 3ch)); color: var(--muted-ink); font-size: 12px; overflow-wrap: anywhere; }
.orch-finding .orch-row-task { padding-bottom: 2px; }
.orch-finding .orch-what:first-child { padding-top: 8px; padding-left: 10px; }
.orch-empty { padding: 14px var(--panel-padding) 16px; }
.orch-more { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
/* One shape for every button with words: outlined, and filled for the one action that matters. */
.orch-copy { display: inline-flex; align-items: center; justify-content: center; gap: 6px; height: 28px; padding: 0 10px;
  border: 1px solid var(--line); border-radius: var(--control); background: var(--surface); color: var(--ink);
  font-size: 12px; font-weight: 500; line-height: 1; white-space: nowrap; text-decoration: none; list-style: none; }
.orch-copy::-webkit-details-marker { display: none; }
.orch-copy:hover { background: var(--hover); }
.orch-copy:disabled { opacity: .6; cursor: default; }
/* The filled button: the one action of a row or a task that moves it on. */
.orch-copy.orch-primary { background: var(--btn); border-color: var(--btn); color: var(--on-btn); font-weight: 600; }
.orch-copy.orch-primary:hover { background: var(--btn); filter: brightness(.94); }
.orch-icon-button { width: 28px; padding: 0; border-color: transparent; background: none; color: var(--muted-ink); }
/* A step bd refused: the button holds bd's words, which wrap on a line of their own. */
.orch-copy.orch-refused { flex: 1 1 100%; height: auto; padding: 6px 8px; border-color: var(--blocked); color: var(--blocked);
  background: var(--surface); line-height: 1.4; white-space: normal; overflow-wrap: anywhere; text-align: left; justify-content: flex-start; }
.orch-row:has(> .orch-refused) { flex-wrap: wrap; padding-bottom: 6px; }
.orch-row > .orch-refused { margin: 0 6px; }
/* A menu opens under its button. Lifted by its shadow in light and by a lighter ground in dark. */
.orch-menu { position: relative; flex: none; }
.orch-menu-list { position: absolute; z-index: 10; top: calc(100% + 4px); right: 0; display: grid; gap: 1px;
  width: max-content; max-width: min(320px, 80vw); padding: 4px; border-radius: var(--radius);
  background: var(--s0); background: light-dark(var(--bg), var(--s0)); box-shadow: 0 8px 24px rgba(0, 0, 0, .22); }
.orch-menu-list .orch-copy { justify-content: flex-start; height: auto; min-height: 28px; padding: 4px 8px; border: 0;
  background: none; font-size: 13px; font-weight: 400; line-height: 1.4; text-align: left; white-space: normal; }
.orch-menu-list .orch-copy:hover { background: var(--hover); }
.orch-keys .orch-menu-list { gap: 8px; padding: 10px; font-size: 13px; white-space: nowrap; }
.orch-keys .orch-menu-list > div { display: grid; grid-template-columns: 52px auto; align-items: center; gap: 10px; }
.orch-keys dt { display: flex; gap: 4px; }
.orch-graph { overflow: hidden; }
.orch-board { overflow-x: auto; background-image: radial-gradient(circle, var(--dot-grid) 1px, transparent 1.2px);
  background-size: 16px 16px; }
.orch-board.orch-unavailable { display: grid; place-items: center; min-height: 96px; padding: 16px; text-align: center;
  background-image: none; }
.orch-canvas { position: relative; min-height: 190px; }
.orch-edge-board { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
.orch-edge-board path { fill: none; stroke: var(--edge); stroke-width: 1.2; }
.orch-edge-board .edge-part { stroke-dasharray: 3 4; }
.orch-edge-board .edge-on { stroke: var(--ink); stroke-width: 1.5; }
.orch-node { display: grid; align-content: center; gap: 4px; position: absolute; min-width: 0; text-align: left;
  padding: 8px 10px; border: 1px solid var(--line); border-radius: var(--control); background: var(--node);
  line-height: 1.25; overflow: hidden; }
.orch-node:hover { background: var(--selected); }
.orch-node[aria-pressed="true"] { border-color: var(--ink); background: var(--selected); }
.orch-node-meta { display: flex; align-items: center; gap: 6px; color: var(--muted-ink); white-space: nowrap; }
.orch-node-meta .orch-icon { width: 14px; height: 14px; }
.orch-node-title { font-weight: 500; font-size: 13px; overflow: hidden; display: -webkit-box;
  -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
.orch-mark { --mark-ink: var(--queued); display: inline-flex; flex: none; color: var(--mark-ink); }
.orch-mark[data-state="done"] { --mark-ink: var(--done); }
.orch-mark:is([data-state="working"], [data-state="starting"], [data-state="in_review"]) { --mark-ink: var(--running); }
.orch-mark[data-state="failed"] { --mark-ink: var(--blocked); }
/* Needs you is a warning's colour, as a quiet claim is: it waits on the reader. */
.orch-mark[data-state="needs_you"] { --mark-ink: var(--stale); }
.orch-mark[data-state="ready"] { --mark-ink: var(--ready); }
/* A state's word is in the text's colour; its colour is the icon's alone. */
.orch-badge { align-items: center; gap: 4px; padding: 1px 8px 1px 6px; border: 1px solid var(--line); border-radius: 999px;
  color: var(--ink); font-size: 12px; font-weight: 500; line-height: 1.5; }
.orch-badge .orch-icon { width: 13px; height: 13px; color: var(--mark-ink); }
/* A chip in a row or a node gives way to the title: its words end in an ellipsis, whole in its title. */
:is(.orch-row-task, .orch-node-meta) .orch-badge { min-width: 0; max-width: 45%; }
.orch-node-meta .orch-badge { max-width: 58%; }
.orch-chip-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.orch-pull { margin-left: auto; padding: 0 5px; border: 1px solid var(--line-strong); border-radius: 4px;
  font: 500 11px/1.5 var(--mono-font); color: var(--muted-ink); }
.orch-pull-ready { background: var(--btn); border-color: var(--btn); color: var(--on-btn); font-weight: 600; }
.orch-side { position: sticky; top: 16px; min-width: 0; }
.orch-back { display: none; margin-bottom: 8px; border-color: transparent; background: none; }
.orch-detail { display: grid; gap: 12px; max-height: calc(100vh - 32px); padding: var(--panel-padding); overflow-y: auto; }
.orch-detail-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.orch-detail h2 { font-size: 16px; line-height: 1.35; overflow-wrap: anywhere; text-wrap: balance; }
.orch-facts { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; margin-top: -6px; font-size: 13px; }
/* The action bar: each button beside the sentence that says what it changes. */
.orch-actions { display: grid; gap: 8px; }
.orch-action { display: grid; grid-template-columns: 128px minmax(0, 1fr); align-items: start; gap: 10px; }
.orch-action:has(> .orch-refused) { grid-template-columns: minmax(0, 1fr); }
.orch-action .orch-copy { width: 100%; }
.orch-effect { padding-top: 5px; color: var(--muted-ink); font-size: 12px; line-height: 1.45; }
/* A permission card: what the agent asks, exactly, above the Allow and Deny it answers with. */
.orch-ask { display: grid; gap: 6px; padding: 10px; border: 1px solid var(--line-strong); border-radius: var(--control); }
.orch-ask h3 { font-size: 13px; overflow-wrap: anywhere; }
.orch-ask-shown { margin: 0; max-height: 320px; overflow: auto; padding: .6em; background: var(--canvas); border: 1px solid var(--line);
  border-radius: var(--control); font: 12px/1.45 var(--mono-font); white-space: pre-wrap; overflow-wrap: anywhere; }
.orch-ask-note { color: var(--muted-ink); font-size: 12px; line-height: 1.45; }
.orch-description, .orch-field p { font-size: 13px; line-height: 1.5; max-width: 68ch; white-space: pre-wrap; overflow-wrap: anywhere; }
.orch-field h3 { font-size: 13px; margin-bottom: 2px; }
.orch-relations { display: grid; gap: 6px; font-size: 13px; }
.orch-relation { display: grid; grid-template-columns: 96px minmax(0, 1fr); align-items: center; gap: 8px; min-height: 24px; }
.orch-relation dt { color: var(--muted-ink); }
.orch-relation dd { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }
.orch-relation dd a { display: inline-flex; align-items: center; gap: 2px; text-underline-offset: 3px; overflow-wrap: anywhere; }
.orch-relation dd a .orch-icon { width: 14px; height: 14px; }
.orch-ref { display: inline-flex; align-items: center; height: 24px; padding: 0 8px; border: 1px solid var(--line);
  border-radius: 999px; background: none; color: var(--ink); text-decoration: none; }
.orch-ref:hover { background: var(--hover); }
.orch-prog { display: inline-flex; align-items: center; gap: 8px; }
.orch-prog progress { width: 72px; }
progress { display: block; appearance: none; height: 4px; border: 0; border-radius: 4px; background: var(--hover); }
progress::-webkit-progress-bar { background: var(--hover); border-radius: 4px; }
progress::-webkit-progress-value { background: var(--ink); border-radius: 4px; }
progress::-moz-progress-bar { background: var(--ink); border-radius: 4px; }
.orch-when { display: flex; align-items: center; gap: 4px; }
/* A held task with no update for as long as the sweep waits: the next refresh releases the claim. */
.orch-stale { display: inline-flex; color: var(--stale); }
.orch-stale .orch-icon { width: 14px; height: 14px; }
.orch-section-bar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
  gap: 6px 12px; min-height: 48px; padding: 8px var(--panel-padding); }
.orch-section-bar h2 { font-size: 14px; }
.orch-section-meta { font-size: 12px; color: var(--muted-ink); }
.orch-hint { padding: 10px var(--panel-padding) 12px; border-top: 1px solid var(--line); }
.orch-spec { max-width: 920px; }
.orch-spec .orch-nav { box-shadow: none; }
.orch-spec .orch-back { display: inline-flex; margin: 0; }
.orch-spec .orch-relation { display: block; }
.orch-doc { padding: 6px var(--panel-padding) 18px; border-top: 1px solid var(--line); font-size: 14px; line-height: 1.6; }
.orch-doc :is(h1, h2, h3) { margin: 1.1em 0 .4em; letter-spacing: -.01em; }
.orch-doc h1 { font-size: 19px; }
.orch-doc :is(p, ul, ol) { margin: .6em 0; }
.orch-doc ul, .orch-doc ol { padding-left: 1.4em; }
.orch-doc a { color: var(--accent); }
.orch-doc pre { background: var(--canvas); border: 1px solid var(--line); border-radius: var(--control); padding: .7em; overflow-x: auto; }
/* The hub: one row a repo, its counts in columns. */
.orch-table { width: 100%; border-collapse: collapse; }
.orch-table :is(th, td) { min-width: 0; padding: 8px; text-align: left; border-top: 1px solid var(--line); }
.orch-table th { font-size: 12px; font-weight: 600; color: var(--muted-ink); }
.orch-table :is(th, td):first-child { padding-left: var(--panel-padding); }
.orch-table :is(th, td):last-child { padding-right: var(--panel-padding); text-align: right; }
.orch-hub-scroll { overflow-x: auto; }
.orch-table.orch-hub { min-width: 760px; }
.orch-table.orch-hub th { white-space: nowrap; }
.orch-table.orch-hub :is(th, td):nth-child(n+2) { text-align: right; font-size: 12px; }
.orch-table.orch-hub td[colspan] { text-align: left; }
.orch-table.orch-hub th .orch-mark { margin-right: 4px; vertical-align: -3px; }
@media (max-width: 825px) {
  .orch-main { padding: 16px 12px 24px; }
  .orch-layout { grid-template-columns: minmax(0, 1fr); }
  .orch-side { position: static; display: none; }
  .orch-opened .orch-side { display: block; }
  .orch-opened .orch-stack { display: none; }
  .orch-back { display: inline-flex; }
  .orch-detail { max-height: none; }
}
@media (max-width: 520px) {
  .orch-row { flex-wrap: wrap; }
  .orch-side-note { flex-basis: 100%; margin: -6px 0 8px; padding-left: calc(42px + var(--id-w, 3ch)); }
}
@media (hover: none) {
  .orch-keys { display: none; }
}
@media (pointer: coarse) {
  :is(.orch-run, .orch-ref, .orch-row-task, .orch-copy, .orch-display button) { min-height: 44px; }
  .orch-ref, .orch-icon-button { min-width: 44px; justify-content: center; }
}
"""
