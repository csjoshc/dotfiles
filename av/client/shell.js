// The shell's client: the panel, the thread over SSE, and comments on what the user points at, a
// passage they select or an element they click. The shell of a markdown doc, of an HTML page and of
// an app all load it. A doc's text is in the shell, and what is pointed at is read here; an HTML page
// or an app runs in a frame on another origin, and its bridge (bridge.js) reports it from there. Only
// this file files a request, and nothing a frame says has the server run anything: the board's own
// client (av/web/src), which runs in the shell's document, posts a task's actions itself.

import {
  bridgeMessage, cutPassage, drawMarks, highlightMessage, initMessage, keepsRoute, linesOf, modeMessage, onMoved,
  pickKey, pickTarget, quoteRequest, readElement, requestFor, shownText, themeMessage,
} from "./capture.js";

// The server serves this file from /p/<signed id>/client/, so its own URL names the page it
// belongs to. The signed id is the page's whole capability: every call goes under it.
const base = new URL("..", import.meta.url).href.replace(/\/$/, "");
const pageId = base.slice(base.lastIndexOf("/") + 1);
// What the server's kinds registry says about requests, carried on the tag that loads this file:
// the caps a request is cut to, the panel's label for each kind, and the arguments that sum up what
// a request of each kind points at. None is defined here.
const { limits, labels, summaries } = JSON.parse(document.querySelector("script[data-av-kinds]").dataset.avKinds);
// Whether the page is a riddle note's: the server says so on the body, and sends the layout's frame with it
// (pages.py). The built client draws that layout; this file only keeps out of its way.
const riddlePage = document.body.classList.contains("av-riddle");
const statusEl = document.querySelector("#av-status");
const entriesEl = document.querySelector("#av-entries");
const input = document.querySelector("#av-input");
input.maxLength = limits.text;
const statuses = {};
// Request id -> its entry, so a phase can quote what it answers.
const reqs = new Map();
let shown = 0;

const esc = (s) => { const d = document.createElement("div"); d.textContent = s; return d.innerHTML; };
// A kind the page has no label for reads as a chat, as it does in the agent's message.
const reqLabel = (e) => labels[e.kind] || labels.chat;
// What a request points at, in a few words: the first of the arguments its kind is summed up by that
// it holds. "" for one that points at nothing, as a chat does, and for what a store held that is
// no request.
const summary = (request) => {
  const args = request.args || {};
  const held = (summaries[request.kind] || []).find((name) => typeof args[name] === "string" && args[name]);
  return held ? args[held] : "";
};

