// Where a block's old text stands in a new text: at its lines, at the span the file's change left,
// at the one other place it stands, or stale/gone by what is left of that span. `box` is a block of
// the state or anything with `lines` ("6" or "6-7"), `was` and `draft`; `before` is the text the
// page held, absent after a reload. Pure: no DOM, no imports.

// The lines of a whole file's text: each ended by LF as the file ends them, a final LF starting
// none, so "" has no line. The lines of a block's text: joined by LF with none after the last,
// so "" is no line and "a\n" is two, the second blank.
function fileLines(text) {
  if (text === "") return [];
  const lines = text.split("\n");
  if (lines[lines.length - 1] === "") lines.pop();
  return lines;
}

function blockLines(text) {
  return text === "" ? [] : text.split("\n");
}

function spanOf(lines) {
  const [first, last] = lines.split("-");
  return [Number(first), Number(last ?? first)];
}

function spanName(first, last) {
  return first === last ? `${first}` : `${first}-${last}`;
}

// A text stands at line n when it is not empty and the file's lines from n on equal its lines,
// one for one; at a span when it stands at the first line and has as many lines as the span.
function standsAt(file, parts, n) {
  if (parts.length === 0 || n + parts.length - 1 > file.length) return false;
  for (let i = 0; i < parts.length; i++) if (file[n - 1 + i] !== parts[i]) return false;
  return true;
}

function standsAtSpan(file, parts, first, last) {
  return parts.length === last - first + 1 && standsAt(file, parts, first);
}

// What became of the span first-last once the lines two texts share at their start and at their
// end are set aside: p shared at the start (counted first), s at the end (p + s within the shorter
// text's count), d the change in length. A line in the shared end moves by d, and so does the line
// one past the last line, which moves with the lines above it; a line before it keeps its place,
// and a line of the changed part becomes the changed text's span. When the new end comes before
// the new start no line is left, and the start is the line the text would be added before.
function movedSpan(first, last, before, after) {
  const shorter = Math.min(before.length, after.length);
  let p = 0;
  while (p < shorter && before[p] === after[p]) p++;
  let s = 0;
  while (s < shorter - p && before[before.length - 1 - s] === after[after.length - 1 - s]) s++;
  const d = after.length - before.length;
  const sharedEnd = before.length - s + 1;
  const insideEnd = (line) => line >= sharedEnd && line <= before.length + 1;
  return [
    first <= p ? first : insideEnd(first) ? first + d : p + 1,
    last <= p ? last : insideEnd(last) ? last + d : after.length - s,
  ];
}

export function place(text, box, before) {
  const file = fileLines(text);
  const was = blockLines(box.was ?? "");
  const draft = box.draft ?? "";
  const [first, last] = spanOf(box.lines);

  const originalStands = standsAtSpan(file, was, first, last);
  const wanted = blockLines(draft);
  // A shortened draft also matches the start of the unchanged block. An unrelated
  // redraw must not close that box while its untrimmed text is still on disk, nor one whose
  // draft already stood at its lines in the text the page held unless the change left exactly the
  // draft's lines there (a shortened draft always stood there, and someone else's edit to the
  // lines it drops is not its save landing).
  const held = before == null ? null : fileLines(before);
  if (draft !== (box.was ?? "") && standsAt(file, wanted, first)
      && !(wanted.length < was.length && originalStands)
      && !(held && standsAt(held, wanted, first)
        && !standsAtSpan(file, wanted, ...movedSpan(first, last, held, file)))) {
    return { placed: "saved", lines: null };
  }
  // An empty old text is an insert point: its line moves with the lines above it.
  if (was.length === 0) {
    if (before == null) return { placed: "at", lines: `${Math.min(first, file.length + 1)}` };
    const [start] = movedSpan(first, last, fileLines(before), file);
    return { placed: "at", lines: `${start}` };
  }
  if (originalStands) {
    return { placed: "at", lines: spanName(first, last) };
  }
  const span = before == null ? null : movedSpan(first, last, fileLines(before), file);
  if (span && standsAtSpan(file, was, ...span)) {
    return { placed: "at", lines: spanName(...span) };
  }
  let only = 0;
  let places = 0;
  for (let n = 1; n <= file.length && places < 2; n++) {
    if (standsAt(file, was, n)) {
      only = n;
      places++;
    }
  }
  if (places === 1) return { placed: "at", lines: spanName(only, only + was.length - 1) };
  if (span) {
    const [start, end] = span;
    if (end < start) return draft === "" ? { placed: "saved", lines: null } : { placed: "gone", lines: `${start}` };
    return { placed: "stale", lines: spanName(start, end) };
  }
  if (first > file.length) return { placed: "gone", lines: `${file.length + 1}` };
  return { placed: "stale", lines: spanName(first, Math.min(last, file.length)) };
}
