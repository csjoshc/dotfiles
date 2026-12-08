// The `block` slice: the box open on a block of the doc, or null when none is ("closed"). A box
// is `{ lines, was, draft, phase, from, said, disk }`: its lines, the old text, the text in the
// field, one of open, asking, saving, restoring, failed, stale and gone, the phase Cancel was
// asked in, the box's own message, and the text on disk a stale box shows. The reducer is the
// phase table: what a box becomes on each action in each phase, the very object it was handed
// when nothing changes.
// A box in `saving` also holds the file's text its save was asked on, and a box in `restoring` the
// restore point it puts back, under keys of this module's own: neither is one of the box's seven
// keys, so they are never written out with them or stored.
// Pure: no DOM, and no import but `place`.

import { place } from "../lib/place.js";

export const name = "block";

export const initial = null;

export const actions = {
  blockOpened(lines) {
    return { type: "blockOpened", lines };
  },
  blockTyped(draft) {
    return { type: "blockTyped", draft };
  },
  blockSaveAsked() {
    return { type: "blockSaveAsked" };
  },
  // `lines` are those of the save's ok answer.
  blockSaved(lines) {
    return { type: "blockSaved", lines };
  },
  blockRefused() {
    return { type: "blockRefused" };
  },
  // `said` is the whole sentence the box shows.
  blockFailed(said) {
    return { type: "blockFailed", said };
  },
  // `name` is the restore point the box puts back, and `said` what a refusal of it told.
  restoreAsked(name) {
    return { type: "restoreAsked", name };
  },
  restoreSaved() {
    return { type: "restoreSaved" };
  },
  restoreRefused(said) {
    return { type: "restoreRefused", said };
  },
  restoreFailed(said) {
    return { type: "restoreFailed", said };
  },
  cancelAsked() {
    return { type: "cancelAsked" };
  },
  discardChosen() {
    return { type: "discardChosen" };
  },
  keepChosen() {
    return { type: "keepChosen" };
  },
  diskTextTaken() {
    return { type: "diskTextTaken" };
  },
  diskTextReplaced() {
    return { type: "diskTextReplaced" };
  },
  // What session storage held: a mode, and a box or null. Every slice reads this action.
  restored({ mode, block }) {
    return { type: "restored", mode, block };
  },
};

const HELD = "Save or cancel this edit first";

// What a refused save says when the newest text leaves its box open: the file changed while
// saving, the draft is kept, and Save is live.
const OUTRAN = "Not saved: the file changed while saving. Your text is kept; save again.";

// The phases a box rests in, which are also the phases Cancel can be asked in.
const RESTS = ["open", "failed", "stale", "gone"];

// The lines of a whole file's text: each ended by LF, a final LF starting none, so "" has no line.
function fileLines(text) {
  if (text === "") return [];
  const lines = text.split("\n");
  if (lines[lines.length - 1] === "") lines.pop();
  return lines;
}

// The first and last line numbers of `lines`.
function span(lines) {
  const [first, last] = lines.split("-");
  return [Number(first), Number(last ?? first)];
}

// The text of `lines` in a file's text, as a block's text: joined by LF, none after the last.
// The slice holds its own cut: `place` counts a file's lines but answers no part of one.
function cut(text, lines) {
  const [first, last] = span(lines);
  return fileLines(text).slice(first - 1, last).join("\n");
}

const clean = (box) => box.phase === "open" && box.draft === box.was;

// The key of the text a saving box's lines number: an arrival leaves the box as it is, so they
// go on numbering the text its save was asked on, whatever the file becomes meanwhile.
const ASKED_ON = Symbol("the text a save was asked on");

// The key of the restore point a restoring box puts back: like ASKED_ON it is no key of the box,
// so it is never written out with them or stored.
const POINT = Symbol("the restore point a box puts back");

// The restore point a restoring box names, or null for any other box.
export const restorePoint = (box) => (box === null || box === undefined ? null : box[POINT] ?? null);

// Whether the file changed while a box's save was on its way. A box read back from its seven
// keys holds no such text, and is taken as asked on the text the page holds.
const outrun = (box, file) => ASKED_ON in box && box[ASKED_ON] !== file.text;

// A box on its way to the server against the old text `was`, asked on the file's `text`; white
// space alone is empty text. A save that would change nothing closes the box instead: nothing
// is written.
function saving(box, was, text) {
  const draft = /\S/.test(box.draft) ? box.draft : "";
  if (draft === was || box.draft === was) return null;
  return {
    ...box, was, draft, phase: "saving", from: null, said: null, disk: null, [ASKED_ON]: text,
  };
}

// A box in `asking` back in the phase the question was asked in. `disk` is null while the box
// asks, so a box that returns to `stale` cuts it again from the text the page holds.
function back(box, text, draft = box.draft) {
  const disk = box.from === "stale" ? cut(text, box.lines) : null;
  return { ...box, draft, phase: box.from, from: null, disk };
}