function addEntry(e) {
  const div = document.createElement("div");
  div.className = "av-e";
  if (e.type === "request") {
    const about = summary(e);
    const sel = about ? `<div class="av-sel">${esc(about)}</div>` : "";
    div.innerHTML = `<div class="av-meta">${esc(reqLabel(e))} <span class="av-tag" data-req="${e.id}"></span></div>${sel}<div class="av-text">${esc(e.text)}</div>`;
    div.dataset.reqEntry = e.id;
    reqs.set(e.id, e);
  } else if (e.type === "phase") {
    div.classList.add("av-phase");
    const quotes = (e.ids || []).map((id) => reqs.get(id)).filter(Boolean)
      .map((r) => `<div class="av-sel">${esc(quoteRequest(r, summaries))}</div>`).join("");
    const txt = e.text ? `<div class="av-text">${esc(e.text)}</div>` : "";
    div.innerHTML = `<div class="av-meta">agent · ${esc(e.phase)}</div>${quotes}${txt}`;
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
// And one, below it, for what went right: never in the red line, which is an alert.
const noteEl = document.querySelector("#av-note");
const say = (line) => {
  noteEl.hidden = true;
  failedEl.textContent = line;
  failedEl.hidden = false;
  unfold();
};
const note = (line) => {
  failedEl.hidden = true;
  noteEl.textContent = line;
  noteEl.hidden = false;
  unfold();
};

// How long a turn waits for the server's answer. Past it the request is given up, so that no button
// stays pending on a server that hangs.
const SEND_TIMEOUT_MS = 30000;
// Files one turn of requests, and says so in the panel when the server did not take it. `kept` is
// where the user still has what they wrote. Resolves to whether the server took the turn.
const file = async (requests, kept) => {
  failedEl.hidden = noteEl.hidden = true;
  let failed;
  try {
    const r = await fetch(`${base}/request`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ requests }),
      signal: AbortSignal.timeout(SEND_TIMEOUT_MS),
    });
    if (r.ok) return true;
    // A 4xx answer is a refusal, and its {done, said} body holds the server's reason. The same
    // requests would be refused again, so that line does not say to send again.
    const body = r.status >= 400 && r.status < 500 ? (await r.text()).trim() : "";
    let reason = "";
    try { reason = JSON.parse(body)?.said ?? ""; } catch { /* not the refusal shape */ }
    reason = reason || body;
    failed = reason ? `${reason}. ${kept}.` : `the server answered ${r.status}. ${kept}; send again.`;
  } catch (error) {
    // The wait ran out. The server may hold the turn all the same, so the line does not say it was not sent.
    if (error.name === "TimeoutError") {
      say(`May not have been sent: the page server did not answer within ${SEND_TIMEOUT_MS / 1000} seconds. ${kept}. ` +
        "Check the conversation before retrying: sending again can create a duplicate.");
      return false;
    }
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
  if (snap.replay) { entriesEl.innerHTML = ""; reqs.clear(); shown = 0; }
  const fresh = snap.entries.slice(shown);
  fresh.forEach(addEntry);
  shown = snap.entries.length;
  // Not what a replay brings back: that was there to read before the reload.
  if (!snap.replay && fresh.some((e) => e.type === "phase")) answered();
  Object.assign(statuses, Object.fromEntries(
    Object.entries(snap.requests).map(([k, v]) => [k, v.status])));
  refreshTags();
  statusEl.textContent = !snap.agentConnected ? "waiting for an agent"
    : snap.agentPulls ? "agent reads requests at its next turn" : "agent connected";
  // The pill's words are short; its tooltip says what they mean for what is sent.
  statusEl.title = !snap.agentConnected
    ? "No agent has this page open yet. What you send waits here, and the agent reads it once it opens the page."
    : snap.agentPulls ? "An agent has this page open, and reads what you send at the start of its next turn."
      : "An agent has this page open: what you send reaches it now.";
  statusEl.classList.toggle("av-on", snap.agentConnected);
  // Handed on as `doc` and `thoughts` are, for what else on the page shows whether an agent is connected.
  document.dispatchEvent(new CustomEvent("av:thread", { detail: snap }));
});
// A doc's new render in the place of its old one, drawn around the nodes of the doc in `kept`. With none,
// the old render is replaced whole. A kept node is never taken out of the page, and neither is an element
// it stands in: a field loses its undo history as it leaves the page, even when the same field is put back
// (so does one moved with `moveBefore`, in Chrome 157). All else of the old render goes, and the new render
// stands whole ahead of what was kept. Where a kept node belongs in it the shell does not know: whoever
// kept the node arranges the new render around it when the shell then asks.
const redraw = (doc, html, kept) => {
  if (!kept.length) { doc.innerHTML = html; return; }
  const clear = (parent) => {
    for (const node of [...parent.childNodes]) {
      if (kept.includes(node)) continue;
      if (kept.some((keeper) => node.contains(keeper))) clear(node);
      else node.remove();
    }
  };
  clear(doc);
  doc.insertAdjacentHTML("afterbegin", html);
};
es.addEventListener("doc", (ev) => {
  const doc = document.querySelector(".av-doc");
  if (!doc) return;
  const drawn = JSON.parse(ev.data);
  // The draw is about to be made: a listener hears of it here, as `av:beforedoc`, with the event's payload
  // as `drawn` and with `keep(node, place)`, which it calls for a node of the doc that must not leave the
  // page. `place`, when the keeper gives one, is its own function that puts the node where it belongs in
  // the new render.
  const kept = [];
  document.dispatchEvent(new CustomEvent("av:beforedoc", { detail: { drawn, keep: (node, place) => kept.push({ node, place }) } }));
  const stays = kept.filter(({ node }) => node instanceof Node && node !== doc && doc.contains(node));
  redraw(doc, drawn.html, stays.map(({ node }) => node));
  // The revision drawn, so a doc page's client can tell which file this render is of.
  if (drawn.rev !== undefined) doc.dataset.rev = drawn.rev;
  // Each kept node takes its place before the marks and before the draw is told: both read the doc, and
  // until then what was kept stands after the new render. A keeper that throws is reported as an error no
  // script caught, and the draw goes on.
  for (const { place } of stays) {
    if (typeof place !== "function") continue;
    try { place(); } catch (error) { reportError(error); }
  }
  // The text the marks were on is gone with the old render.
  mark();
  // The draw is done: the client hears of it here, with the event's payload as it came.
  document.dispatchEvent(new CustomEvent("av:doc", { detail: drawn }));
});
// The layout comes with the page: when the doc became a riddle note, or is one no longer, the page is loaded
// again and the server sends the other layout. An event that names no layout changes none. This hears the
// event as it is handed on above, once the doc's new text is in place.
document.addEventListener("av:doc", (e) => {
  if (e.detail.layout === (riddlePage ? "plain" : "riddle")) location.reload();
});
// A note's thoughts, handed on as they came. The page has this one stream, so what shows them listens on the
// document for `av:thoughts`.
es.addEventListener("thoughts", (ev) => {
  document.dispatchEvent(new CustomEvent("av:thoughts", { detail: JSON.parse(ev.data) }));
});
// The stream reconnects by itself. An `open` after an `error` means the server was away and is back:
// the shell reloads, so it shows what the server serves now. The drafts and the comment being typed
// come back from the page's own store.
// Not the board's page: its client rides a drop out, catches up from the stream's snapshot and
// offers a newer build itself; the thread's replay brings the panel up to date.
let lost = false;
es.addEventListener("error", () => { lost = true; });
es.addEventListener("open", () => { if (lost && !document.querySelector("#board-root")) location.reload(); });

