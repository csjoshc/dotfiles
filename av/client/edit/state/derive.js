// The selectors: why Edit is off, what each key and pointer input means, and what the open box
// shows, read out of the state's plain data. A key or a pointer input answers one word of the
// fixed list — "open", "move", "refuse", "save", "cancel", "keep", "toggle" — or null, and sends
// nothing: the view that asked sends the word's action. Pure: no DOM, no imports.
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

// A bare Enter: on a block it does what a click there does. In a cell's field it saves, since the
// row of a table can hold no second line; anywhere else it is a field's new line, or nothing.
const bareEnter = (state, press) => {
  if (press.at === "block" && state.mode.name === "edit") return overBox(state.block);
  return press.at === "box-field" && state.block?.cell !== undefined ? "save" : null;
};

// The words of the cause that keeps Edit off, or null for a file the page may edit: the
// server's `why` as it sent it, or the `file` slice's own words for a page behind its file.
// Before the first arrival `why` is null, and so is the answer.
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
    if (bare) return bareEnter(state, press);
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

// The field's text: a cell's words when the box was opened on one, else the whole draft.
const shown = (box) => (box.cell === undefined ? box.draft : box.draft.slice(box.cell.start, box.cell.end));

// The age of a restore point, from its `at` to `now`, in the largest whole unit that fits: "just
// now", "5 minutes ago", "2 hours ago", "3 days ago". "" for a time that cannot be read.
const AGES = [[86400, "day"], [3600, "hour"], [60, "minute"]];

export function pointAge(at, now) {
  const then = Date.parse(at);
  if (!Number.isFinite(then) || !Number.isFinite(now)) return "";
  const seconds = Math.max(0, Math.floor((now - then) / 1000));
  for (const [size, unit] of AGES) {
    if (seconds < size) continue;
    const count = Math.floor(seconds / size);
    return `${count} ${unit}${count === 1 ? "" : "s"} ago`;
  }
  return "just now";
}

// A box whose save or restore is on its way: its field takes no typing, and its presses wait.
const onItsWay = (phase) => phase === "saving" || phase === "restoring";

// Cancel waits while a save or restore is on its way, and under a question it already asks.
const cancelOff = (working, phase) => working || phase === "asking";

// The restore line of the box: the file's one point, its name and age, and whether a restore is on
// its way. Null when the file has no history.
function restoreLine(state, phase) {
  const point = state.file.history?.[0];
  if (point === undefined) return null;
  // `busy` is the label; `off` is the press, which the restore reducer takes only in RESTS.
  return { name: point.name, age: pointAge(point.at, Date.now()), busy: phase === "restoring",
           off: onItsWay(phase) || phase === "asking" };
}

// What the open box shows, or null while none is open. The box's view copies the answer into its
// elements and holds no rule of its own for a phase:
//   head      the file's name and the box's lines, "plan.md · lines 6-7"; one line is "line 6"
//   label     the field's name
//   first     the box's first line, which its VS Code link opens
//   shown     the field's text: a cell's words when the box has `cell`, else the whole draft
//   readOnly  whether the field takes no typing: while a save or restore is on its way
//   inPlace   whether the box stands for the block on its lines, which is hidden meanwhile; not
//             when its lines only say where text would be added
//   said      the box's message or null: the block slice's own words, else what `gone` and
//             `stale` say
//   disk      the text on disk a stale box shows, else null
//   restore   the file's restore point as { name, age, busy }, or null when it has none
//   buttons   Save and Cancel, which stand in every phase
//   choices   what a phase offers beside them
// A button is { name, label, title, sends, shown, disabled, busy, focus }: `sends` names the
// creator of its one action, `title` its key or null, `busy` a save on its way, which takes no
// press, and `focus` the choice the keyboard goes to as it comes into view.
export function boxView(state) {
  const box = state.block;
  if (box === null) return null;
  const { phase } = box;
  // Where the box rests: under the question, the phase it was asked in.
  const rests = phase === "asking" ? box.from : phase;
  const saving = phase === "saving";
  const working = onItsWay(phase);
  const lines = box.lines.includes("-") ? `lines ${box.lines}` : `line ${box.lines}`;
  const file = state.file.name;
  const button = (name, label, sends, shown, more) => ({
    name, label, title: null, sends, shown, disabled: false, busy: false, focus: false, ...more,
  });
  let said = box.said;
  if (said === null && phase === "gone") said = "These lines are gone from the file";
  if (said === null && phase === "stale") said = "These lines changed on disk";
  return {
    // Before the file's path is known there is no name to give.
    head: file === null ? lines : `${file} · ${lines}`,
    label: file === null ? `Source of ${lines}` : `Source of ${lines} of ${file}`,
    first: box.lines.split("-")[0],
    shown: shown(box),
    readOnly: working,
    // A gone box's line is where its text would be added, and so is the line of a box with no
    // old text: a save that puts text back.
    inPlace: rests !== "gone" && box.was !== "",
    said,
    disk: box.disk,
    restore: restoreLine(state, phase),
    buttons: [
      button("save", saving ? "Saving" : "Save", "blockSaveAsked", true, {
        title: "Save these lines (Cmd+Enter or Ctrl+Enter)",
        // In `stale` and `gone` Save waits for my choice, and so it does under their question.
        disabled: rests === "stale" || rests === "gone" || working,
        busy: saving,
      }),
      button("cancel", "Cancel", "cancelAsked", true, {
        title: "Cancel this edit (Esc)",
        disabled: cancelOff(working, phase),
      }),
    ],
    choices: [
      button("retry", "Try again", "blockSaveAsked", phase === "failed"),
      button("replace", "Replace the text on disk", "diskTextReplaced", phase === "stale"),
      button("use-disk", "Use the text on disk", "diskTextTaken", phase === "stale"),
      button("put-back", "Put my text back", "diskTextReplaced", phase === "gone"),
      // The answer that loses nothing: Esc gives it too.
      button("keep", "Keep editing", "keepChosen", phase === "asking", { title: "Keep editing (Esc)", focus: true }),
      button("discard", "Discard changes", "discardChosen", phase === "asking" || phase === "gone"),
    ],
  };
}
