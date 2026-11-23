// The marks of a riddle note, drawn alone in their layer: a box over the words of each open thought.
// Nothing is laid out here, so a spy answers the boxes of a range by the words the range holds, and a
// test says where the page has each passage. That a box lies over its words as a browser lays them
// out, and what the layer's own style does, are the browser tests'.
import { act, fireEvent } from "@testing-library/react";
import { Profiler } from "react";

import { Marks } from "./Marks.jsx";
import { message, renderView, thought } from "./testing.jsx";

// What cmark-gfm writes for a note with a list in a list, an image and four paragraphs.
const NOTE = `<h1 data-sourcepos="1:1-1:16">Search rewrite</h1>
<ul data-sourcepos="3:1-6:0">
<li data-sourcepos="3:1-6:0">Outer one
<ul data-sourcepos="4:3-6:0">
<li data-sourcepos="4:3-4:13">Inner one</li>
<li data-sourcepos="5:3-6:0">Inner two</li>
</ul>
</li>
</ul>
<p data-sourcepos="7:1-7:23"><img src="chart.png" alt="The chart" /></p>
<p data-sourcepos="9:1-9:52">The <strong>p50</strong> latency <code>dropped</code> from 180 ms to 120 ms.</p>
<p data-sourcepos="11:1-11:42">We could cache the results, sorted or not.</p>
<p data-sourcepos="13:1-13:40">مرحبا بالعالم, ship 🚀 it.</p>
<p data-sourcepos="15:1-15:27">Write &lt;b&gt;bold&lt;/b&gt; &amp; ship.</p>`;
const GONE = "These words are no longer in the note.";
// Two open thoughts whose words are in the note: 1 on "p50 latency dropped" (line 9), 2 on line 11.
const P50 = thought();
const CACHE = thought({ id: 2, quote: "cache the results", lines: "11" });
const FONTS = Object.getOwnPropertyDescriptor(document, "fonts");

const rect = (left, top, width, height) => new DOMRect(left, top, width, height);
// Where the page has each passage: the boxes of a range, by the words it holds. A test changes them
// as a page that moved would; `measured` is the spy that answers them.
let boxes;
let measured;
beforeEach(() => {
  boxes = { [P50.quote]: [rect(100, 200, 150, 20)], [CACHE.quote]: [rect(80, 260, 120, 20)] };
  measured = vi.spyOn(Range.prototype, "getClientRects").mockImplementation(function rects() {
    return boxes[this.toString()] ?? [];
  });
});

afterEach(() => {
  // What the setup file does not put back: where the window is scrolled to, and fonts a test made ready.
  vi.restoreAllMocks();
  window.scrollTo(0, 0);
  Object.defineProperty(document, "fonts", FONTS);
});

const draw = (thoughts, state = {}, View = Marks) => renderView(View, { state: { thoughts, ...state }, note: NOTE, region: "rd-marks" });
// The marks shown, each as [thought, left, top, width, height], and the thoughts of the lit ones.
const SIDES = ["left", "top", "width", "height"];
const marks = (layer) => [...layer.querySelectorAll(".rd-mark")].map((mark) => [Number(mark.dataset.thought), ...SIDES.map((side) => parseFloat(mark.style[side]))]);
const lit = (layer) => [...layer.querySelectorAll(".rd-lit")].map((mark) => Number(mark.dataset.thought));
// What a card sends when its passage is asked for.
const ask = (detail) => act(() => document.dispatchEvent(new CustomEvent("rd:show", { detail })));
// The page's next frame, when the marks are placed for what the page told of since the last one.
const frame = () => act(() => new Promise((done) => { requestAnimationFrame(done); }));
const scrolls = () => vi.spyOn(window, "scrollTo").mockImplementation(() => {});