// Send is pending while its request is out: `aria-busy`, the hook .av-button's style reads (pages.py), and
// words that say so, as its label and in the status line: a screen reader reads out a status line's new
// words, and not a button's new name. No press and no Enter sends again until the answer, or until the wait
// for one runs out (SEND_TIMEOUT_MS); not disabled, so focus stays on it.
const sendButton = document.querySelector("#av-form .av-button");
const sendLabel = sendButton.textContent;
const SENDING = "Sending…";
// The words wait this long: a send is answered in about 5 ms, and words set at once would show for a
// frame at most, as a blink of a wider button, a narrower box and a line above them.
const SAYS_AFTER_MS = 150;
const send = async () => {
  const text = input.value.trim();
  if (!text || sendButton.getAttribute("aria-busy") === "true") return;
  input.value = "";
  sendButton.setAttribute("aria-busy", "true");
  const says = setTimeout(() => {
    sendButton.textContent = SENDING;
    // Progress neither opens a folded panel nor replaces a newer outcome from another action.
    if (failedEl.hidden && noteEl.hidden) {
      noteEl.textContent = SENDING;
      noteEl.hidden = false;
    }
  }, SAYS_AFTER_MS);
  const taken = await file([{ kind: "chat", text }], "Your message is back in its box");
  clearTimeout(says);
  sendButton.removeAttribute("aria-busy");
  sendButton.textContent = sendLabel;
  // The status line's words go with the send, unless something else was said there meanwhile. Where the
  // send failed, the alert has taken the line's place already.
  if (noteEl.textContent === SENDING) { noteEl.hidden = true; noteEl.textContent = ""; }
  if (taken) return;
  // Ahead of whatever was typed while the request was out.
  input.value = input.value ? `${text}\n${input.value}` : text;
};
input.addEventListener("keydown", (e) => {
  // An Enter pressed while an IME composes ends the candidate, it sends nothing.
  if (e.isComposing) return;
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
});
// The form's submit never navigates: Send is the fetch above. Stopping it is the client's, not an
// inline handler's — the board's policy refuses inline script, and a submit that ran would reload
// the page.
document.querySelector("#av-form").addEventListener("submit", (e) => e.preventDefault());
sendButton.addEventListener("click", send);

