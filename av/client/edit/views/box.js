// The box a block is edited in: a head with the file's name, the box's lines and the VS Code
// link, the field, Save and Cancel, the box's message, the text on disk and the choices of its
// phase. What it shows is the selectors' answer for the state (`boxView`), copied into elements
// that are made once and updated in place; what it sends is the block slice's action for a press,
// for typing, and for the keys the selectors name.
//
// The box stands in the doc's own tree, and the shell replaces that tree whole at every draw. The
// view then puts the same box back at the lines the store gives, so the field keeps its text, its
// caret and its undo history, and the keyboard when it had it.

import { boxView, forKey } from "../state/derive.js";
import { vscodeLink } from "../state/file.js";
import { blockOf } from "../lib/pick.js";
import { el, on, watch } from "./dom.js";

// Where the box and its parts sit. The field, the buttons and the message look as the shell's
// shared field, button and line of status do. New words and choices come in under Save and
// Cancel, so nothing that appears moves a button out from under the pointer.
const RULES = `
.av-doc .editing { display: none; }
.block-edit { box-sizing: border-box; margin: 0 0 var(--space-4); padding: var(--space-3);
  background: var(--bg2); color: var(--fg); border: 1px solid var(--s1); border-radius: var(--radius-3);
  font-size: var(--type-body); font-weight: 400; line-height: var(--line-body); }
.block-edit [hidden] { display: none; }
.be-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between;
  gap: var(--space-1) var(--space-3); margin-bottom: var(--space-2);
  color: color-mix(in srgb, var(--dim) 55%, var(--fg)); font-size: var(--type-small); overflow-wrap: anywhere; }
#av-edit-box-link { border-radius: var(--radius-1); }
#av-edit-box-link:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.be-source { font-family: ui-monospace, monospace; }
#av-edit-field { display: block; width: 100%; resize: none; field-sizing: content; }
.be-row { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-2); }
.block-edit .be-said { margin-top: var(--space-2); }
#av-edit-disk { margin: var(--space-2) 0 0; padding: var(--space-2); background: var(--bg);
  border-radius: var(--radius-2); font-size: var(--type-small); line-height: var(--line-body);
  white-space: pre-wrap; overflow-wrap: anywhere; }
`;

// The action each word of the keyboard's table sends from inside the box.
const SENDS = { save: "blockSaveAsked", cancel: "cancelAsked", keep: "keepChosen" };

// A property or an attribute is written only when it holds another value, so a draw that changes
// nothing touches nothing. An attribute is off the node for null.
const put = (node, name, value) => {
  if (node[name] !== value) node[name] = value;
};
const set = (node, name, value) => {
  if (value === null) node.removeAttribute(name);
  else if (node.getAttribute(name) !== value) node.setAttribute(name, value);
};

// The first and the last line of "6-7" or "6".
const span = (lines) => {
  const [first, last = first] = lines.split("-").map(Number);
  return [first, last];
};

