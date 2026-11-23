// Where a quote's words are in the texts the page shows. `lettersOf` gives each letter and digit
// the place it stands in its text; `locate` finds a quote's letters across the texts joined in
// reading order, so a quote may run from one text into the next. The match is by letters and digits
// alone: the server stores a quote as the page shows it, so case, spacing and marks never decide,
// and the module holds no markdown rule. A quote with no letter or digit (a passage of emoji) is
// matched by every character of it that is no white space, when one of them is a picture or a
// symbol: punctuation alone marks no passage. Where the quote stands more than once, the text that
// stood before it when the owner selected it (a thought's `prefix`) tells which place is meant. It
// imports nothing; a view hands it the texts of the blocks a thought's lines name.

const WORD = /[\p{L}\p{N}]/u;
// White space as the server's rule has it (`_written` in av/avlib/riddle/anchor.py, which asks
// Python's `str.isspace`), written out: \s takes U+FEFF too, and leaves out U+0085 and the four
// separators from U+001C.
const SPACE = /[\t-\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/;
// A skin tone: a symbol by its category, which shows only on the emoji before it.
const TONE = "[\\u{1F3FB}-\\u{1F3FF}]";
// A character that shows by itself as a picture or a symbol: an emoji or a symbol, as the server's
// rule has it (`_shows` there).
const SHOWS = new RegExp(`(?!${TONE})[\\p{So}\\p{Sm}\\p{Sc}\\p{Sk}]`, "u");
// The rest of a character, read from where a match ends: combining marks (an accent written after
// its letter is no letter, and a variation selector is a mark), a skin tone, and a joiner with the
// picture it joins on, each as often as it follows.
const REST = new RegExp(`(?:\\p{M}|${TONE}|\\u200D${SHOWS.source})*`, "uy");

// Where what ends at `end` in text ends once the rest of its character is taken, as the server's
// rule takes it (`_whole` in av/avlib/riddle/anchor.py).
function whole(text, end) {
  REST.lastIndex = end;
  return end + REST.exec(text)[0].length;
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
 * not there. A part ends after the rest of its last matched character (`whole`). Markup cuts a
 * block's text in two anywhere, so the rest of the last character is looked for in the texts that
 * follow as well, and each it goes on in is one more part. The server looks for it in the match's
 * own block alone: `blocks` names the block of each text, the same value for the texts of one, and
 * the texts of another block are then not looked in. With none given the texts are read as one block.
 *
 * Of several places the first is taken, unless the letters of `prefix`, the text that stood before
 * the quote when the owner selected it, stand right before another. The letters before a place are
 * held against the last of the prefix's: as many as the prefix has, or as many as the texts hold
 * before the place when those are fewer. The place the most letters were the same for is taken, and
 * the first of two with as many. A place that starts the texts has none to hold, which counts as
 * more than letters that are not the prefix's. The server chooses by the same rule over the whole
 * note (`_places` in av/avlib/riddle/anchor.py); a view hands over the texts of a thought's lines.
 */
export function locate(texts, quote, prefix = "", blocks = null) {
  // By its letters, or with none by what is written when a picture or a symbol is among it, as the
  // server looks (`_wanted` there). A quote of neither is matched by nothing, and stands nowhere.
  const letters = lettersOf(quote).string;
  const counted = letters ? lettered : written;
  const want = letters || (SHOWS.test(quote) ? held(quote, written).string : "");
  const all = texts.map((text) => held(text, counted));
  const joined = all.map((one) => one.string).join("");
  const end = lettersOf(prefix).string;
  // The letters that stand right before the place at `at` of the joined string, as many as the
  // prefix has at most. For a quote with no letter that string holds every character, so there
  // the letters are read from the texts up to the place.
  const stood = (at) => {
    if (letters) return joined.slice(Math.max(0, at - end.length), at);
    let leaf = 0;
    while (at >= all[leaf].string.length) at -= all[leaf++].string.length;
    const before = texts.slice(0, leaf).join("") + texts[leaf].slice(0, all[leaf].from[at]);
    return lettersOf(before).string.slice(-end.length);
  };
  let first = want ? joined.indexOf(want) : -1;
  // No place after one the whole prefix stands before has more of it, so none is looked at.
  for (let at = first, most = -2; end && at >= 0 && most < end.length; at = joined.indexOf(want, at + 1)) {
    const seen = stood(at);
    const agreed = end.endsWith(seen) ? seen.length : -1;
    if (agreed > most) [first, most] = [at, agreed];
  }
  if (first < 0) return null;
  const found = [];
  let base = 0;
  all.forEach((one, leaf) => {
    const low = Math.max(first, base);
    const high = Math.min(first + want.length, base + one.string.length);
    if (low < high) found.push({ leaf, start: one.from[low - base], end: whole(texts[leaf], one.to[high - 1 - base]) });
    base += one.string.length;
  });
  // The rest of the last character, over the texts of its block from its own on.
  const last = found.at(-1);
  let { leaf } = last;
  let after = leaf + 1;
  while (after < texts.length && (!blocks || blocks[after] === blocks[leaf])) after++;
  let stop = whole(texts.slice(leaf, after).join(""), last.end);
  last.end = Math.min(stop, texts[leaf].length);
  while (stop > texts[leaf].length) {
    stop -= texts[leaf++].length;
    if (texts[leaf]) found.push({ leaf, start: 0, end: Math.min(stop, texts[leaf].length) });
  }
  return found;
}
