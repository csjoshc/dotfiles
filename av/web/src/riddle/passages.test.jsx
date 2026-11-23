// Where a thought's passage stands in the note: the note's blocks and their lines (blocks.js), and
// the range, the boxes and the top of a thought's words in them, and the scroll to them (passages.js).
// No view is drawn: the note is put on the page as the shell draws it, and a spy gives the boxes.
import { blocks, blocksOn, linesOf, note, starts } from "./blocks.js";
import { boxesOf, rangeOf, showIn, topOf } from "./passages.js";
import { thought } from "./testing.jsx";

// What cmark-gfm writes for a note with a list in a list, a quote, a table, a code block and four
// paragraphs: the second has inline elements, the third words of another script and an emoji, and
// the fourth starts as the second one's neighbour does.
const NOTE = `<h1 data-sourcepos="1:1-1:16">Search rewrite</h1>
<ul data-sourcepos="3:1-7:0">
<li data-sourcepos="3:1-5:13">Outer one
<ul data-sourcepos="4:3-5:13">
<li data-sourcepos="4:3-4:13">Inner one</li>
<li data-sourcepos="5:3-5:13">Inner two</li>
</ul>
</li>
<li data-sourcepos="6:1-7:0">Outer two</li>
</ul>
<blockquote data-sourcepos="8:1-9:10">
<p data-sourcepos="8:3-9:10">A quoted line
goes on.</p>
</blockquote>
<table data-sourcepos="11:1-14:18">
<thead>
<tr data-sourcepos="11:1-11:15">
<th data-sourcepos="11:2-11:8">Stage</th>
<th data-sourcepos="11:10-11:14">p50</th>
</tr>
</thead>
<tbody>
<tr data-sourcepos="13:1-13:19">
<td data-sourcepos="13:2-13:9">Before</td>
<td data-sourcepos="13:11-13:18">180 ms</td>
</tr>
<tr data-sourcepos="14:1-14:18">
<td data-sourcepos="14:2-14:8">After</td>
<td data-sourcepos="14:10-14:17">120 ms</td>
</tr>
</tbody>
</table>
<pre data-sourcepos="16:1-19:3"><code class="language-sh">make bench
make ship
</code></pre>
<p data-sourcepos="21:1-21:52">The <strong>p50</strong> latency <code>dropped</code> from 180 ms to 120 ms.</p>
<p data-sourcepos="23:1-23:42">We could cache the results, sorted or not.</p>
<p data-sourcepos="25:1-25:40">مرحبا بالعالم, ship 🚀 it.</p>
<p data-sourcepos="27:1-27:33">We could cache the results later.</p>`;

// Before each test the note is on the page, as the shell draws it into its region.
beforeEach(() => {
  const region = document.body.appendChild(document.createElement("main"));
  region.className = "av-doc";
  region.innerHTML = NOTE;
});

const rect = (left, top, width, height) => new DOMRect(left, top, width, height);
const said = (list) => list.map((block) => block.textContent.trim());
// A thought on `quote` at `lines`, as the server sends one whose words are in the note.
const on = (quote, lines, more = {}) => thought({ quote, lines, ...more });
// The words a range holds, each run of white space as one space.
const words = (range) => range.toString().replace(/\s+/g, " ");
const lineOf = (node) => node.parentElement.closest("[data-sourcepos]").dataset.sourcepos;

afterEach(() => {
  // What the setup file does not put back: where the window is scrolled to, and the system's motion.
  vi.restoreAllMocks();
  window.scrollTo(0, 0);
  happyDOM.settings.device.prefersReducedMotion = "no-preference";
});