// happy-dom's ResizeObserver is never told of a size. This one keeps what it watches, and a test
// tells it (`moved`), as a browser does when the note's size or the page's changed.
const moved = (made) => (made[0].told([]), frame());
function sizes() {
  const made = [];
  vi.stubGlobal("ResizeObserver", function watcher(told) {
    const one = { told, watched: [], observe: (element) => one.watched.push(element), disconnect: () => one.watched.splice(0) };
    made.push(one);
    return one;
  });
  return made;
}

// Fonts that are ready when the test says so: the setup file's never are.
function fonts() {
  let arrive;
  Object.defineProperty(document, "fonts", { value: { ready: new Promise((done) => { arrive = done; }) }, configurable: true });
  return () => act(async () => arrive());
}

describe("the marks", () => {
  it("draws a mark over the words of each open thought, where the page has them, and asks the server nothing", () => {
    boxes[P50.quote] = [rect(100.5, 200, 150, 20.25)];
    const { container, api } = draw([P50, CACHE]);

    expect(marks(container)).toEqual([[1, 100.5, 200, 150, 20.25], [2, 80, 260, 120, 20]]);
    expect(Object.values(api).flatMap((asked) => asked.mock.calls)).toEqual([]);
  });

  it("places a mark by the page and not by the window, which is scrolled", () => {
    window.scrollTo(30, 400);
    boxes[P50.quote] = [rect(100, -150, 150, 20)];
    const { container } = draw([P50]);

    expect(marks(container)).toEqual([[1, 130, 250, 150, 20]]);
  });

  it("draws no mark while there is no thought, and none for words the page gives no box", () => {
    const { container, store } = draw([]);
    expect(container).toBeEmptyDOMElement();

    boxes = {};
    act(() => store.send({ type: "thoughts", thoughts: [P50], rev: "r2" }));

    expect(container).toBeEmptyDOMElement();
  });

  it.each([
    ["resolved", thought({ state: "resolved" })],
    ["dismissed", thought({ state: "dismissed" })],
    ["on the whole note", thought({ quote: null, lines: "9" })],
    ["without a quote", (({ quote, ...rest }) => rest)(thought())],
    ["on words that are gone", thought({ here: false })],
    ["on words the page cannot find", thought({ quote: "words the note never held" })],
  ])("draws no mark for a thought that is %s", (_, unmarked) => {
    // Every range the page is asked for has a box here: the thought has no mark for what it is.
    measured.mockReturnValue([rect(100, 200, 150, 20)]);
    const { container } = draw([unmarked, CACHE]);

    expect(marks(container)).toEqual([[2, 100, 200, 150, 20]]);
  });

  it("joins the boxes of one line of text into one mark, and draws a mark a line", () => {
    // A run of text, a code span's text a few pixels on (its padding), and under both the next line.
    boxes[P50.quote] = [rect(100, 200, 80, 20), rect(184, 201, 40, 18), rect(20, 224, 300, 20)];
    const { container } = draw([P50]);

    expect(marks(container)).toEqual([[1, 100, 200, 124, 20], [1, 20, 224, 300, 20]]);
  });

  it("keeps apart two boxes of a line with room for letters between them, as two cells of a table's row", () => {
    boxes[P50.quote] = [rect(100, 200, 50, 20), rect(190, 200, 50, 20)];
    const { container } = draw([P50]);

    expect(marks(container)).toEqual([[1, 100, 200, 50, 20], [1, 190, 200, 50, 20]]);
  });

  it("joins two runs of a line when the box that stands between them comes after both", () => {
    boxes[P50.quote] = [rect(100, 200, 50, 20), rect(300, 200, 50, 20), rect(152, 200, 146, 20)];
    const { container } = draw([P50]);

    expect(marks(container)).toEqual([[1, 100, 200, 250, 20]]);
  });

  it("leaves out the box of an element that lies over the boxes of its own words", () => {
    // A list item wholly inside the passage covers both of its lines; an emphasis has its text's very box.
    boxes[P50.quote] = [rect(90, 196, 400, 52), rect(100, 200, 80, 20), rect(100, 200, 80, 20), rect(100, 224, 60, 20)];
    const { container } = draw([P50]);

    expect(marks(container)).toEqual([[1, 100, 200, 80, 20], [1, 100, 224, 60, 20]]);
  });

  it("gives the marks of the lit thought the lit class, and those of no other", () => {
    boxes[P50.quote] = [rect(100, 200, 150, 20), rect(20, 224, 60, 20)];
    const { container, store } = draw([P50, CACHE], { lit: 1 });
    const classes = () => [...container.children].map((mark) => mark.className);

    expect(classes()).toEqual(["rd-mark rd-lit", "rd-mark rd-lit", "rd-mark"]);
    act(() => store.send({ type: "lit", id: 2 }));
    expect(classes()).toEqual(["rd-mark", "rd-mark", "rd-mark rd-lit"]);
    act(() => store.send({ type: "lit", id: null }));
    expect(classes()).toEqual(["rd-mark", "rd-mark", "rd-mark"]);
    // A lit thought that has no mark lights no other's.
    act(() => store.send({ type: "lit", id: 99 }));
    expect(lit(container)).toEqual([]);
  });

  it("holds no text and no control, whatever a thought says: a mark is an empty box", () => {
    const loud = thought({ id: 3, quote: "b>bold</b> & ship", lines: "15", messages: [message({ text: "<img src=x onerror=alert(1)> <b>مرحبا</b> 🚀" })] });
    boxes[loud.quote] = [rect(60, 340, 130, 20)];
    const { container } = draw([loud, P50], { lit: 3 });

    expect(marks(container)).toEqual([[3, 60, 340, 130, 20], [1, 100, 200, 150, 20]]);
    expect(container.textContent).toBe("");
    // Nothing in the layer but the marks, and nothing on a mark to press, to focus or to read out.
    expect([...container.querySelectorAll("*")].map((mark) => [mark.localName, mark.getAttributeNames().sort(), mark.childNodes.length])).toEqual([
      ["div", ["class", "data-thought", "style"], 0], ["div", ["class", "data-thought", "style"], 0],
    ]);
  });

  it("marks words of a right-to-left script, and words with an emoji between them", () => {
    boxes = { "مرحبا بالعالم": [rect(300, 320, 110, 20)], "ship 🚀 it": [rect(180, 320, 70, 20)] };
    const { container } = draw([thought({ id: 4, quote: "مرحبا بالعالم", lines: "13" }), thought({ id: 5, quote: "ship it", lines: "13" })]);

    expect(marks(container)).toEqual([[4, 300, 320, 110, 20], [5, 180, 320, 70, 20]]);
  });

  it("draws a mark for each of many thoughts on the same words, and a mark a line of the longest passage", () => {
    const many = Array.from({ length: 50 }, (_, at) => thought({ id: at + 1 }));
    const { container, store } = draw(many);
    expect(marks(container)).toEqual(many.map((one) => [one.id, 100, 200, 150, 20]));

    // 3000 characters, the most a call's quote holds, laid out as forty lines.
    const long = "words".padEnd(3000, " word");
    document.querySelector(".av-doc").innerHTML = `<p data-sourcepos="1:1-40:80">${long}</p>`;
    boxes[long] = Array.from({ length: 40 }, (_, line) => rect(20, 100 + 24 * line, 640, 20));
    act(() => store.send({ type: "doc", thoughts: [thought({ id: 7, quote: long, lines: "1-40" })], thoughtsRev: "r2" }));

    expect(marks(container)).toEqual(boxes[long].map((box) => [7, 20, box.top, 640, 20]));
  });

  it("marks the words of a list item that holds another list", () => {
    measured.mockReturnValue([rect(60, 80, 70, 20)]);
    const { container } = draw([thought({ quote: "Outer one", lines: "3-5" })]);

    expect(marks(container)).toEqual([[1, 60, 80, 70, 20]]);
  });
});

