// The bridge: av's script in a framed page, loaded by the tag the content port adds. It tells the
// page's shell that it is here, which passage the user selected and that Esc was pressed. That is
// all it can do: a frame has no way to file a request, and the shell treats each message as page data.

import { cutPassage, shownText } from "./capture.js";

// What the frame's document holds that is never text the page shows: source the browser runs or
// keeps aside. The bridge draws nothing of its own in the page yet.
const NEVER_SHOWN = "script, style, noscript, template";

// Set by the shell's `init`: the origin it came from, where everything after `ready` goes, and the
// caps a passage is cut to. The bridge holds no number of its own.
let shell = null;
let caps = null;

const tell = (message) => { if (shell) window.parent.postMessage(message, shell); };

window.addEventListener("message", (event) => {
  // Only the window that frames this page is its shell; the page's own scripts and frames are not.
  if (event.source !== window.parent || !event.data || event.data.type !== "init") return;
  shell = event.origin;
  caps = event.data.limits.args.comment;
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

document.addEventListener("mouseup", () => {
  if (!caps) return;
  if (dropped()) { seen = null; return; }
  const range = window.getSelection().getRangeAt(0);
  const asSeen = seen
    && range.compareBoundaryPoints(Range.START_TO_START, seen) === 0
    && range.compareBoundaryPoints(Range.END_TO_END, seen) === 0;
  if (asSeen) return;
  seen = range.cloneRange();
  // Cut at the two ends of the selection's range, as the shell does for a doc: the place selected,
  // not the first place with the same words.
  const shown = shownText(document, NEVER_SHOWN, range);
  const passage = cutPassage(shown.text, shown.start, shown.end, caps);
  // A double-click between words selects only white space: nothing the agent could find.
  if (passage.exact.trim()) tell({ type: "selected", passage });
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") tell({ type: "escape" });
});

// `ready` holds nothing, so it may go to a parent on any origin: the bridge does not know its
// shell's until `init` answers. Sent last, once the listeners above can take what follows.
window.parent.postMessage({ type: "ready" }, "*");