describe("the note's blocks", () => {
  it("finds the region the shell draws the note into, and none on a page without one", () => {
    const region = note();
    expect([region.localName, region.className, region.parentElement]).toEqual(["main", "av-doc", document.body]);

    region.remove();

    expect([note(), blocks(), blocksOn("21")]).toEqual([null, [], []]);
  });

  it("lists the blocks of nested markup in reading order: an item and the items of the list in it, a quote's paragraph, a table's cells, a code block", () => {
    // Not the lists, the quote, the table or its rows: each holds a block and has no words of its own.
    // The item that holds a list has words beside it, and comes before the items it holds.
    expect(blocks().map((block) => [block.localName, block.textContent.trim()])).toEqual([
      ["h1", "Search rewrite"], ["li", "Outer one\n\nInner one\nInner two"],
      ["li", "Inner one"], ["li", "Inner two"], ["li", "Outer two"], ["p", "A quoted line\ngoes on."],
      ["th", "Stage"], ["th", "p50"], ["td", "Before"], ["td", "180 ms"], ["td", "After"], ["td", "120 ms"],
      ["pre", "make bench\nmake ship"], ["p", "The p50 latency dropped from 180 ms to 120 ms."],
      ["p", "We could cache the results, sorted or not."], ["p", "مرحبا بالعالم, ship 🚀 it."], ["p", "We could cache the results later."],
    ]);
  });

  it("reads the blocks of the element it is given, and takes no element that names no lines", () => {
    const other = document.createElement("section");
    other.innerHTML = '<p>No lines.</p><div data-sourcepos="2:1-4:9">\n<p data-sourcepos="2:1-2:9">Two</p>\n<p data-sourcepos="4:1-4:9">Four</p>\n</div>';

    expect(said(blocks(other))).toEqual(["Two", "Four"]);
    expect(said(blocksOn("4", starts(other)))).toEqual(["Four"]);
    expect(said(blocksOn("21", starts(other)))).toEqual([]);
  });

  it("takes an element that holds blocks when words of its own stand beside them, as the server reads them", () => {
    // The words of an element that names no lines are those of the nearest one above it that does.
    note().innerHTML = '<blockquote data-sourcepos="2:1-4:9"><p data-sourcepos="2:3-2:5">Two</p><p>None</p><p data-sourcepos="4:3-4:6">Four</p></blockquote>';

    expect(blocks().map((block) => block.localName)).toEqual(["blockquote", "p", "p"]);
    expect(said(blocksOn("2"))).toEqual(["TwoNoneFour", "Two"]);
    // White space alone is no words: the list and the quote of the note hold blocks and nothing else.
    note().innerHTML = NOTE;
    expect(blocks().some((block) => ["ul", "blockquote", "table", "tr"].includes(block.localName))).toBe(false);
  });

  it.each([["9:1-9:40", "9"], ["8:3-9:10", "8-9"], ["16:1-19:3", "16-19"], ["120:7-1034:2", "120-1034"]])("names a block at %s as lines %s", (place, lines) => {
    const block = document.createElement("p");
    block.dataset.sourcepos = place;

    expect(linesOf(block)).toBe(lines);
  });

  const MALFORMED = ["", "9", "9:1", "9:1-9", "9-10", "a:1-b:2", " 9:1-9:40", "9:1-9:40;", "-9:1-9:40", "9:1–9:40"];
  it.each(MALFORMED)("names no lines for a block whose data-sourcepos is %j", (place) => {
    const block = document.createElement("p");
    block.dataset.sourcepos = place;

    expect(linesOf(block)).toBe("");
    expect(linesOf(document.createElement("p"))).toBe("");
  });

  it("names a block that ends at column 0 by the line before, as a thought does", () => {
    // A list's last item: the server (anchor.py) and a selection's lines (capture.js) end it there too.
    const last = blocks().find((block) => block.textContent === "Outer two");

    expect(last.dataset.sourcepos).toBe("6:1-7:0");
    expect(linesOf(last)).toBe("6");
    last.dataset.sourcepos = "6:1-9:0";
    expect(linesOf(last)).toBe("6-8");
  });

  it("finds the blocks that start on one line: a paragraph, and each cell of a table's row", () => {
    expect(said(blocksOn("21"))).toEqual(["The p50 latency dropped from 180 ms to 120 ms."]);
    expect(said(blocksOn("11"))).toEqual(["Stage", "p50"]);
    expect(said(blocksOn("1"))).toEqual(["Search rewrite"]);
  });

  it("finds the blocks whose first line is within a span of lines, both ends in", () => {
    expect(said(blocksOn("4-6"))).toEqual(["Inner one", "Inner two", "Outer two"]);
    expect(said(blocksOn("21-23"))).toEqual(["The p50 latency dropped from 180 ms to 120 ms.", "We could cache the results, sorted or not."]);
    expect(said(blocksOn("8-9"))).toEqual(["A quoted line\ngoes on."]);
    // By where a block starts: the quote starts on 8 and the code on 16, and neither is within 9 to 15.
    expect(said(blocksOn("9-15"))).toEqual(["Stage", "p50", "Before", "180 ms", "After", "120 ms"]);
    expect(blocksOn("1-999")).toEqual(blocks());
  });

  it.each(["2", "12", "22", "99", "9-10", "28-400", "23-21", "0"])("finds no block for lines %s, which no block starts on", (lines) => {
    expect(blocksOn(lines)).toEqual([]);
  });

  // Not every block: words that are gone and name no line have no place to scroll to (topOf).
  it.each(["", null, undefined, "abc", "21:1-21:52", "21-", "-21", " 21", "21,23", "21-23-27", "٢١"])("finds no block for %j, which is no lines", (lines) => {
    expect(blocksOn(lines)).toEqual([]);
  });

  it("leaves a block whose data-sourcepos is malformed on no line", () => {
    note().innerHTML = '<p data-sourcepos="bogus">One</p><p data-sourcepos="">Two</p><p data-sourcepos="3:1-3:5">Three</p>';

    expect(said(blocks())).toEqual(["One", "Two", "Three"]);
    expect(said(blocksOn("1-99"))).toEqual(["Three"]);
  });
});