export function mount(store, io) {
  const page = io.document;
  const root = page.querySelector(".av-doc");
  page.head.append(el("style", { textContent: RULES }));

  const head = el("span");
  const link = el("a", { id: "av-edit-box-link", textContent: "Open in VS Code" });
  const field = el("textarea", { id: "av-edit-field", className: "av-field" });
  const said = el("div", { id: "av-edit-said", className: "be-said av-status", role: "alert", "data-state": "error" });
  const disk = el("pre", { id: "av-edit-disk" });
  const rows = { buttons: el("div", { className: "be-row" }), choices: el("div", { className: "be-row" }) };
  const box = el("div", { id: "av-edit-box", className: "block-edit" }, [
    el("div", { className: "be-head" }, [head, link]),
    el("div", { className: "be-source" }, [field]),
    rows.buttons,
    said,
    disk,
    rows.choices,
  ]);

  // A press sends the button's one action, unless the box does not offer it now: a save on its
  // way takes no second press.
  const press = (name) => {
    const view = boxView(store.getState());
    const spec = view === null ? undefined : [...view.buttons, ...view.choices].find((button) => button.name === name);
    if (spec === undefined || !spec.shown || spec.disabled || spec.busy) return;
    store.dispatch(store.actions[spec.sends]());
  };

  // The buttons are made as the selectors first name them, hidden until a phase shows them.
  const buttons = new Map();
  const buttonOf = (spec, row) => {
    if (!buttons.has(spec.name)) {
      const node = el("button", { id: `av-edit-${spec.name}`, className: "av-button", hidden: true });
      node.setAttribute("type", "button");
      if (spec.name === "save") node.dataset.variant = "primary";
      on(node, "click", () => press(spec.name));
      buttons.set(spec.name, node);
      row.append(node);
    }
    return buttons.get(spec.name);
  };

  // The control of the box that has the keyboard, kept to hand it back: a draw of the doc takes the
  // box out of the page and the keyboard with it. The browser says the keyboard left before it
  // takes the box out, so whether it left for good is read once the script that took it is done:
  // not when the box is out of the page, and not when the keyboard is in the box again or still
  // with its element, as it is while another window has it.
  let keyboard = null;
  on(box, "focusin", (event) => {
    keyboard = event.target;
  });
  on(box, "focusout", () => {
    queueMicrotask(() => {
      if (box.isConnected && !box.contains(page.activeElement)) keyboard = null;
    });
  });

  // The blocks of the doc in its order: each element that opens as itself, with its lines.
  const blocks = () => {
    const found = [];
    for (const node of root.querySelectorAll("[data-sourcepos]")) {
      const chain = [];
      for (let up = node; up !== null && up !== root; up = up.parentElement) {
        chain.push({ tag: up.localName, sourcepos: up.getAttribute("data-sourcepos") });
      }
      const block = blockOf(chain);
      if (block !== null && block.index === 0) found.push({ node, lines: block.lines });
    }
    return found;
  };

  // Where a box on `lines` stands. `block` is the block it stands for: the innermost on exactly
  // those lines, as a click opens it. `before` is what it is put before: that block, else the first
  // block that holds its first line, else the first that starts after it, and null for the doc's end.
  const placeOf = (lines, inPlace) => {
    const all = blocks();
    const own = inPlace ? all.findLast((found) => found.lines === lines) : undefined;
    if (own !== undefined) return { block: own.node, before: own.node };
    const [line] = span(lines);
    const holds = (found) => span(found.lines)[0] <= line && line <= span(found.lines)[1];
    const near = all.find(holds) ?? all.find((found) => span(found.lines)[0] > line);
    return { block: null, before: near === undefined ? null : near.node };
  };

  const unhide = () => {
    for (const node of root.querySelectorAll(".editing")) node.classList.remove("editing");
  };

  // Put the box where its lines say, unless it stands there: "back" for a box that was out of the
  // page, "moved" for one that stood elsewhere, null for one left where it was. Where it stands is
  // kept on the box itself.
  const stand = (lines, inPlace) => {
    const stands = `${inPlace ? "on" : "at"} ${lines}`;
    if (box.isConnected && box.dataset.stands === stands) return null;
    const did = box.isConnected ? "moved" : "back";
    unhide();
    const { block, before } = placeOf(lines, inPlace);
    if (before === null) root.append(box);
    else before.before(box);
    if (block !== null) block.classList.add("editing");
    box.dataset.stands = stands;
    return did;
  };

  // The keyboard goes to a block of the doc, which takes it only with a tabindex: one the view
  // adds is taken off again as the keyboard leaves. The scroll stays.
  const hand = (block) => {
    if (!block.hasAttribute("tabindex")) {
      block.setAttribute("tabindex", "-1");
      const off = on(block, "blur", () => {
        off();
        block.removeAttribute("tabindex");
      });
    }
    block.focus({ preventScroll: true });
  };

  // The box leaves the page. When it had the keyboard, the block it stood for takes it, or the
  // block it stood before: never the top of the page.
  const close = () => {
    const stood = box.dataset.stands;
    if (stood === undefined) return;
    const had = keyboard !== null;
    unhide();
    box.remove();
    delete box.dataset.stands;
    keyboard = null;
    if (!had) return;
    const [how, lines] = stood.split(" ");
    const home = placeOf(lines, how === "on").before ?? root.lastElementChild;
    if (home !== null) hand(home);
  };

  const draw = () => {
    const state = store.getState();
    const view = boxView(state);
    if (view === null) {
      close();
      return;
    }
    const opened = box.dataset.stands === undefined;
    const held = keyboard;
    const caret = [field.selectionStart, field.selectionEnd, field.selectionDirection];

    put(head, "textContent", view.head);
    const href = vscodeLink(state, view.first);
    set(link, "href", href);
    put(link, "hidden", href === null);
    set(field, "aria-label", view.label);
    put(field, "readOnly", view.readOnly);
    // For a browser that does not size a field by its content: as many rows as the text has lines.
    put(field, "rows", view.draft.split("\n").length);
    // The field's text is replaced only when the store holds another: typing never resets it, so
    // the caret, the selection and the undo history stay.
    const replaced = field.value !== view.draft;
    if (replaced) field.value = view.draft;
    put(said, "textContent", view.said ?? "");
    put(said, "hidden", view.said === null);
    put(disk, "textContent", view.disk ?? "");
    put(disk, "hidden", view.disk === null);
    let asked = null;
    for (const [row, specs] of [[rows.buttons, view.buttons], [rows.choices, view.choices]]) {
      for (const spec of specs) {
        const node = buttonOf(spec, row);
        if (node.hidden && spec.shown && spec.focus) asked = node;
        put(node, "textContent", spec.label);
        set(node, "title", spec.title);
        put(node, "disabled", spec.disabled);
        set(node, "aria-busy", spec.busy ? "true" : null);
        put(node, "hidden", !spec.shown);
      }
      put(row, "hidden", specs.every((spec) => !spec.shown));
    }

    const did = stand(state.block.lines, view.inPlace);
    const block = box.nextElementSibling;
    const code = block !== null && block.classList.contains("editing") && block.localName === "pre";
    put(field, "spellcheck", !code);

    // Who has the keyboard now. A choice that asks for it takes it as it comes up. The field takes
    // it when the box opens or moves, and when the control that had it can hold it no longer. A box
    // put back after a draw of the doc hands it to whoever had it, with the caret where it was.
    const lost = held !== null && (held.disabled || held.closest("[hidden]") !== null);
    if (asked !== null) {
      asked.focus();
    } else if (opened || did === "moved" || lost) {
      field.focus();
    } else if (did === "back" && held !== null) {
      held.focus({ preventScroll: true });
      if (held === field && !replaced) field.setSelectionRange(...caret);
    }
    if (opened || replaced) field.setSelectionRange(0, 0);
  };

  on(field, "input", () => store.dispatch(store.actions.blockTyped(field.value)));

  // Input inside the box is the box's own: the shell and the other views hear none of it, so no
  // click or selection here is a comment, and no key here is a key of the page.
  for (const type of ["click", "mouseup", "mouseover"]) on(box, type, (event) => event.stopPropagation());
  on(box, "keydown", (event) => {
    event.stopPropagation();
    const press = {
      key: event.key,
      metaKey: event.metaKey,
      ctrlKey: event.ctrlKey,
      altKey: event.altKey,
      shiftKey: event.shiftKey,
      // Some browsers report the key that ends a composition as code 229 with the flag already off.
      isComposing: event.isComposing || event.keyCode === 229,
      at: event.target === field ? "box-field" : "box",
    };
    const sends = SENDS[forKey(store.getState(), press)];
    if (sends === undefined) return;
    event.preventDefault();
    store.dispatch(store.actions[sends]());
  });

  watch(store, (state) => state.block, draw);
  watch(store, (state) => state.file, draw);
  // The shell tells the store of a draw only when the file's revision is another, and it drops the
  // box at every draw: one that left the store as it was is seen here, in the doc itself.
  new MutationObserver(() => {
    if (box.dataset.stands !== undefined && !box.isConnected) draw();
  }).observe(root, { childList: true });
  draw();
}
