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
  // `path` rides only on the arrival `source` makes; `drawn` is the revision the shell had drawn.
  fileArrived({ path, text, rev, editable, why, drawn }) {
    return { type: "fileArrived", path, text, rev, editable, why, drawn };
  },
};

export function reducer(state, action) {
  // An arrival of the revision the page already holds changes nothing, its path included: the file
  // may have changed while the page loaded, and `source` then answers what `av:doc` already drew.
  if (action.type !== "fileArrived" || action.rev === state.file.rev) return state.file;
  const behind = action.rev !== action.drawn;
  const blank = typeof action.text !== "string" || action.text.trim() === "";
  let why = action.why;
  if (behind) {
    // A reload is what brings the server's own reason into view, so these words win over it
    // and over an empty file.
    why = "This page is behind the file. Reload it.";
  } else if (action.editable === true && blank) {
    // The server classes no file as empty, so the slice does: an empty file has no block to edit.
    why = "This file is empty: there is no block to edit.";
  }
  const path = action.path ?? state.file.path;
  return {
    path,
    name: path === null ? null : path.slice(path.lastIndexOf("/") + 1),
    text: action.text,
    rev: action.rev,
    drawn: action.drawn,
    editable: action.editable === true && !behind && !blank,
    why,
  };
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
