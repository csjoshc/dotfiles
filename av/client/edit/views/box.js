// The box a block is edited in: a head with the file's name, the box's lines and the VS Code
// link, the field, Save and Cancel, the box's message, the text on disk and the choices of its
// phase. What it shows is the selectors' answer for the state (`boxView`), copied into elements
// that are made once and updated in place; what it sends is the block slice's action for a press,
// for typing, and for the keys the selectors name.
//
// The box stands in the doc's own tree, which the shell draws anew at every change of the file. The
// view asks the shell to keep the box through each draw (`av:beforedoc`) and, as the shell then
// asks, has the new render take its place around the box, at the lines the store will give: the
// field never leaves the page, so it keeps its text, its caret, the keyboard and the browser's
// undo history.

import { boxView, forKey } from "../state/derive.js";
import { vscodeLink } from "../state/file.js";
import { reducer } from "../state/store.js";
import { blockOf } from "../lib/pick.js";
import { arrival } from "../effects/seam.js";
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
/* The restore point: one line, its name and age, and the press that puts it back. */
.be-restore { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--space-1) var(--space-2);
  margin-bottom: var(--space-2); color: var(--dim); font-size: var(--type-small); overflow-wrap: anywhere; }
.be-restore-line { font-family: ui-monospace, monospace; }
#av-edit-box-link { color: inherit; border-radius: var(--radius-1); }
#av-edit-box-link:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.be-source { font-family: ui-monospace, monospace; }
#av-edit-field { display: block; width: 100%; resize: none; field-sizing: content; }
.be-row { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-2); }
/* The box's message is always a warning: tinted, with an icon a screen reader skips. The shared
   --error-tint holds once the palette names it; until then the mix it replaces stands in. */
.block-edit .be-said { margin-top: var(--space-2); border-color: var(--err);
  background: var(--error-tint, color-mix(in srgb, var(--err) 8%, var(--bg))); }
.block-edit .be-said::before { content: "\\26A0\\FE0E" / ""; margin-right: var(--space-1); color: var(--err); }
/* A Save held back reads as one: outlined and muted, not a paler primary that looks pressable. */
#av-edit-save:disabled { opacity: 1; background: transparent; border-color: var(--s1); color: var(--dim); }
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

// Where the caret goes as the box opens or its text is replaced: a cell's words are all selected.
const atOpen = (opened, state, field) =>
  opened && state.block?.cell !== undefined ? field.value.length : 0;

// Typing in a cell's field is put back into its row at the cell's offsets; anywhere else the
// field is the box's whole text.
function typed(store, field) {
  const box = store.getState().block;
  if (box === null || box.cell === undefined) {
    store.dispatch(store.actions.blockTyped(field.value));
    return;
  }
  const row = box.draft.slice(0, box.cell.start) + field.value + box.draft.slice(box.cell.end);
  store.dispatch(store.actions.blockTyped(row));
}

// A press on Restore asks first: the point replaces the whole file, and the box's own draft with
// it. The page answers through `io.ask`, which the mount is handed.
function restorePressed(store, io) {
  const view = boxView(store.getState());
  const point = view === null ? null : view.restore;
  if (point === null || point.off) return;
  const question = `Restore ${point.name}? This puts the file's text back to that point.`;
  if (io.ask === undefined || !io.ask(question)) return;
  store.dispatch(store.actions.restoreAsked(point.name));
}

// The restore line as the view has it: one line of the point's name and age, and its press.
function drawRestore(row, line, button, point) {
  put(row, "hidden", point === null);
  if (point === null) return;
  put(line, "textContent", `${point.name} · ${point.age}`);
  put(button, "textContent", point.busy ? "Restoring" : "Restore");
  put(button, "disabled", point.off);
}