// Comments on what the user points at: a passage with the text on each side of it, or an element
// with what the page says of it, each value cut to its cap.
const caps = limits.args;
// A doc's rendered text. The shell of an HTML page has none: that page's text is in the frame. The
// board's page has none either, but the board's own elements fill the shell's document, so that is
// read here as a doc's is — minus the panel, the comment box and the marks, which are the shell's
// chrome, never the page's.
const doc = document.querySelector(".av-doc") || (document.querySelector("#board-root") ? document.body : null);
const panel = document.querySelector("#av-panel");
const box = document.querySelector("#av-comment");
// The header's own parts: what the page is and the cluster, and the help they open. Its zone between
// them is the page's: the board's tools stand there, and are pointed at as the board's other elements are.
const own = [...document.querySelectorAll("#av-where, #av-cluster, #av-help-dialog")];
const shellOwn = (target) => panel.contains(target) || box.contains(target) || own.some((part) => part.contains(target));
// Whether `target` is the shell's own chrome and never the page's: it can be only on the board's
// page, where the document read for picking is the body's.
const chrome = (target) => Boolean(target) && doc === document.body && shellOwn(target);
const ctext = box.querySelector("textarea");
ctext.maxLength = limits.text;
const aboutEl = box.querySelector(".av-about");
// What the comment box is about: the request it would make, as {kind, args}, and where that is in
// a doc, an element or a range, for its mark.
let pending = null;
let pendingAt = null;
// The comment being typed is kept beside the drafts as it is typed, with what it is about and where
// the box was, so a reload brings the box back as it was.
const typingKey = `av-comment:${pageId}`;
const hide = () => {
  box.style.display = "none";
  pending = null;
  pendingAt = null;
  sessionStorage.removeItem(typingKey);
};
// The box takes the keyboard as it opens: it opens only for what the user did with the Comment toggle on.
const openBox = (request, at, left, top, text) => {
  pending = request;
  pendingAt = at;
  // The box says what it is about. Set here alone, with the target, and as text: it is page data.
  aboutEl.textContent = summary(request);
  box.style.display = "block";
  box.style.left = left;
  box.style.top = top;
  ctext.value = text;
  ctext.focus();
};
ctext.addEventListener("input", () => {
  const typing = { text: ctext.value, ...pending, left: box.style.left, top: box.style.top };
  sessionStorage.setItem(typingKey, JSON.stringify(typing));
});
try {
  const typing = JSON.parse(sessionStorage.getItem(typingKey));
  // Kept when the registry can sum up what it is about. Where that was in the page is not kept.
  if (typing && typeof typing.text === "string" && summary(typing)) {
    openBox({ kind: typing.kind, args: typing.args }, null, typing.left, typing.top, typing.text);
  }
} catch { /* nothing usable was kept */ }
// What the user pointed at, in the doc or in the frame, as a checked `selected` or `picked` message.
// It sets what the comment box is about, and nothing more: the comment's text, Add and Send stay the
// user's. Pointing at something new starts a new comment, so what was typed for the last one goes
// with it.
const point = (message, at, left, top) => {
  sessionStorage.removeItem(typingKey);
  openBox(requestFor(message), at, left, top, "");
};

// The frame of an HTML page. Its address gives its origin, which the shell uses both ways: the only
// origin a message is taken from, and the only one a message is posted to.
const frame = document.querySelector(".av-frame");
const frameOrigin = frame && new URL(frame.dataset.src).origin;
const tellFrame = ({ message, origin }) => frame.contentWindow.postMessage(message, origin);

// Whether `url` is a page route this very server answers: a shell on its port, under 127.0.0.1 or a
// page's own hostname. Only such an address is followed from what a page said.
const servedHere = (url) => {
  const target = typeof url === "string" && URL.canParse(url) ? new URL(url) : null;
  return Boolean(target && target.protocol === "http:" && target.port === location.port
    && (target.hostname === "127.0.0.1" || target.hostname.endsWith(".localhost"))
    && target.pathname.startsWith("/p/"));
};

// The theme toggle: light or dark, whatever the system says. The choice is one for every page: the
// server holds it and serves each shell with it on the root, where the palette's variables read it,
// and a press posts it there. Each page has an origin of its own, so no store of the browser would
// reach them all. A page that is open takes a choice made on another at its next load. A press that
// lands on the system's own setting forgets the choice, so the pages follow the system again. A frame
// is told the choice: a page av wrote follows it, and the frame's own `color-scheme` passes it to a
// page that asks the browser which scheme is preferred.
const THEMES = ["light", "dark"];
const systemDark = matchMedia("(prefers-color-scheme: dark)");
let theme = THEMES.find((name) => name === document.documentElement.dataset.avTheme) ?? "";
const showTheme = () => {
  const root = document.documentElement;
  if (theme) root.dataset.avTheme = theme; else delete root.dataset.avTheme;
  root.dataset.avShown = theme || (systemDark.matches ? "dark" : "light");
  document.querySelector("#av-theme").setAttribute("aria-label", `Switch to ${root.dataset.avShown === "dark" ? "light" : "dark"} theme`);
  if (!frame) return;
  frame.style.colorScheme = theme;
  if (frame.contentWindow) tellFrame(themeMessage(frameOrigin, theme));
};
document.querySelector("#av-theme").addEventListener("click", () => {
  const next = document.documentElement.dataset.avShown === "dark" ? "light" : "dark";
  theme = next === (systemDark.matches ? "dark" : "light") ? "" : next;
  showTheme();
  // A choice the server did not take holds on this page until its next load.
  fetch(`${base}/theme`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ theme }),
  }).catch(() => {});
});
systemDark.addEventListener("change", showTheme);
showTheme();

// The header's height, for what stands under it: the panel, the board and a frame fill the rest of the
// window (pages.py). Measured, since a narrow window wraps the header onto more rows.
const bar = document.querySelector("#av-bar");
const measureBar = () => document.documentElement.style.setProperty("--av-bar-h", `${bar.getBoundingClientRect().height}px`);
new ResizeObserver(measureBar).observe(bar);
measureBar();

