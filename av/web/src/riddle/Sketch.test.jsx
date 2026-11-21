// The pictures a message of riddle's may carry, each drawn alone: the four charts, a flow, a
// comparison, a call stack read a stage at a time, and a drawing shown as one image a step in the
// page's theme. Every word and number of one is on the page as text, which is what these read.
import { act, fireEvent, waitFor } from "@testing-library/react";
import { useState } from "react";

import { Sketch } from "./Sketch.jsx";
import { BASE, renderView } from "./testing.jsx";

const draw = (sketch) => renderView(() => <Sketch sketch={sketch} />);
const chart = (type, points, more = {}) => ({ kind: "chart", type, points: points.map(([label, value]) => ({ label, value })), ...more });
const STACK = { kind: "stack", title: "Calls of a query", frames: [{ call: "search(a b)", returns: "3 notes" }, { call: "lookup(a)" }] };
// A drawing as the server sends one: a caption a step, and the address of its image in each theme's inks.
const image = (step, theme) => `drawing/1/1/${step}.${theme}.svg`;
const drawing = (...captions) => ({ kind: "drawing", steps: captions.map((caption, i) => ({ caption, src: { light: image(i + 1, "light"), dark: image(i + 1, "dark") } })) });
// Characters that would make elements of themselves if any of them were read as markup.
const RAW = `<b>bold</b> & <img src=x onerror="alert(1)"> 'q'`;

const rows = (table) => [...table.querySelectorAll("tr")].map((row) => [...row.children].map((cell) => cell.textContent));
const numbers = (container) => [...container.querySelectorAll("svg text")].map((text) => text.textContent);
const attribute = (container, selector, name) => [...container.querySelectorAll(selector)].map((el) => Number(el.getAttribute(name)));
const shown = (container) => container.querySelector("img").getAttribute("src");
// What a sketch read a step at a time shows now: its list, its sentence, which step, and whether Back and Next are disabled.
function stepped({ container, getByRole, getByText }) {
  return {
    list: [...container.querySelectorAll("li")].map((item) => item.textContent),
    said: container.querySelector("[aria-live=polite]").textContent,
    step: getByText(/^Step \d+ of \d+$/).textContent,
    ends: ["Back", "Next"].map((name) => getByRole("button", { name }).disabled),
  };
}

