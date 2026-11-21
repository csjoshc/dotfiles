// Where a quote's words sit in the texts the page shows: matched by letters and digits alone,
// so case, spacing and marks never decide, and what a quote is stored as is what is looked for.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { lettersOf, locate } from "../../../../av/client/riddle/lib/quote.js";

// The texts the page shows, in reading order.
const TEXTS = [
  "The new search is faster because p50 latency dropped & held.",
  "First item with code",
  "Second item",
  "A naïve café plan cut 180 ms to 120 ms.",
];

// The words each part of a find cuts out of its own text.
const cut = (found, texts = TEXTS) => found.map(({ leaf, start, end }) => texts[leaf].slice(start, end));

// The cases the server's rule is held to as well: tests/av/riddle/riddle_anchor_test.py reads the
// same file. Each text is one block, on the line of its number. One given as a list is a block that
// markup cuts into text nodes: the page looks in the nodes, and the server reads the block's text
// whole. A case with a `prefix` has the text that stood before the quote when it was selected.
const SHARED = JSON.parse(readFileSync(new URL("./quote_cases.json", import.meta.url), "utf8"));

// A find as the server answers it: the lines of the blocks it runs over, and the words from its
// first character to its last, one space between two blocks in place of white space at their ends.
// `blocks` holds the text nodes of each block, and a find names a node by its place among them all.
function stored(blocks, found) {
  if (!found) return null;
  // Each node's block, and where the node starts in the block's text.
  const nodes = blocks.flatMap((texts, block) => texts.map((_, at) => ({ block, from: texts.slice(0, at).join("").length })));
  const first = nodes[found[0].leaf];
  const last = nodes[found.at(-1).leaf];
  const parts = blocks.slice(first.block, last.block + 1).map((texts) => texts.join(""));
  parts[parts.length - 1] = parts.at(-1).slice(0, last.from + found.at(-1).end);
  parts[0] = parts[0].slice(first.from + found[0].start);
  const lines = first.block === last.block ? `${first.block + 1}` : `${first.block + 1}-${last.block + 1}`;
  return [lines, parts.map((part) => part.trim()).join(" ")];
}