describe("the marks, when the words may have moved", () => {
  it("are placed again when the thoughts change: one more, one resolved, one whose words went, one reopened", () => {
    const { container, store } = draw([P50]);
    const arrive = (...thoughts) => act(() => store.send({ type: "thoughts", thoughts, rev: JSON.stringify(thoughts) }));
    expect(marks(container)).toEqual([[1, 100, 200, 150, 20]]);

    arrive(P50, CACHE);
    expect(marks(container)).toEqual([[1, 100, 200, 150, 20], [2, 80, 260, 120, 20]]);
    arrive({ ...P50, state: "resolved" }, CACHE);
    expect(marks(container)).toEqual([[2, 80, 260, 120, 20]]);
    arrive({ ...P50, state: "resolved" }, { ...CACHE, here: false });
    expect(marks(container)).toEqual([]);
    arrive(P50, { ...CACHE, here: false });
    expect(marks(container)).toEqual([[1, 100, 200, 150, 20]]);
  });

  it("are placed again when the note is drawn again, though the thoughts are as they were", () => {
    const { container, store } = draw([P50]);
    const held = store.get().thoughts;
    // The shell draws the note with words before the passage on its own line: it stands further along.
    document.querySelector(".av-doc").innerHTML = NOTE.replace("The <strong>", "Maybe the <strong>");
    boxes[P50.quote] = [rect(160, 200, 150, 20)];
    // Nothing told the view yet.
    expect(marks(container)).toEqual([[1, 100, 200, 150, 20]]);

    act(() => store.send({ type: "doc", thoughts: [thought()], thoughtsRev: "" }));

    expect(store.get().thoughts).toBe(held);
    expect(marks(container)).toEqual([[1, 160, 200, 150, 20]]);
    // And when the note comes with no thoughts, since they could not be read: the ones held stay marked.
    boxes[P50.quote] = [rect(40, 224, 150, 20)];
    act(() => store.send({ type: "doc", thoughts: null, said: "The thoughts could not be read." }));
    expect(marks(container)).toEqual([[1, 40, 224, 150, 20]]);
  });

  it("are placed again at the page's next frame when the note or the page changes its size, as with the window's width", async () => {
    const made = sizes();
    const { container } = draw([P50]);
    expect(made.map((one) => one.watched)).toEqual([[document.querySelector(".av-doc"), document.body]]);
    // Narrower, the passage runs over two lines.
    boxes[P50.quote] = [rect(240, 180, 90, 20), rect(20, 204, 60, 20)];

    made[0].told([]);
    expect(marks(container)).toEqual([[1, 100, 200, 150, 20]]);
    await frame();

    expect(marks(container)).toEqual([[1, 240, 180, 90, 20], [1, 20, 204, 60, 20]]);
  });

  it("are placed again when an image of the note has loaded", async () => {
    const { container } = draw([P50]);
    boxes[P50.quote] = [rect(100, 440, 150, 20)];

    fireEvent.load(document.querySelector(".av-doc img"));
    await frame();

    expect(marks(container)).toEqual([[1, 100, 440, 150, 20]]);
  });

  it("are placed again once the note's fonts are ready", async () => {
    const ready = fonts();
    const { container } = draw([P50]);
    boxes[P50.quote] = [rect(104, 200, 158, 20)];

    await ready();
    await frame();

    expect(marks(container)).toEqual([[1, 104, 200, 158, 20]]);
  });

  it("are not drawn again when a measuring finds each of them where it was", async () => {
    const made = sizes();
    const draws = vi.fn();
    const Counted = () => <Profiler id="marks" onRender={draws}><Marks /></Profiler>;
    draw([P50, CACHE], {}, Counted);
    // After a change React runs a view once more to find its state as it was: the measurings after
    // that one show what the view itself does.
    await moved(made);
    const [drawings, measurings] = [draws.mock.calls.length, measured.mock.calls.length];

    await moved(made);
    await moved(made);
    expect(measured).toHaveBeenCalledTimes(measurings + 4);
    expect(draws).toHaveBeenCalledTimes(drawings);

    // One of them a pixel lower: drawn again.
    boxes[CACHE.quote] = [rect(80, 261, 120, 20)];
    await moved(made);
    expect(draws).toHaveBeenCalledTimes(drawings + 1);
  });

  it("are none on a page that has no note, where a passage asked for is said to be gone", async () => {
    const made = sizes();
    // renderView always puts the note's region on the page: this view takes it away before the marks are drawn.
    const Bare = () => {
      document.querySelector(".av-doc")?.remove();
      return <Marks />;
    };
    const { container, store } = draw([P50], {}, Bare);

    await moved(made);
    ask({ id: 1 });

    expect(container).toBeEmptyDOMElement();
    expect(made[0].watched).toEqual([document.body]);
    expect(store.get().status).toBe(GONE);
  });

  it("measure nothing and answer nothing once the view has left the page", async () => {
    const [made, ready] = [sizes(), fonts()];
    const { store, unmount } = draw([P50]);
    // A size told of as the view goes is not measured for at the frame after.
    made[0].told([]);
    unmount();
    const measurings = measured.mock.calls.length;

    fireEvent.load(document.querySelector(".av-doc img"));
    await ready();
    await frame();
    ask({ id: 1 });
    ask({ id: 99 });

    expect(measured).toHaveBeenCalledTimes(measurings);
    expect(made[0].watched).toEqual([]);
    expect([store.get().lit, store.get().status]).toEqual([null, ""]);
  });
});