describe("the range of a thought's words", () => {
  it("is the words themselves when they stand in one run of text", () => {
    const range = rangeOf(on("from 180 ms to 120 ms", "21"));

    expect(range.toString()).toBe("from 180 ms to 120 ms");
    expect(range.startContainer).toBe(range.endContainer);
    expect(range.startContainer.nodeType).toBe(Node.TEXT_NODE);
  });

  it("includes the final accent when inline markup separates it from its letter", () => {
    note().innerHTML = '<p data-sourcepos="1:1-1:15">caf<strong>e</strong>\u0301 noir</p>';
    expect(rangeOf(on("cafe\u0301", "1")).toString()).toBe("cafe\u0301");
  });

  it("runs across inline elements, from inside the first to inside the last", () => {
    const range = rangeOf(on("p50 latency dropped from", "21"));

    expect(range.toString()).toBe("p50 latency dropped from");
    expect([range.startContainer.parentElement.localName, range.startOffset]).toEqual(["strong", 0]);
    expect([range.endContainer.parentElement.localName, range.endContainer.data.slice(0, range.endOffset)]).toEqual(["p", " from"]);
  });

  it("runs from one block into the next: two paragraphs, two cells of a row, two lines of code", () => {
    const across = rangeOf(on("120 ms. We could cache", "21-23"));
    expect(words(across)).toBe("120 ms. We could cache");
    expect([lineOf(across.startContainer), lineOf(across.endContainer)]).toEqual(["21:1-21:52", "23:1-23:42"]);
    expect(words(rangeOf(on("Stage p50", "11")))).toBe("Stage p50");
    expect(words(rangeOf(on("bench make", "16-19")))).toBe("bench make");
    expect(words(rangeOf(on("line goes on", "8-9")))).toBe("line goes on");
  });

  it("finds words written in other case, spacing and punctuation, and answers them as the note has them", () => {
    expect(rangeOf(on("THE  P50—latency, “dropped”!", "21")).toString()).toBe("The p50 latency dropped");
    expect(rangeOf(on("sorted/or/not", "23")).toString()).toBe("sorted or not");
  });

  it("finds words of a right-to-left script, and words with an emoji between them", () => {
    expect(rangeOf(on("مرحبا بالعالم", "25")).toString()).toBe("مرحبا بالعالم");
    // An emoji is no letter: the quote is found by its letters, and the range holds what stands between them.
    expect(rangeOf(on("ship it", "25")).toString()).toBe("ship 🚀 it");
    expect(rangeOf(on("ship 🚀 it.", "25")).toString()).toBe("ship 🚀 it");
    // The emoji alone has no letter to be found by: it is found by its characters, white space aside.
    expect(rangeOf(on(" 🚀 ", "25")).toString()).toBe("🚀");
  });

  it("looks in the blocks the thought's lines name, so the same words further down are another passage", () => {
    const first = rangeOf(on("We could cache the results", "23"));
    const second = rangeOf(on("We could cache the results", "27"));

    expect([lineOf(first.startContainer), lineOf(second.startContainer)]).toEqual(["23:1-23:42", "27:1-27:33"]);
    // Lines that hold both: the first of them, in reading order.
    expect(lineOf(rangeOf(on("We could cache the results", "23-27")).startContainer)).toBe("23:1-23:42");
  });

  it("is the place the thought's prefix stands before, where its words stand twice in its lines", () => {
    // "ms" stands twice in the last run of text of line 21, " from 180 ms to 120 ms.": at 10 and at 20.
    const at = (more) => rangeOf(on("ms", "21", more)).startOffset;
    expect(at({ prefix: "The p50 latency dropped from 180 ms to 120 " })).toBe(20);
    // In other case and spacing, and reaching back past the thought's lines: the letters the lines hold are its last.
    expect(at({ prefix: "sorted or not. THE P50  LATENCY dropped\nfrom 180 ms to 120" })).toBe(20);
    expect(at({ prefix: "sorted or not. The p50 latency dropped from 180 " })).toBe(10);
    // No prefix, as a thought of riddle's has none, one of nothing, and one the lines do not hold: the first place.
    expect([at(), at({ prefix: "" }), at({ prefix: "latency fell from 180 ms to 120 " })]).toEqual([10, 10, 10]);
    // In lines that hold the words in two blocks: the block the prefix stands before.
    const block = (more) => lineOf(rangeOf(on("We could cache the results", "23-27", more)).startContainer);
    expect([block(), block({ prefix: ", ship 🚀 it. " })]).toEqual(["23:1-23:42", "27:1-27:33"]);
    // The boxes of the passage, which the mark is drawn from, are of that place.
    const measured = vi.spyOn(Range.prototype, "getClientRects").mockReturnValue([rect(10, 20, 30, 16)]);
    boxesOf(on("ms", "21", { prefix: "from 180 ms to 120 " }));
    expect(measured.mock.contexts.map((range) => [range.startOffset, range.toString()])).toEqual([[20, "ms"]]);
  });

  it.each([
    ["words the note does not hold", on("nothing of the kind", "21")],
    ["words that stand on other lines than the thought names", on("from 180 ms to 120 ms", "23")],
    ["lines that name no block", on("from 180 ms to 120 ms", "99")],
    ["no lines", on("from 180 ms to 120 ms", "")],
    ["a quote of no letter or digit whose characters the note does not write", on("🚀 —!?", "25")],
    ["a quote of white space alone", on(" \n ", "21")],
    ["an empty quote", on("", "21")],
    ["words cut off mid-way by the end of the named blocks", on("120 ms. We could cache", "21")],
  ])("is null for %s", (_, asked) => {
    expect(rangeOf(asked)).toBeNull();
  });

  it("is null for a thought on the whole note, for one with no quote, and for words that are gone", () => {
    const { quote, ...bare } = on("from 180 ms to 120 ms", "21");

    expect(rangeOf(thought({ quote: null }))).toBeNull();
    expect(rangeOf(bare)).toBeNull();
    // The server says the words are gone: the page does not look, though the lines hold such words.
    expect(rangeOf(on(quote, "21", { here: false }))).toBeNull();
    expect(rangeOf(on(quote, "21"))).not.toBeNull();
  });

  it("is null on a page that has no note", () => {
    note().remove();

    expect(rangeOf(on("from 180 ms to 120 ms", "21"))).toBeNull();
  });

  it("finds the words of a list item that holds another list", () => {
    // The server sends them with the item's lines, "3-5", which the items inside it start on too.
    expect(rangeOf(on("Outer one", "3-5"))?.toString()).toBe("Outer one");
    expect(words(rangeOf(on("Outer one. Inner one, inner two", "3-5")))).toBe("Outer one Inner one Inner two");
    // The item's words are its own alone: on its first line it holds none of the list inside it.
    expect(rangeOf(on("Outer one", "3"))?.toString()).toBe("Outer one");
    expect(rangeOf(on("Inner one", "3"))).toBeNull();
    expect(rangeOf(on("Inner one", "4"))?.toString()).toBe("Inner one");
  });

  it("reads an item's words where they stand: before the list inside it, and after", () => {
    note().innerHTML = `<ul data-sourcepos="1:1-3:13"><li data-sourcepos="1:1-3:13">Outer starts
<ul data-sourcepos="2:3-2:15"><li data-sourcepos="2:3-2:15">Nested item</li></ul>
and goes on</li></ul>`;

    expect(words(rangeOf(on("starts, nested item and goes", "1-3")))).toBe("starts Nested item and goes");
    expect(rangeOf(on("goes on", "1-3"))?.toString()).toBe("goes on");
    // Not one after the other: the item's words do not run on past the list as if it were not there.
    expect(rangeOf(on("starts and goes", "1-3"))).toBeNull();
  });
});

