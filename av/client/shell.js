// The shell's client: the panel, the thread over SSE, and comments on what the user points at, a
// passage they select or an element they click. The shell of a markdown doc, of an HTML page and of
// an app all load it. A doc's text is in the shell, and what is pointed at is read here; an HTML page
// or an app runs in a frame on another origin, and its bridge (bridge.js) reports it from there. Only
// this file files a request, and only it has the server run a step of a board, start, cancel or reply
// to a task from the panel, create a task, show a task's changes, or merge a pull request.

import {
  MERGE, answeredMessage, bridgeMessage, cancelBody, cancelPlanOf, cancelSays, confirmBody, cutPassage, drawMarks,
  highlightMessage, initMessage, keepsRoute, linesOf, mergeOf, modeMessage, onMoved, passkeyWindow, pickKey, pickTarget,
  quoteRequest, readElement, requestFor, sectionOf, shownText, startBody, startPlanOf, stepBody, takesAsk, themeMessage,
} from "./capture.js";

// The verbs of a board's Reply, View changes and New task buttons: the shell opens the Reply section of its
// panel, the task's diff page, or the New task section, and no such press is a step. The New task button
// holds NEW_BEAD where a task's button holds its bead (board/state.py NEW_TASK, NEW_BEAD).
const REPLY = "reply";
const DIFF = "diff";
const NEW_TASK = "new_task";
const NEW_BEAD = "new";

// The server serves this file from /p/<signed id>/client/, so its own URL names the page it
// belongs to. The signed id is the page's whole capability: every call goes under it.
const base = new URL("..", import.meta.url).href.replace(/\/$/, "");
const pageId = base.slice(base.lastIndexOf("/") + 1);
// What the server's kinds registry says about requests, carried on the tag that loads this file:
// the caps a request is cut to, the panel's label for each kind, and the arguments that sum up what
// a request of each kind points at. A board's page carries `steps` as well: the verbs the server
// runs on a press, and the caps of a press's fields. None is defined here.
const { limits, labels, summaries, steps } = JSON.parse(document.querySelector("script[data-av-kinds]").dataset.avKinds);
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
    // A 4xx answer is a refusal, and its body is the server's reason. The same requests would be
    // refused again, so that line does not say to send again.
    const reason = r.status >= 400 && r.status < 500 ? (await r.text()).trim() : "";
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
// Whether `target` is the shell's own chrome and never the page's: it can be only on the board's
// page, where the document read for picking is the body's.
const chrome = (target) => Boolean(target) && doc === document.body && (panel.contains(target) || box.contains(target));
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
// page's own hostname. Only such an address is followed or opened from what a page or a post said.
const servedHere = (url) => {
  const target = typeof url === "string" && URL.canParse(url) ? new URL(url) : null;
  return Boolean(target && target.protocol === "http:" && target.port === location.port
    && (target.hostname === "127.0.0.1" || target.hostname.endsWith(".localhost"))
    && target.pathname.startsWith("/p/"));
};

