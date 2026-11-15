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

// The panel has one line for what went wrong. It sits above the form, outside the drafts list, so
// a list longer than its box cannot scroll it away.
const failedEl = document.querySelector("#av-failed");
const say = (line) => {
  failedEl.textContent = line;
  failedEl.hidden = false;
};

// Files one turn of requests, and says so in the panel when the server did not take it. `kept` is
// where the user still has what they wrote. Resolves to whether the server took the turn.
const file = async (requests, kept) => {
  failedEl.hidden = true;
  let failed;
  try {
    const r = await fetch(`${base}/request`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ requests }),
    });
    if (r.ok) return true;
    // A 4xx answer is a refusal, and its body is the server's reason. The same requests would be
    // refused again, so that line does not say to send again.
    const reason = r.status >= 400 && r.status < 500 ? (await r.text()).trim() : "";
    failed = reason ? `${reason}. ${kept}.` : `the server answered ${r.status}. ${kept}; send again.`;
  } catch {
    // fetch rejects when nothing answered at all
    failed = `the page server did not answer. ${kept}; send again.`;
  }
  say(`Not sent: ${failed}`);
  return false;
};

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

const send = async () => {
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  if (await file([{ kind: "chat", text }], "Your message is back in its box")) return;
  // Ahead of whatever was typed while the request was out.
  input.value = input.value ? `${text}\n${input.value}` : text;
};
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
});
document.querySelector("#av-form button").addEventListener("click", send);

// Selection comments: a quote with the text on each side of it, each cut to its cap.
const caps = limits.args.comment;
const doc = document.querySelector(".av-doc") || document.body;
const panel = document.querySelector("#av-panel");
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

// What `doc` holds that is never text the page shows: source the browser runs or keeps aside, and
// av's own panel and comment box, which sit in the same body on a wrapped page.
const NEVER_SHOWN = "script, style, noscript, template, #av-panel, #av-comment";

// The text `doc` shows, and where the two ends of `range` fall in it. One walk over the text nodes
// gives all three, so the offsets always index the text they come with. Not doc.textContent: on a
// wrapped page it also holds script and style source, hidden text and av's own markup.
const shownText = (range) => {
  const walker = document.createTreeWalker(doc, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, (node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      // Asked of each text's own element: visibility is inherited, and a child can turn it back on.
      const visible = getComputedStyle(node.parentElement).visibility === "visible";
      return visible ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
    }
    // An element with no box is not rendered, and neither is anything inside it: rejecting it
    // leaves all of that out. `display: contents` has no box of its own, but what it holds is laid out.
    const rendered = node.checkVisibility() || getComputedStyle(node).display === "contents";
    return node.matches(NEVER_SHOWN) || !rendered ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_SKIP;
  });
  let text = "", start = 0, end = 0;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    // Where the node begins: before the range (-1), inside it (0) or after it (1). An end of the
    // range that lies in this very node counts the characters up to it instead.
    const begins = range.comparePoint(node, 0);
    start += node === range.startContainer ? range.startOffset : begins < 0 ? node.length : 0;
    end += node === range.endContainer ? range.endOffset : begins <= 0 ? node.length : 0;
    text += node.data;
  }
  return { text, start, end };
};

// A mouse release that selected nothing is a click away from the comment, and closes the box. Not
// one in the panel: a full turn is sent or thinned there while the comment waits in the box.
const clickedAway = (e) => { if (!panel.contains(e.target)) hide(); };

document.addEventListener("mouseup", (e) => {
  if (box.contains(e.target)) return;
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || !doc.contains(sel.anchorNode)) { clickedAway(e); return; }
  // Cut at the two ends of the selection's range: the place selected, not the first place with
  // the same words. Not sel.toString(): it adds line breaks between blocks that the text lacks.
  const shown = shownText(sel.getRangeAt(0));
  const passage = cutPassage(shown.text, shown.start, shown.end, caps);
  // A double-click between words selects only whitespace, and a selection in the panel no text of
  // the page: nothing the agent could find.
  if (!passage.exact.trim()) { clickedAway(e); return; }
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
    // The panel's line was about the drafts as they were: a full turn, or one refused.
    drop.addEventListener("click", () => { drafts.splice(i, 1); failedEl.hidden = true; showDrafts(); });
    li.append(body, drop);
    return li;
  }));
  sendAll.textContent = drafts.length === 1 ? "Send 1 comment" : `Send ${drafts.length} comments`;
  draftsEl.hidden = drafts.length === 0;
};

sendAll.addEventListener("click", async () => {
  sendAll.disabled = true;
  if (await file(drafts, "Your drafts are kept")) drafts = [];
  sendAll.disabled = false;
  showDrafts();
});

const draft = () => {
  if (!pending || !ctext.value.trim()) return hide();
  // The registry refuses a turn of more than limits.requests, so the page stops at that many. The
  // box stays open with its text: the comment is added once the drafts are sent or one is removed.
  if (drafts.length >= limits.requests) {
    return say(`This turn is full: it holds ${limits.requests} comments. ` +
      "Send them or remove one, then add this comment.");
  }
  drafts.push({ kind: "comment", text: ctext.value.trim(), args: pending });
  showDrafts();
  hide();
};
box.querySelector(".av-cancel").addEventListener("click", hide);
box.querySelector(".av-add").addEventListener("click", draft);
const sendNow = box.querySelector(".av-now");
sendNow.addEventListener("click", async () => {
  if (!pending || !ctext.value.trim()) return hide();
  const passage = pending;
  sendNow.disabled = true;
  const taken = await file([{ kind: "comment", text: ctext.value.trim(), args: passage }],
    "Your comment is still in its box");
  sendNow.disabled = false;
  // The box closes once the server has the comment, unless a new selection has opened it again.
  if (taken && pending === passage) hide();
});
ctext.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); draft(); }
  if (e.key === "Escape") hide();
});
showDrafts();
