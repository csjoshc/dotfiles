// The page client: the panel, the thread over SSE, and comments on selected text. Rendered docs
// and wrapped user pages both load it; on docs the thread lives beside the text, on user pages
// in the same panel.

import { cutPassage } from "./capture.js";

// The server serves this file from /p/<signed id>/client/, so its own URL names the page it
// belongs to. The signed id is the page's whole capability: every call goes under it.
const base = new URL("..", import.meta.url).href.replace(/\/$/, "");
const pageId = base.slice(base.lastIndexOf("/") + 1);
// What the server's kinds registry says about requests, carried on the tag that loads this file:
// the caps a request is cut to and the panel's label for each kind. Neither is defined here.
const { limits, labels } = JSON.parse(document.querySelector("script[data-av-kinds]").dataset.avKinds);
const statusEl = document.querySelector("#av-status");
const entriesEl = document.querySelector("#av-entries");
const input = document.querySelector("#av-input");
input.maxLength = limits.text;
const statuses = {};
let shown = 0;

const esc = (s) => { const d = document.createElement("div"); d.textContent = s; return d.innerHTML; };
// A kind the page has no label for reads as a chat, as it does in the agent's message.
const reqLabel = (e) => labels[e.kind] || labels.chat;

function addEntry(e) {
  const div = document.createElement("div");
  div.className = "av-e";
  if (e.type === "request") {
    const sel = e.args && e.args.selection ? `<div class="av-sel">${esc(e.args.selection)}</div>` : "";
    div.innerHTML = `<div class="av-meta">${esc(reqLabel(e))} <span class="av-tag" data-req="${e.id}"></span></div>${sel}<div class="av-text">${esc(e.text)}</div>`;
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

// Selection comments: a quote with the text on each side of it, each cut to its cap.
const caps = limits.args.comment;
const doc = document.querySelector(".av-doc") || document.body;
const box = document.querySelector("#av-comment");
const ctext = box.querySelector("textarea");
ctext.maxLength = limits.text;
let pending = null;
// The comment being typed is kept beside the drafts as it is typed, with its passage and where
// the box was, so a reload brings the box back as it was.
const typingKey = `av-comment:${pageId}`;
const hide = () => { box.style.display = "none"; pending = null; sessionStorage.removeItem(typingKey); };
const openBox = (passage, left, top, text) => {
  pending = passage;
  box.style.display = "block";
  box.style.left = left;
  box.style.top = top;
  ctext.value = text;
  ctext.focus();
};
ctext.addEventListener("input", () => {
  const typing = { text: ctext.value, args: pending, left: box.style.left, top: box.style.top };
  sessionStorage.setItem(typingKey, JSON.stringify(typing));
});
try {
  const typing = JSON.parse(sessionStorage.getItem(typingKey));
  if (typing && typeof typing.text === "string" && typing.args && typeof typing.args.selection === "string") {
    openBox(typing.args, typing.left, typing.top, typing.text);
  }
} catch { /* nothing usable was kept */ }

// Where a point of the page falls in the text of `doc`. The text of a range from the start of
// `doc` to the point is the beginning of doc.textContent, so its length is the offset.
const offsetInDoc = (node, offset) => {
  const before = document.createRange();
  before.selectNodeContents(doc);
  before.setEnd(node, offset);
  return before.toString().length;
};

document.addEventListener("mouseup", (e) => {
  if (box.contains(e.target)) return;
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || !doc.contains(sel.anchorNode)) { hide(); return; }
  // Cut at the two ends of the selection's range: the place selected, not the first place with
  // the same words. Not sel.toString(): it adds line breaks between blocks that the text lacks.
  const range = sel.getRangeAt(0);
  const passage = cutPassage(doc.textContent, offsetInDoc(range.startContainer, range.startOffset),
    offsetInDoc(range.endContainer, range.endOffset), caps);
  // A double-click between words selects only whitespace: nothing the agent could find.
  if (!passage.exact.trim()) { hide(); return; }
  // A new selection starts a new comment: what was typed for the last one goes with it.
  sessionStorage.removeItem(typingKey);
  openBox({ selection: passage.exact, prefix: passage.prefix, suffix: passage.suffix },
    Math.min(e.clientX, innerWidth - 300) + "px", (e.clientY + 10) + "px", "");
});
// Drafts: comments wait here and go to the agent together, as one message. They live in
// sessionStorage so a reload or a re-render of the doc doesn't lose unsent ones.
const draftsEl = document.querySelector("#av-drafts");
const listEl = draftsEl.querySelector("ul");
const sendAll = draftsEl.querySelector(".av-send-all");
const failedEl = draftsEl.querySelector(".av-failed");
const draftKey = `av-drafts:${pageId}`;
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