describe("the boxes of a thought's passage", () => {
  it("are the range's boxes as the window has them, while the window is not scrolled", () => {
    const measured = vi.spyOn(Range.prototype, "getClientRects").mockReturnValue([rect(100.5, 50, 80, 20), rect(20, 74.25, 60, 20)]);

    expect(boxesOf(on("from 180 ms to 120 ms", "21"))).toEqual([
      { left: 100.5, top: 50, width: 80, height: 20 }, { left: 20, top: 74.25, width: 60, height: 20 },
    ]);
    // Of the range of the thought's words, not of another.
    expect(measured.mock.contexts.map((range) => range.toString())).toEqual(["from 180 ms to 120 ms"]);
  });

  it("are in the page's coordinates when the window is scrolled", () => {
    vi.spyOn(Range.prototype, "getClientRects").mockReturnValue([rect(100, -50, 80, 20), rect(20, -26, 60, 20)]);
    window.scrollTo(30, 400);

    expect(boxesOf(on("from 180 ms to 120 ms", "21"))).toEqual([
      { left: 130, top: 350, width: 80, height: 20 }, { left: 50, top: 374, width: 60, height: 20 },
    ]);
  });

  it("leave out a box with no width or no height", () => {
    vi.spyOn(Range.prototype, "getClientRects").mockReturnValue([rect(10, 10, 0, 20), rect(100, 50, 80, 20), rect(10, 70, 40, 0), rect(0, 0, 0, 0)]);

    expect(boxesOf(on("from 180 ms to 120 ms", "21"))).toEqual([{ left: 100, top: 50, width: 80, height: 20 }]);
  });

  it("are none, with nothing measured, for a thought that has no range", () => {
    const measured = vi.spyOn(Range.prototype, "getClientRects").mockReturnValue([rect(100, 50, 80, 20)]);

    expect(boxesOf(thought({ quote: null }))).toEqual([]);
    expect(boxesOf(on("nothing of the kind", "21"))).toEqual([]);
    expect(boxesOf(on("from 180 ms to 120 ms", "21", { here: false }))).toEqual([]);
    expect(measured).not.toHaveBeenCalled();
  });

  it("are none where nothing is laid out", () => {
    expect(boxesOf(on("from 180 ms to 120 ms", "21"))).toEqual([]);
  });
});

