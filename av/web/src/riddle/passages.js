// Where a thought's passage stands in the note as the shell drew it. Each function reads the page
// when called and keeps nothing: the shell replaces the note's text on every change. Places are in
// the page's own coordinates (from the top left of the body), which the marks' layer and the wide
// margin share. A view that places every thought at once reads the note's blocks once (`starts` of
// blocks.js) and hands them on as `held`, and places once a frame (`framed`).
import { locate } from "../../../client/riddle/lib/quote.js";
import { blockOf, blocksOn } from "./blocks.js";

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
