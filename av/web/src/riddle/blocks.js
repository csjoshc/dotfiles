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
