// The selectors: why Edit is off, and what each key and pointer input means, read out of the
// state's plain data. Each answers one word of the fixed list — "open", "move", "refuse",
// "save", "cancel", "keep", "toggle" — or null, and sends nothing: the view that asked sends
// the word's action. Pure: no DOM, no imports.
//
// The words of the box a press meets: "no box" is `block` null, "clean" an `open` box whose
// draft is its old text, "held" any other (`open` changed, `asking`, `failed`, `stale` or
// `gone`), and "saving" a box in `saving`.

// What Enter on a focused block, or a click on one, does to the box it meets.
const overBox = (block) => {
  if (block === null) return "open";
  if (block.phase === "open" && block.draft === block.was) return "move";
  return "refuse";
};

// The words of the cause that keeps Edit off, or null for a file the page may edit: the
// server's `why` as it sent it, or the `file` slice's own words for an empty file or a page
// behind its file. Before the first arrival `why` is null, and so is the answer.
export function editReason(state) {
  return state.file.editable === true ? null : state.file.why;
}

// `press` is what the browser told the view of one key press, under the event's own names —
// `key`, the four modifiers and `isComposing` — plus `at`, where the keyboard is: "page" for
// anywhere that is none of the rest, "block" a block of the doc that has focus, "field" a field
// of the panel or comment box, "box-field" the open box's field and "box" the rest of it. While
// a composition is under way every key is the composition's, and a key with no row answers null.
export function forKey(state, press) {
  if (press.isComposing === true) return null;
  const bare =
    press.metaKey !== true && press.ctrlKey !== true && press.altKey !== true && press.shiftKey !== true;
  // The Edit toggle's key: nothing while the file may not be edited, and a letter in a field.
  if (press.key === "e" && bare && (press.at === "page" || press.at === "block")) {
    return state.file.editable === true ? "toggle" : null;
  }
  if (press.key === "Enter") {
    // A bare Enter on a focused block with Edit on does what a click there does; anywhere else
    // it is a control's click, a field's new line, or nothing.
    if (bare) {
      return press.at === "block" && state.mode.name === "edit" ? overBox(state.block) : null;
    }
    // Cmd or Ctrl with Enter in the box's field is Save: nothing while a save is on its way
    // or waits on the choice of a stale or gone box.
    if ((press.metaKey === true || press.ctrlKey === true) && press.at === "box-field") {
      const phase = state.block === null ? null : state.block.phase;
      return phase === "saving" || phase === "stale" || phase === "gone" ? null : "save";
    }
    return null;
  }
  if (press.key === "Escape") {
    // Inside the box the press is the box's and goes no further: "Keep editing" while it asks,
    // nothing while a save is on its way, else Cancel. Anywhere else the client turns Edit off;
    // the shell's own listener closes its comment box and turns Comment off.
    if (press.at === "box-field" || press.at === "box") {
      const phase = state.block === null ? null : state.block.phase;
      if (phase === "asking") return "keep";
      if (phase === "saving") return null;
      return "cancel";
    }
    return state.mode.name === "edit" ? "toggle" : null;
  }
  // `c` answers nothing: Comment is the shell's key, and the store only mirrors it.
  return null;
}

// `press` is what the browser told the view of one pointer press: `target`, the class of what
// was pressed — "block" or "link" the text of a block that has source lines (a press on a
// comment's mark has the class of what lies under it), "task" a task-list box, "no-lines" a
// place with no source lines, "box" anywhere inside the open box, "chrome" the panel or av's
// comment box and "vscode-link" a block's VS Code link — plus the event's `button` and
// modifiers, its `pointerType` and `selected`, whether the press selected text. Only one cell
// answers a word: Edit on, the main button, no modifier and no selection, on a block, a link
// or a task box — and it does what Enter on a block does. A tap is a click: `pointerType`
// changes no answer.
export function forPointer(state, press) {
  const bare =
    press.metaKey !== true && press.ctrlKey !== true && press.altKey !== true && press.shiftKey !== true;
  const opens = press.target === "block" || press.target === "link" || press.target === "task";
  if (state.mode.name === "edit" && opens && press.button === 0 && bare && press.selected === false) {
    return overBox(state.block);
  }
  return null;
}
