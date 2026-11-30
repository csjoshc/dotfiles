// The `notice` slice: null, or `{ tone, text, lines }` with tone "ok" or "warn" — the words of
// each state outside a box. One notice shows at a time: a new one takes the place of the one
// before. A slice is `name`, `initial`, `actions` and `reducer(state, action)`; the reducer is
// handed the whole state as it was and answers this slice's next value, the very value it was
// handed when nothing changes.
// Pure: no DOM, and no import but `block`: whether a refused save leaves the box open is the
// block slice's call, so the notice asks it what the same action leaves; a box it leaves
// open is never called saved.

import { reducer as nextBlock } from "./block.js";

export const name = "notice";

export const initial = null;

export const actions = {
  // The storage effect sends `draftNotKept` when a write is refused.
  draftNotKept() {
    return { type: "draftNotKept" };
  },
  noticeClosed() {
    return { type: "noticeClosed" };
  },
};

// The lines of a whole file's text: each ended by LF, a final LF starting none, so "" has no
// line, counted as `lib/place.js` counts them and kept here because a slice takes nothing from `lib`.
function fileLines(text) {
  if (typeof text !== "string" || text === "") return [];
  const lines = text.split("\n");
  if (lines[lines.length - 1] === "") lines.pop();
  return lines;
}

// One line is named in the singular.
function words(verb, lines) {
  return lines.includes("-") ? `${verb} lines ${lines}` : `${verb} line ${lines}`;
}

function span(lines) {
  const [first, last] = lines.split("-");
  return [Number(first), Number(last ?? first)];
}

function spanName(first, last) {
  return first === last ? `${first}` : `${first}-${last}`;
}

// The lines of a draft's own text, counted from `first`: lines put back are sent parted from
// the text around them by a blank line on each side that needs one, and a blank line stands
// no text of its own.
function textLines(first, draft) {
  let lead = 0;
  while (lead < draft.length && draft[lead].trim() === "") lead++;
  let tail = 0;
  while (tail < draft.length - lead && draft[draft.length - 1 - tail].trim() === "") tail++;
  return spanName(first + lead, first + draft.length - 1 - tail);
}

// The one line the block after removed lines now starts on: the first line that is not blank
// after them, numbered as the file numbers it once they are gone — null when none follows.
// The save's answer and the file's arrival come in either order, so the text may hold the
// removed lines still (its `was` stands at its `lines`) or no longer.
function afterRemoved(file, lines, was) {
  const all = fileLines(file.text);
  const [first, last] = span(lines);
  const count = last - first + 1;
  const wasLines = was === "" ? [] : was.split("\n");
  const stillThere =
    wasLines.length === count && wasLines.every((line, i) => all[first - 1 + i] === line);
  for (let i = stillThere ? last : first - 1; i < all.length; i++) {
    if (all[i].trim() !== "") return `${i + 1 - (stillThere ? count : 0)}`;
  }
  return null;
}

export function reducer(state, action) {
  switch (action.type) {
    case "blockSaved": {
      // A box not in saving is not waiting on an answer, as the block slice ignores it.
      const box = state.block;
      if (box === null || box.phase !== "saving") return state.notice;
      if (action.lines === "") {
        return {
          tone: "ok",
          text: words("Removed", box.lines),
          lines: afterRemoved(state.file, box.lines, box.was),
        };
      }
      // A save of lines to add, whose old text is empty, is sent parted by blank lines the
      // answer counts in its span; the notice names the lines of the text alone.
      const [first] = span(action.lines);
      const lines = box.was === "" ? textLines(first, box.draft.split("\n")) : action.lines;
      return { tone: "ok", text: words("Saved", lines), lines };
    }
    case "blockRefused": {
      // A box not in saving is not waiting on an answer, as the block slice ignores it.
      const box = state.block;
      if (box === null || box.phase !== "saving") return state.notice;
      const draft = box.draft === "" ? [] : box.draft.split("\n");
      // The refusal ends as a save that landed, so the box closes, when the newest text
      // already holds the whole draft at the box's lines; the notice is the save's own.
      // The block slice answers what the same action leaves of the box, so the two slices
      // decide by the one rule: a box it leaves open is never called saved.
      if (draft.length === 0 || nextBlock(state, action) !== null) return state.notice;
      const [first] = span(box.lines);
      const lines = box.was === "" ? textLines(first, draft) : spanName(first, first + draft.length - 1);
      return { tone: "ok", text: words("Saved", lines), lines };
    }
    case "modeChosen":
      return action.on === true && state.file.editable === false &&
          typeof state.file.why === "string" && state.file.why !== ""
        ? { tone: "warn", text: state.file.why, lines: null }
        : state.notice;
    case "draftNotKept":
      return { tone: "warn", text: "This draft is not kept across a reload", lines: null };
    case "noticeClosed":
      return null;
    default:
      return state.notice;
  }
}
