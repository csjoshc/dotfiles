// The shell's client: the panel, the thread over SSE, and comments on selected text. The shell of
// a markdown doc and of an HTML page both load it. A doc's text is in the shell, and a selection
// is read here; an HTML page runs in a frame on another origin, and its bridge (bridge.js) reports
// a selection from there. Only this file files a request.

import { bridgeMessage, cutPassage, initMessage, shownText } from "./capture.js";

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
// The stream reconnects by itself. An `open` after an `error` means the server was away and is back:
// the shell reloads, so it shows what the server serves now. The drafts and the comment being typed
// come back from the page's own store.
let lost = false;
es.addEventListener("error", () => { lost = true; });
es.addEventListener("open", () => { if (lost) location.reload(); });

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
// A doc's rendered text. The shell of an HTML page has none: that page's text is in the frame.
const doc = document.querySelector(".av-doc");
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

// What `doc` holds that is never text the page shows: source the browser runs or keeps aside.
const NEVER_SHOWN = "script, style, noscript, template";

// A mouse release that selected nothing is a click away from the comment, and closes the box. Not
// one in the panel: a full turn is sent or thinned there while the comment waits in the box.
const clickedAway = (e) => { if (!panel.contains(e.target)) hide(); };

document.addEventListener("mouseup", (e) => {
  if (box.contains(e.target)) return;
  const sel = window.getSelection();
  if (!doc || !sel || sel.isCollapsed || !doc.contains(sel.anchorNode)) { clickedAway(e); return; }
  // Cut at the two ends of the selection's range: the place selected, not the first place with
  // the same words. Not sel.toString(): it adds line breaks between blocks that the text lacks.
  const shown = shownText(doc, NEVER_SHOWN, sel.getRangeAt(0));
  const passage = cutPassage(shown.text, shown.start, shown.end, caps);
  // A double-click between words selects only whitespace, and a selection in the panel no text of
  // the page: nothing the agent could find.
  if (!passage.exact.trim()) { clickedAway(e); return; }
  // A new selection starts a new comment: what was typed for the last one goes with it.
  sessionStorage.removeItem(typingKey);
  openBox({ selection: passage.exact, prefix: passage.prefix, suffix: passage.suffix },
    Math.min(e.clientX, innerWidth - 300) + "px", (e.clientY + 10) + "px", "");
});

// The frame of an HTML page. Its address gives its origin, which the shell uses both ways: the only
// origin a message is taken from, and the only one a message is posted to.
const frame = document.querySelector(".av-frame");
if (frame) {
  const address = frame.dataset.src;
  const frameOrigin = new URL(address).origin;
  const unavailable = document.querySelector("#av-unavailable");
  // Each document the frame loads says `ready` once, around the frame's load event. A load with no
  // `ready` is a page the bridge is not in: its tag was blocked, or a link took the frame to a file
  // that is not HTML or to another site. The bridge posts before the load event; the wait covers a
  // `ready` delivered after it.
  const READY_WAIT_MS = 1000;
  let unmatched = false; // a `ready` came that no load has been matched with yet
  let waiting = 0; // the timer of a load still waiting for its `ready`

  window.addEventListener("message", (event) => {
    // Any window can post here. Only the frame's own window, while it holds a document of the frame's
    // origin, is the page; what it says is still page data, so bridgeMessage checks it.
    if (event.source !== frame.contentWindow || event.origin !== frameOrigin) return;
    const message = bridgeMessage(event.data, caps);
    if (!message) return;
    if (message.type === "ready") {
      if (waiting) { clearTimeout(waiting); waiting = 0; } else unmatched = true;
      unavailable.hidden = true;
      const init = initMessage(frameOrigin, limits);
      frame.contentWindow.postMessage(init.message, init.origin);
    } else if (message.type === "escape") {
      hide();
    } else {
      // A selection in the page sets what the comment box is about, as one in a doc does, and
      // nothing more: the comment's text, Add and Send stay the user's. A new selection starts a new
      // comment, so what was typed for the last one goes with it.
      const { exact, prefix, suffix } = message.passage;
      sessionStorage.removeItem(typingKey);
      // The frame says what was selected, not where: the box opens in the frame's corner by the panel,
      // and inside the window when the frame is narrower than the box.
      const corner = frame.getBoundingClientRect();
      const left = Math.max(0, corner.right - 300);
      openBox({ selection: exact, prefix, suffix }, left + "px", (corner.top + 10) + "px", "");
    }
  });
  frame.addEventListener("load", () => {
    if (unmatched) { unmatched = false; return; }
    clearTimeout(waiting);
    waiting = setTimeout(() => { waiting = 0; unavailable.hidden = false; }, READY_WAIT_MS);
  });
  // The shell cannot reload a frame on another origin through its window: it sets the address again.
  // Also the first load, which starts here, after the listeners above: nothing the frame says is missed.
  const loadFrame = () => {
    unmatched = false;
    clearTimeout(waiting);
    waiting = 0;
    frame.src = address;
  };
  // A file beside the page changed: the frame reloads, and the shell with its drafts stays.
  es.addEventListener("reload", loadFrame);
  loadFrame();
}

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
