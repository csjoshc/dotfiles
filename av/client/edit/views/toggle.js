// The Edit toggle and the status line in the panel's head. The view draws what the store holds —
// the mode, why Edit is off, the notice — and sends one action, the mode the user chose: for a
// press on the toggle, and for the keys the selectors answer "toggle" for. The panel is the
// shell's: the view adds its two nodes there and writes to nothing else of it.

import { editReason, forKey } from "../state/derive.js";
import { el, on, watch } from "./dom.js";

// The toggle's `title` while the file may be edited. It names the key, as Comment's names `c`.
const TITLE = "Edit a block of the doc in place (e)";

// Where the two nodes sit, and no more: their look is the shell's shared button and status line.
// The one state the shared button has no hook for is a disabled control that stays in the Tab
// order, so that state takes the shared look of a disabled button here.
const RULES = `
#av-edit { margin-left: var(--space-1); }
#av-edit[aria-disabled="true"] { opacity: .6; cursor: default; filter: none; }
#av-edit-status { margin: var(--space-2) var(--space-3); }
`;

// What takes a typed letter as text, as the shell tells a key on the page from one in a field.
const FIELDS = "input, textarea, select, [contenteditable]";

// Where the keyboard is, in the selectors' words: a field, the doc, or anywhere else on the page.
const where = (target) => {
  const inside = (selector) => target instanceof Element && target.closest(selector) !== null;
  if (inside(FIELDS)) return "field";
  return inside(".av-doc") ? "block" : "page";
};

// An attribute that is on the node with `value`, or off it for null.
const set = (node, name, value) => {
  if (value === null) node.removeAttribute(name);
  else node.setAttribute(name, value);
};

export function mount(store, io) {
  const page = io.document;
  page.head.append(el("style", { textContent: RULES }));

  const toggle = el("button", { id: "av-edit", className: "av-button", textContent: "Edit" });
  toggle.setAttribute("type", "button");
  const status = el("p", { id: "av-edit-status", className: "av-status" });
  page.querySelector("#av-pick").after(toggle);
  page.querySelector("#av-head").after(status);

  const draw = () => {
    const state = store.getState();
    const pressed = state.mode.name === "edit";
    set(toggle, "aria-pressed", String(pressed));
    // Filled while it is on, as Comment is.
    set(toggle, "data-variant", pressed ? "primary" : null);
    // Never the `disabled` attribute: the toggle keeps its place in the Tab order, so focus reads
    // why Edit is off and a press says it in the status line.
    set(toggle, "aria-disabled", state.file.editable === true ? null : "true");
    toggle.title = editReason(state) || TITLE;

    // A refusal is an alert and says so in words; anything else is read out when its turn comes.
    const notice = state.notice;
    const refused = notice !== null && notice.tone === "warn";
    set(status, "role", refused ? "alert" : "status");
    set(status, "data-state", refused ? "error" : null);
    status.textContent = notice === null ? "" : notice.text;
    status.hidden = notice === null;
  };
  for (const part of [(state) => state.mode, (state) => state.file, (state) => state.notice]) {
    watch(store, part, draw);
  }
  draw();

  // A press on a disabled toggle sends the choice too: the store keeps the mode and gives the reason.
  const choose = () => store.dispatch(store.actions.modeChosen(store.getState().mode.name !== "edit"));
  on(toggle, "click", choose);
  on(page, "keydown", (event) => {
    const press = {
      key: event.key,
      metaKey: event.metaKey,
      ctrlKey: event.ctrlKey,
      altKey: event.altKey,
      shiftKey: event.shiftKey,
      // Some browsers report the key that ends a composition as code 229 with the flag already off.
      isComposing: event.isComposing || event.keyCode === 229,
      at: where(event.target),
    };
    if (forKey(store.getState(), press) === "toggle") choose();
  });
}