// The one help of every page, a modal the header's help button opens (pages.py). A page whose client has
// help of its own hears the press as `av:help`, takes it with preventDefault, and fills the help's body
// itself (web/src/components/HelpOverlay.jsx). Every other page shows the shell's keys there.
const helpDialog = document.querySelector("#av-help-dialog");
const helpBody = helpDialog.querySelector("#av-help-body");
const SHELL_KEYS = [
  ["c", "Turn Comment on or off: point at a passage or an element to comment on it"],
  ["Esc", "Turn Comment off, and close the comment box"],
  ["Enter", "Send the message you typed"],
  ["Shift+Enter", "A new line in the message"],
  ["Cmd/Ctrl+Enter", "Add the comment you typed to the drafts"],
];
const keyTable = (rows) => {
  const table = document.createElement("dl");
  table.className = "av-keys";
  for (const [press, label] of rows) {
    const key = document.createElement("dt");
    key.append(Object.assign(document.createElement("kbd"), { textContent: press }));
    table.append(key, Object.assign(document.createElement("dd"), { textContent: label }));
  }
  return table;
};
document.querySelector("#av-help").addEventListener("click", () => {
  if (!document.dispatchEvent(new CustomEvent("av:help", { cancelable: true }))) return;
  helpDialog.querySelector("#av-help-title").textContent = "Keyboard shortcuts";
  helpBody.replaceChildren(keyTable(SHELL_KEYS));
  helpDialog.showModal();
});
helpDialog.querySelector(".av-help-close").addEventListener("click", () => helpDialog.close());
// A press on the scrim, which is the dialog's own box outside its content, closes it.
helpDialog.addEventListener("click", (e) => { if (e.target === helpDialog) helpDialog.close(); });

// The header's text size: the root's font size as a per cent, 80 to 150 in steps of 10, kept in the
// page origin's storage. Every size of a page's text is in rem, so it follows; the panel, in px, is
// left alone. The board brings its own, with its keys (web/src/zoom.js, the same steps), into the same
// place; a framed page's text is the frame's, and the server hides the place there.
const textSlot = document.querySelector("#av-text");
if (!document.querySelector("#board-root") && !textSlot.hidden) {
  const TEXT_KEY = "av-text-size";
  const [LEAST, MOST, STEP_BY] = [80, 150, 10];
  let size = Number.parseInt(localStorage.getItem(TEXT_KEY), 10);
  if (!(size >= LEAST && size <= MOST && size % STEP_BY === 0)) size = 100;
  const button = (id, label, tip) => {
    const made = document.createElement("button");
    Object.assign(made, { id, type: "button", className: "av-icon", textContent: label, title: tip });
    made.setAttribute("aria-label", tip);
    textSlot.append(made);
    return made;
  };
  const smaller = button("zoom-out", "A−", "Make the text smaller");
  const reset = button("zoom-reset", "100%", "Back to the text's own size");
  const larger = button("zoom-in", "A+", "Make the text larger");
  const showSize = () => {
    document.documentElement.style.fontSize = size === 100 ? "" : `${size}%`;
    reset.textContent = `${size}%`;
    smaller.setAttribute("aria-disabled", String(size <= LEAST));
    larger.setAttribute("aria-disabled", String(size >= MOST));
    if (size === 100) localStorage.removeItem(TEXT_KEY); else localStorage.setItem(TEXT_KEY, String(size));
  };
  const step = (by) => { size = Math.min(MOST, Math.max(LEAST, size + by * STEP_BY)); showSize(); };
  smaller.addEventListener("click", () => step(-1));
  larger.addEventListener("click", () => step(1));
  reset.addEventListener("click", () => { size = 100; showSize(); });
  showSize();
}

