// The bridge: av's script in a framed page, loaded by the tag the content port adds. It tells the
// page's shell that it is here, which passage the user selected, which element they clicked while
// picking, the route the page was on each time, and that Esc or the Comment key was pressed. In
// normal use it reports the address of a link to another of av's pages that a click met, which the
// shell follows in place of its own page, and nothing else the user does in the page. It marks the
// targets the shell names, in an overlay of its own.
// That is all it can do: a frame has no way to file a request or to have the server run anything,
// and the shell treats each message as page data.

import {
  anchorAt, anchorOf, cappedRect, cutPassage, drawMarks, generationOf, keepScroll, onMoved, pickEvent, pickKey,
  readElement, sameTarget, shownText,
} from "./capture.js";
keepScroll();

// The overlay: a layer over the window where the marks are drawn. It is in a shadow tree, so the
// page's styles do not reach it, its own do not reach the page, and no element of the page is
// changed. Its stylesheet comes with the bridge tag: the frame reads none of the shell's.
const overlay = document.createElement("av-overlay");
const layer = document.createElement("div");
layer.className = "av-marks";
const style = new CSSStyleSheet();
style.replaceSync(document.querySelector("script[data-av-marks]").dataset.avMarks);
const tree = overlay.attachShadow({ mode: "closed" });
tree.adoptedStyleSheets = [style];
tree.append(layer);
overlay.setAttribute("popover", "manual");
// Beside the body, not in it: a rule of the page for what its body holds does not lay it out.
document.documentElement.append(overlay);
overlay.showPopover();

// A page's dialog or popover can enter the top layer after the marks; move the marks above it.
document.addEventListener("toggle", (event) => {
  const target = event.target;
  const topLayerControl = target instanceof HTMLDialogElement ||
    (target instanceof HTMLElement && target.hasAttribute("popover"));
  if (target === overlay || event.newState !== "open" || !topLayerControl) return;
  overlay.hidePopover();
  overlay.showPopover();
}, true);

// What the frame's document holds that is never text the page shows: source the browser runs or
// keeps aside, and the overlay.
const NEVER_SHOWN = "script, style, noscript, template, av-overlay";

// The address of one of av's pages: a shell's `/p/` route on a loopback host. The page server answers
// http alone, so an https one is no page's: held here, the shell would drop it and the click do nothing.
const SHELL_URL = /^http:\/\/(127\.0\.0\.1|[\w-]+\.localhost):\d+\/p\//;

// Set by the shell's `init`: the origin it came from, where everything after `ready` goes, and the
// caps what is captured is cut to. The bridge holds no number of its own.
let shell = null;
let caps = null;
// How the page takes clicks, as the shell says in `init` and `mode`. While picking, a click points
// at an element and does not reach the page, and the cursor says a click points.
let picking = false;
const setMode = (value) => {
  picking = value === "pick";
  if (!picking) hovered = null;
  document.documentElement.style.cursor = picking ? "crosshair" : "";
};
// What was reported last, as {target, at}: the passage or the element as the shell was told of it,
// and the range or the element it is in the page. A draft is made of this, if of anything.
let last = null;
// The reports the shell's last `highlight` named: each is the target of a draft.
let drafted = [];
// The element a click would point at now.
let hovered = null;
const THEMES = ["light", "dark"];

const tell = (message) => { if (shell) window.parent.postMessage(message, shell); };
// The route the page is on: its path, query and fragment, cut to `cap`. Read when the user points,
// so a navigation the app made without loading a page is in it.
const route = (cap) => (location.pathname + location.search + location.hash).slice(0, cap);
const draw = () => drawMarks(layer, drafted.map((report) => report.at), hovered);

window.addEventListener("message", (event) => {
  // Only the window that frames this page is its shell; the page's own scripts and frames are not.
  if (event.source !== window.parent || !event.data) return;
  const { type } = event.data;
  if (type === "init") {
    shell = event.origin;
    caps = event.data.limits.args;
    setMode(event.data.mode);
  } else if (event.origin !== shell) {
    return;
  } else if (type === "mode") {
    setMode(event.data.value);
  } else if (type === "theme") {
    // Said on the page's root and on the marks' host. A page av wrote takes its colours from it
    // (doc_css.colour_variables); any other page may read it, and is left as it is when it does not.
    for (const el of [document.documentElement, overlay]) {
      if (THEMES.includes(event.data.value)) el.dataset.avTheme = event.data.value;
      else delete el.dataset.avTheme;
    }
  } else if (type === "highlight") {
    // A target is found among what was reported, never looked for in the page again. The last
    // report is the one a new draft was made of.
    const reported = last ? [...drafted, last] : drafted;
    drafted = event.data.targets.flatMap((target) => reported.find((report) => sameTarget(report.target, target)) ?? []);
  }
  draw();
});

