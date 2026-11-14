"""Page templates: the rendered doc shell and the client injected into both docs and
user HTML. Colors come from theme/palette.json (repo rule); mocha for dark, latte under
prefers-color-scheme: light.

A page's signed id is its whole capability: every client call goes to /p/<signed>/...
on the pages origin, which can only touch that page's own thread."""

from __future__ import annotations

import json
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]


def _palette() -> tuple[dict[str, str], dict[str, str]]:
    try:
        data = json.loads((_REPO / "theme" / "palette.json").read_text())
        return data["catppuccin_mocha"], data["catppuccin_latte"]
    except (OSError, ValueError, KeyError):
        dark = {
            "base": "#1e1e2e",
            "mantle": "#181825",
            "surface0": "#313244",
            "surface1": "#45475a",
            "text": "#cdd6f4",
            "subtext0": "#a6adc8",
            "blue": "#89b4fa",
            "mauve": "#cba6f7",
            "green": "#a6e3a1",
            "red": "#f38ba8",
        }
        light = {
            "base": "#eff1f5",
            "mantle": "#e6e9ef",
            "surface0": "#ccd0da",
            "surface1": "#bcc0cc",
            "text": "#4c4f69",
            "subtext0": "#6c6f85",
            "blue": "#1e66f5",
            "mauve": "#8839ef",
            "green": "#40a02b",
            "red": "#d20f39",
        }
        return dark, light