// The panel's edge: dragged, or moved by the arrow keys. The stylesheet holds the limits, so the
// width asked for is set as it is, and what is kept and said is the width the panel then has.
const sizeKey = "av-panel-width";
const size = document.querySelector("#av-size");
const STEP = 16; // pixels an arrow key moves the edge
// The width the panel and the page share: the window's, less a scrollbar that takes room.
const across = () => document.documentElement.clientWidth;
const setWidth = (px) => {
  if (px) document.documentElement.style.setProperty("--av-panel-width", `${px}px`);
  // A separator says where it is as a share of what it divides.
  size.setAttribute("aria-valuenow", String(Math.round(100 * panel.clientWidth / across())));
};
// Kept and set is the width the panel got: one asked for past a limit would return in a wider window.
const keepWidth = () => {
  setWidth(panel.clientWidth);
  localStorage.setItem(sizeKey, String(panel.clientWidth));
};
size.addEventListener("pointerdown", (e) => {
  if (e.button !== 0) return;
  // Captured: its moves come here while it is over the frame, a window of another origin.
  size.setPointerCapture(e.pointerId);
  size.classList.add("av-held");
  // No text is selected by the drag.
  e.preventDefault();
});
size.addEventListener("pointermove", (e) => {
  if (size.hasPointerCapture(e.pointerId)) setWidth(across() - e.clientX);
});
size.addEventListener("lostpointercapture", () => { size.classList.remove("av-held"); keepWidth(); });
size.addEventListener("keydown", (e) => {
  // The panel is on the right: its edge moved left widens it.
  const wider = { ArrowLeft: 1, ArrowRight: -1 }[e.key];
  if (!wider) return;
  e.preventDefault();
  setWidth(panel.clientWidth + wider * STEP);
  keepWidth();
});
addEventListener("resize", () => setWidth());
setWidth(Number(localStorage.getItem(sizeKey)));

// The fold button: the panel, or a rail that holds the button alone. With no choice made a window
// too narrow for panel and page side by side opens folded. The choice is kept as the theme's is.
const foldKey = "av-panel";
const FOLDS = ["folded", "open"];
const fold = document.querySelector("#av-fold");
// Narrower than the panel's 320px and a page of 400px beside it.
const narrow = matchMedia("(max-width: 719px)");
let folding = FOLDS.find((name) => name === localStorage.getItem(foldKey)) ?? "";
// With no kept choice a page that serves the panel folded — the board's, which gives the page the
// room — is folded whatever the window's width; every other is folded only in a narrow one. Read
// once, before showPanel rewrites the mark: a window that turns wide again folds the board's panel too.
const servedFolded = document.documentElement.dataset.avPanel === "folded";
const given = () => servedFolded || narrow.matches;
let folded = folding ? folding === "folded" : given();
// The agent answered while the panel was folded, and the panel has not been opened since.
let unread = false;
const showPanel = () => {
  const root = document.documentElement;
  if (folded) root.dataset.avPanel = "folded"; else delete root.dataset.avPanel;
  unread &&= folded;
  fold.classList.toggle("av-unread", unread);
  fold.setAttribute("aria-expanded", String(!folded));
  const leads = unread ? "Show the panel: the agent answered" : "Show the panel";
  fold.setAttribute("aria-label", folded ? leads : "Hide the panel");
  // The edge is back with the panel, and says where it is now.
  setWidth();
};
fold.addEventListener("click", () => {
  folded = !folded;
  // A press that lands on what the window gives anyway forgets the choice, as the theme's does.
  folding = folded === given() ? "" : folded ? "folded" : "open";
  if (folding) localStorage.setItem(foldKey, folding); else localStorage.removeItem(foldKey);
  showPanel();
});
narrow.addEventListener("change", () => {
  if (folding) return;
  folded = given();
  showPanel();
});
// A folded panel opens for what only it shows and the user must act on: a draft to send, the line
// that says what went wrong. The kept choice stays for the next page.
const unfold = () => {
  if (!folded) return;
  folded = false;
  showPanel();
};
// An answer does not open the panel, folded to read the page: the button says one waits.
const answered = () => {
  if (!folded) return;
  unread = true;
  showPanel();
};
showPanel();

// Drafts: comments wait here and go to the agent together, as one message. They live in
// sessionStorage so a reload or a re-render of the doc doesn't lose unsent ones.
const draftsEl = document.querySelector("#av-drafts");
const listEl = draftsEl.querySelector("ul");
const sendAll = draftsEl.querySelector(".av-send-all");
const draftKey = `av-drafts:${pageId}`;
let drafts = [];
try {
  const stored = JSON.parse(sessionStorage.getItem(draftKey)) || [];
  // A store may hold anything: a draft is kept when the registry can sum up what it is about.
  drafts = stored.filter((d) => d && typeof d.text === "string" && summary(d));
} catch { drafts = []; }

// The target of every draft made since the page opened is marked while the draft waits. In a doc
// the shell draws the marks over its own text, with an outline around the element a click would
// point at; in a frame the bridge draws them, told which targets. A draft a reload brought back is
// listed and not marked: where its target was is not kept, and nothing is looked for again.
const marks = document.querySelector(".av-marks");
const places = new WeakMap(); // draft -> the element or the range of the doc it is about
let hovered = null;
const mark = () => {
  if (frame) tellFrame(highlightMessage(frameOrigin, drafts));
  else if (doc) drawMarks(marks, drafts.flatMap((made) => places.get(made) ?? []), hovered);
};

