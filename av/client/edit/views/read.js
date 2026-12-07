// The doc with Edit on: the block a click opens, the outline, the Tab order, each block's VS Code
// link, and the saved block's tint. The shell alone sets the content of `.av-doc`; a draw drops
// what this view adds to a block, so it is put back on each change of the store and of the doc's
// own tree. The view holds no rule for what a press means: `forPointer` and `forKey` answer a word
// for the press they are handed and the word's action is sent. Where the pointer is stays in the
// page, as does the word a click lands on. The view keeps one thing of its own, the block that has
// the keyboard: a draw takes that block out of the page, and nothing in the page says where it was.

import { forKey, forPointer } from "../state/derive.js";
import { blockOf, caretAt, cellRange } from "../lib/pick.js";
import { textAt, vscodeLink } from "../state/file.js";
import { el, on, watch } from "./dom.js";

// The view's rules, added in one style element when it mounts. Every colour is one of the palette's
// variables and every size a step of the shell's scale where one fits, so the outline, the tint and
// the link follow the theme toggle and the root's text size with no rule for either. A hovered
// block under a hovered one does not take the outline: the pointer's block is the innermost with
// `tabindex`, which is the one a click there would open. Nor does the list or the quote the open
// box stands in, while the pointer is on the box.
const RULES = `
.av-doc.can-edit [tabindex] { cursor: text; border-radius: var(--radius-1); }
.av-doc.can-edit [tabindex]:hover:not(:has([tabindex]:hover, #av-edit-box:hover)),
.av-doc.can-edit [tabindex]:focus { outline: 2px solid var(--accent); outline-offset: 3px; }
/* The tint fades by the veil's shadow: an inset shadow spreads over the block and covers its own
   ground, so a pre keeps its ground under it. It rides box-shadow and not background, whose
   colour on a pre or a striped row is the theme's and would lag the toggle by the fade's time. */
.av-doc [data-sourcepos] { transition: box-shadow .8s ease; }
.av-doc .saved { box-shadow: inset 0 0 0 9999px color-mix(in srgb, var(--ok) 16%, transparent);
  border-radius: var(--radius-1); }
/* The link is a tab that hangs in the doc's right margin, its words running down it: the margin
   is narrower than the words are long, and it is the one place beside a block where no block has
   a line. The text colour on the page's ground reads at over 7:1 in both themes. */
#av-edit-link { position: absolute; inset: auto; margin: 0 0 0 var(--space-2);
  padding: var(--space-2) var(--space-1); overflow: visible; writing-mode: vertical-rl;
  background: var(--bg); color: var(--fg); border: 1px solid var(--s0); border-radius: var(--radius-1);
  font-size: var(--type-small); line-height: var(--line-tight); white-space: nowrap; text-decoration: none; }
#av-edit-link:hover { border-color: var(--accent); }
#av-edit-link:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
/* The first block of an empty file: a place to click, since the doc renders no block. */
#av-edit-first { margin: var(--space-4) 0; padding: var(--space-3); color: var(--dim);
  border: 1px dashed var(--s1); border-radius: var(--radius-2); }
@media (prefers-reduced-motion: reduce) {
  .av-doc [data-sourcepos] { transition: none; }
}
`;

// The first and the last line of "6-7" or "6".
const span = (lines) => {
  const [first, last = first] = lines.split("-").map(Number);
  return [first, last];
};

// The lines of a file's text, as the box counts them: a final LF starts none.
const lineCount = (text) => (text === "" ? 0 : text.replace(/\n$/, "").split("\n").length);

// The cell a pick names, and the offsets of its words in a row: null when the pick is no cell.
const cellOf = (found) => found.cell ?? null;
const range = (row, cell) => (cell === null ? null : cellRange(row, cell));
const words = (row, cell) => (cell === null ? row : row.slice(cell.start, cell.end));

