// The picking toggle and what it shows: the Comment button, the line that says what picking does,
// and the Esc and `c` keys. Where the comment box opens for what was pointed at is here too.
// Nothing here reads the page: the shell hands it what it owns.

import { modeMessage, pickKey } from "../capture.js";

// A line that stays while picking is on: what a click and a drag do then. Not the status line,
// which each send replaces.
function mountPickingLine(head) {
  const line = document.createElement("p");
  line.id = "av-picking";
  line.className = "av-status";
  line.textContent = "Picking: click an element or select text to comment. Esc stops.";
  line.hidden = true;
  head.after(line);
  return line;
}

// The Comment toggle is the one switch of picking: while it is on, a click points at an element and
// does not reach the page, and a selection is a passage to comment on. Every page opens with it off:
// a selection made to copy, or a double-click, opens no box. Pressing it, or `c`, turns picking on or
// off. Esc, in the shell or in the frame, turns it off, and clicks are the page's again.
// `resetHover` drops the mark of what a click would point at, and `mark` draws the marks again.
export function mountPicking({ riddlePage, frame, frameOrigin, tellFrame, doc, mark, resetHover }) {
  const toggle = document.querySelector("#av-pick");
  const line = mountPickingLine(document.querySelector("#av-head"));
  let on = toggle.getAttribute("aria-pressed") === "true";
  const set = (value) => {
    // A riddle note's page has its own menu for a selection, so nothing there turns picking on.
    if (value && riddlePage) return;
    on = value;
    toggle.setAttribute("aria-pressed", String(value));
    line.hidden = !value;
    resetHover();
    if (frame) tellFrame(modeMessage(frameOrigin, value ? "pick" : "interact"));
    else {
      // The cursor says a click points; in a frame the bridge sets its own.
      if (doc) doc.style.cursor = value ? "crosshair" : "";
      mark();
    }
    // The client mirrors the toggle from this event; it cannot turn it on or off itself.
    document.dispatchEvent(new CustomEvent("av:picking", { detail: { on: value } }));
  };
  toggle.addEventListener("click", () => set(!on));
  // Esc pressed in the shell, where the keyboard is after a click, leaves picking as it does in the
  // page: it discards nothing, so a comment in the box stays. `c` presses the Comment toggle from the
  // keyboard, in the shell as in the page by way of the bridge.
  // Neither while the help is open: its Esc closes the help alone, and the page behind it keeps its comment.
  document.addEventListener("keydown", (e) => {
    if (document.querySelector("#av-help-dialog")?.open) return;
    if (e.key === "Escape") {
      set(false);
      // A comment in the box stays open: keep the keyboard able to dismiss it.
      const cancel = document.querySelector(".av-cancel");
      if (cancel && cancel.offsetParent !== null) cancel.focus();
    } else if (pickKey(e)) set(!on);
  });
  // The client turns Comment off through the seam alone: the toggle is the shell's.
  document.addEventListener("av:edit", () => set(false));
  return { picking: () => on, setPicking: set };
}

// Where the comment box opens for what was pointed at in a doc: by the pointer, inside the window.
export const byThePointer = (e) => [Math.min(e.clientX, innerWidth - 300) + "px", (e.clientY + 10) + "px"];

// Where it opens for what a frame pointed at: at the rect the frame reported, placed in this window,
// and just under it. A message with no rect is placed at the frame's corner by the panel, as before.
export const frameAt = (corner, rect) => {
  if (!rect) return [Math.max(0, corner.right - 300) + "px", (corner.top + 10) + "px"];
  const left = Math.min(Math.max(0, corner.left + rect.left), Math.max(0, innerWidth - 300));
  const top = Math.min(Math.max(0, corner.top + rect.top + rect.height + 6), Math.max(0, innerHeight - 160));
  return [left + "px", top + "px"];
};