// The Comment toggle is the one switch of picking: while it is on, a click points at an element and
// does not reach the page, and a selection is a passage to comment on. Every page opens with it off:
// a selection made to copy, or a double-click, opens no box. Pressing it, or `c`, turns picking on or
// off. Esc, in the shell or in the frame, turns it off, and clicks are the page's again.
const toggle = document.querySelector("#av-pick");
let picking = toggle.getAttribute("aria-pressed") === "true";
const setPicking = (on) => {
  // A riddle note's page has its own menu for a selection, so nothing there turns picking on.
  if (on && riddlePage) return;
  picking = on;
  toggle.setAttribute("aria-pressed", String(on));
  hovered = null;
  if (frame) tellFrame(modeMessage(frameOrigin, on ? "pick" : "interact"));
  else mark();
  // The client mirrors the toggle from this event; it cannot turn it on or off itself.
  document.dispatchEvent(new CustomEvent("av:picking", { detail: { on } }));
};
toggle.addEventListener("click", () => setPicking(!picking));
// Esc pressed in the shell, where the keyboard is after a click, closes the comment box as well.
// `c` presses the Comment toggle from the keyboard, in the shell as in the page by way of the bridge.
// Neither while the help is open: its Esc closes the help alone, and the page behind it keeps its comment.
document.addEventListener("keydown", (e) => {
  if (document.querySelector("#av-help-dialog")?.open) return;
  if (e.key === "Escape") { hide(); setPicking(false); }
  else if (pickKey(e)) setPicking(!picking);
});
// The client turns Comment off through the seam alone: the toggle is the shell's.
document.addEventListener("av:edit", () => setPicking(false));

// What `doc` holds that is never text the page shows: source the browser runs or keeps aside.
const NEVER_SHOWN = "script, style, noscript, template";
// Where the comment box opens for what was pointed at in a doc: by the pointer, inside the window.
const byThePointer = (e) => [Math.min(e.clientX, innerWidth - 300) + "px", (e.clientY + 10) + "px"];

// A mouse release that selected nothing is a click away from the comment, and closes the box. Not
// one in the panel: a full turn is sent or thinned there while the comment waits in the box.
const clickedAway = (e) => { if (!shellOwn(e.target)) hide(); };

// The mouse press under way selected a passage: the click that ends it points at no element.
let selecting = false;
document.addEventListener("mousedown", () => { selecting = false; }, true);

document.addEventListener("mouseup", (e) => {
  if (box.contains(e.target)) return;
  const sel = window.getSelection();
  if (!picking || !doc || !sel || sel.isCollapsed || !doc.contains(sel.anchorNode) || chrome(sel.anchorNode)) {
    clickedAway(e);
    return;
  }
  // Cut at the two ends of the selection's range: the place selected, not the first place with
  // the same words. Not sel.toString(): it adds line breaks between blocks that the text lacks.
  const range = sel.getRangeAt(0);
  const shown = shownText(doc, NEVER_SHOWN, range);
  const passage = cutPassage(shown.text, shown.start, shown.end, caps.comment);
  // What the doc's own capture reads is checked as a frame's message is. A double-click between
  // words selects only whitespace, and a selection in the panel no text of the page: nothing the
  // agent could find.
  const message = bridgeMessage({ type: "selected", passage }, caps);
  if (!message) { clickedAway(e); return; }
  selecting = true;
  // The lines of the file the passage is in are read here, after the check: only a doc has them.
  point({ ...message, lines: linesOf(doc, range) }, range.cloneRange(), ...byThePointer(e));
});

if (doc) {
  // On the board's page a click means the component it lands in — the card, the tool, the field —
  // not the span or icon inside it: the named ancestor is the target. The page's elements are the
  // only ones with ids, so `closest` stops there and never reaches the panel's or the box's.
  const pointed = (target) => (doc === document.body ? target.closest?.("[id]") ?? target : target);
  // In the capture phase, before any handler of the page: a click made to point follows no link and
  // presses nothing of the page — a bubble listener would reach it only after the page's own did.
  doc.addEventListener("click", (e) => {
    if (!picking) return;
    // A click on the shell's own chrome stays the panel's and the box's, and one in the edit box
    // stays the box's: it kept its presses for itself when this listener still heard the bubble.
    if (chrome(e.target) || e.target.closest?.("#av-edit-box")) return;
    e.preventDefault();
    e.stopPropagation();
    const target = pickTarget(pointed(e.target), doc);
    if (selecting || !target) return;
    const message = bridgeMessage({ type: "picked", ...readElement(target, NEVER_SHOWN, caps.element) }, caps);
    if (message) point(message, target, ...byThePointer(e));
  }, true);
  doc.addEventListener("mouseover", (e) => {
    if (!picking) return;
    const target = pickTarget(pointed(e.target), doc);
    hovered = chrome(target) ? null : target;
    mark();
  });
  doc.addEventListener("mouseleave", () => { hovered = null; mark(); });
  onMoved(doc, mark);
}