describe("how far down the page a passage starts", () => {
  // Each block's box by the line it starts on; any other element has none.
  const blocksAt = (tops) => vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function measure() {
    const line = /^\d+/.exec(this.dataset?.sourcepos ?? "")?.[0];
    return line in tops ? rect(40, tops[line], 600, 24) : rect(0, 0, 0, 0);
  });

  it("is the top of its first box, in the page's coordinates", () => {
    vi.spyOn(Range.prototype, "getClientRects").mockReturnValue([rect(100, 310, 80, 20), rect(20, 334, 60, 20)]);
    blocksAt({ 21: 300 });

    expect(topOf(on("from 180 ms to 120 ms", "21"))).toBe(310);
    window.scrollTo(0, 1000);
    expect(topOf(on("from 180 ms to 120 ms", "21"))).toBe(1310);
  });

  it("falls back to the first block of its lines when its words are gone", () => {
    vi.spyOn(Range.prototype, "getClientRects").mockReturnValue([rect(100, 310, 80, 20)]);
    blocksAt({ 21: 300, 23: 340 });
    window.scrollTo(0, 50);

    expect(topOf(on("words the owner deleted", "21", { here: false }))).toBe(350);
    expect(topOf(on("words the owner deleted", "21-23", { here: false }))).toBe(350);
    expect(topOf(on("words the owner deleted", "23", { here: false }))).toBe(390);
  });

  it("falls back to the block when the page cannot find its words, or finds them with no box", () => {
    blocksAt({ 21: 300 });

    expect(topOf(on("nothing of the kind", "21"))).toBe(300);
    // Found, and nothing of it is laid out: every box of the range is empty.
    vi.spyOn(Range.prototype, "getClientRects").mockReturnValue([rect(0, 0, 0, 0)]);
    expect(topOf(on("from 180 ms to 120 ms", "21"))).toBe(300);
  });

  it("is null for a thought on the whole note, for one with no quote, and for gone words whose lines name no block", () => {
    blocksAt({ 21: 300 });
    const { quote, ...bare } = on("words the owner deleted", "21", { here: false });

    expect(topOf(thought({ quote: null, lines: "21" }))).toBeNull();
    expect(topOf(bare)).toBeNull();
    expect(topOf(on(quote, "99", { here: false }))).toBeNull();
    expect(topOf(on(quote, "", { here: false }))).toBeNull();
  });
});

