// The marks of a riddle note, drawn alone in their layer: what a placing of many marks costs, and
// how often they are placed when the page tells of several changes at once. Where a mark is drawn,
// and what makes the marks be placed again, is in Marks.test.jsx.
import { act, fireEvent } from "@testing-library/react";

import { Marks } from "./Marks.jsx";
import { renderView, thought } from "./testing.jsx";

const LINES = Array.from({ length: 60 }, (_, at) => at + 1);
// A note of sixty paragraphs and an image, and an open thought on words of each paragraph.
const NOTE = `<p data-sourcepos="100:1-100:9"><img src="chart.png" alt="The chart" /></p>${LINES.map((line) => `<p data-sourcepos="${line}:1-${line}:30">Paragraph ${line} of the note.</p>`).join("")}`;
const THOUGHTS = LINES.map((line) => thought({ id: line, lines: String(line), quote: `Paragraph ${line} of` }));

// happy-dom's ResizeObserver is never told of a size: the test tells this one.
function sizes() {
  const made = { tell: null };
  vi.stubGlobal("ResizeObserver", function watcher(told) {
    made.tell = () => told([]);
    return { observe: () => {}, disconnect: () => {} };
  });
  return made;
}
// The page's next frame: what the marks put off until then is done.
const frame = () => act(() => new Promise((done) => { requestAnimationFrame(done); }));

describe("a placing of the marks", () => {
  it("reads the whole note once, however many thoughts are marked, and is made once a frame, however much changed", async () => {
    const made = sizes();
    // Every passage has a box, a line lower each time the page is measured anew.
    let lower = 0;
    vi.spyOn(Range.prototype, "getClientRects").mockImplementation(() => [new DOMRect(100, 200 + lower, 150, 20)]);
    const walked = vi.spyOn(document, "createTreeWalker");
    // The walks that begin at the note itself: each reads every text of it.
    const walks = () => walked.mock.calls.filter(([from]) => from === document.querySelector(".av-doc")).length;
    const tops = (layer) => [...new Set([...layer.querySelectorAll(".rd-mark")].map((mark) => mark.style.top))];

    const { store, container } = renderView(Marks, { state: { thoughts: THOUGHTS }, note: NOTE, region: "rd-marks" });
    expect(container.querySelectorAll(".rd-mark")).toHaveLength(60);
    expect(walks()).toBe(1);

    // The note and the page changed their size and an image loaded, all in one frame.
    walked.mockClear();
    lower = 24;
    made.tell();
    made.tell();
    fireEvent.load(document.querySelector(".av-doc img"));
    expect([walks(), tops(container)]).toEqual([0, ["200px"]]);
    await frame();
    expect([walks(), tops(container)]).toEqual([1, ["224px"]]);

    // The thoughts changed: placed at once, before the page is painted.
    walked.mockClear();
    lower = 48;
    act(() => store.send({ type: "thoughts", thoughts: THOUGHTS.slice(1), rev: "r2" }));
    expect([walks(), tops(container), container.querySelectorAll(".rd-mark").length]).toEqual([1, ["248px"], 59]);
  });

  it("reads nothing of the note while no thought is marked", async () => {
    const made = sizes();
    const walked = vi.spyOn(document, "createTreeWalker");

    renderView(Marks, { state: { thoughts: [thought({ state: "resolved" }), thought({ id: 2, quote: null })] }, note: NOTE, region: "rd-marks" });
    made.tell();
    await frame();

    expect(walked).not.toHaveBeenCalled();
  });
});
