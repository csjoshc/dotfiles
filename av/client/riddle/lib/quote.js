// Where a quote's words are in the texts the page shows. `lettersOf` gives each letter and digit
// the place it stands in its text; `locate` finds a quote's letters across the texts joined in
// reading order, so a quote may run from one text into the next. The match is by letters and digits
// alone: the server stores a quote as the page shows it, so case, spacing and marks never decide,
// and the module holds no markdown rule. A quote with no letter or digit (a passage of emoji) is
// matched by every character of it that is no white space. It imports nothing; a view hands it
// the texts of the blocks a thought's lines name.

const WORD = /[\p{L}\p{N}]/u;
// White space as the server's rule has it (`_written` in av/avlib/riddle/anchor.py, which asks
// Python's `str.isspace`), written out: \s takes U+FEFF too, and leaves out U+0085 and the four
// separators from U+001C.
const SPACE = /[\t-\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/;
// Combining marks, read from where a match ends: an accent written after its letter is no letter.
const MARKS = /\p{M}*/uy;

// Where what ends at `end` in text ends once the combining marks that follow it are taken, as the
// server's rule takes them (`_with_marks` in av/avlib/riddle/anchor.py).
export function withMarks(text, end) {
  MARKS.lastIndex = end;
  return end + MARKS.exec(text)[0].length;
}

// What of one character a quote is matched by, by its letters: the character lower-cased first,
// then each character of that kept when it is a letter or a digit, as the server's rule does
// (`_lettered` in av/avlib/riddle/anchor.py). The capital I with a dot above lower-cases to an i
// and a combining dot, and the dot is no letter.
function lettered(char) {
  let kept = "";
  for (const low of char.toLowerCase()) if (WORD.test(low)) kept += low;
  return kept;
}

// And by what is written: the character as it is, unless it is white space (`_written` there).
const written = (char) => (SPACE.test(char) ? "" : char);

// What `counted` keeps of each character of text, with where each kept one starts and ends in the text.
function held(text, counted) {
  const out = { string: "", from: [], to: [] };
  let at = 0;
  for (const char of text) {
    const kept = counted(char);
    out.string += kept;
    for (let i = 0; i < kept.length; i++) {
      out.from.push(at);
      out.to.push(at + char.length);
    }
    at += char.length;
  }
  return out;
}

/** The letters and digits of text, lower-cased, with where each one starts and ends in the text. */
export const lettersOf = (text) => held(text, lettered);

/**
 * Where a quote sits in the page's texts, as [{leaf, start, end}] in reading order; null when it is
 * not there. A part ends after the combining marks that follow its last matched character.
 */
export function locate(texts, quote) {
  // By its letters, or with none by what is written, as the server looks (`_wanted` there).
  const letters = lettersOf(quote).string;
  const counted = letters ? lettered : written;
  const want = letters || held(quote, written).string;
  const all = texts.map((text) => held(text, counted));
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