// Which row of the table places a box in `text`: `place`'s word, but for two answers that name
// no lines of the file a box could rest on.
function rowOf(text, box, before) {
  const row = place(text, box, before);
  if (row.placed === "stale") {
    // No text can have changed past the last line: those lines are gone, and an empty draft is
    // a removal that landed. `place` says it of a box one past the end of the text the page held.
    const [first] = span(row.lines);
    if (first <= fileLines(text).length) return row;
    return box.draft === "" ? { placed: "saved", lines: null } : { placed: "gone", lines: `${first}` };
  }
  // An empty old text is put at the line its text would be added before, as a gone box is.
  // A failed box is left to follow that line: it is that save, waiting to be tried again.
  const added = row.placed === "at" && box.was === "" && box.phase !== "failed";
  return added && cut(text, row.lines) !== "" ? { placed: "gone", lines: row.lines } : row;
}

// Where its row puts a box that is open, failed, stale or gone, placed in `text`; null closes it.
// Every text is cut from `text`, and what the box said stays only while its phase does.
function land(box, text, before) {
  const { placed, lines } = rowOf(text, box, before);
  const to = (phase, fields) => ({
    ...box,
    disk: null,
    ...fields,
    phase,
    said: phase === box.phase ? box.said : null,
  });
  switch (placed) {
    case "saved":
      // The lines hold the draft. A box with no change of mine has no draft to land.
      return clean(box) ? box : null;
    case "at":
      // The old text stands: a failed box keeps its failure, and any other is open there.
      return to(box.phase === "failed" ? "failed" : "open", { lines });
    case "gone":
      return clean(box) ? null : to("gone", { lines });
    default: {
      // The lines hold another text. A box with no change of mine takes it; a gone box is
      // placed by its old text alone, so it stays gone and only its line moves.
      if (box.phase === "gone") return to("gone", { lines: `${span(lines)[0]}` });
      const disk = cut(text, lines);
      return clean(box) ? to("open", { lines, was: disk, draft: disk }) : to("stale", { lines, disk });
    }
  }
}

// The draft "Put my text back" sends, as lines to add before the box's line: it stands as a
// block of its own once a blank line parts it from text above it and from text below. A blank
// line there already, or the file's edge, asks for none.
function ownBlock(box, text) {
  const all = fileLines(text);
  const [first] = span(box.lines);
  let draft = box.draft;
  if ((all[first - 2] ?? "").trim() !== "") draft = `\n${draft}`;
  if ((all[first - 1] ?? "").trim() !== "") draft = `${draft}\n`;
  return { ...box, draft };
}

// A box in `asking` is placed as a box in the phase the question was asked in and goes on
// asking: the phase its row names is the one "Keep editing" returns to.
function placed(box, text, before) {
  if (box.phase !== "asking") return land(box, text, before);
  const rests = land({ ...box, phase: box.from, from: null }, text, before);
  return rests === null ? null : { ...rests, phase: "asking", from: rests.phase, disk: null };
}

// The phase a stored box rests in: a save or restore on its way was never kept, and a question
// rests in the phase it was asked in.
function resting(phase, from) {
  if (phase === "saving" || phase === "restoring") return "open";
  return phase === "asking" ? from : phase;
}

// What a stored box keeps of its message: nothing from a save or restore that was on its way.
const keptSaid = (phase, said) => (phase !== "saving" && phase !== "restoring" && typeof said === "string" ? said : null);

// The box session storage held, as it returns: a save that was on its way is open again and a
// question is back in the phase it was asked in. Null for anything that is no box.
function stored(value) {
  if (value === null || typeof value !== "object") return null;
  const { lines, was, draft, phase, from, said } = value;
  if (typeof lines !== "string" || !/^[1-9]\d*(-[1-9]\d*)?$/.test(lines)) return null;
  const [first, last] = span(lines);
  if (first > last || typeof was !== "string" || typeof draft !== "string") return null;
  const rests = resting(phase, from);
  if (!RESTS.includes(rests)) return null;
  return { lines, was, draft, phase: rests, from: null, said: keptSaid(phase, said), disk: null };
}

// A box whose save or restore is on its way: its field takes no typing, and no arrival places it.
const onItsWay = (phase) => phase === "saving" || phase === "restoring";

// A restore point asked for over a box at rest: the box puts it back and says nothing until.
function restoreAskedBox(box, phase, name) {
  if (box === null || !RESTS.includes(phase)) return box;
  return { ...box, phase: "restoring", from: null, said: null, disk: null, [POINT]: name };
}