describe("a chart", () => {
  it("draws a bar a point, as long as its share of the greatest, with every label and amount in a table", () => {
    const { container, getByRole, getByText, getAllByRole } = draw(chart("bar", [["before", 180], ["after", 120], ["idle", 0]], { title: "p50 latency", unit: "ms" }));

    expect(getByRole("img", { name: "Bar chart: p50 latency" })).toBe(container.querySelector("svg"));
    expect(getByText("p50 latency").tagName).toBe("FIGCAPTION");
    expect(rows(getByRole("table"))).toEqual([["before", "180 ms"], ["after", "120 ms"], ["idle", "0 ms"]]);
    expect(getAllByRole("rowheader").map((label) => label.textContent)).toEqual(["before", "after", "idle"]);
    expect(numbers(container)).toEqual(["180", "120", "0"]);
    const [most, less, none] = attribute(container, "rect", "width");
    expect(less / most).toBeCloseTo(120 / 180);
    // A bar of nothing is a sliver, so its row is not empty.
    expect(none).toBeGreaterThan(0);
    expect(none).toBeLessThan(less / 10);
  });

  it("draws a line through a dot a point, the greatest at the top and a dip's number under its dot", () => {
    const { container, getByRole } = draw(chart("line", [["Mon", 180], ["Tue", 150], ["Wed", 170]]));

    expect(getByRole("img", { name: "Line chart" })).toBe(container.querySelector("svg"));
    expect(container.querySelector("polyline").getAttribute("points").split(" ")).toHaveLength(3);
    const dots = attribute(container, "circle", "cy");
    expect([...dots].sort((one, other) => one - other)).toEqual([dots[0], dots[2], dots[1]]);
    expect(attribute(container, "svg text", "y").map((y, i) => y > dots[i])).toEqual([false, true, false]);
    expect(numbers(container)).toEqual(["180", "150", "170"]);
    expect(rows(getByRole("table"))).toEqual([["Mon", "180"], ["Tue", "150"], ["Wed", "170"]]);
  });

  it("leaves the numbers of a line of more than six points to the table", () => {
    const points = Array.from({ length: 7 }, (_, i) => [`day ${i + 1}`, i * 10]);
    const { container, getByRole } = draw(chart("line", points));

    expect(container.querySelectorAll("circle")).toHaveLength(7);
    expect(numbers(container)).toEqual([]);
    expect(rows(getByRole("table"))).toEqual(points.map(([label, value]) => [label, String(value)]));
  });

  it("draws a slice a share of a pie, its number on the side the slice is on", () => {
    const { container, getByRole } = draw(chart("pie", [["hits", 75], ["misses", 25]], { unit: "%" }));

    expect(getByRole("img", { name: "Pie chart" })).toBe(container.querySelector("svg"));
    expect(container.querySelectorAll("path")).toHaveLength(2);
    expect([...container.querySelectorAll("svg text")].map((text) => [text.textContent, text.getAttribute("text-anchor")])).toEqual([["75", "start"], ["25", "end"]]);
    expect(rows(getByRole("table"))).toEqual([["hits", "75%"], ["misses", "25%"]]);
  });

  it("draws no slice for a share of nothing, and a pie of one share as a whole circle", () => {
    const { container, getByRole } = draw(chart("pie", [["all", 10], ["none", 0]]));

    const slices = container.querySelectorAll("path");
    expect(slices).toHaveLength(1);
    // Two half turns: an arc from a point round to the same point draws nothing.
    expect(slices[0].getAttribute("d").match(/A /g)).toHaveLength(2);
    expect([...container.querySelectorAll("svg text")].map((text) => [text.textContent, text.getAttribute("text-anchor")])).toEqual([["10", "middle"]]);
    expect(rows(getByRole("table"))).toEqual([["all", "10"], ["none", "0"]]);
  });

  it("puts a dot a point on a track from the least to the greatest, its number at the track's end", () => {
    const { container, getByRole } = draw(chart("dot", [["small", 5], ["mid", 6002.5], ["large", 12000]], { unit: "$", title: "Cost" }));

    expect(getByRole("img", { name: "Dot chart: Cost" })).toBe(container.querySelector("svg"));
    const [least, middle, most] = attribute(container, "circle", "cx");
    expect(middle - least).toBeCloseTo(most - middle);
    expect(new Set(attribute(container, "svg text", "x")).size).toBe(1);
    expect(numbers(container)).toEqual(["5", "6,002.5", "12K"]);
    expect(rows(getByRole("table"))).toEqual([["small", "$5"], ["mid", "$6,002.5"], ["large", "$12K"]]);
  });

  it.each([["line", 3], ["dot", 3], ["bar", 0]])("draws a %s chart of equal values with no number that is none", (type, value) => {
    const { container } = draw(chart(type, [["one", value], ["other", value]]));

    expect(container.querySelector("svg").outerHTML).not.toMatch(/NaN|Infinity|undefined/);
    expect(numbers(container)).toEqual([String(value), String(value)]);
    // Equal dots stand in the middle of their track, one under the other.
    if (type === "dot") expect(attribute(container, "circle", "cx")).toEqual(Array(2).fill(Number(container.querySelector("line").getAttribute("x2")) / 2));
  });

  it.each([
    [1234.56, undefined, "1,234.6"], [9999, "", "9,999"], [10000, "req/s", "10K req/s"], [-15000, "ms", "-15K ms"],
    [0.04, "%", "0.04%"], [2500000, "£", "£2.5M"], [7, "€", "€7"], [7, "¥", "¥7"],
  ])("writes the amount %s with the unit %j as %s", (value, unit, said) => {
    const { getByRole } = draw(chart("dot", [["a", value], ["b", 1]], unit === undefined ? {} : { unit }));

    expect(rows(getByRole("table"))[0]).toEqual(["a", said]);
  });

  it.each([["bar", "Bar chart"], ["line", "Line chart"], ["pie", "Pie chart"], ["dot", "Dot chart"]])("names a %s chart with no title by its type alone, and shows no title", (type, name) => {
    const { container, getByRole } = draw(chart(type, [["a", 1], ["b", 2]]));

    expect(getByRole("img", { name })).toBe(container.querySelector("svg"));
    expect(container.querySelector("figcaption")).toBeNull();
  });

  it.each(["area", "constructor", "", undefined])("draws nothing for a chart of the type %j", (type) => {
    const { container } = draw(chart(type, [["a", 1], ["b", 2]], { title: "A title" }));

    expect(container).toBeEmptyDOMElement();
  });
});

