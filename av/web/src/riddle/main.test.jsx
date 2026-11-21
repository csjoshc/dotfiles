// The entry of a riddle note's page: its first read of the thoughts, the layout and the setup, made
// again for as long as it fails. The read is driven here over a real store and a server that
// answers what the test lines up, on a clock the test moves. The page as a whole, drawn in its
// regions, is the browser tests'.
import { initial, reduce, store as makeStore } from "../../../client/riddle/state.js";
import { reading } from "./main.jsx";
import { thought } from "./testing.jsx";

const SETUP = { values: { goal: "Decide by Friday" }, editable: true, why: "" };
const READ = { ok: true, layout: "riddle", thoughts: [thought()], rev: "r1", setup: SETUP };
const NO_ANSWER = { ok: false, kind: "unanswered" };
const UNANSWERED = "No answer came. Your drafts are kept: send again, and nothing is filed twice.";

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

    expect(store.get()).toMatchObject({ layout: "riddle", thoughts: READ.thoughts, rev: "r1", gen: 1, setup: SETUP, said: "" });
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
    expect(store.get()).toMatchObject({ setup: null, thoughts: [], said: UNANSWERED });
  });

  it("shows the setup and the thoughts of the first read that is answered, and asks no more", async () => {
    const { store, api } = page(NO_ANSWER, { ok: false, kind: "invalid", said: "search.md.riddle.json is not a file av wrote" }, READ);
    reading({ store, api });
    await pass(0);
    expect(store.get()).toMatchObject({ said: UNANSWERED, setup: null });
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

    expect(store.get()).toMatchObject({ thoughts: live, rev: "r7", gen: 1, setup: SETUP, layout: "riddle" });
  });

  it("says once that the thoughts could not be read, and never over thoughts that were", async () => {
    const { store, api } = page();
    const again = reading({ store, api });
    await pass(0);
    const unread = store.get();
    expect(unread).toMatchObject({ said: UNANSWERED, drawn: 1 });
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
