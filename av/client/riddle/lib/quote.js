// Where a quote's words are in the texts the page shows. `lettersOf` gives each letter and digit
// the place it stands in its text; `locate` finds a quote's letters across the texts joined in
// reading order, so a quote may run from one text into the next. The match is by letters and digits
// alone: the server stores a quote as the page shows it, so case, spacing and marks never decide,
// and the module holds no markdown rule. It imports nothing; a view hands it the texts of the
// blocks a thought's lines name.

const WORD = /[\p{L}\p{N}]/u;
// Combining marks, read from where a match ends: an accent written after its letter is no letter.
const MARKS = /\p{M}*/uy;

// Where what ends at `end` in text ends once the combining marks that follow it are taken, as the
// server's rule takes them (`_with_marks` in av/avlib/riddle/anchor.py).
function withMarks(text, end) {
  MARKS.lastIndex = end;
  return end + MARKS.exec(text)[0].length;
}

/** The letters and digits of text, lower-cased, with where each one starts and ends in the text. */
export function lettersOf(text) {
  const out = { string: "", from: [], to: [] };
  let at = 0;
  for (const char of text) {
    // Lower-cased first, then each character of that kept when it is a letter or a digit, as the
    // server's rule does (`_lettered` in av/avlib/riddle/anchor.py): the capital I with a dot above
    // lower-cases to an i and a combining dot, and the dot is no letter.
    for (const low of char.toLowerCase()) {
      if (!WORD.test(low)) continue;
      for (let i = 0; i < low.length; i++) {
        out.string += low[i];
        out.from.push(at);
        out.to.push(at + char.length);
      }
    }
    at += char.length;
  }
  return out;
}

/**
 * Where a quote sits in the page's texts, as [{leaf, start, end}] in reading order; null when it is
 * not there. A part ends after the combining marks that follow its last letter.
 */
export function locate(texts, quote) {
  const want = lettersOf(quote).string;
  const all = texts.map(lettersOf);
  const first = want ? all.map((one) => one.string).join("").indexOf(want) : -1;
  if (first < 0) return null;
  const found = [];
  let base = 0;
  all.forEach((one, leaf) => {
    const low = Math.max(first, base);
    const high = Math.min(first + want.length, base + one.string.length);
    if (low < high) found.push({ leaf, start: one.from[low - base], end: withMarks(texts[leaf], one.to[high - 1 - base]) });
    base += one.string.length;
  });
  return found;
}