describe("a passage that is asked for", () => {
  it("is scrolled to, a third of the window's height down, and its marks are lit", () => {
    boxes[CACHE.quote] = [rect(80, 1200, 120, 20)];
    const scrolled = scrolls();
    const { container, store } = draw([P50, CACHE]);

    ask({ id: 2 });

    expect(scrolled.mock.calls).toEqual([[{ top: 1200 - 768 / 3, behavior: "smooth" }]]);
    expect([store.get().lit, lit(container), store.get().status]).toEqual([2, [2], ""]);
    // The next one asked for is the lit one; words near the page's top are scrolled to its top.
    ask({ id: 1 });
    expect(scrolled).toHaveBeenLastCalledWith({ top: 0, behavior: "smooth" });
    expect([store.get().lit, lit(container)]).toEqual([1, [1]]);
  });

  it("is scrolled to though its thought is resolved and has no mark to light", () => {
    const scrolled = scrolls();
    const { container, store } = draw([{ ...P50, state: "resolved" }]);

    ask({ id: 1 });

    expect(scrolled).toHaveBeenCalledTimes(1);
    expect([store.get().lit, marks(container), store.get().status]).toEqual([1, [], ""]);
  });

  it.each([
    ["a thought whose words are gone", thought({ here: false }), { id: 1 }],
    ["a thought on the whole note", thought({ quote: null }), { id: 1 }],
    ["words the page cannot find", thought({ quote: "words the note never held" }), { id: 1 }],
    ["a thought the page does not hold", P50, { id: 99 }],
    ["no thought", P50, undefined],
  ])("says the words are gone, scrolls nowhere and lights nothing new when asked for %s", (_, first, detail) => {
    const scrolled = scrolls();
    const { container, store } = draw([first, CACHE], { lit: 2 });

    ask(detail);

    expect([store.get().status, store.get().lit, lit(container)]).toEqual([GONE, 2, [2]]);
    expect(scrolled).not.toHaveBeenCalled();
  });

  it("takes back that the words are gone once a passage is shown", () => {
    scrolls();
    const { store } = draw([P50]);
    ask({ id: 99 });
    expect(store.get().status).toBe(GONE);

    ask({ id: 1 });

    expect(store.get().lit).toBe(1);
    expect(store.get().status).toBe("");
    // What another view says is not this one's to take back.
    act(() => store.send({ type: "say", status: "Copied." }));
    ask({ id: 1 });
    expect(store.get().status).toBe("Copied.");
  });
});
