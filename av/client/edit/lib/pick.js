// Which element of a click's chain opens, and where its caret goes. A chain is `{tag, sourcepos}`
// objects, one for each element from the clicked one up to the doc's root, the root left out; tag
// is the lower-case tag name and sourcepos the element's data-sourcepos or null. Pure but for
// `sourceLines`: no DOM.

import { sourceLines } from "../../capture.js";

// The element a click opens: the first of the chain whose sourcepos gives lines, or the chain's
// table when it has lines of its own — cmark-gfm gives a table's rows and cells lines of their
// own, and the table opens whole. {index, lines} for the element, null when no sourcepos gives
// lines.
export function blockOf(chain) {
  let first = null;
  let table = null;
  chain.forEach((element, index) => {
    const lines = sourceLines([element.sourcepos]);
    if (!lines) return;
    if (first === null) first = { index, lines };
    if (table === null && element.tag === "table") table = { index, lines };
  });
  return table ?? first;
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