def _css() -> str:
    d, l = _palette()
    return f"""
:root {{
  --bg: {d["base"]}; --bg2: {d["mantle"]}; --s0: {d["surface0"]}; --s1: {d["surface1"]};
  --fg: {d["text"]}; --dim: {d["subtext0"]}; --accent: {d["blue"]}; --hi: {d["mauve"]};
  --ok: {d["green"]}; --err: {d["red"]};
  --btn: var(--accent); --on-btn: var(--bg);
}}
@media (prefers-color-scheme: light) {{
  :root {{
    --bg: {l["base"]}; --bg2: {l["mantle"]}; --s0: {l["surface0"]}; --s1: {l["surface1"]};
    --fg: {l["text"]}; --dim: {l["subtext0"]}; --accent: {l["blue"]}; --hi: {l["mauve"]};
    --ok: {l["green"]}; --err: {l["red"]};
    /* A button label on latte blue is 4.3:1 at best; the text colour as the fill is 7:1. */
    --btn: var(--fg);
  }}
}}
.av-body {{ background: var(--bg); color: var(--fg); font: 16px/1.6 -apple-system, sans-serif;
  margin: 0; display: flex; }}
.av-doc {{ max-width: 880px; margin: 0 auto; padding: 2rem 3rem 6rem; flex: 1; min-width: 0; }}
.av-doc pre {{ background: var(--bg2); padding: 1em; border-radius: 6px; overflow-x: auto; }}
.av-doc code {{ font-family: ui-monospace, monospace; font-size: .9em; }}
.av-doc :not(pre) > code {{ background: var(--s0); padding: .15em .4em; border-radius: 4px; }}
.av-doc blockquote {{ border-left: 3px solid var(--s1); margin-left: 0; padding-left: 1em; color: var(--dim); }}
.av-doc img {{ max-width: 100%; }}
.av-doc table {{ border-collapse: collapse; }}
.av-doc th, .av-doc td {{ border: 1px solid var(--s1); padding: .3em .8em; }}
.av-doc a {{ color: var(--accent); }}
#av-panel {{ width: 320px; flex: none; background: var(--bg2); border-left: 1px solid var(--s0);
  display: flex; flex-direction: column; height: 100vh; position: sticky; top: 0; }}
#av-panel.av-float {{ position: fixed; right: 0; top: 0; box-shadow: -4px 0 16px rgba(0,0,0,.35); }}
#av-panel.av-hidden {{ display: none; }}
#av-status {{ padding: .5em .8em; font-size: 12px; color: var(--dim); border-bottom: 1px solid var(--s0); }}
#av-status.av-on {{ color: var(--ok); }}
#av-entries {{ flex: 1; overflow-y: auto; padding: .8em; }}
.av-e {{ margin-bottom: .8em; font-size: 13px; }}
.av-e .av-meta {{ color: var(--dim); font-size: 11px; margin-bottom: 2px; }}
.av-e.av-phase .av-text {{ white-space: pre-wrap; }}
.av-e .av-sel {{ border-left: 2px solid var(--hi); padding-left: .5em; color: var(--dim);
  font-style: italic; margin: .2em 0; font-size: 12px; }}
.av-e .av-tag {{ display: inline-block; font-size: 10px; padding: 0 .5em; border-radius: 8px;
  background: var(--s0); color: var(--dim); margin-left: .5em; }}
.av-e .av-tag.av-working {{ color: var(--accent); }}
.av-e .av-tag.av-done {{ color: var(--ok); }}
.av-e .av-tag.av-error, .av-e .av-tag.av-interrupted {{ color: var(--err); }}
.av-e .av-tag.av-needs-reply {{ color: var(--hi); }}
#av-form {{ display: flex; border-top: 1px solid var(--s0); }}
#av-input {{ flex: 1; background: var(--bg); color: var(--fg); border: 0; padding: .7em .8em;
  font: inherit; font-size: 13px; resize: none; }}
#av-form button, #av-comment button {{ background: var(--btn); color: var(--on-btn); border: 0;
  padding: 0 1em; cursor: pointer; font-weight: 600; }}
#av-comment {{ position: fixed; z-index: 99999; background: var(--s0); border-radius: 6px;
  padding: .5em; box-shadow: 0 4px 16px rgba(0,0,0,.4); display: none; width: 280px; }}
#av-comment textarea {{ width: 100%; box-sizing: border-box; background: var(--bg); color: var(--fg);
  border: 1px solid var(--s1); border-radius: 4px; font: inherit; font-size: 13px; padding: .4em; }}
#av-comment .av-row {{ display: flex; gap: .4em; margin-top: .4em; justify-content: flex-end; }}
#av-comment .av-row button {{ padding: .3em .8em; border-radius: 4px; }}
#av-comment .av-cancel, #av-comment .av-now {{ background: var(--bg); color: var(--fg);
  border: 1px solid var(--s1); }}
#av-drafts {{ border-top: 1px solid var(--s0); padding: .6em .8em; font-size: 13px; max-height: 40vh;
  overflow-y: auto; }}
#av-drafts[hidden] {{ display: none; }}
#av-drafts h2 {{ font-size: 11px; font-weight: 600; margin: 0 0 .4em; }}
#av-drafts ul {{ list-style: none; margin: 0; padding: 0; }}
#av-drafts li {{ display: flex; gap: .5em; align-items: flex-start; padding: .4em 0;
  border-bottom: 1px solid var(--s0); }}
#av-drafts li > div {{ flex: 1; min-width: 0; overflow-wrap: anywhere; }}
#av-drafts .av-quote {{ font-size: 12px; font-style: italic; }}
#av-drafts .av-drop {{ background: var(--bg); border: 1px solid var(--s1); color: var(--fg); border-radius: 4px;
  padding: .1em .5em; cursor: pointer; font: inherit; font-size: 12px; }}
#av-drafts .av-send-all {{ background: var(--btn); color: var(--on-btn); border: 0; border-radius: 4px;
  padding: .45em .8em; margin-top: .6em; cursor: pointer; font-weight: 600; width: 100%; font-size: 13px; }}
#av-drafts .av-send-all:disabled {{ opacity: .6; cursor: default; }}
#av-drafts .av-failed {{ border: 1px solid var(--err); border-radius: 4px; padding: .4em .6em; margin: .5em 0 0; }}
#av-drafts button:focus-visible, #av-comment button:focus-visible {{ outline: 2px solid var(--accent);
  outline-offset: 2px; }}
"""