describe("showing a passage", () => {
  const at = (top) => vi.spyOn(Range.prototype, "getClientRects").mockReturnValue([rect(100, top, 80, 20)]);
  const scrolls = () => vi.spyOn(window, "scrollTo").mockImplementation(() => {});

  it("scrolls the window smoothly so the words start a third of its height down, and says it had a passage", () => {
    at(1000);
    const scrolled = scrolls();

    expect(showIn(on("from 180 ms to 120 ms", "21"))).toBe(true);

    expect(scrolled.mock.calls).toEqual([[{ top: 1000 - 768 / 3, behavior: "smooth" }]]);
  });

  it("measures from the page's top in a scrolled window, and by the window's height as it is", () => {
    happyDOM.setViewport({ width: 600, height: 300 });
    window.scrollTo(0, 2000);
    at(-500);
    const scrolled = scrolls();

    showIn(on("from 180 ms to 120 ms", "21"));

    expect(scrolled.mock.calls).toEqual([[{ top: 1400, behavior: "smooth" }]]);
  });

  it("never scrolls above the top of the page", () => {
    at(100);
    const scrolled = scrolls();

    expect(showIn(on("from 180 ms to 120 ms", "21"))).toBe(true);

    expect(scrolled.mock.calls).toEqual([[{ top: 0, behavior: "smooth" }]]);
  });

  it("scrolls at once for an owner who asked for less motion", () => {
    happyDOM.settings.device.prefersReducedMotion = "reduce";
    at(1000);
    const scrolled = scrolls();

    showIn(on("from 180 ms to 120 ms", "21"));

    expect(scrolled.mock.calls).toEqual([[{ top: 744, behavior: "auto" }]]);
  });

  it("scrolls to the block of words that are gone", () => {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function measure() {
      return this.dataset?.sourcepos === "23:1-23:42" ? rect(40, 900, 600, 24) : rect(0, 0, 0, 0);
    });
    const scrolled = scrolls();

    expect(showIn(on("words the owner deleted", "23", { here: false }))).toBe(true);

    expect(scrolled.mock.calls).toEqual([[{ top: 644, behavior: "smooth" }]]);
  });

  it("scrolls nowhere and says so when the thought has no passage", () => {
    at(1000);
    const scrolled = scrolls();

    expect(showIn(thought({ quote: null }))).toBe(false);
    expect(showIn(on("words the owner deleted", "99", { here: false }))).toBe(false);

    expect(scrolled).not.toHaveBeenCalled();
  });
});
