// Which element of a click's chain opens, where its caret goes and which part of a table row it
// edits. A chain is `{tag, sourcepos}` objects, one for each element from the clicked one up to the
// doc's root, the root left out; tag is the lower-case tag name and sourcepos the element's
// data-sourcepos or null. Pure but for `sourceLines`: no DOM.

import { sourceLines } from "../../capture.js";

// The byte columns of a table cell in its row, from its sourcepos "line:first-line:last": cmark-gfm
// counts columns in UTF-8 bytes, one-based, the last inclusive.
function columns(sourcepos) {
  const found = /^(\d+):(\d+)-(\d+):(\d+)$/.exec(sourcepos ?? "");
  if (!found || found[1] !== found[3]) return null;
  return { first: Number(found[2]), last: Number(found[4]) };
}

// The element a click opens: the first of the chain whose sourcepos gives lines, a table cell
// before the table it stands in, or the chain's table when it has lines of its own. A cell opens
// alone so one cell of a table is edited; `cells` false reads the table whole, as the box places
// itself by a block. {index, lines, cell} for the element, `cell` only of a th or td, null when no
// sourcepos gives lines.
export function blockOf(chain, cells = true) {
  let first = null;
  let table = null;
  chain.forEach((element, index) => {
    const lines = sourceLines([element.sourcepos]);
    if (!lines) return;
    if (first === null) first = { index, lines };
    if (table === null && element.tag === "table") table = { index, lines };
  });
  return nearest(chain, cells, { first, table });
}

// The element a chain opens: its cell when `cells` reads one, else its table, else the first
// element with lines.
function nearest(chain, cells, { first, table }) {
  const cell = cells ? cellOf(chain) : null;
  return cell ?? table ?? first;
}

// The first th or td of the chain whose sourcepos names one line, as {index, lines, cell}.
function cellOf(chain) {
  for (const [index, element] of chain.entries()) {
    const lines = sourceLines([element.sourcepos]);
    const span = lines && (element.tag === "th" || element.tag === "td") ? columns(element.sourcepos) : null;
    if (span !== null) return { index, lines, cell: span };
  }
  return null;
}

// The part of `row` a cell's sourcepos names, as UTF-16 offsets into the row, the cell's surrounding
// white space left out: the field edits those words alone, and the save puts them back between the
// same spaces. Source columns count UTF-8 bytes, so they are read through bytes and counted back
// into the row's own units. A column inside a multi-byte character is not one cmark names; decoded
// alone it would be U+FFFD, and the offsets around it would drift. {start, end}, equal for a cell
// of white space alone.
export function cellRange(row, cell) {
  const bytes = new TextEncoder().encode(row);
  const text = (from, to) => new TextDecoder().decode(bytes.slice(from, to));
  const start = text(0, Math.max(0, cell.first - 1)).length;
  let coreStart = start;
  let coreEnd = start + text(cell.first - 1, cell.last).length;
  while (coreStart < coreEnd && /\s/.test(row[coreStart])) coreStart++;
  while (coreEnd > coreStart && /\s/.test(row[coreEnd - 1])) coreEnd--;
  return { start: coreStart, end: coreEnd };
}

// The caret for a clicked word: where the word stands in the block's lines, in UTF-16 code units
// as the field counts them, when it is not empty and stands exactly once; 0 when it stands twice
// or not at all.
export function caretAt(word, text) {
  if (!word) return 0;
  const at = text.indexOf(word);
  if (at === -1 || text.indexOf(word, at + 1) !== -1) return 0;
  return at;
}
