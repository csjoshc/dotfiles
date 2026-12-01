// The entry of a riddle note's page: its first read of the thoughts, the layout and the setup, made
// again for as long as it fails. The read is driven here over a real store and a server that
// answers what the test lines up, on a clock the test moves. The page as a whole, drawn in its
// regions, is the browser tests'.
import { cleanup, render } from "@testing-library/react";

import { initial, reduce, store as makeStore } from "../../../client/riddle/state.js";
import { hearing, reading } from "./main.jsx";
import { thought } from "./testing.jsx";
import { Whole } from "./Whole.jsx";

const SETUP = { values: { goal: "Decide by Friday" }, editable: true, why: "" };
const READ = { ok: true, layout: "riddle", thoughts: [thought()], rev: "r1", setup: SETUP };
const NO_ANSWER = { ok: false, kind: "unanswered" };
const UNREAD = "No answer came. This note's thoughts could not be read: the page tries again, or reload it.";

// A page whose server answers each read with the next of `answers`, and with no answer once they
// are used up. An answer that is a promise comes when the test resolves it.
function page(...answers) {
  const thoughts = vi.fn(async () => answers.shift() ?? NO_ANSWER);
  return { store: makeStore(reduce, initial()), api: { thoughts } };
}

// The clock moved on by so many milliseconds, with every answer that came meanwhile taken.
const pass = (wait) => vi.advanceTimersByTimeAsync(wait);

describe("the page's first read", () => {
  beforeEach(() => vi.useFakeTimers());

  it("is made once when it is answered, whatever comes after", async () => {
    const { store, api } = page(READ);
    const again = reading({ store, api });
    await pass(0);

    expect(store.get()).toMatchObject({ thoughts: READ.thoughts, rev: "r1", gen: 1, setup: SETUP, said: "" });
    await pass(60000);
    again();
    await pass(60000);
    expect(api.thoughts).toHaveBeenCalledTimes(1);
  });

  it("is made again 1, 3 and 9 seconds after it failed, and then no more until a live event", async () => {
    const { store, api } = page();
    const again = reading({ store, api });
    const asked = [];
    for (const wait of [0, 999, 1, 2999, 1, 8999, 1, 600000]) {
      await pass(wait);
      asked.push(api.thoughts.mock.calls.length);
    }

    expect(asked).toEqual([1, 1, 2, 2, 3, 3, 4, 4]);
    again();
    await pass(0);
    expect(api.thoughts).toHaveBeenCalledTimes(5);
    expect(store.get()).toMatchObject({ setup: null, thoughts: [], said: UNREAD });
  });

  it("shows the setup and the thoughts of the first read that is answered, and asks no more", async () => {
    const { store, api } = page(NO_ANSWER, { ok: false, kind: "invalid", said: "search.md.riddle.json is not a file av wrote" }, READ);
    reading({ store, api });
    await pass(0);
    expect(store.get()).toMatchObject({ said: UNREAD, setup: null });
    await pass(1000);
    // Why it failed this time is another sentence, and the newer one is said.
    expect(store.get()).toMatchObject({ said: "search.md.riddle.json is not a file av wrote", setup: null });
    await pass(3000);

    expect(store.get()).toMatchObject({ said: "", setup: SETUP, thoughts: READ.thoughts, rev: "r1" });
    await pass(600000);
    expect(api.thoughts).toHaveBeenCalledTimes(3);
  });

  it("is made again at once at a live event, from the count of arrivals that event left", async () => {
    const { store, api } = page(NO_ANSWER, READ);
    const again = reading({ store, api });
    await pass(0);
    // As the page does: the store hears the event first, then the read is asked for.
    const live = [thought({ id: 7 })];
    store.send({ type: "thoughts", thoughts: live, rev: "r7" });
    again();
    await pass(0);

    expect(api.thoughts).toHaveBeenCalledTimes(2);
    // The read was handled after the event, so its thoughts are the newer ones.
    expect(store.get()).toMatchObject({ thoughts: READ.thoughts, rev: "r1", gen: 2, setup: SETUP });
  });

  it("replaces no thought that arrived while it was under way, and still brings the setup", async () => {
    let come;
    const { store, api } = page(new Promise((resolve) => (come = resolve)));
    reading({ store, api });
    const live = [thought({ id: 7 })];
    store.send({ type: "thoughts", thoughts: live, rev: "r7" });
    come(READ);
    await pass(0);

    expect(store.get()).toMatchObject({ thoughts: live, rev: "r7", gen: 1, setup: SETUP });
  });

  it("says once that the thoughts could not be read, and never over thoughts that were", async () => {
    const { store, api } = page();
    const again = reading({ store, api });
    await pass(0);
    const unread = store.get();
    // The note was not drawn again: a menu open on its words stays, and nothing is measured anew.
    expect(unread).toMatchObject({ said: UNREAD, drawn: 0 });
    await pass(1000);
    // The same sentence again is nothing new: no view is told.
    expect(api.thoughts).toHaveBeenCalledTimes(2);
    expect(store.get()).toBe(unread);

    const live = [thought({ id: 7 })];
    store.send({ type: "thoughts", thoughts: live, rev: "r7" });
    again();
    await pass(0);
    expect(api.thoughts).toHaveBeenCalledTimes(3);
    expect(store.get()).toMatchObject({ thoughts: live, said: "", setup: null });
  });

  it("is made again as soon as it fails when a live event came while it was under way", async () => {
    let come;
    const { store, api } = page(new Promise((resolve) => (come = resolve)), READ);
    const again = reading({ store, api });
    again();
    await pass(0);
    expect(api.thoughts).toHaveBeenCalledTimes(1);
    come(NO_ANSWER);
    await pass(0);

    expect(api.thoughts).toHaveBeenCalledTimes(2);
    expect(store.get()).toMatchObject({ setup: SETUP, said: "" });
  });
});