// A selection is reported once: when the mouse is released and finds it somewhere other than the
// last release did. A click on a button or a link of the page leaves the selection as it was and says
// nothing new; without this the comment box would come back with every click while text stays selected.
let seen = null; // the selection's range at the last release that found one
const dropped = () => {
  const selection = window.getSelection();
  return !selection || selection.isCollapsed;
};
// Dropped and then made again over the same text is a new selection.
document.addEventListener("selectionchange", () => { if (dropped()) seen = null; });

// The mouse press under way selected text: it is a passage, and the click that ends it points at
// no element.
let selecting = false;
window.addEventListener("mousedown", () => { selecting = false; }, true);

// On the window, as the click below is: ahead of the page's own listeners, and of the one further down
// that keeps a release from them while picking.
window.addEventListener("mouseup", () => {
  // Only while picking: in normal use a selection is the user's own, made to read or to copy.
  if (!caps || !picking) return;
  if (dropped()) { seen = null; return; }
  const range = window.getSelection().getRangeAt(0);
  const asSeen = seen
    && range.compareBoundaryPoints(Range.START_TO_START, seen) === 0
    && range.compareBoundaryPoints(Range.END_TO_END, seen) === 0;
  if (asSeen) return;
  selecting = true;
  seen = range.cloneRange();
  // Cut at the two ends of the selection's range, as the shell does for a doc: the place selected,
  // not the first place with the same words.
  const shown = shownText(document, NEVER_SHOWN, range);
  const passage = cutPassage(shown.text, shown.start, shown.end, caps.comment);
  // A double-click between words selects only white space: nothing the agent could find.
  if (!passage.exact.trim()) return;
  last = { target: passage, at: seen };
  // Where the passage is in the frame's window, for the shell to open the comment box at it.
  const rect = cappedRect(seen.getBoundingClientRect());
  tell({ type: "selected", passage, at: anchorOf(range), generation: generationOf(document), route: route(caps.comment.route), ...(rect ? { rect } : {}) });
}, true);

// First of all the listeners a click meets, so that none of the page's hears a click made to point.
window.addEventListener("click", (event) => {
  if (!picking) {
    // A link to another of av's pages — a shell's address on a loopback host — is the reader's own
    // move between pages, but the frame cannot make it: it has no top navigation, and a shell it
    // loaded inside itself would refuse to show. A plain click on such a link is held here and the
    // shell is told of it; it follows the link itself. Only the click the user made, and only the
    // link's own move: a modifier or a target is the browser's to open at the top level.
    const anchor = event.isTrusted && event.target instanceof Element && event.target.closest("a[href]");
    if (
      anchor && (!anchor.target || anchor.target === "_self") && SHELL_URL.test(anchor.href)
      && !(event.metaKey || event.ctrlKey || event.altKey || event.shiftKey)
    ) {
      event.preventDefault();
      tell({ type: "open", url: anchor.href });
    }
    // Any other click in normal use is the page's own: the shell is told nothing of it.
    return;
  }
  // No link is followed and no button pressed.
  event.preventDefault();
  event.stopImmediatePropagation();
  const target = pickEvent(event, document.body);
  if (selecting || !target) return;
  // offsetX/Y are CSS pixels of the canvas's padding box; what was drawn is in bitmap pixels, so
  // the point is scaled into them (a canvas shown at its own size divides by itself).
  const canvas = event.target instanceof Element ? event.target.closest("canvas") : null;
  const point = canvas ? {
    x: Math.round(event.offsetX * canvas.width / (canvas.clientWidth || 1)),
    y: Math.round(event.offsetY * canvas.height / (canvas.clientHeight || 1)),
  } : null;
  const picked = readElement(target, NEVER_SHOWN, caps.element, point);
  last = { target: picked.target, at: target };
  tell({ type: "picked", ...picked, at: anchorAt(target), generation: generationOf(document), route: route(caps.element.route) });
}, true);

// The press and the release that make a click are kept from the page while picking, as the click is: a
// menu or a drag handle acts on the press, and would be worked by a click made to point. Only the
// page's listeners lose them. What the browser does with them stays: a drag still selects a passage.
// Added after the bridge's own listeners for a press and a release, which the window calls first.
for (const type of ["pointerdown", "mousedown", "pointerup", "mouseup"]) {
  window.addEventListener(type, (event) => { if (picking) event.stopImmediatePropagation(); }, true);
}

window.addEventListener("mouseover", (event) => {
  if (!picking) return;
  hovered = pickEvent(event, document.body);
  draw();
}, true);
document.documentElement.addEventListener("mouseleave", () => { hovered = null; draw(); });
onMoved(document.documentElement, draw);

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") tell({ type: "escape" });
  else if (pickKey(event)) tell({ type: "pick-toggle" });
});

// `ready` holds nothing, so it may go to a parent on any origin: the bridge does not know its
// shell's until `init` answers. Sent last, once the listeners above can take what follows.
window.parent.postMessage({ type: "ready" }, "*");