describe("a quote's place in the texts", () => {
  for (const { why, texts, quote, prefix, found } of SHARED) {
    it(`finds what the server finds: ${why}`, () => {
      const blocks = texts.map((text) => [text].flat());
      const of = blocks.flatMap((nodes, block) => nodes.map(() => block));
      assert.deepEqual(stored(blocks, locate(blocks.flat(), quote, prefix, of)), found);
    });
  }

  it("finds each quote by its letters", () => {
    const cases = [
      { quote: "p50 latency dropped", leaves: [0], words: ["p50 latency dropped"] },
      { quote: "P50 Latency, dropped!", leaves: [0], words: ["p50 latency dropped"] },
      { quote: "search is faster because p50", leaves: [0], words: ["search is faster because p50"] },
      { quote: "held. First item", leaves: [0, 1], words: ["held", "First item"] },
      { quote: "naïve café", leaves: [3], words: ["naïve café"] },
      { quote: "180 ms to 120 ms", leaves: [3], words: ["180 ms to 120 ms"] },
      { quote: "p99 latency", leaves: null },
      { quote: "...!?", leaves: null },
    ];
    for (const { quote, leaves, words } of cases) {
      const found = locate(TEXTS, quote);
      if (leaves === null) {
        assert.equal(found, null, quote);
        continue;
      }
      assert.deepEqual(found.map(({ leaf }) => leaf), leaves, quote);
      assert.deepEqual(cut(found), words, quote);
    }
    // One case pinned as numbers too, so an off-by-one in an offset is not hidden by the slices.
    assert.deepEqual(locate(TEXTS, "p50 latency dropped"), [{ leaf: 0, start: 33, end: 52 }]);
  });

  it("follows a quote from one text into the next", () => {
    // "held" ends the first text and "First item" starts the second; the join has no seam.
    assert.deepEqual(locate(TEXTS, "held. First item"), [
      { leaf: 0, start: 55, end: 59 },
      { leaf: 1, start: 0, end: 10 },
    ]);
  });

  it("keeps where each letter stands", () => {
    const text = "A naïve Café, 2 cups";
    const held = lettersOf(text);
    assert.equal(held.string, "anaïvecafé2cups");
    assert.deepEqual(held.from, [0, 2, 3, 4, 5, 6, 8, 9, 10, 11, 14, 16, 17, 18, 19]);
    assert.deepEqual(held.to, [1, 3, 4, 5, 6, 7, 9, 10, 11, 12, 15, 17, 18, 19, 20]);
    for (let i = 0; i < held.string.length; i++) {
      assert.equal(text.slice(held.from[i], held.to[i]).toLowerCase(), held.string[i]);
    }
  });

  it("counts a wide letter as it stands in the text", () => {
    // U+20000 is one letter in two code units, so it stands twice in the letter string and both
    // halves keep its whole span; what follows it still indexes the text.
    const text = "x\u{20000} tail";
    assert.deepEqual(lettersOf(text), {
      string: "x\u{20000}tail",
      from: [0, 1, 1, 4, 5, 6, 7],
      to: [1, 3, 3, 5, 6, 7, 8],
    });
    assert.deepEqual(locate([text], "tail"), [{ leaf: 0, start: 4, end: 8 }]);
  });

  it("answers null for words that are not there", () => {
    assert.equal(locate(TEXTS, "...!?"), null);
    assert.equal(locate(TEXTS, ""), null);
    assert.equal(locate(TEXTS, "p99 latency"), null);
    assert.equal(locate([], "p50"), null);
  });

  it("holds no markdown rule", () => {
    // A quote stored as the page shows it is found; the same words written as a markdown link are not.
    assert.equal(locate(TEXTS, "[p50 latency](https://x.test/p50) dropped"), null);
    assert.notEqual(locate(TEXTS, "p50 latency dropped"), null);
  });

  it("finds the first of a quote that occurs twice", () => {
    // In one text: the second "The cache" starts at 19.
    assert.deepEqual(locate(["The cache is warm. The cache is cold."], "the cache"), [{ leaf: 0, start: 0, end: 9 }]);
    // And in two texts.
    assert.deepEqual(locate(["Set the marker.", "Move the marker."], "the marker"), [{ leaf: 0, start: 4, end: 14 }]);
  });

  it("finds the place a prefix stands before when a quote occurs twice", () => {
    const warm = ["The cache is warm. The cache is cold."];
    // The second "The cache" starts at 19, and the text before it is the prefix.
    assert.deepEqual(locate(warm, "the cache", "The cache is warm. "), [{ leaf: 0, start: 19, end: 28 }]);
    // With no prefix, one of nothing, or one the text does not hold: the first, as before.
    for (const prefix of [undefined, "", "The index is warm. "]) {
      assert.deepEqual(locate(warm, "the cache", prefix), [{ leaf: 0, start: 0, end: 9 }]);
    }
    // In two texts. A view hands over the texts of a thought's lines alone, so a prefix may hold
    // more than stands in them: the letters there are before the place are its last ones.
    const marker = ["Set the marker.", "Move the marker."];
    assert.deepEqual(locate(marker, "the marker", "Set the marker. Move "), [{ leaf: 1, start: 5, end: 15 }]);
    assert.deepEqual(locate(marker.slice(1), "the marker", "Set the marker. Move "), [{ leaf: 0, start: 5, end: 15 }]);
    // A quote of no letter is looked for among every character, and the letters before a place
    // are read from the texts. "done" stands before both places, and "then done" before the second.
    assert.deepEqual(locate(["Done ✓ then", "done ✓ again"], "✓", "then done "), [{ leaf: 1, start: 5, end: 6 }]);
  });

  it("finds a quote in a script other than Latin, whatever its case", () => {
    const texts = ["Поиск стал быстрее."];
    const found = locate(texts, "СТАЛ, быстрее");
    assert.deepEqual(found, [{ leaf: 0, start: 6, end: 18 }]);
    assert.deepEqual(cut(found, texts), ["стал быстрее"]);
    assert.equal(lettersOf("Το ΠΡΏΤΟ βήμα").string, "τοπρώτοβήμα");
  });

  it("reads the capital I with a dot above as the server does: one i", () => {
    // Its lower-case form is an i and a combining dot. The dot is no letter, so it is left out, and
    // the letter keeps the place of the one character it came from.
    assert.deepEqual(lettersOf("İs"), { string: "is", from: [0, 1], to: [1, 2] });
    assert.deepEqual(locate(["İstanbul is far."], "istanbul"), [{ leaf: 0, start: 0, end: 8 }]);
    // And the other way: the note has the plain letters and the quote the dotted capital.
    assert.deepEqual(locate(["To istanbul by train."], "İSTANBUL"), [{ leaf: 0, start: 3, end: 11 }]);
  });

  it("counts a combining accent as no letter, joins no letter to it, and ends a find after it", () => {
    // "é" written as e and a combining acute: the mark is no letter, and nothing here composes
    // the two. So it is found where the note writes it the same way, and what is found ends after
    // the mark: it is part of the letter before it.
    const decomposed = "cafe\u0301";
    assert.deepEqual(lettersOf(`${decomposed} au`), { string: "cafeau", from: [0, 1, 2, 3, 6, 7], to: [1, 2, 3, 4, 7, 8] });
    assert.deepEqual(locate([`A ${decomposed} plan`], decomposed), [{ leaf: 0, start: 2, end: 7 }]);
    // Every mark that follows the last letter, also one of two places (U+1D165, a musical stem),
    // and none that follows what stands after it.
    assert.deepEqual(locate(["no\u0302\u0301\u{1D165}.\u0301 x"], "NO"), [{ leaf: 0, start: 0, end: 6 }]);
    // Each part of a find that runs on ends after its own marks.
    const across = ["Au cafe\u0301", "du\u0308 coin"];
    assert.deepEqual(cut(locate(across, "cafe du"), across), ["cafe\u0301", "du\u0308"]);
    // A note that writes it as the one letter "é" does not hold those letters, either way round.
    assert.equal(locate(["A caf\u00e9 plan"], decomposed), null);
    assert.equal(locate([`A ${decomposed} plan`], "caf\u00e9"), null);
  });

  it("counts an emoji as no letter, and as the two places it takes in the text", () => {
    assert.deepEqual(lettersOf("go 🚀 now"), { string: "gonow", from: [0, 1, 6, 7, 8], to: [1, 2, 7, 8, 9] });
    // A thumb with a skin tone is two characters of two places each, and neither is a letter.
    assert.equal(lettersOf("ok 👍🏽").string, "ok");
    const texts = ["Ship it 🚀 today"];
    const found = locate(texts, "it 🚀 today");
    assert.deepEqual(found, [{ leaf: 0, start: 5, end: 16 }]);
    assert.deepEqual(cut(found, texts), ["it 🚀 today"]);
    // The quote without the emoji has the same letters.
    assert.deepEqual(locate(texts, "it today"), found);
  });

  it("finds a quote of no letter or digit by its characters, white space aside", () => {
    // A passage of emoji alone has no letter to be matched by. Each emoji here is two places, and
    // the thumb's skin is a character of its own.
    const texts = ["Ship it 🚀 today, 👍🏿 over."];
    assert.deepEqual(locate(texts, "👍🏿"), [{ leaf: 0, start: 18, end: 22 }]);
    assert.deepEqual(locate(texts, " 🚀\n"), [{ leaf: 0, start: 8, end: 10 }]);
    // As they are: another skin, or the thumb the other way up, is not there.
    assert.equal(locate(texts, "👍🏽"), null);
    assert.equal(locate(texts, "👎"), null);
    // From one text into the next, as letters are followed: the two texts of one paragraph.
    assert.deepEqual(locate(["Done ✓ ", "✗ not done"], "✓ ✗"), [
      { leaf: 0, start: 5, end: 6 },
      { leaf: 1, start: 0, end: 1 },
    ]);
  });

  it("finds nothing for a quote of signs that show nothing by themselves", () => {
    // Each sign is in the texts, and none is a letter, a digit, a picture or a symbol: punctuation, a
    // soft hyphen, a zero-width space, an accent, the heart's selector, the coder's joiner, the
    // thumb's tone, and a key cap whose base is punctuation. A mark on such a quote would stand at
    // the first full stop of the note.
    const texts = ["Ship it 👍🏽 on Friday. We ❤\ufe0f speed, the team 👩\u200d💻 agrees... cafe\u0301 first;", "soft\u00adhyphen and zero\u200bwidth (see above). Press #\ufe0f\u20e3 to end."];
    const signs = [".", "...", ").", ";", "\u00ad", "\u200b", "\u0301", "\ufe0f", "\u200d", "\u{1F3FD}", "#\ufe0f\u20e3", ". \u200d\ufe0f", " \n\t"];
    for (const quote of signs) {
      for (const sign of quote) assert.ok(/\s/.test(sign) || texts.join("").includes(sign), JSON.stringify(sign));
      assert.equal(locate(texts, quote), null, JSON.stringify(quote));
    }
  });

  it("ends a find after the rest of its last character, in whichever text that stands", () => {
    // The thumb's tone, the heart's selector and the picture the coder is joined to are each part of
    // the character the find ends in. The tone and the coder are two places each, the joiner one.
    const texts = ["Ship it 👍🏽 now, we ❤\ufe0f it, the team 👩\u200d💻 agrees"];
    assert.deepEqual(locate(texts, "👍"), [{ leaf: 0, start: 8, end: 12 }]);
    assert.deepEqual(locate(texts, "❤"), [{ leaf: 0, start: 21, end: 23 }]);
    assert.deepEqual(locate(texts, "👩"), [{ leaf: 0, start: 37, end: 42 }]);
    // Markup cuts a text in two anywhere: after the letter, after the joiner, inside a run of marks.
    // The find goes on into each text the character goes on in, and a text of nothing is passed over.
    assert.deepEqual(locate(["A caf", "e", "\u0301 plan"], "cafe"), [
      { leaf: 0, start: 2, end: 5 },
      { leaf: 1, start: 0, end: 1 },
      { leaf: 2, start: 0, end: 1 },
    ]);
    assert.deepEqual(locate(["no\u0302", "", "\u0301", "\u0308.\u0301"], "no"), [
      { leaf: 0, start: 0, end: 3 },
      { leaf: 2, start: 0, end: 1 },
      { leaf: 3, start: 0, end: 1 },
    ]);
    assert.deepEqual(locate(["team 👩\u200d", "💻 agrees"], "👩"), [
      { leaf: 0, start: 5, end: 8 },
      { leaf: 1, start: 0, end: 2 },
    ]);
    // A joiner with no picture after it joins nothing on, in its own text or the next.
    assert.deepEqual(locate(["Done ✓\u200d", "x"], "✓"), [{ leaf: 0, start: 5, end: 6 }]);
    assert.deepEqual(locate(["Done ✓\u200d"], "✓"), [{ leaf: 0, start: 5, end: 6 }]);
  });

  it("looks for the rest of a character in the texts of its own block, and in every text when told no block", () => {
    const texts = ["A caf", "e", "\u0301 plan"];
    // The accent starts another block: it is no part of the letter that ends the block before.
    assert.deepEqual(locate(texts, "cafe", "", ["p1", "p1", "p2"]), [
      { leaf: 0, start: 2, end: 5 },
      { leaf: 1, start: 0, end: 1 },
    ]);
    // The same block, and no blocks named: the accent is the letter's.
    for (const blocks of [["p1", "p1", "p1"], null, undefined]) {
      assert.deepEqual(locate(texts, "cafe", "", blocks).at(-1), { leaf: 2, start: 0, end: 1 }, `${blocks}`);
    }
  });
});
