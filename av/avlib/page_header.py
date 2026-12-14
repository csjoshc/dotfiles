"""The one header of every page the shell draws (pages.py), and the one help it opens: their markup and
their stylesheet. The client that drives both is av/client/shell.js; a page's own client fills the
header's page zone and, for a page with help of its own, the help's body (web/src/components)."""

# The one header of every page the shell draws: what the page is, on the left; the page's own tools in
# the zone after it, which the page's client fills (the board's toolbar, a riddle note's setup); and
# the cluster on the right, the same on every page: the theme, the help, the text size and the panel.
BAR_HTML = """
<header id="av-bar" aria-label="Page header">
  <div id="av-where"><span id="av-kind">{kind}</span>{title}</div>
  <div id="av-tools">{tools}</div>
  <div id="av-cluster" role="group" aria-label="Page controls">
    <button id="av-theme" class="av-icon" type="button" aria-label="Switch theme" title="Switch between light and dark">
      <svg class="av-sun" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="8" r="2.8"/><path d="M8 1.5v1.6M8 12.9v1.6M1.5 8h1.6M12.9 8h1.6M3.4 3.4l1.1 1.1M11.5 11.5l1.1 1.1M3.4 12.6l1.1-1.1M11.5 4.5l1.1-1.1"/></svg>
      <svg class="av-moon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><path d="M13.5 9.6A5.8 5.8 0 0 1 6.4 2.5a5.8 5.8 0 1 0 7.1 7.1z"/></svg>
    </button>
    <button id="av-help" class="av-icon" type="button" aria-haspopup="dialog" aria-label="Help and keys" title="Help and keyboard shortcuts (?)">
      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="8" r="6.25"/><path d="M6.3 6.2a1.8 1.8 0 1 1 2.5 1.7c-.5.2-.8.6-.8 1.1v.4M8 11.4v.2"/></svg>
    </button>
    <div id="av-text" role="group" aria-label="Text size"{text}></div>
    <button id="av-fold" class="av-icon" type="button" aria-expanded="true" aria-label="Hide the panel" title="Hide or show the panel"{fold}>
      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><rect x="1.75" y="2.75" width="12.5" height="10.5" rx="1.5"/><path d="M10 2.75v10.5"/></svg>
    </button>
  </div>
</header>
"""

# The one help of every page, a modal the header's help button opens: its title, Close and a body the
# page fills (shell.js; web/src/components/HelpOverlay.jsx).
HELP_HTML = """
<dialog id="av-help-dialog" aria-labelledby="av-help-title">
  <div class="av-help-head">
    <h2 id="av-help-title">Keyboard shortcuts</h2>
    <button class="av-button av-help-close" type="button">Close</button>
  </div>
  <div id="av-help-body" role="region" aria-labelledby="av-help-title" tabindex="0"></div>
</dialog>
"""


def css(quiet_ink: str) -> str:
    """The header's and the help's rules, the text that is quieter than the body's in `quiet_ink`."""
    return f"""/* The one header. Kind and title on the left, the page's zone after it, and the cluster on the right, the
   same on every page. It stays at the window's top while the page scrolls. */
#av-bar {{ grid-column: 1 / -1; grid-row: 1; position: sticky; top: 0; z-index: 25; box-sizing: border-box;
  display: flex; align-items: stretch; gap: var(--space-3); min-height: 2.75rem; padding: 0 var(--space-3);
  background: var(--bg2); border-bottom: 1px solid var(--s0); font-size: var(--type-body); line-height: var(--line-tight); }}
#av-where {{ display: flex; align-items: baseline; align-self: center; gap: var(--space-2); flex: 0 1 auto; min-width: 0;
  white-space: nowrap; /* A page wider than the window scrolls; the page's name stays at the window's left edge. */
  position: sticky; left: var(--space-3); z-index: 1; background: var(--bg2); }}
#av-kind {{ font-weight: var(--strong-weight); flex: none; }}
#av-title {{ min-width: 0; overflow: hidden; text-overflow: ellipsis; color: {quiet_ink}; }}
#av-tools {{ display: flex; align-items: center; flex: 1 1 auto; min-width: 0; }}
#av-cluster {{ display: flex; align-items: center; gap: var(--space-1); flex: none; margin-left: auto; }}
#av-text {{ display: flex; align-items: center; gap: 2px; }}
#av-cluster [hidden] {{ display: none; }}
.av-icon {{ display: grid; place-items: center; flex: none; box-sizing: border-box; min-width: 1.75rem; height: 1.75rem;
  padding: 0 var(--space-1); background: none; color: {quiet_ink}; border: 0; border-radius: var(--radius-2); cursor: pointer;
  font: inherit; font-size: var(--type-small); font-weight: 500; }}
.av-icon:hover:not(:disabled):not([aria-disabled="true"]) {{ background: color-mix(in srgb, var(--s0) 55%, transparent); color: var(--fg); }}
.av-icon:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 1px; }}
.av-icon:disabled, .av-icon[aria-disabled="true"] {{ opacity: .6; cursor: default; }}
.av-icon svg {{ width: 1rem; height: 1rem; }}
/* The one help of every page, the header's help button opens it: a modal over a scrim, a head with its
   title and Close that stays, and a body that scrolls within the window. The page fills the body: its keys
   as a table (.av-keys), and what it says in short sections (.av-help-section). */
#av-help-dialog {{ box-sizing: border-box; width: min(36rem, calc(100vw - 2rem)); max-height: calc(100dvh - 2rem);
  padding: 0; border: 1px solid var(--s1); border-radius: var(--radius-3); background: var(--bg); color: var(--fg);
  font: inherit; font-size: var(--type-body); line-height: var(--line-body); }}
#av-help-dialog[open] {{ display: flex; flex-direction: column; }}
#av-help-dialog::backdrop {{ background: color-mix(in srgb, var(--bg2) 70%, transparent); }}
.av-help-head {{ display: flex; align-items: center; justify-content: space-between; gap: var(--space-4); flex: none;
  padding: var(--space-3) var(--space-4); border-bottom: 1px solid var(--s0); }}
#av-help-title {{ margin: 0; font-size: var(--type-title); font-weight: var(--strong-weight); line-height: var(--line-tight); }}
#av-help-body {{ flex: 1; min-height: 0; overflow-y: auto; padding: var(--space-2) var(--space-4) var(--space-4); }}
.av-keys {{ display: grid; grid-template-columns: max-content 1fr; gap: var(--space-1) var(--space-3); margin: var(--space-2) 0 0; }}
.av-keys > div {{ display: contents; }}
.av-keys dt {{ text-align: right; }}
.av-keys dd {{ margin: 0; color: {quiet_ink}; }}
.av-keys kbd {{ font-family: inherit; font-weight: var(--strong-weight); }}
.av-help-section h3 {{ margin: var(--space-3) 0 var(--space-1); font-size: var(--type-body); font-weight: var(--strong-weight);
  line-height: var(--line-tight); }}
.av-help-section ul {{ margin: 0; padding-left: var(--space-4); }}
.av-help-section li + li {{ margin-top: var(--space-1); }}
"""