describe("a flow and a comparison", () => {
  it("lists a flow's steps in their order under its title", () => {
    const { getByText, getAllByRole, getByRole } = draw({ kind: "flow", title: "A query's path", steps: ["Parse the query", "Look up each word", "Cross the lists"] });

    expect(getByText("A query's path").tagName).toBe("FIGCAPTION");
    expect(getByRole("list").tagName).toBe("OL");
    expect(getAllByRole("listitem").map((item) => item.textContent)).toEqual(["Parse the query", "Look up each word", "Cross the lists"]);
  });

  it("shows a flow's words whole in any script, and no title when it has none", () => {
    const steps = ["x".repeat(200), "ابحث عن كل كلمة", "🚀 發射 👩‍🚀"];
    const { container, getAllByRole } = draw({ kind: "flow", steps });

    expect(getAllByRole("listitem").map((item) => item.textContent)).toEqual(steps);
    expect(container.querySelector("figcaption")).toBeNull();
  });

  it("sets a comparison's columns side by side, a shorter one ending in empty cells", () => {
    const columns = [{ label: "Per query", items: ["Small"] }, { label: "Per user", items: ["Large", "Shared by all users"] }];
    const { getByText, getByRole, getAllByRole } = draw({ kind: "compare", title: "Where to cache", columns });

    expect(getByText("Where to cache").tagName).toBe("FIGCAPTION");
    expect(getAllByRole("columnheader").map((label) => label.textContent)).toEqual(["Per query", "Per user"]);
    expect(rows(getByRole("table"))).toEqual([["Per query", "Per user"], ["Small", "Large"], ["", "Shared by all users"]]);
  });
});

