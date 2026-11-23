// The note's blocks as the shell drew them: each element of the note's region that names its lines
// (data-sourcepos) and holds no other such element. The shell replaces the region's children on
// every change, so a caller reads them again each time and keeps a block by its number, not its node.

/** The region the shell draws the note into. */
export const note = () => document.querySelector(".av-doc");

/** The leaf blocks of the note, in reading order. */
export function blocks(root = note()) {
  if (!root) return [];
  return [...root.querySelectorAll("[data-sourcepos]")].filter((el) => !el.querySelector("[data-sourcepos]"));
}

/** The lines a block is on, as a thought names them: "12" or "12-14". */
export function linesOf(block) {
  const found = /^(\d+):\d+-(\d+):\d+$/.exec(block.dataset.sourcepos ?? "");
  if (!found) return "";
  return found[1] === found[2] ? found[1] : `${found[1]}-${found[2]}`;
}

/** The blocks whose first line is within `lines` ("12" or "12-14"); all of them when it names none. */
export function blocksOn(lines, root = note()) {
  const found = /^(\d+)(?:-(\d+))?$/.exec(lines ?? "");
  if (!found) return [];
  const first = Number(found[1]);
  const last = Number(found[2] ?? found[1]);
  return blocks(root).filter((block) => {
    const at = Number(/^(\d+):/.exec(block.dataset.sourcepos ?? "")?.[1]);
    return at >= first && at <= last;
  });
}