// One post of the shell to its server, as the page's own: {ok, answer} with what the server
// answered, or {ok: false, said} with why there is none. An answer that is not 200 is the server's
// refusal, and its body the reason.
const post = async (route, body) => {
  try {
    const r = await fetch(`${base}/${route}`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (r.ok) return { ok: true, answer: await r.json() };
    return { ok: false, said: (await r.text()).trim() || `the server answered ${r.status}` };
  } catch {
    return { ok: false, said: "the page server did not answer" };
  }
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
  post("theme", { theme });
});
systemDark.addEventListener("change", showTheme);
showTheme();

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
// room — starts folded whatever the window's width; every other starts folded only in a narrow one.
let folded = folding ? folding === "folded" : document.documentElement.dataset.avPanel === "folded" || narrow.matches;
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
  folding = folded === narrow.matches ? "" : folded ? "folded" : "open";
  if (folding) localStorage.setItem(foldKey, folding); else localStorage.removeItem(foldKey);
  showPanel();
});
narrow.addEventListener("change", () => {
  if (folding) return;
  folded = narrow.matches;
  showPanel();
});
// A folded panel opens for what only it shows and the user must act on: a draft to send, a pull
// to confirm, the line that says what went wrong. The kept choice stays for the next page.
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
document.addEventListener("keydown", (e) => {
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
const clickedAway = (e) => { if (!panel.contains(e.target)) hide(); };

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
  doc.addEventListener("click", (e) => {
    if (!picking) return;
    // A click on the shell's own chrome stays the panel's and the box's; one made to point follows
    // no link and presses nothing of the page.
    if (chrome(e.target)) return;
    e.preventDefault();
    const target = pickTarget(e.target, doc);
    if (selecting || !target) return;
    const message = bridgeMessage({ type: "picked", ...readElement(target, NEVER_SHOWN, caps.element) }, caps);
    if (message) point(message, target, ...byThePointer(e));
  });
  doc.addEventListener("mouseover", (e) => {
    if (!picking) return;
    const target = pickTarget(e.target, doc);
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
  // Whether the frame holds a project's board, the page av generates: the server says so on the
  // frame, and runs a step or a merge for no other page whatever a client does.
  const board = frame.hasAttribute("data-board");
  // What a press on a board button may hold: a step the server runs, the merge the panel confirms, the
  // Reply its box sends, View changes, which opens the task's diff page, or New task, which opens its section.
  const press = board && steps ? { verbs: [...steps.verbs, MERGE, REPLY, DIFF, NEW_TASK], caps: steps.caps } : null;
  // A Copy attach command answers the command alone: the panel puts it on the clipboard, and says so. Where the
  // browser refuses, the panel shows the command to copy by hand.
  const copyAttach = async (command) => {
    try {
      await navigator.clipboard.writeText(command);
      note("Copied. Paste it in any terminal to continue this conversation.");
    } catch {
      say(`Not copied: the browser refused the clipboard. Paste this in any terminal to continue this conversation: ${command}`);
    }
  };
  // Has the server run the step of a press, and tells the frame what bd answered, for the pressed
  // button to show. No request is filed: no agent is part of a step. What bd refused is also said in
  // the panel's line, which a reload of the frame leaves where it is.
  const run = async (step) => {
    failedEl.hidden = noteEl.hidden = true;
    const got = await post("act", step);
    const told = answeredMessage(frameOrigin, step, got.ok ? got.answer : { done: false, said: got.said });
    if (frame.contentWindow) tellFrame(told);
    if (!told.message.done) say(`Not done (${step.verb} ${step.bead}): ${told.message.said || "bd gave no answer"}`);
    else if (step.verb === "terminal" && told.message.said) await copyAttach(told.message.said);
  };

  // The merge section of the panel: the one place a pull request is merged from. It is in the shell,
  // so no script of the framed page can read it or press in it. A press on the board's Merge button
  // only opens it, and gives it a bead: the pull shown is the one the server read for that bead, and
  // Confirm posts that bead and the number shown. The server checks that the post is the shell's own,
  // and then waits for the owner's passkey: Confirm opens a small window on localhost (passkey.py says
  // why there), which asks the browser for it and hands the server the answer. The section learns what
  // came of the merge from the server's answer to its own post, not from that window.
  const mergeEl = document.querySelector("#av-merge");
  const mergeSaid = mergeEl.querySelector(".av-merge-said");
  const confirm = mergeEl.querySelector(".av-confirm");
  const cancel = mergeEl.querySelector(".av-cancel");
  // What the section is open for, {bead, pull, passkey, over}; `pull` is null until the server has answered,
  // and `over` is set once there is no Confirm left to press: the merge was answered, or no pull was
  // read. Until then the section is about that one pull, and a further report from the page changes
  // nothing in it, so a page cannot swap the pull under a Confirm about to be pressed.
  let merging = null;
  // How long Confirm takes no press after it shows a pull: a click already on its way to something
  // else when the section opened, or changed to another pull, confirms nothing.
  const SETTLE_MS = 1000;
  const showPull = (pull) => {
    for (const el of mergeEl.querySelectorAll("[data-pull]")) {
      // As text: each value is what gh said, and a title is whatever its author wrote.
      const value = pull?.[el.dataset.pull] ?? "";
      el.textContent = el.dataset.pull === "number" && pull ? `#${value}` : value;
    }
  };
  const openMerge = async (bead) => {
    if (merging && !merging.over) return;
    const opened = merging = { bead, pull: null, over: false };
    showPull(null);
    mergeSaid.textContent = "Reading the pull request…";
    confirm.hidden = true;
    cancel.textContent = "Cancel";
    mergeEl.hidden = false;
    unfold();
    const got = await post("pull", { bead });
    // Cancelled while gh was asked: the answer is for a section that is no longer open.
    if (merging !== opened) return;
    const read = got.ok ? mergeOf(bead, got.answer) : null;
    if (!read) {
      mergeSaid.textContent = `Nothing to merge: ${got.ok ? "the server's answer was not a pull request" : got.said}.`;
      cancel.textContent = "Close";
      opened.over = true;
      return;
    }
    opened.pull = read.pull;
    opened.passkey = read.passkey ?? null;
    showPull(read.pull);
    // No passkey step, or a server that cannot check one: the pull is shown, and there is no Confirm.
    if (!opened.passkey || opened.passkey.ready) {
      mergeSaid.textContent = `Merge is disabled: ${opened.passkey?.ready || "the server did not say how a merge is confirmed."}`;
      cancel.textContent = "Close";
      opened.over = true;
      return;
    }
    mergeSaid.textContent = "Nothing merges until you press Confirm merge and use your passkey.";
    confirm.disabled = true;
    confirm.hidden = false;
    setTimeout(() => { if (merging === opened) confirm.disabled = false; }, SETTLE_MS);
  };
  // The window a passkey is used in: the shell's own port under localhost, with a challenge in its
  // address and nothing else. noopener: it reaches back into no page.
  const openPasskey = (ticket) => window.open(passkeyWindow(location.port, ticket), "av-passkey", "popup,width=440,height=320,noopener");
  cancel.addEventListener("click", () => { merging = null; mergeEl.hidden = true; });
  confirm.addEventListener("click", async () => {
    const confirmed = merging;
    if (!confirmed?.pull || !confirmed.passkey || confirmed.over) return;
    // One Confirm, one post: the buttons take no press until the server has answered, and the
    // section then shows what came of it, with no Confirm left to press again.
    confirm.disabled = cancel.disabled = true;
    if (!confirmed.passkey.registered) {
      // Nothing to answer a challenge with: the passkey section offers to register one, and nothing is posted.
      mergeSaid.textContent = "Nothing merged: a merge needs your passkey, and none is registered. Register one, then press Merge again.";
      offerPasskey(confirmed.passkey.register);
    } else {
      openPasskey(confirmed.passkey.ticket);
      mergeSaid.textContent = "Use your passkey in the window that opened (allow pop-ups here if none did): nothing merges until you do.";
      const got = await post("merge", confirmBody(confirmed));
      const said = got.ok && typeof got.answer?.said === "string" ? got.answer.said : "";
      // The result, the check that stopped it, or gh's own error: the server's words, as text.
      mergeSaid.textContent = got.ok ? said || (got.answer?.done === true ? "Merged." : "Not merged.") : `Not merged: ${got.said}.`;
    }
    confirm.hidden = true;
    cancel.disabled = false;
    cancel.textContent = "Close";
    confirmed.over = true;
  });

  // The passkey section: Register a passkey, offered when a Confirm found none registered. Its button opens
  // the passkey window for the registration challenge the server answered with the pull, and its post waits
  // for the server to check what that window handed over. One challenge, one try: a second needs Merge again.
  const passkeyEl = document.querySelector("#av-passkey");
  const passkeySaid = passkeyEl.querySelector(".av-said");
  const register = passkeyEl.querySelector(".av-confirm");
  let registering = "";
  const offerPasskey = (ticket) => {
    registering = ticket;
    passkeySaid.textContent = "";
    register.hidden = register.disabled = false;
    passkeyEl.hidden = false;
    unfold();
  };
  passkeyEl.querySelector(".av-close").addEventListener("click", () => { registering = ""; passkeyEl.hidden = true; });
  register.addEventListener("click", async () => {
    const ticket = registering;
    if (!ticket) return;
    registering = "";
    register.disabled = true;
    openPasskey(ticket);
    passkeySaid.textContent = "Register your passkey in the window that opened (allow pop-ups here if none did).";
    const got = await post("register", { ticket });
    const done = got.ok && got.answer?.done === true;
    const said = got.ok && typeof got.answer?.said === "string" ? got.answer.said : `No passkey was registered: ${got.said}.`;
    passkeySaid.textContent = done ? `${said} Press Merge on the board again.` : said;
    register.hidden = true;
  });

  // The Start and Cancel sections of the panel, beside the merge's and built as it is: a press on the
  // board's Start, Trust and start or Cancel only opens one for its bead, the section shows what the server
  // read for it, and nothing runs until its own button is pressed, after SETTLE_MS. Start's section is
  // where the harness is picked; Cancel's lists what a Cancel will stop, close, remove and keep.
  const section = (selector, plan, show) => {
    const el = document.querySelector(selector);
    const said = el.querySelector(".av-said");
    const go = el.querySelector(".av-confirm");
    const close = el.querySelector(".av-close");
    // What the section is open for, {bead, plan, over}, as `merging` is for the merge's.
    let open = null;
    close.addEventListener("click", () => { open = null; el.hidden = true; });
    const opening = async (bead) => {
      if (open && !open.over) return;
      const opened = open = { bead, plan: null, over: false };
      said.textContent = "Reading the task…";
      go.hidden = true;
      close.disabled = false;
      el.hidden = false;
      unfold();
      const got = await post(plan.route, { bead });
      if (open !== opened) return;
      const read = got.ok ? plan.read(bead, got.answer) : null;
      if (!read) {
        said.textContent = `Nothing to do: ${got.ok ? "the server's answer was not what this section shows" : got.said}.`;
        opened.over = true;
        return;
      }
      opened.plan = read;
      show(el, read, said, go);
      go.disabled = true;
      go.hidden = false;
      setTimeout(() => { if (open === opened) go.disabled = false; }, SETTLE_MS);
    };
    go.addEventListener("click", async () => {
      const pressed = open;
      if (!pressed?.plan || pressed.over) return;
      go.disabled = close.disabled = true;
      const got = await post("act", plan.body(el, pressed.plan));
      said.textContent = got.ok && typeof got.answer?.said === "string" ? got.answer.said || (got.answer.done ? "Done." : "Not done.")
        : `Not done: ${got.said}.`;
      go.hidden = true;
      close.disabled = false;
      pressed.over = true;
    });
    return opening;
  };
  const picker = document.querySelector("#av-harness");
  // The button and the line under the picker follow the harness picked: Trust and start, naming the
  // folder, for one that asks to trust it first.
  const showPick = (starting, said, go) => {
    const folder = Object.hasOwn(starting.trust, picker.value) ? starting.trust[picker.value] : null;
    go.textContent = folder === null ? "Start" : "Trust and start";
    said.textContent = folder === null ? "Nothing starts until you press Start."
      : `${picker.value} does not trust ${folder} yet: Trust and start lets it work there.`;
  };
  let startFor = null;
  picker.addEventListener("change", () => {
    const el = picker.closest("section");
    if (startFor) showPick(startFor, el.querySelector(".av-said"), el.querySelector(".av-confirm"));
  });
  const openStart = section("#av-start-task", {
    route: "start-plan", read: startPlanOf, body: (el, starting) => startBody(starting, picker.value),
  }, (el, starting, said, go) => {
    // Each harness as an option, as text; one that cannot start here is shown disabled with why.
    picker.replaceChildren(...starting.harnesses.map((row) => {
      const option = document.createElement("option");
      option.value = row.name;
      option.textContent = row.available ? `${row.name}: ${row.available}` : row.name;
      option.disabled = Boolean(row.available);
      return option;
    }));
    const usable = starting.harnesses.filter((row) => !row.available).map((row) => row.name);
    picker.value = usable.includes(starting.chosen) ? starting.chosen : usable[0] ?? "";
    startFor = starting;
    showPick(starting, said, go);
  });
  const openCancel = section("#av-cancel-task", {
    route: "cancel-plan", read: cancelPlanOf, body: (el, cancelling) => cancelBody(cancelling),
  }, (el, cancelling, said) => {
    el.querySelector(".av-plan").replaceChildren(...cancelSays(cancelling).map((line) => {
      const li = document.createElement("li");
      li.textContent = line;
      return li;
    }));
    said.textContent = "Nothing is stopped, closed or removed until you press Confirm cancel.";
  });

  // The Reply section, beside the others: a press on the board's Reply opens it for its bead, and its Send
  // posts the bead and what was typed here, in the shell, where no script of the page can type or press. The
  // server files it on the task's thread for its agent, and resumes a stopped agent for it.
  const replyEl = document.querySelector("#av-reply-task");
  const replyText = replyEl.querySelector("textarea");
  const replySaid = replyEl.querySelector(".av-said");
  const replySend = replyEl.querySelector(".av-confirm");
  const replyClose = replyEl.querySelector(".av-close");
  replyText.maxLength = limits.text;
  // What the section is open for, {bead, sending}; a press for another bead while one is sent changes nothing.
  let replying = null;
  const openReply = (bead) => {
    if (replying?.sending) return;
    replying = { bead, sending: false };
    // As text: the bead is what the page's button said.
    replyEl.querySelector("h2").textContent = `Reply to the agent on ${bead}`;
    replySaid.textContent = "Nothing is sent until you press Send.";
    replySend.disabled = replyClose.disabled = false;
    replyEl.hidden = false;
    unfold();
    replyText.focus();
  };
  replyClose.addEventListener("click", () => { replying = null; replyEl.hidden = true; });
  replySend.addEventListener("click", async () => {
    const pressed = replying;
    const text = replyText.value;
    if (!pressed || pressed.sending || !text.trim()) return;
    pressed.sending = true;
    replySend.disabled = replyClose.disabled = true;
    replySaid.textContent = "Sending…";
    const got = await post("reply", { bead: pressed.bead, text });
    pressed.sending = false;
    replySend.disabled = replyClose.disabled = false;
    const answer = got.ok ? got.answer : { done: false, said: got.said };
    const said = typeof answer?.said === "string" ? answer.said : "";
    // Sent: the box is empty for the next one. Not sent: what was typed stays in it.
    if (answer?.done === true) replyText.value = "";
    replySaid.textContent = answer?.done === true ? said || "Sent." : `Not sent: ${said || "the server gave no answer"}`;
    if (frame.contentWindow) tellFrame(answeredMessage(frameOrigin, { verb: REPLY, bead: pressed.bead }, answer));
  });

  // The New task section, beside Reply's: the board's New task button opens it, and its Create posts the title,
  // the details and the harness picked, each typed or chosen here in the shell, where no script of the page can
  // type or press. The server checks them and hands them to bd as the values of its options. What was typed stays
  // until a task was created from it, so a refusal costs nothing.
  const newEl = document.querySelector("#av-new-task");
  const newTitle = newEl.querySelector("input");
  const newDetails = newEl.querySelector("textarea");
  const newPicker = newEl.querySelector("select");
  const newSaid = newEl.querySelector(".av-said");
  const newCreate = newEl.querySelector(".av-confirm");
  const newClose = newEl.querySelector(".av-close");
  let creating = false; // a Create is on its way: no second one is posted until it is answered
  const option = (value, text, disabled = false) => Object.assign(document.createElement("option"), { value, textContent: text, disabled });
  const openNewTask = async () => {
    if (!newEl.hidden) { newTitle.focus(); return; }
    newEl.hidden = false;
    unfold();
    newCreate.disabled = true;
    newSaid.textContent = "Reading the agents…";
    const got = await post("create-plan", {});
    const plan = got.ok ? got.answer : null;
    const rows = Array.isArray(plan?.harnesses) ? plan.harnesses.filter((row) => typeof row?.name === "string" && typeof row.available === "string") : [];
    const named = typeof plan?.default === "string" ? plan.default : "";
    // The default first, by its name; then each harness as text, one that cannot start here disabled with why.
    newPicker.replaceChildren(
      option("", named ? `Default (${named[0].toUpperCase()}${named.slice(1)})` : "Default"),
      ...rows.map((row) => option(row.name, row.available ? `${row.name}: ${row.available}` : row.name, Boolean(row.available))),
    );
    const caps = plan?.caps ?? {};
    if (Number.isInteger(caps.title)) newTitle.maxLength = caps.title;
    if (Number.isInteger(caps.details)) newDetails.maxLength = caps.details;
    newSaid.textContent = got.ok ? "Nothing is created until you press Create." : `The agents could not be read (${got.said}); Create makes the task for the default one.`;
    newCreate.disabled = false;
    newTitle.focus();
  };
  newClose.addEventListener("click", () => { newEl.hidden = true; });
  newCreate.addEventListener("click", async () => {
    if (creating) return;
    creating = true;
    newCreate.disabled = newClose.disabled = true;
    newSaid.textContent = "Creating…";
    const got = await post("create", { title: newTitle.value, details: newDetails.value, harness: newPicker.value });
    creating = false;
    newCreate.disabled = newClose.disabled = false;
    const answer = got.ok ? got.answer : { done: false, said: got.said };
    const said = typeof answer?.said === "string" ? answer.said : "";
    if (answer?.done === true) {
      newTitle.value = newDetails.value = newPicker.value = "";
    }
    newSaid.textContent = answer?.done === true ? said || "Created." : `Not created: ${said || "the server gave no answer"}`;
    if (frame.contentWindow) tellFrame(answeredMessage(frameOrigin, { verb: NEW_TASK, bead: NEW_BEAD }, answer));
  });

  // View changes: the server writes the task's diff as a page bound to its agent and answers its address,
  // which opens in a tab of its own when it is one this server serves. The press in the frame lets the
  // shell open it: a click activates the frames around the one clicked in.
  const viewChanges = async (bead) => {
    const got = await post("diff", { bead });
    const answer = got.ok ? got.answer : { done: false, said: got.said };
    if (frame.contentWindow) tellFrame(answeredMessage(frameOrigin, { verb: DIFF, bead }, answer));
    const url = typeof answer?.url === "string" ? answer.url : "";
    if (answer?.done !== true || !servedHere(url)) {
      say(`Not shown (${bead}): ${typeof answer?.said === "string" && answer.said ? answer.said : "the server gave no address"}`);
      return;
    }
    const tab = window.open(url, "_blank");
    if (tab) tab.opener = null;
    else say(`The browser kept the changes of ${bead} from opening in a tab: allow pop-ups here, or open ${url}`);
  };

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
    const message = bridgeMessage(event.data, caps, press);
    if (!message) return;
    if (message.type === "asked") {
      // A press on a button of the board, in normal use: taken at once, with no box and no draft.
      // With the toggle on, the bridge reports that click as a pick and never as an ask.
      // Only from the board itself: a file a link took the frame to runs and asks for nothing.
      if (picking || !takesAsk(message.route, opened)) return;
      // A step is run by the server, from its verb and its bead alone, and an Allow or a Deny with the
      // request its card showed. A press on Merge, Start, Trust and start or Cancel runs nothing: it opens
      // the panel's section for its bead, and nothing else it says is used.
      const opens = { merge: openMerge, start: openStart, cancel: openCancel }[sectionOf(message)]
        ?? { [REPLY]: openReply, [DIFF]: viewChanges, [NEW_TASK]: openNewTask }[message.ask.verb];
      if (opens) opens(message.ask.bead);
      else run(stepBody(message));
    } else if (message.type === "ready") {
      if (waiting) { clearTimeout(waiting); waiting = 0; } else unmatched = true;
      unavailable.hidden = true;
      tellFrame(initMessage(frameOrigin, limits, picking ? "pick" : "interact", press?.caps));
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