describe("a stack", () => {
  it("is read a stage at a time, the newest call on top, to the last return and back to the first call", async () => {
    const drawn = draw(STACK);
    const { user, getByRole, getByText } = drawn;
    const stages = [
      { list: ["search(a b)"], said: "search(a b) is called.", step: "Step 1 of 4", ends: [true, false] },
      { list: ["lookup(a)", "search(a b)"], said: "lookup(a) is called, and search(a b) waits.", step: "Step 2 of 4", ends: [false, false] },
      // A call that returns nothing says so in fewer words.
      { list: ["lookup(a)", "search(a b)"], said: "lookup(a) returns.", step: "Step 3 of 4", ends: [false, false] },
      { list: ["search(a b)"], said: "search(a b) returns 3 notes.", step: "Step 4 of 4", ends: [false, true] },
    ];

    expect(getByText("Calls of a query").tagName).toBe("FIGCAPTION");
    const read = [stepped(drawn)];
    for (const name of ["Next", "Next", "Next", "Back", "Back", "Back"]) {
      await user.click(getByRole("button", { name }));
      read.push(stepped(drawn));
    }
    expect(read).toEqual([...stages, stages[2], stages[1], stages[0]]);
    // The call that runs now is the marked one, and it is the one on top.
    expect([...drawn.container.querySelectorAll("li")].map((call) => call.className)).toEqual(["rd-now"]);
  });

  it("hands the focus to the button that still steps at each end, so the keys that stepped there step back", async () => {
    const drawn = draw(STACK);
    const { user, getByRole } = drawn;

    getByRole("button", { name: "Next" }).focus();
    await user.keyboard("{Enter}{Enter}");
    expect(getByRole("button", { name: "Next" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(getByRole("button", { name: "Back" })).toHaveFocus();
    await user.keyboard(" ");
    expect(stepped(drawn).step).toBe("Step 3 of 4");
    await user.keyboard("{Enter}{Enter}");
    expect(stepped(drawn).step).toBe("Step 1 of 4");
    expect(getByRole("button", { name: "Next" })).toHaveFocus();
  });

  it("takes no focus from elsewhere when a press that does not focus reaches an end", () => {
    const { getByRole } = draw(STACK);
    const field = document.body.appendChild(document.createElement("input"));
    field.focus();

    // A pointer's press leaves the focus where it was in a browser that does not focus a pressed button.
    for (let stage = 1; stage < 4; stage++) fireEvent.click(getByRole("button", { name: "Next" }));

    expect(getByRole("button", { name: "Next" })).toBeDisabled();
    expect(field).toHaveFocus();
  });

  // bug: a stack shown at a late stage that comes again with fewer calls throws ("Cannot read
  // properties of undefined"), and the page's margin is replaced by "could not be drawn"; it should
  // show its last stage, as a drawing shows its last step.
  it.fails("shows the last stage of a stack that comes again with fewer calls than the stage shown", async () => {
    let change;
    function Held() {
      const [sketch, set] = useState({ kind: "stack", frames: [{ call: "a()" }, { call: "b()" }, { call: "c()" }] });
      change = set;
      return <Sketch sketch={sketch} />;
    }
    const drawn = renderView(Held);
    for (let stage = 1; stage < 6; stage++) await drawn.user.click(drawn.getByRole("button", { name: "Next" }));
    vi.spyOn(console, "error").mockImplementation(() => {});

    act(() => change({ kind: "stack", frames: [{ call: "a()" }, { call: "b()" }] }));

    expect(stepped(drawn)).toEqual({ list: ["a()"], said: "a() returns.", step: "Step 4 of 4", ends: [false, true] });
  });
});

describe("a drawing", () => {
  it("shows its one step as an image named by its caption, with nothing to step through", () => {
    const { container, getByRole, queryByRole, queryByText } = draw(drawing("Each word has a list of notes."));

    expect(getByRole("img", { name: "Each word has a list of notes." })).toHaveAttribute("src", `${BASE}/${image(1, "light")}`);
    expect(container.querySelector("figcaption")).toHaveTextContent("Each word has a list of notes.");
    expect(container.querySelector("figcaption")).toHaveAttribute("aria-live", "polite");
    expect([queryByRole("button"), queryByText(/^Step/)]).toEqual([null, null]);
  });

  it("shows a step with no caption as an image with an empty name and no line under it", () => {
    const { container } = draw(drawing(""));

    expect(container.querySelector("img")).toHaveAttribute("alt", "");
    expect(container.querySelector("figcaption")).toBeNull();
  });

  it("steps through its images with Back and Next, each end disabled and the focus handed on there", async () => {
    const drawn = draw(drawing("Each word has a list of notes.", "Two lists are crossed.", "The shorter list leads."));
    const { user, container, getByRole } = drawn;
    const now = () => [shown(container), container.querySelector("img").alt, stepped(drawn).said, stepped(drawn).step, stepped(drawn).ends];

    expect(now()).toEqual([`${BASE}/${image(1, "light")}`, "Each word has a list of notes.", "Each word has a list of notes.", "Step 1 of 3", [true, false]]);
    await user.click(getByRole("button", { name: "Next" }));
    expect(now()).toEqual([`${BASE}/${image(2, "light")}`, "Two lists are crossed.", "Two lists are crossed.", "Step 2 of 3", [false, false]]);
    await user.click(getByRole("button", { name: "Next" }));
    expect(now()).toEqual([`${BASE}/${image(3, "light")}`, "The shorter list leads.", "The shorter list leads.", "Step 3 of 3", [false, true]]);
    expect(getByRole("button", { name: "Back" })).toHaveFocus();
    await user.keyboard("{Enter}{Enter}");
    expect(now()).toEqual([`${BASE}/${image(1, "light")}`, "Each word has a list of notes.", "Each word has a list of notes.", "Step 1 of 3", [true, false]]);
    expect(getByRole("button", { name: "Next" })).toHaveFocus();
    expect(container.querySelectorAll("img")).toHaveLength(1);
  });

  it.each([
    ["light", undefined, "light"], ["dark", undefined, "dark"], ["light", "dark", "dark"], ["dark", "light", "light"],
    // A theme the page does not know is no choice: the system's stands.
    ["dark", "sepia", "dark"], ["light", "sepia", "light"],
  ])("on a %s system with the page's theme set to %j, asks for the %s image", (system, chosen, theme) => {
    window.happyDOM.settings.device.prefersColorScheme = system;
    if (chosen) document.documentElement.dataset.avTheme = chosen;

    const { container, api } = draw(drawing("One."));

    expect(shown(container)).toBe(`${BASE}/${image(1, theme)}`);
    expect(api.drawingUrl).toHaveBeenLastCalledWith(image(1, theme));
  });

  it("asks for the step's image anew when a theme is chosen for the page, and when the choice is taken back", async () => {
    const { user, container, getByRole } = draw(drawing("One.", "Two."));
    await user.click(getByRole("button", { name: "Next" }));

    document.documentElement.dataset.avTheme = "dark";
    await waitFor(() => expect(shown(container)).toBe(`${BASE}/${image(2, "dark")}`));
    document.documentElement.dataset.avTheme = "light";
    await waitFor(() => expect(shown(container)).toBe(`${BASE}/${image(2, "light")}`));
    window.happyDOM.settings.device.prefersColorScheme = "dark";
    document.documentElement.removeAttribute("data-av-theme");
    await waitFor(() => expect(shown(container)).toBe(`${BASE}/${image(2, "dark")}`));
    // The step and the focus are as they were: only the image's address changed.
    expect(getByRole("img", { name: "Two." })).toBe(container.querySelector("img"));
  });

  it("follows the system's theme as it changes, and no longer once the drawing is gone", () => {
    // A media query here never tells of a change, so one that does stands in for the system's.
    const told = new Set();
    const system = { matches: false, addEventListener: (_, tell) => told.add(tell), removeEventListener: (_, tell) => told.delete(tell) };
    vi.stubGlobal("matchMedia", () => system);
    const { container, unmount } = draw(drawing("One."));
    expect(shown(container)).toBe(`${BASE}/${image(1, "light")}`);

    system.matches = true;
    act(() => told.forEach((tell) => tell()));

    expect(shown(container)).toBe(`${BASE}/${image(1, "dark")}`);
    unmount();
    expect(told.size).toBe(0);
  });

  it("draws nothing of a drawing with no step", () => {
    expect(draw(drawing()).container).toBeEmptyDOMElement();
  });

  // bug: a drawing shown at step 3 that comes again with two steps shows its second image under
  // "Step 3 of 2", and the first press of Back changes only that line; it should say "Step 2 of 2".
  it.fails("says which step it shows when it comes again with fewer steps than the one shown", async () => {
    let change;
    function Held() {
      const [sketch, set] = useState(drawing("One.", "Two.", "Three."));
      change = set;
      return <Sketch sketch={sketch} />;
    }
    const drawn = renderView(Held);
    await drawn.user.click(drawn.getByRole("button", { name: "Next" }));
    await drawn.user.click(drawn.getByRole("button", { name: "Next" }));

    act(() => change(drawing("One.", "Two.")));

    // The image is the last one there is, which is as it should be.
    expect(drawn.getByRole("img", { name: "Two." })).toHaveAttribute("src", `${BASE}/${image(2, "light")}`);
    expect(stepped(drawn).step).toBe("Step 2 of 2");
  });
});

describe("a sketch", () => {
  it.each([{ kind: "map", steps: ["a", "b"] }, { kind: "constructor" }, { kind: "toString" }, { kind: "Chart" }, {}, null, undefined])("draws nothing for %j", (sketch) => {
    expect(draw(sketch).container).toBeEmptyDOMElement();
  });

  // How many times the text is on the page at first, and the picture's name where it has one.
  it.each([
    ["a chart", chart("bar", [[RAW, 1], [RAW, 2]], { title: RAW, unit: RAW }), 5, `Bar chart: ${RAW}`],
    ["a flow", { kind: "flow", title: RAW, steps: [RAW, RAW] }, 3, null],
    ["a comparison", { kind: "compare", title: RAW, columns: [{ label: RAW, items: [RAW] }, { label: RAW, items: [RAW, RAW] }] }, 6, null],
    ["a stack", { kind: "stack", title: RAW, frames: [{ call: RAW, returns: RAW }, { call: RAW, returns: RAW }] }, 3, null],
    ["a drawing", drawing(RAW, RAW), 1, RAW],
  ])("shows markup characters in every string of %s as the text they are", async (_, sketch, places, name) => {
    const { user, container, getByRole, queryByRole } = draw(sketch);
    // Nothing was made of the text: no element it names, and no image but a drawing's own.
    const made = () => [container.querySelector("b, script, [onerror]"), container.querySelectorAll("img[src=x]").length];

    expect(container.textContent.split(RAW)).toHaveLength(places + 1);
    if (name) expect(getByRole("img", { name })).toBeVisible();
    expect(made()).toEqual([null, 0]);
    // Every step of one that is read in steps, the returns of a stack among them.
    while (queryByRole("button", { name: "Next" })?.disabled === false) {
      await user.click(getByRole("button", { name: "Next" }));
      expect(made()).toEqual([null, 0]);
    }
    expect(container.textContent).toContain(RAW);
  });
});