if (frame) {
  const address = frame.dataset.src;
  // Whether the frame holds an app: the server says so on the frame. A comment on an app keeps the
  // route it was made on, which tells the app's screens apart. One on an HTML file carries none,
  // unless a link took the frame to another file than the one it opened at.
  const app = frame.hasAttribute("data-app");
  const opened = new URL(address).pathname;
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
      tellFrame(initMessage(frameOrigin, limits, picking ? "pick" : "interact"));
      tellFrame(themeMessage(frameOrigin, theme));
    } else if (message.type === "escape") {
      // Esc in the page turns the toggle off and closes no box: nothing a page says discards a comment.
      setPicking(false);
    } else if (message.type === "pick-toggle") {
      setPicking(!picking);
    } else if (message.type === "open") {
      // A link in the page to another of av's pages, which a frame cannot follow itself: the shell
      // follows it in place of its own page. But only the route this very server answers — what the
      // frame posted is page data, not a destination it chooses for the reader.
      if (servedHere(message.url)) location.href = new URL(message.url).href;
    } else if (!pending) {
      // Taken only while the box is closed: an open box is about what it shows, so a page that names
      // another target after the user's click changes neither what is filed nor what was typed.
      // And only while the toggle is on. Any script in the frame can post a report at any time: with
      // the toggle off the user is using the page, and nothing it says opens a box or moves the keyboard.
      if (!picking) return;
      if (!keepsRoute(message.route, app, opened)) delete message.route;
      // The frame says what was pointed at, not where: the box opens in the frame's corner by the
      // panel, and inside the window when the frame is narrower than the box.
      const corner = frame.getBoundingClientRect();
      point(message, null, Math.max(0, corner.right - 300) + "px", (corner.top + 10) + "px");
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

const showDrafts = () => {
  sessionStorage.setItem(draftKey, JSON.stringify(drafts));
  listEl.replaceChildren(...drafts.map((d, i) => {
    const li = document.createElement("li");
    const body = document.createElement("div");
    const about = summary(d);
    const quote = document.createElement("div");
    quote.className = "av-quote";
    quote.textContent = `"${about}"`;
    const note = document.createElement("div");
    note.textContent = d.text;
    body.append(quote, note);
    const drop = document.createElement("button");
    drop.className = "av-drop";
    drop.textContent = "Remove";
    drop.setAttribute("aria-label", `Remove comment on "${about.slice(0, 40)}"`);
    // The panel's line was about the drafts as they were: a full turn, or one refused.
    drop.addEventListener("click", () => { drafts.splice(i, 1); failedEl.hidden = true; showDrafts(); });
    li.append(body, drop);
    return li;
  }));
  sendAll.textContent = drafts.length === 1 ? "Send 1 comment" : `Send ${drafts.length} comments`;
  // One filled Send at a time: while comments wait, theirs is the panel's, and the message's is outlined.
  if (drafts.length) sendButton.removeAttribute("data-variant");
  else sendButton.dataset.variant = "primary";
  draftsEl.hidden = drafts.length === 0;
  // Also the drafts a reload brought back: they wait in a panel that may have been kept folded.
  if (drafts.length) unfold();
  // A draft removed or sent is marked no more.
  mark();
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
  const made = { kind: pending.kind, text: ctext.value.trim(), args: pending.args };
  if (pendingAt) places.set(made, pendingAt);
  drafts.push(made);
  showDrafts();
  hide();
};
box.querySelector(".av-cancel").addEventListener("click", hide);
box.querySelector(".av-add").addEventListener("click", draft);
const sendNow = box.querySelector(".av-now");
sendNow.addEventListener("click", async () => {
  if (!pending || !ctext.value.trim()) return hide();
  const request = pending;
  sendNow.disabled = true;
  const taken = await file([{ kind: request.kind, text: ctext.value.trim(), args: request.args }],
    "Your comment is still in its box");
  sendNow.disabled = false;
  // The box closes once the server has the comment, unless the user has pointed at something new.
  if (taken && pending === request) hide();
});
ctext.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); draft(); }
});
showDrafts();