// What the store reads of every thought with no check of its own is checked where thoughts come in.
// These are not lists of thoughts that each hold a list of messages.
const UNFIT = [undefined, "none", [null], [{ id: 1 }], [thought(), { id: 2, messages: [null] }]];

describe("thoughts the store cannot take", () => {
  beforeEach(() => vi.useFakeTimers());

  // The page as it listens: `hear` is an event of the shell's, on a stand-in for the document.
  function listening(...answers) {
    const { store, api } = page(...answers);
    const shell = new EventTarget();
    hearing({ store, api }, shell);
    return { store, api, hear: (name, detail) => shell.dispatchEvent(new CustomEvent(name, { detail })) };
  }

  it("in the answer to the first read: the page says it could not read them, and reads again", async () => {
    // The page's own requests are checked before they answer (api.js); this is a throw of the store whatever let it through.
    const { store, api } = page({ ok: true, layout: "riddle", rev: "r1", setup: SETUP }, READ);
    reading({ store, api });
    await pass(0);
    expect(store.get()).toMatchObject({ said: UNREAD, thoughts: [], setup: null });

    await pass(1000);
    expect(api.thoughts).toHaveBeenCalledTimes(2);
    expect(store.get()).toMatchObject({ said: "", thoughts: READ.thoughts, setup: SETUP });
  });

  it.each(UNFIT.map((unfit) => [unfit]))("in a live event (%j): the thoughts shown stay, and the page reads the note's again", async (unfit) => {
    const now = { ...READ, thoughts: [thought({ id: 7 })], rev: "r7" };
    const { store, api, hear } = listening(READ, now);
    await pass(0);
    const before = store.get();

    hear("av:thoughts", { thoughts: unfit, rev: "r9" });
    expect(store.get()).toBe(before);
    await pass(0);
    expect(api.thoughts).toHaveBeenCalledTimes(2);
    expect(store.get()).toMatchObject({ thoughts: now.thoughts, rev: "r7" });

    // A later event whose thoughts are a list is taken as ever, and asks for no read.
    hear("av:thoughts", { thoughts: READ.thoughts, rev: "r1" });
    await pass(60000);
    expect(store.get()).toMatchObject({ thoughts: READ.thoughts, rev: "r1" });
    expect(api.thoughts).toHaveBeenCalledTimes(2);
  });

  it("in an event that carries nothing at all: nothing changes, and the page reads again", async () => {
    const { store, api, hear } = listening(READ, READ);
    await pass(0);
    const before = store.get();

    hear("av:thoughts", null);
    await pass(0);
    expect(store.get()).toBe(before);
    expect(api.thoughts).toHaveBeenCalledTimes(2);
  });

  it("in a re-render of the note: the views are told the text was drawn again, the thoughts stay, and the page reads again", async () => {
    const now = { ...READ, thoughts: [thought({ id: 7 })], rev: "r7" };
    const { store, api, hear } = listening(READ, now);
    await pass(0);

    hear("av:doc", { html: "<p>new</p>", layout: "riddle", thoughts: [{ id: 2 }], thoughtsRev: "r9" });
    expect(store.get()).toMatchObject({ drawn: 1, thoughts: READ.thoughts, rev: "r1" });
    await pass(0);
    expect(api.thoughts).toHaveBeenCalledTimes(2);
    expect(store.get()).toMatchObject({ drawn: 1, thoughts: now.thoughts, rev: "r7" });
  });

  it("in an event that comes while a read is under way: the read's answer is taken, and the page reads once more", async () => {
    let come;
    const now = { ...READ, thoughts: [thought({ id: 7 })], rev: "r7" };
    const { store, api, hear } = listening(new Promise((resolve) => (come = resolve)), now);

    hear("av:thoughts", { thoughts: [{ id: 2 }], rev: "r9" });
    come(READ);
    await pass(0);
    expect(api.thoughts).toHaveBeenCalledTimes(2);
    expect(store.get()).toMatchObject({ thoughts: now.thoughts, rev: "r7", setup: SETUP });
    await pass(60000);
    expect(api.thoughts).toHaveBeenCalledTimes(2);
  });

  it("takes the events it can as before: thoughts, a re-render with thoughts, with none and with why they could not be read, and who answers", async () => {
    const { store, api, hear } = listening(READ);
    await pass(0);

    hear("av:thoughts", { thoughts: [thought({ id: 7 })], rev: "r7" });
    expect(store.get()).toMatchObject({ thoughts: [{ id: 7 }], rev: "r7", gen: 2 });
    hear("av:doc", { thoughts: [thought({ id: 8 })], thoughtsRev: "r8" });
    expect(store.get()).toMatchObject({ thoughts: [{ id: 8 }], rev: "r8", gen: 3, drawn: 1 });
    hear("av:doc", { thoughts: null, said: "plan.md.riddle.json is not a file av wrote" });
    expect(store.get()).toMatchObject({ thoughts: [{ id: 8 }], said: "plan.md.riddle.json is not a file av wrote", gen: 3, drawn: 2 });
    hear("av:doc", { html: "<p>plain</p>" });
    expect(store.get()).toMatchObject({ thoughts: [{ id: 8 }], gen: 3, drawn: 3 });
    hear("av:thread", { agentConnected: true });
    expect(store.get()).toMatchObject({ agentConnected: true });
    await pass(60000);
    expect(api.thoughts).toHaveBeenCalledTimes(1);
  });
});

describe("Whole error boundary", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  function Broken({ boom }) {
    if (boom) throw new Error("boom");
    return <p>ok</p>;
  }

  it("shows the default reload alert when rendered without instead, and recovers when of changes", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});

    const view = render(<Whole><Broken boom /></Whole>);
    expect(view.getByRole("alert").textContent).toBe("This part of the page could not be drawn. Reload the page.");
    view.unmount();

    const card = render(<Whole of="bad" instead={<p role="alert">fallback</p>}><Broken boom /></Whole>);
    expect(card.getByRole("alert").textContent).toBe("fallback");
    card.rerender(<Whole of="good" instead={<p role="alert">fallback</p>}><Broken boom={false} /></Whole>);
    expect(card.getByText("ok")).toBeTruthy();
  });
});