// The point is back. The box keeps its lines and takes the text they hold now: a draw that came
// first already brought the restored text, and one that comes after places the box on it as a
// clean box.
function restoreSavedBox(box, phase, text) {
  if (phase !== "restoring") return box;
  const rest = { ...box };
  delete rest[POINT];
  const now = cut(text, box.lines);
  return { ...rest, was: now, draft: now, phase: "open", from: null, said: null, disk: null };
}

// Refused as changed: the text that changed is shown on disk, and the box waits.
function restoreRefusedBox(box, phase, text, said) {
  if (phase !== "restoring") return box;
  const rest = { ...box };
  delete rest[POINT];
  return { ...rest, phase: "stale", from: null, said, disk: cut(text, box.lines) };
}

function restoreFailedBox(box, phase, said) {
  if (phase !== "restoring") return box;
  const rest = { ...box };
  delete rest[POINT];
  return { ...rest, phase: "failed", from: null, said };
}

// An arrival of the revision the page holds is no arrival, and a box whose save or restore is on
// its way stays as it is: its own answer decides.
function arrivedBox(box, phase, state, action) {
  if (action.rev === state.file.rev || phase === "closed" || onItsWay(phase)) return box;
  return placed(box, action.text ?? "", state.file.text ?? undefined);
}

export function reducer(state, action) {
  const box = state.block;
  const phase = box === null ? "closed" : box.phase;
  // A file that is not text has no line the page can read: it is placed in as the empty text.
  const text = state.file.text ?? "";
  switch (action.type) {
    case "blockOpened": {
      if (state.mode.name !== "edit") return box;
      // Only a box with no change of mine moves to the block that was clicked.
      if (box !== null && !clean(box)) return { ...box, said: HELD };
      const was = cut(text, action.lines);
      return { lines: action.lines, was, draft: was, phase: "open", from: null, said: null, disk: null };
    }
    case "blockTyped":
      // The field is read-only while a save is on its way; typing answers "Keep editing".
      if (phase === "closed" || onItsWay(phase)) return box;
      return phase === "asking" ? back(box, text, action.draft) : { ...box, draft: action.draft };
    case "blockSaveAsked": {
      // In `stale` and `gone` Save waits for my choice, and so it does under their question.
      const rests = phase === "asking" ? box.from : phase;
      return rests === "open" || rests === "failed" ? saving(box, box.was, state.file.text) : box;
    }
    case "blockSaved":
      return phase === "saving" ? null : box;
    case "blockRefused": {
      if (phase !== "saving") return box;
      const { [ASKED_ON]: before, ...sent } = box;
      // The lines the save was sent with number an older text: the box is placed from that
      // text, as an arrival places an open box, so it never rests on a line by its number
      // alone. Where that leaves it open it says the save did not happen; its own phases
      // say what they always say, and a placing that holds the draft closes it.
      if (outrun(box, state.file)) {
        return land({ ...sent, phase: "open", said: OUTRAN }, text, before);
      }
      const row = place(text, sent);
      if (row.placed === "gone") return { ...sent, lines: row.lines, phase: "gone", said: null };
      // Refused as changed, wherever the old text stands: the box shows the text on disk.
      const lines = row.lines ?? sent.lines;
      return { ...sent, lines, phase: "stale", said: null, disk: cut(text, lines) };
    }
    case "blockFailed": {
      if (phase !== "saving") return box;
      const { [ASKED_ON]: before, ...sent } = box;
      const failed = { ...sent, phase: "failed", said: action.said };
      // As above: the failed box is placed from the text its save was asked on.
      return outrun(box, state.file) ? land(failed, text, before) : failed;
    }
    case "cancelAsked":
      if (!RESTS.includes(phase)) return box;
      return clean(box) ? null : { ...box, phase: "asking", from: phase, disk: null };
    case "keepChosen":
      return phase === "asking" ? back(box, text) : box;
    case "discardChosen":
      return phase === "asking" || phase === "gone" ? null : box;
    case "diskTextTaken":
      if (phase !== "stale") return box;
      return { ...box, was: box.disk, draft: box.disk, phase: "open", said: null, disk: null };
    case "diskTextReplaced":
      // Against the text on disk, or as lines added where they were: an empty old text and
      // one line number is the form that adds text before that line.
      if (phase === "stale") return saving(box, box.disk, state.file.text);
      return phase === "gone" ? saving(ownBlock(box, text), "", state.file.text) : box;
    case "restoreAsked":
      return restoreAskedBox(box, phase, action.name);
    case "restoreSaved":
      return restoreSavedBox(box, phase, text);
    case "restoreRefused":
      return restoreRefusedBox(box, phase, text, action.said);
    case "restoreFailed":
      return restoreFailedBox(box, phase, action.said);
    case "fileArrived":
      return arrivedBox(box, phase, state, action);
    case "restored": {
      // The stored box meets the file as it now is, with no text to compare it with.
      const kept = stored(action.block);
      return kept === null ? null : land(kept, text);
    }
    default:
      return box;
  }
}
