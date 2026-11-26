// Where a thought's passage stands in the note, for a view that places many thoughts at once: the
// note's blocks read once (blocks.js) and handed to what finds a passage in them (passages.js), and
// what is put off to the page's next frame. What each function answers with nothing handed to it is
// in passages.test.jsx.
import { blocks, blocksOn, note, starts } from "./blocks.js";
import { boxesOf, framed, rangeOf, topOf } from "./passages.js";
import { thought } from "./testing.jsx";

const NOTE = `<h1 data-sourcepos="1:1-1:16">Search rewrite</h1>
<ul data-sourcepos="3:1-5:13">
<li data-sourcepos="3:1-5:13">Outer one
<ul data-sourcepos="4:3-5:13">
<li data-sourcepos="4:3-4:13">Inner one</li>
<li data-sourcepos="5:3-5:13">Inner two</li>
</ul>
</li>
</ul>
<p data-sourcepos="7:1-7:52">The <strong>p50</strong> latency <code>dropped</code> from 180 ms to 120 ms.</p>
<p data-sourcepos="9:1-9:42">We could cache the results, sorted or not.</p>
<p>A paragraph that names no line.</p>`;

beforeEach(() => {
  const region = document.body.appendChild(document.createElement("main"));
  region.className = "av-doc";
  region.innerHTML = NOTE;
});

const rect = (left, top, width, height) => new DOMRect(left, top, width, height);
const said = (list) => list.map((block) => block.textContent.trim());
const on = (quote, lines, more = {}) => thought({ quote, lines, ...more });
// How often the whole note is read: a walk of every text of it, and a search of every element of it.
function readings() {
  const walked = vi.spyOn(document, "createTreeWalker");
  const searched = vi.spyOn(note(), "querySelectorAll");
  return () => [walked.mock.calls.filter(([from]) => from === note()).length, searched.mock.calls.length];
}

describe("the note's blocks, read once", () => {
  it("are the note's blocks in reading order, each with the line it starts on", () => {
    expect(starts().map(({ block, at }) => [block.textContent.trim().split("\n")[0], at])).toEqual([
      ["Search rewrite", 1], ["Outer one", 3], ["Inner one", 4], ["Inner two", 5],
      ["The p50 latency dropped from 180 ms to 120 ms.", 7], ["We could cache the results, sorted or not.", 9],
    ]);
    expect(starts().map(({ block }) => block)).toEqual(blocks());
  });

  it("are those of the element given, and none on a page without a note", () => {
    const other = document.body.appendChild(document.createElement("div"));
    other.innerHTML = '<p data-sourcepos="2:1-2:3">Two</p>';

    expect(starts(other).map(({ block, at }) => [block.textContent, at])).toEqual([["Two", 2]]);
    note().remove();
    expect(starts()).toEqual([]);
  });

  it("answer the blocks on a thought's lines as the note itself does, with the note not read again", () => {
    const held = starts();
    const read = readings();

    for (const lines of ["1", "3", "3-5", "4-9", "7", "1-999", "2", "", "nine", undefined]) expect(blocksOn(lines, held)).toEqual(blocksOn(lines));
    expect(said(blocksOn("4-7", held))).toEqual(["Inner one", "Inner two", "The p50 latency dropped from 180 ms to 120 ms."]);
    // Read by the calls that were handed nothing, and by no other.
    expect(read()).toEqual([7, 7]);
  });

  it("are the page as it stood: a block the shell drew since is not among them", () => {
    const held = starts();
    note().insertAdjacentHTML("beforeend", '<p data-sourcepos="11:1-11:9">New words</p>');

    expect([said(blocksOn("11", held)), said(blocksOn("11"))]).toEqual([[], ["New words"]]);
  });
});

describe("a thought's passage, found in blocks read before", () => {
  it("has the range, the boxes and the top it has when the note is read for it", () => {
    vi.spyOn(Range.prototype, "getClientRects").mockReturnValue([rect(100, 50, 80, 20)]);
    const held = starts();
    const read = readings();
    const asked = [on("from 180 ms to 120 ms", "7"), on("Outer one. Inner one", "3-5"), on("words the note never held", "9"), on("We could", "40"), thought({ quote: null })];

    const found = asked.map((one) => [rangeOf(one, held)?.toString() ?? null, boxesOf(one, held), topOf(one, held)]);

    expect(read()).toEqual([0, 0]);
    expect(found).toEqual(asked.map((one) => [rangeOf(one)?.toString() ?? null, boxesOf(one), topOf(one)]));
    expect(found.map(([words, , top]) => [words?.replace(/\s+/g, " ") ?? null, top])).toEqual([
      ["from 180 ms to 120 ms", 50], ["Outer one Inner one", 50], [null, 0], [null, null], [null, null],
    ]);
  });
});

describe("what is put off to the next frame", () => {
  const frame = () => new Promise((done) => { requestAnimationFrame(done); });

  it("is done once, however often it was asked for before the frame, and again when asked after it", async () => {
    const done = vi.fn();
    const ask = framed(done);

    ask();
    ask();
    ask();
    expect(done).not.toHaveBeenCalled();
    await frame();
    expect(done).toHaveBeenCalledTimes(1);

    await frame();
    expect(done).toHaveBeenCalledTimes(1);
    ask();
    await frame();
    expect(done).toHaveBeenCalledTimes(2);
  });

  it("is not done once it is forgotten, and is done when asked for again", async () => {
    const done = vi.fn();
    const ask = framed(done);

    ask();
    ask.forget();
    await frame();
    expect(done).not.toHaveBeenCalled();

    ask();
    await frame();
    expect(done).toHaveBeenCalledTimes(1);
  });
});

describe("a passage whose last letter ends its block", () => {
  it("ends there, though the next block starts with a mark that would go on a letter before it", () => {
    note().innerHTML = '<p data-sourcepos="1:1-1:4">cafe</p><p data-sourcepos="2:1-2:6">\u0301 next</p>';
    const first = note().querySelector("p").firstChild;

    const range = rangeOf(on("cafe", "1-2"));

    expect([range.endContainer, range.endOffset]).toEqual([first, 4]);
    expect(range.toString()).toBe("cafe");
  });

  it("takes the mark when it stands in the same block, behind markup", () => {
    note().innerHTML = '<p data-sourcepos="1:1-1:12"><em>cafe</em>\u0301 next</p>';

    expect(rangeOf(on("cafe", "1")).toString()).toBe("cafe\u0301");
  });
});
