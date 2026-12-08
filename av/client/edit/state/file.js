// The `file` slice: the file as the server last said it, and the revision the shell has drawn.
// A slice is `name`, `initial`, `actions` and `reducer(state, action)`; the reducer is handed the
// whole state as it was and answers this slice's next value, the very object it was handed when
// nothing changes. An action is `{ type, ...fields }` with `type` its creator's name.
// Pure: no DOM, no imports.

export const name = "file";

export const initial = {
  path: null,
  name: null,
  text: null,
  rev: null,
  drawn: null,
  editable: false,
  why: null,
};

export const actions = {
  // `path` rides only on the arrival `source` makes; `drawn` is the revision the shell shows as
  // the arrival comes, which for a draw is its own. `history` is the file's restore points, when
  // the arrival carries them: a draw carries none, and leaves those the slice holds.
  fileArrived({ path, text, rev, editable, why, drawn, history }) {
    return { type: "fileArrived", path, text, rev, editable, why, drawn, history };
  },
};

// The last part of a path, or null while the path is not known.
const nameOf = (path) => (path === null ? null : path.slice(path.lastIndexOf("/") + 1));

// `next` with its restore points set to `points`: the key is left out when there are none, so a
// file with no history is the object it always was.
function withHistory(next, points) {
  if (Array.isArray(points) && points.length) next.history = points;
  else delete next.history;
  return next;
}

// An arrival of the revision the slice holds: only a path it lacks, or new restore points, is news.
function sameRevision(held, action, points) {
  const path = held.path ?? action.path ?? null;
  if (path === held.path && points === held.history) return held;
  return withHistory({ ...held, path, name: nameOf(path) }, points);
}

export function reducer(state, action) {
  if (action.type !== "fileArrived") return state.file;
  const held = state.file;
  const same = action.rev === held.rev;
  // The page is behind the file unless the arrival's revision is the one it says the shell drew.
  const behind = action.rev !== action.drawn;
  // A page that was behind catches up when the shell draws the revision the slice holds.
  const caughtUp = same && !behind && held.drawn !== held.rev;
  const points = action.history !== undefined ? action.history : held.history;
  // A revision brings its text and its permission once. `source` may answer the one the shell
  // drew first, and then only its path, or its restore points, is news.
  if (same && !caughtUp) return sameRevision(held, action, points);
  // The text changes with the revision alone, which is when the block slice places its box anew.
  const text = same ? held.text : action.text;
  const blank = typeof text !== "string" || text.trim() === "";
  let why = action.why;
  if (behind) {
    // A reload is what brings the server's own reason into view, so these words win over it
    // and over an empty file.
    why = "This page is behind the file. Reload it.";
  } else if (action.editable === true && blank) {
    // The server classes no file as empty, so the slice does: an empty file has no block to edit.
    why = "This file is empty: there is no block to edit.";
  }
  const path = action.path ?? held.path;
  return withHistory({
    path,
    name: nameOf(path),
    text,
    rev: action.rev,
    drawn: action.drawn,
    editable: action.editable === true && !behind && !blank,
    why,
  }, points);
}

// The text of `lines` ("6" or "6-7") as a block's text: a line ends at LF alone, a final LF starts
// no new line, and the lines are joined by LF with none after the last. "" when the text is null
// or holds none of the lines.
export function textAt(state, lines) {
  const { text } = state.file;
  if (text === null || text === "") return "";
  const all = text.split("\n");
  if (all[all.length - 1] === "") all.pop();
  const [first, last] = lines.split("-");
  return all.slice(Number(first) - 1, Number(last ?? first)).join("\n");
}

// `vscode://file`, then the path with each part between slashes percent-encoded and the slashes
// kept, then ":" and the line; null while the path is not known.
export function vscodeLink(state, line) {
  const { path } = state.file;
  if (path === null) return null;
  return `vscode://file${path.split("/").map(encodeURIComponent).join("/")}:${line}`;
}