# The client: panel, SSE thread, selection comments. Rendered for both docs and user
# pages; on docs the thread lives beside the text, on user pages in the same panel.
_CLIENT_JS = r"""
(() => {
  const base = `${location.origin}/p/${AV_ID}`;
  const statusEl = document.querySelector("#av-status");
  const entriesEl = document.querySelector("#av-entries");
  const input = document.querySelector("#av-input");
  const statuses = {};
  let shown = 0;

  const esc = (s) => { const d = document.createElement("div"); d.textContent = s; return d.innerHTML; };
  const reqLabel = (e) => e.kind === "comment" ? "comment" : "you";

  function addEntry(e) {
    const div = document.createElement("div");
    div.className = "av-e";
    if (e.type === "request") {
      const sel = e.args && e.args.selection ? `<div class="av-sel">${esc(e.args.selection)}</div>` : "";
      div.innerHTML = `<div class="av-meta">${reqLabel(e)} <span class="av-tag" data-req="${e.id}"></span></div>${sel}<div class="av-text">${esc(e.text)}</div>`;
      div.dataset.reqEntry = e.id;
    } else if (e.type === "phase") {
      div.classList.add("av-phase");
      const txt = e.text ? `<div class="av-text">${esc(e.text)}</div>` : "";
      div.innerHTML = `<div class="av-meta">agent · ${esc(e.phase)}</div>${txt}`;
    }
    entriesEl.appendChild(div);
    entriesEl.scrollTop = entriesEl.scrollHeight;
  }

  function refreshTags() {
    document.querySelectorAll("[data-req]").forEach((t) => {
      const st = statuses[t.dataset.req];
      t.textContent = st === "waiting" ? "sent" : st || "";
      t.className = "av-tag" + (st ? " av-" + st : "");
    });
  }

  function post(kind, text, args) {
    return fetch(`${base}/request`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, text, args: args || {} }),
    });
  }

  const es = new EventSource(`${base}/events`);
  es.addEventListener("thread", (ev) => {
    const snap = JSON.parse(ev.data);
    // One event can carry several new entries: comments sent together land as a batch.
    if (snap.replay) { entriesEl.innerHTML = ""; shown = 0; }
    snap.entries.slice(shown).forEach(addEntry);
    shown = snap.entries.length;
    Object.assign(statuses, Object.fromEntries(
      Object.entries(snap.requests).map(([k, v]) => [k, v.status])));
    refreshTags();
    statusEl.textContent = !snap.agentConnected ? "waiting for an agent"
      : snap.agentPulls ? "agent reads requests at its next turn" : "agent connected";
    statusEl.classList.toggle("av-on", snap.agentConnected);
  });
  es.addEventListener("doc", (ev) => {
    const doc = document.querySelector(".av-doc");
    if (doc) doc.innerHTML = JSON.parse(ev.data).html;
  });
  es.addEventListener("reload", () => location.reload());

  const send = () => {
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    post("chat", text);
  };
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
  });
  document.querySelector("#av-form button").addEventListener("click", send);

  // Selection comments: a quote with 60 chars of context each side.
  const doc = document.querySelector(".av-doc") || document.body;
  const box = document.querySelector("#av-comment");
  const ctext = box.querySelector("textarea");
  let pending = null;
  const hide = () => { box.style.display = "none"; pending = null; };

  document.addEventListener("mouseup", (e) => {
    if (box.contains(e.target)) return;
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || !doc.contains(sel.anchorNode)) { hide(); return; }
    const text = sel.toString();
    // A double-click between words selects only whitespace: nothing the agent could find.
    if (!text.trim()) { hide(); return; }
    const full = doc.textContent;
    const at = full.indexOf(text);
    pending = {
      selection: text.slice(0, 500),
      prefix: at > 0 ? full.slice(Math.max(0, at - 60), at) : "",
      suffix: at >= 0 ? full.slice(at + text.length, at + text.length + 60) : "",
    };
    box.style.display = "block";
    box.style.left = Math.min(e.clientX, innerWidth - 300) + "px";
    box.style.top = (e.clientY + 10) + "px";
    ctext.value = "";
    ctext.focus();
  });
  // Drafts: comments wait here and go to the agent together, as one message. They live in
  // sessionStorage so a reload or a re-render of the doc doesn't lose unsent ones.
  const draftsEl = document.querySelector("#av-drafts");
  const listEl = draftsEl.querySelector("ul");
  const sendAll = draftsEl.querySelector(".av-send-all");
  const failedEl = draftsEl.querySelector(".av-failed");
  const draftKey = `av-drafts:${AV_ID}`;
  let drafts = [];
  try {
    const stored = JSON.parse(sessionStorage.getItem(draftKey)) || [];
    drafts = stored.filter((d) => d && typeof d.text === "string" && d.args && typeof d.args.selection === "string");
  } catch { drafts = []; }

  const showDrafts = () => {
    sessionStorage.setItem(draftKey, JSON.stringify(drafts));
    listEl.replaceChildren(...drafts.map((d, i) => {
      const li = document.createElement("li");
      const body = document.createElement("div");
      const quote = document.createElement("div");
      quote.className = "av-quote";
      quote.textContent = `"${d.args.selection}"`;
      const note = document.createElement("div");
      note.textContent = d.text;
      body.append(quote, note);
      const drop = document.createElement("button");
      drop.className = "av-drop";
      drop.textContent = "Remove";
      drop.setAttribute("aria-label", `Remove comment on "${d.args.selection.slice(0, 40)}"`);
      drop.addEventListener("click", () => { drafts.splice(i, 1); showDrafts(); });
      li.append(body, drop);
      return li;
    }));
    sendAll.textContent = drafts.length === 1 ? "Send 1 comment" : `Send ${drafts.length} comments`;
    draftsEl.hidden = drafts.length === 0;
  };

  sendAll.addEventListener("click", async () => {
    sendAll.disabled = true;
    failedEl.hidden = true;
    try {
      const r = await fetch(`${base}/request`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ requests: drafts }),
      });
      if (!r.ok) throw new Error(`the server answered ${r.status}`);
      drafts = [];
    } catch (err) {
      // fetch rejects with a TypeError when nothing answered at all
      const why = err instanceof TypeError ? "the page server did not answer" : err.message;
      failedEl.textContent = `Not sent: ${why}. Your drafts are kept; send again.`;
      failedEl.hidden = false;
    }
    sendAll.disabled = false;
    showDrafts();
  });

  const draft = () => {
    if (!pending || !ctext.value.trim()) return hide();
    drafts.push({ kind: "comment", text: ctext.value.trim(), args: pending });
    showDrafts();
    hide();
  };
  box.querySelector(".av-cancel").addEventListener("click", hide);
  box.querySelector(".av-add").addEventListener("click", draft);
  box.querySelector(".av-now").addEventListener("click", () => {
    if (!pending || !ctext.value.trim()) return hide();
    post("comment", ctext.value.trim(), pending);
    hide();
  });
  ctext.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); draft(); }
    if (e.key === "Escape") hide();
  });
  showDrafts();
})();
"""