export function mount(store, io) {
  const doc = io.document;
  const view = doc.defaultView;
  const root = doc.querySelector(".av-doc");
  doc.head.append(el("style", { textContent: RULES }));
  // The one link the view moves: it stands outside the doc, so no comment reads it and the doc's
  // draws do not touch it. It is a popover, shown from the block it stands for: the browser then
  // takes it as the next Tab stop after that block, wherever it is in the page's own order.
  const link = el("a", { id: "av-edit-link", textContent: "Open in VS Code" });
  // A browser with no popovers has neither their methods nor their selector. There the link is a
  // plain element in the same place: the pointer reaches it as before and Tab does not, so the
  // keyboard's way to the address is the link in the block's box.
  const popover = "showPopover" in link;
  if (popover) link.setAttribute("popover", "manual");
  else link.hidden = true;
  const linkShown = () => (popover ? link.matches(":popover-open") : !link.hidden);
  const hideLink = () => {
    if (popover) link.hidePopover();
    else link.hidden = true;
  };
  // What a screen reader says after a block's own words. Never shown: each block refers to it.
  const hint = el("p", { id: "av-edit-hint", hidden: true, textContent: "Press Enter to edit this block." });
  // An empty file renders no block, so Edit on offers the first one: a place on line 1, clicked
  // or reached by Tab like any other block, that opens a box whose text is added before line 1.
  const first = el("div", {
    id: "av-edit-first",
    "data-sourcepos": "1:1-1:1",
    "data-av-chrome": "",
    textContent: "This file is empty. Click here to write its first block.",
  });
  doc.body.append(link, hint);

  // What `blockOf` answers for the chain of elements above `element` up to the doc's root: the
  // element a press there opens, with the lines of the file it is on; null when `element` is
  // outside the doc or no element of the chain has source lines. The open box stands in its
  // block's place, inside the list or the quote around that block: a place in the box is in none.
  // `cells` false reads a table whole: a click names a cell to edit, while the Tab stops, the VS
  // Code link and the saved tint belong to the table as one block, since every cell shares its
  // row's line and a large table would otherwise be a Tab stop per cell.
  const pickAt = (element, cells = true) => {
    if (element === null || !root.contains(element) || element.closest("#av-edit-box")) return null;
    const chain = [];
    for (let at = element; at !== root; at = at.parentElement) chain.push(at);
    const found = blockOf(
      chain.map((at) => ({ tag: at.localName, sourcepos: at.getAttribute("data-sourcepos") })),
      cells,
    );
    return found && { element: chain[found.index], lines: found.lines, cell: cellOf(found) };
  };

  // The blocks of the doc: the elements `blockOf` answers for their own chain, a list and a block
  // quote among them, as {element, lines}.
  const blocks = () =>
    [...root.querySelectorAll("[data-sourcepos]")]
      .map((element) => ({ element, pick: pickAt(element, false) }))
      .filter(({ element, pick }) => pick !== null && pick.element === element)
      .map(({ element, pick }) => ({ element, lines: pick.lines }));

  // The block of `all` that stands on `lines`: the innermost on exactly those lines, else the
  // innermost that holds their first line. With `near`, when that line is in no block, the block
  // that starts or ends closest to it; null when there is none.
  const blockOn = (all, lines, near = false) => {
    const [line] = span(lines);
    const away = (block) => {
      const [first, last] = span(block.lines);
      return line < first ? first - line : line > last ? line - last : 0;
    };
    const found = all.findLast((block) => block.lines === lines) ?? all.findLast((block) => away(block) === 0);
    if (found !== undefined || !near) return found ?? null;
    return all.reduce((best, block) => (best === null || away(block) < away(best) ? block : best), null);
  };

  // The block of the doc the pointer is on, from the deepest element the page says is hovered.
  const hoveredBlock = () => {
    const over = root.querySelectorAll(":hover");
    const under = over[over.length - 1];
    return under ? pickAt(under, false) : null;
  };

  // `element` when it is a block of the doc — the keyboard rests on a block itself, not inside one.
  const pickFocus = (element) => {
    const pick = pickAt(element, false);
    return pick && pick.element === element ? pick : null;
  };

  // The block the link stands for, found again by its lines: the link stays while the pointer or
  // the keyboard is on it, and both leave the doc to reach it.
  const heldBlock = () => (link.dataset.lines ? blockOn(blocks(), link.dataset.lines) : null);

  // Hand `element` the keyboard where it stands, with no scroll. A block takes it only with a
  // tabindex, which Edit off leaves it without: -1 keeps it out of the Tab order, and comes off
  // as the keyboard leaves unless Edit has made the block a Tab stop since.
  const give = (element) => {
    if (!element.hasAttribute("tabindex")) {
      element.setAttribute("tabindex", "-1");
      const off = on(element, "blur", () => {
        off();
        if (element.getAttribute("tabindex") === "-1") element.removeAttribute("tabindex");
      });
    }
    element.focus({ preventScroll: true });
  };

  // Show the link for `pick`, or hide it for none. `anew` says to show it again from the block's
  // element though it stands on those lines already: the doc may have been drawn since, which
  // takes the element it was shown from out of the page, or the keyboard is on another block of
  // the same lines.
  const placeLink = (pick, anew) => {
    // No link for a block that is not drawn. The open box hides the block it stands for, and
    // until the pointer next moves the page still says the pointer is on that block. Nor for a
    // block the open box stands in, a list item around it: the box's head has the link already.
    const drawn = pick && pick.element.getClientRects().length > 0 && !pick.element.querySelector("#av-edit-box");
    const address = drawn && vscodeLink(store.getState(), span(pick.lines)[0]);
    const shown = linkShown();
    if (!address) {
      if (shown) hideLink();
      delete link.dataset.lines;
      return;
    }
    link.setAttribute("href", address);
    if (!popover) {
      link.hidden = false;
      // A popover takes its place in the Tab order from the element it is shown from, and only as it
      // is shown: to stand for another block it is hidden and shown again, and keeps the keyboard.
    } else if (anew || !shown || link.dataset.lines !== pick.lines) {
      const had = doc.activeElement === link;
      if (shown) link.hidePopover();
      link.showPopover({ source: pick.element });
      if (had) link.focus({ preventScroll: true });
    }
    link.dataset.lines = pick.lines;
    // The link's top is level with the block's top, and its left edge is the right edge of the
    // doc's column of text, which its own margin clears: it stands in the doc's right padding,
    // where no block reaches, so no line of any block lies under it. It scrolls with the page
    // since it is placed in document coordinates.
    const column = root.getBoundingClientRect().right - Number.parseFloat(view.getComputedStyle(root).paddingRight);
    link.style.top = `${pick.element.getBoundingClientRect().top + view.scrollY}px`;
    link.style.left = `${column + view.scrollX}px`;
  };

  // Where the link belongs now: on the block it stands for while the pointer or the keyboard is on
  // the link itself, else on the block under the pointer or the one that has focus — focus first
  // when the keyboard just moved. `over` and `focus` say what the pointer and the keyboard are on
  // for calls made as they move between the doc, the link and outside, where a read of the page
  // would be early or late.
  const updateLink = ({ onLink, over, focus, preferFocus, anew } = {}) => {
    let pick = null;
    if (store.getState().mode.name === "edit") {
      const keyboard = focus === undefined ? doc.activeElement : focus;
      const held = ((onLink ?? link.matches(":hover")) || keyboard === link) && heldBlock();
      const hovered = over !== undefined ? over : hoveredBlock();
      const focused = pickFocus(keyboard);
      pick = held || (preferFocus ? focused ?? hovered : hovered ?? focused);
    }
    placeLink(pick, anew);
  };

  // The word a click lands on: the run of non-space around the caret its point falls in, "" when
  // the point is not in text or the browser will not say where it falls.
  const clickedWord = (event) => {
    const caret = doc.caretRangeFromPoint?.(event.clientX, event.clientY);
    const node = caret?.startContainer;
    if (!node || node.nodeType !== 3) return "";
    const data = node.data;
    let first = caret.startOffset;
    let last = caret.startOffset;
    while (first > 0 && /\S/.test(data[first - 1])) first--;
    while (last < data.length && /\S/.test(data[last])) last++;
    return data.slice(first, last);
  };

  const isTaskBox = (target) => target.matches?.("input[type='checkbox']") === true;

  // The task box a press is on: the pressed element, or the box whose place holds the point. The
  // shell draws a ticked box with its tick cut out of it, so a press on the tick lands on the list
  // behind the box.
  const taskBoxAt = (event) => {
    if (isTaskBox(event.target)) return event.target;
    const holds = (box) => {
      const at = box.getBoundingClientRect();
      return at.left <= event.clientX && event.clientX <= at.right && at.top <= event.clientY && event.clientY <= at.bottom;
    };
    return [...root.querySelectorAll("input[type='checkbox']")].find(holds) ?? null;
  };

  // A press on the doc. `forPointer` hears of it under the names the browser gave it, with `target`
  // the class of what was pressed; its word decides everything. A word that opens nothing leaves
  // the press to the browser: a link is followed, a drag's selection stays, the rest is as today.
  const press = (event) => {
    const box = taskBoxAt(event);
    const target = box ?? event.target;
    const pick = pickAt(target);
    const pressed = target.closest?.("#av-edit-box")
      ? "box"
      : target.closest?.("a")
        ? "link"
        : box
          ? "task"
          : pick
            ? "block"
            : "no-lines";
    const state = store.getState();
    const word = forPointer(state, {
      target: pressed,
      button: event.button,
      metaKey: event.metaKey,
      ctrlKey: event.ctrlKey,
      altKey: event.altKey,
      shiftKey: event.shiftKey,
      pointerType: event.pointerType ?? "mouse",
      selected: !view.getSelection().isCollapsed,
    });
    if (pick === null || (word !== "open" && word !== "move" && word !== "refuse")) return;
    event.preventDefault();
    // A cell's words are the field's text, so the caret counts inside them.
    const row = textAt(state, pick.lines);
    const cell = range(row, pick.cell);
    // The clicked word is read before the box opens: the box then stands in the block's place, and
    // the click's point is on the box.
    const caret = caretAt(clickedWord(event), words(row, cell));
    store.dispatch(store.actions.blockOpened(pick.lines, cell));
    // The box's field is in the page by the time dispatch returns, when this client's box draws it.
    const field = doc.querySelector("#av-edit-field");
    if (field === null) return;
    // A refusal lets no state change go through, so the box hears nothing: the view moves the focus.
    if (word === "refuse") field.focus();
    else field.setSelectionRange(caret, caret);
  };

  // A task's box is disabled, and the browser sends no click for a press on a disabled control:
  // the pointer's release still reaches the doc, so a press on a box is heard there and nowhere else.
  on(root, "click", (event) => {
    if (!isTaskBox(event.target)) press(event);
  });
  on(root, "pointerup", (event) => {
    if (isTaskBox(event.target)) press(event);
  });

  // A key press, heard on the document as the shell's own keys are. `at` is where the keyboard is:
  // a focused block of the doc, a field of the panel or comment box, the open box's field, the rest
  // of the box, or anywhere else. Only the words a press on a block can answer are this view's;
  // "toggle", "save", "cancel" and "keep" belong to the other views and pass it by.
  on(doc, "keydown", (event) => {
    const target = event.target;
    const pick = pickAt(target);
    const at = pick !== null && pick.element === target
      ? "block"
      : target.id === "av-edit-field"
        ? "box-field"
        : target.closest?.("#av-edit-box")
          ? "box"
          : target.closest?.("#av-panel, #av-comment") && target.matches?.("input, textarea, select")
            ? "field"
            : "page";
    const word = forKey(store.getState(), {
      key: event.key,
      metaKey: event.metaKey,
      ctrlKey: event.ctrlKey,
      altKey: event.altKey,
      shiftKey: event.shiftKey,
      isComposing: event.isComposing,
      at,
    });
    if (pick === null || (word !== "open" && word !== "move" && word !== "refuse")) return;
    event.preventDefault();
    const row = textAt(store.getState(), pick.lines);
    store.dispatch(store.actions.blockOpened(pick.lines, range(row, pick.cell)));
    if (word === "refuse") doc.querySelector("#av-edit-field")?.focus();
  });

  // The link tracks the pointer between the doc, the link and outside. The link stands in the margin
  // beside its block, so the pointer crosses the doc's own ground to reach it: off the block to its
  // right, level with the block or the link, it is on its way there and the link stays.
  const onWay = (event) => {
    const held = heldBlock();
    if (held === null) return false;
    const from = held.element.getBoundingClientRect();
    const to = link.getBoundingClientRect();
    return event.clientX >= from.right
      && event.clientY >= Math.min(from.top, to.top) && event.clientY <= Math.max(from.bottom, to.bottom);
  };
  const track = (event) => {
    const over = pickAt(event.target);
    updateLink({ over, onLink: over === null && onWay(event) ? true : undefined });
  };
  on(root, "pointerover", track);
  // No element is entered as the pointer moves over the doc's ground, so its way is read at each move.
  on(root, "pointermove", (event) => {
    if (linkShown() && pickAt(event.target) === null) track(event);
  });
  on(root, "pointerout", (event) => {
    if (root.contains(event.relatedTarget)) return;
    updateLink({ onLink: event.relatedTarget === link, over: null });
  });
  on(link, "pointerout", (event) => {
    if (!root.contains(event.relatedTarget)) updateLink({ onLink: false, over: null });
  });

  // The block that has the keyboard, as {element, lines}; null while none has it. Kept because a
  // draw of the doc takes the block out of the page and the keyboard falls to the page with it:
  // the next draw of this view then hands it to the block now on those lines.
  let kept = null;
  on(root, "focusin", (event) => {
    kept = pickFocus(event.target);
    updateLink({ preferFocus: true, anew: true });
  });
  on(root, "focusout", (event) => {
    // The browser says the keyboard left a block before a draw takes the block out of the page, so
    // whether it left for good is read once the script that moved it is done: it did when the block
    // is still in the page and the keyboard is not on it. While another window is in front the
    // keyboard is still the block's.
    view.queueMicrotask(() => {
      if (kept !== null && kept.element.isConnected && doc.activeElement !== kept.element) kept = null;
    });
    updateLink({ focus: event.relatedTarget });
  });
  on(link, "focusout", (event) => updateLink({ focus: event.relatedTarget }));
  on(view, "resize", () => updateLink());
  // A draw or a folding panel flows the layout again and moves the block under the link.
  new view.ResizeObserver(() => updateLink()).observe(root);

  // The saved block's tint ends at the next scroll or click, in either mode.
  const endTint = () => {
    if (store.getState().notice?.lines != null) store.dispatch(store.actions.noticeClosed());
  };
  on(view, "scroll", endTint);
  on(doc, "click", endTint);

  // An empty file has no block to click: Edit on offers a first one, out of the way of a box. A
  // file of white space alone offers it after its last line, so the offer never replaces that text.
  const offer = (state, editing) => {
    const text = state.file.text ?? "";
    const blank = editing && state.block === null && text.trim() === "";
    if (!blank) {
      first.remove();
      return;
    }
    const line = lineCount(text) + 1;
    first.setAttribute("data-sourcepos", `${line}:1-${line}:1`);
    first.textContent = text === ""
      ? "This file is empty. Click here to write its first block."
      : "This file holds only white space. Click here to write a block.";
    if (!first.isConnected) root.append(first);
  };

  // Put on the doc what the state says. `redrawn` says the doc's own tree changed, which a draw of
  // the shell does: the element the link was shown from may be out of the page.
  const draw = (redrawn) => {
    const state = store.getState();
    const editing = state.mode.name === "edit";
    root.classList.toggle("can-edit", editing);
    offer(state, editing);
    const all = blocks();
    // The notice's lines are the block to tint: the lines a save wrote, or the line the block after
    // removed lines now starts on.
    const tinted = state.notice?.lines != null ? blockOn(all, state.notice.lines)?.element : undefined;
    for (const { element } of all) {
      if (editing) {
        element.setAttribute("tabindex", "0");
        element.setAttribute("aria-describedby", hint.id);
      } else {
        element.removeAttribute("aria-describedby");
        // With Edit off no block keeps the Tab stop Edit gave it: the keyboard leaves the one that
        // had it and goes to the page. A -1 stays: whoever handed that block the keyboard takes it off.
        if (element.getAttribute("tabindex") === "0") {
          if (element === doc.activeElement) element.blur();
          element.removeAttribute("tabindex");
        }
      }
      element.classList.toggle("saved", element === tinted);
    }
    // The shell drew the doc while a block had the keyboard: the block on its lines takes it, or
    // the nearest one when those lines are gone, never the page.
    if (kept !== null && !kept.element.isConnected && doc.activeElement === doc.body) {
      const block = blockOn(all, kept.lines, true);
      kept = null;
      if (block !== null) give(block.element);
    }
    updateLink({ anew: redrawn });
  };

  watch(store, (state) => state, () => draw(false));
  // The saved block takes the keyboard once, as its notice arrives, and no later change of the
  // store hands it over again. It waits for the views after this one to draw the same change: the
  // box is then out of the block's place.
  watch(store, (state) => state.notice, (notice) => {
    if (notice === null || notice.lines === null) return;
    view.queueMicrotask(() => {
      const block = blockOn(blocks(), notice.lines);
      if (block !== null) give(block.element);
    });
  });
  // The shell tells the store of a draw only when the file is another, and a draw of the same file
  // drops what this view added all the same: every draw is seen in the doc's own tree.
  new view.MutationObserver(() => draw(true)).observe(root, { childList: true });
  draw(false);
}