export function mount(store, io) {
  const page = io.document;
  const root = page.querySelector(".av-doc");
  const style = el("style", { textContent: RULES });
  page.head.append(style);

  const head = el("span");
  const link = el("a", { id: "av-edit-box-link", textContent: "Open in VS Code" });
  const restoreLine = el("span", { className: "be-restore-line" });
  const restoreButton = el("button", { id: "av-edit-restore", className: "av-button", textContent: "Restore" });
  restoreButton.setAttribute("type", "button");
  const restore = el("div", { className: "be-restore", hidden: true }, [restoreLine, restoreButton]);
  const field = el("textarea", { id: "av-edit-field", className: "av-field" });
  const said = el("div", { id: "av-edit-said", className: "be-said av-status", role: "alert", "data-state": "error" });
  const disk = el("pre", { id: "av-edit-disk" });
  const rows = { buttons: el("div", { className: "be-row" }), choices: el("div", { className: "be-row" }) };
  // Marked as the shell's own: a comment beside the box quotes none of its words (capture.js).
  const box = el("div", { id: "av-edit-box", className: "block-edit", "data-av-chrome": "" }, [
    el("div", { className: "be-head" }, [head, link]),
    restore,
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

  on(restoreButton, "click", () => restorePressed(store, io));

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

  // The control of the box that has the keyboard, kept to hand it back: a box that is moved leaves
  // the page for a moment, and the keyboard with it. The browser says the keyboard left before it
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

  // The state the store will hold once it hears of the draw `drawn`. It hears as the shell tells
  // the draw (effects/seam.js), which is after the box must stand in its place: the arrival the
  // seam makes is reduced here and not sent, and what it takes for none leaves the state as it is.
  const heard = (drawn) => {
    const action = arrival(store, drawn ?? {});
    return action === null ? store.getState() : reducer(store.getState(), action);
  };

  // A draw the box asked to be kept through leaves it displaced: in the page, but not at its place
  // in the new render. Until it has taken that place, the elements it stands in are what is left
  // of the old render. It takes that place as the shell asks: before the comments' marks are
  // drawn and before any listener hears of the draw, which both read the doc.
  let displaced = false;
  const offBeforeDoc = on(page, "av:beforedoc", (event) => {
    if (box.dataset.stands === undefined || !root.contains(box)) return;
    const { drawn, keep } = event.detail;
    keep(box, () => draw(heard(drawn)));
    displaced = true;
  });

  // The elements a node stands in, from its parent up to the doc's root, the root left out.
  const above = (node) => {
    const chain = [];
    for (let up = node.parentNode; up !== root; up = up.parentNode) chain.push(up);
    return chain;
  };

  // What is left of the old render around a displaced box: the outermost element it stands in.
  // One already out of the page stands in nothing, so there is nothing to read.
  const remains = () => (displaced && root.contains(box) ? above(box).at(-1) : undefined);

  // The blocks of the doc in its order: each element that opens as itself, with its lines.
  const blocks = () => {
    const found = [];
    for (const node of root.querySelectorAll("[data-sourcepos]")) {
      if (displaced && node.contains(box)) continue;
      const chain = [];
      for (let up = node; up !== null && up !== root; up = up.parentElement) {
        chain.push({ tag: up.localName, sourcepos: up.getAttribute("data-sourcepos") });
      }
      // A table is read whole here: the box stands for the block its lines fall in, not a cell.
      const block = blockOf(chain, false);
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

  // The box opened, moved or left: the comments' marks are drawn again (capture.js, onMoved), as
  // a box in place of a block of its own height changes no size the shell watches.
  const moved = () => root.dispatchEvent(new Event("av:moved"));

  const unhide = () => {
    for (const node of root.querySelectorAll(".editing")) node.classList.remove("editing");
  };

  // The children of `from` go around `keeper`, which stays where it is: those ahead of `pivot`
  // before it and the rest after it, in their order; all of them before it when `pivot` is null.
  const surround = (keeper, from, pivot) => {
    const nodes = [...from.childNodes].filter((node) => node !== keeper);
    const at = pivot === null ? nodes.length : nodes.indexOf(pivot);
    keeper.before(...nodes.slice(0, at));
    keeper.after(...nodes.slice(at));
  };

  // After a draw the box was kept through, the new render takes its place around the box, so that
  // the box stands before `before` (at the doc's end for null) and never left the page. Each
  // element the box stands in becomes the new render's element at its depth: it takes that one's
  // attributes, its children and its place, and that one goes. False when the two are not elements
  // of the same kinds, depth for depth: the box is then moved as any other.
  const settle = (before) => {
    const olds = above(box);
    const news = before === null ? [] : above(before);
    if (olds.length !== news.length || olds.some((old, depth) => old.localName !== news[depth].localName)) return false;
    surround(box, before === null ? root : before.parentNode, before);
    olds.forEach((old, depth) => {
      const fresh = news[depth];
      for (const name of old.getAttributeNames()) old.removeAttribute(name);
      for (const name of fresh.getAttributeNames()) old.setAttribute(name, fresh.getAttribute(name));
      surround(old, fresh.parentNode, fresh);
      fresh.remove();
    });
    return true;
  };

  // Put the box where its lines say, unless it stands there: "back" for a box a draw of the doc
  // took out of the page, "moved" for one that stood elsewhere, null for one left where it was,
  // as a displaced box is when the new render can take its place around it. Where it stands is
  // kept on the box itself.
  const stand = (lines, inPlace) => {
    const stands = `${inPlace ? "on" : "at"} ${lines}`;
    if (box.isConnected && !displaced && box.dataset.stands === stands) return null;
    unhide();
    const { block, before } = placeOf(lines, inPlace);
    let did = null;
    // Settling is only for a box still in the doc: one another keeper's place took out of it has
    // no chain of old elements to match the new render's, and is put back like any other.
    if (!(displaced && root.contains(box)) || !settle(before)) {
      did = box.isConnected && !displaced ? "moved" : "back";
      const left = remains();
      if (before === null) root.append(box);
      else before.before(box);
      left?.remove();
    }
    displaced = false;
    // A fold the box stands in is opened: a draw brings the front matter's back closed (render.py).
    for (const up of above(box)) if (up.localName === "details") up.open = true;
    if (block !== null) block.classList.add("editing");
    box.dataset.stands = stands;
    if (did !== null) moved();
    return did;
  };

  // The keyboard goes to a block of the doc, which takes it only with a tabindex: one the view
  // adds is taken off again as the keyboard leaves, unless Edit has made the block a Tab stop
  // since, which is the read view's own and stays. The scroll stays.
  const hand = (block) => {
    if (!block.hasAttribute("tabindex")) {
      block.setAttribute("tabindex", "-1");
      const off = on(block, "blur", () => {
        off();
        if (block.getAttribute("tabindex") === "-1") block.removeAttribute("tabindex");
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
    (remains() ?? box).remove();
    displaced = false;
    delete box.dataset.stands;
    keyboard = null;
    moved();
    if (!had) return;
    const [how, lines] = stood.split(" ");
    const home = placeOf(lines, how === "on").before ?? root.lastElementChild;
    if (home !== null) hand(home);
  };

  // The box as `state` has it: the store's state, or the one it is about to hold.
  const draw = (state = store.getState()) => {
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
    put(field, "rows", view.shown.split("\n").length);
    // The field's text is replaced only when the store holds another: typing never resets it, so
    // the caret, the selection and the undo history stay.
    const replaced = field.value !== view.shown;
    if (replaced) field.value = view.shown;
    put(said, "textContent", view.said ?? "");
    put(said, "hidden", view.said === null);
    put(disk, "textContent", view.disk ?? "");
    put(disk, "hidden", view.disk === null);
    drawRestore(restore, restoreLine, restoreButton, view.restore);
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
    if (opened || replaced) field.setSelectionRange(0, atOpen(opened, state, field));
  };

  on(field, "input", () => typed(store, field));

  // Input inside the box is the box's own: the shell and the other views hear none of it, so no
  // click or selection here is a comment, and no key here is a key of the page.
  for (const type of ["click", "mouseup", "mouseover"]) on(box, type, (event) => event.stopPropagation());
  // A drag that starts in the box and is let go outside it, or crosses it, selects the box's own
  // words with the doc's: the release is the box's too, and is stopped before the shell hears it.
  const offPage = on(page, "mouseup", (event) => {
    const selection = page.getSelection();
    if (box.isConnected && selection !== null && !selection.isCollapsed && selection.getRangeAt(0).intersectsNode(box)) {
      event.stopPropagation();
    }
  }, true);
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

  const endBlock = watch(store, (state) => state.block, () => draw());
  const endFile = watch(store, (state) => state.file, () => draw());
  // The box takes its place as the shell asks for it. One left out of it all the same, displaced
  // by a draw or out of the page, is seen here, in the doc itself: the store may hear of nothing.
  const observer = new MutationObserver(() => {
    if (box.dataset.stands !== undefined && (displaced || !box.isConnected)) draw();
  });
  observer.observe(root, { childList: true });
  draw();
  // Everything the mount put on what outlives it — the page, the store, the doc — is taken off.
  return () => {
    offPage();
    offBeforeDoc();
    observer.disconnect();
    endBlock();
    endFile();
    style.remove();
  };
}
