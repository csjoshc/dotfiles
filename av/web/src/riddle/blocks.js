// The note's blocks as the shell drew them: each element of the note's region that names its lines
// (data-sourcepos) and holds words of its own, or no other such element. The shell replaces the
// region's children on every change, so a caller reads them again each time and keeps a block by
// its number, not its node.
import { sourceLines } from "../../../client/capture.js";

const NAMED = "[data-sourcepos]";

/** The region the shell draws the note into. */
export const note = () => document.querySelector(".av-doc");

/** The element a text of the note belongs to: the nearest one above it that names its lines, or null. */
export const blockOf = (text) => text.parentElement?.closest(NAMED) ?? null;

/**
 * The blocks of the note, in reading order: each element that names its lines and holds no other
 * such element, and each that holds one beside words of its own (a list item with a list in it).
 * The words of such a block are its own alone, as the server reads them (`shown` in
 * av/avlib/riddle/anchor.py): `blockOf` says whose a text is.
 */
export function blocks(root = note()) {
  if (!root) return [];
  const worded = new Set();
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) if (walk.currentNode.data.trim()) worded.add(blockOf(walk.currentNode));
  return [...root.querySelectorAll(NAMED)].filter(
    (el) => !el.closest("details:not([open])") && (worded.has(el) || !el.querySelector(NAMED)),
  );
}

/**
 * The lines a block is on, as a thought names them: "12" or "12-14", and "" when it names none. A
 * block that ends at column 0 ends with the line before, by the one rule a selection's lines have.
 */
export const linesOf = (block) => sourceLines([block.dataset.sourcepos]);

/**
 * The note's blocks, each with the line it starts on: `[{block, at}]` in reading order, `at` not a
 * number when the block names its lines in no way that is read. Made by one reading of the note. A
 * view that places many passages at once reads it once and hands it to each `blocksOn`, so the
 * note is not read again for every passage. It is the page as it stood: kept for one placing.
 */
export const starts = (root = note()) => blocks(root).map((block) => ({ block, at: Number(/^(\d+):/.exec(block.dataset.sourcepos ?? "")?.[1]) }));

/**
 * The blocks whose first line is within `lines` ("12" or "12-14"); none when it names no line: a
 * passage with no lines has no place in the note, and the whole note is not it. `held` is what
 * `starts` answered a moment ago; with none, the note is read now.
 */
export function blocksOn(lines, held) {
  const found = /^(\d+)(?:-(\d+))?$/.exec(lines ?? "");
  if (!found) return [];
  const first = Number(found[1]);
  const last = Number(found[2] ?? found[1]);
  return (held ?? starts()).filter(({ at }) => at >= first && at <= last).map(({ block }) => block);
}

// Where a thought's passage stands in the note as the shell drew it. Each function reads the page
// when called and keeps nothing: the shell replaces the note's text on every change. Places are in
// the page's own coordinates (from the top left of the body), which the marks' layer and the wide
// margin share. A view that places every thought at once reads the note's blocks once (`starts` of
// blocks.js) and hands them on as `held`, and places once a frame (`framed`).
import { locate } from "../../../client/riddle/lib/quote.js";

// The texts of the blocks in reading order, each block's own: the text of a block inside one of
// them is taken when that block is among them too, and where it stands on the page.
function textsOf(blocks) {
  const asked = new Set(blocks);
  const nodes = [];
  let around = null;
  for (const block of blocks) {
    // A block inside the one before it was walked with that one.
    if (around?.contains(block)) continue;
    around = block;
    const walk = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) if (asked.has(blockOf(walk.currentNode))) nodes.push(walk.currentNode);
  }
  return nodes;
}

const paged = (rect) => ({ left: rect.left + scrollX, top: rect.top + scrollY, width: rect.width, height: rect.height });

/**
 * The range of a thought's words in the note, or null: a thought on the whole note, words that are gone, or words the page cannot find.
 * Where the words stand more than once in its lines, it is the place the thought's `prefix` stands before: the one the owner selected.
 * `held`, here and below, is the note's blocks as `starts` read them a moment ago; with none, the note is read now.
 */
export function rangeOf(thought, held) {
  if (thought.quote === null || thought.quote === undefined || !thought.here) return null;
  const nodes = textsOf(blocksOn(thought.lines, held));
  // Each text's block is handed over too: the rest of a match's last character is looked for in its own block alone, as the server looks.
  const found = locate(nodes.map((node) => node.data), thought.quote, thought.prefix, nodes.map(blockOf));
  if (!found?.length) return null;
  const range = document.createRange();
  range.setStart(nodes[found[0].leaf], found[0].start);
  const { leaf, end } = found.at(-1);
  range.setEnd(nodes[leaf], end);
  return range;
}

/** The boxes of a thought's passage, one a line of text it covers; none when it has no range. */
export function boxesOf(thought, held) {
  const range = rangeOf(thought, held);
  return range ? [...range.getClientRects()].filter((rect) => rect.width && rect.height).map(paged) : [];
}

/** How far down the page a thought's passage starts: its words' top, else its lines' first block's, else null (the whole note). */
export function topOf(thought, held) {
  const boxes = boxesOf(thought, held);
  if (boxes.length) return boxes[0].top;
  const block = thought.quote === null || thought.quote === undefined ? null : blocksOn(thought.lines, held)[0];
  return block ? paged(block.getBoundingClientRect()).top : null;
}

/** Scrolls the note so a thought's passage is in view, clear of the bars; whether it had one. */
export function showIn(thought) {
  const top = topOf(thought);
  if (top === null) return false;
  const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
  window.scrollTo({ top: Math.max(0, top - innerHeight / 3), behavior: smooth ? "smooth" : "auto" });
  return true;
}

/**
 * Answers a function that asks for `act` at the page's next frame: asked however often before that
 * frame, `act` runs once. Several things tell of one change (a part's size, the page's, an image),
 * and a view measures the page once for them all. Its `forget()` drops what was asked for.
 */
export function framed(act) {
  let asked = 0;
  const ask = () => {
    asked ||= requestAnimationFrame(() => {
      asked = 0;
      act();
    });
  };
  ask.forget = () => {
    cancelAnimationFrame(asked);
    asked = 0;
  };
  return ask;
}