_PANEL_HTML = """
<aside id="av-panel"{hidden}>
  <div id="av-status">connecting…</div>
  <div id="av-entries"></div>
  <section id="av-drafts" hidden>
    <h2>Drafted comments</h2>
    <ul></ul>
    <p class="av-failed" role="alert" hidden></p>
    <button class="av-send-all" type="button">Send comments</button>
  </section>
  <form id="av-form" onsubmit="return false">
    <textarea id="av-input" rows="2" placeholder="Message the agent…"></textarea>
    <button type="submit">Send</button>
  </form>
</aside>
<div id="av-comment">
  <textarea rows="3" placeholder="Comment on the selection…"></textarea>
  <div class="av-row">
    <button class="av-cancel" type="button">Cancel</button>
    <button class="av-now" type="button">Send now</button>
    <button class="av-add" type="button">Add comment</button>
  </div>
</div>
"""


def doc_page(title: str, body_html: str, signed_id: str, chat: bool = True) -> str:
    panel = _PANEL_HTML.format(hidden="" if chat else ' class="av-hidden"')
    script = f"<script>const AV_ID = {json.dumps(signed_id)};</script><script>{_CLIENT_JS}</script>"
    return f"""<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>{_css()}</style>
<body class="av-body">
<main class="av-doc">{body_html}</main>
{panel}
{script}
"""


def wrap_user_page(html: str, signed_id: str, chat: bool = True) -> str:
    """Inject the panel + client into an agent-written HTML page. Its own scripts keep
    running; the injected client can only reach this page's thread."""
    cls = "av-float" + ("" if chat else " av-hidden")
    panel = _PANEL_HTML.format(hidden=f' class="{cls}"')
    inject = (
        f"<style>{_css()}</style>{panel}"
        f"<script>const AV_ID = {json.dumps(signed_id)};</script><script>{_CLIENT_JS}</script>"
    )
    low = html.lower()
    at = low.rfind("</body>")
    return html[:at] + inject + html[at:] if at >= 0 else html + inject
