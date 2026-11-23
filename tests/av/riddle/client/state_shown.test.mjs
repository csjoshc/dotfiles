// The two lists of the page's store that live only as long as the page: `shown`, the dismissed
// thoughts still drawn as cards because riddle declined them while the page watched, and `fresh`,
// the thoughts riddle answered outside the window. The rest of the store is in state.test.mjs.
// Every state and action handed to the reducer here is frozen all the way down, so a reducer that
// wrote into either would throw.
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { initial, reduce, store } from "../../../../av/client/riddle/state.js";

const frozen = (value) => {
  if (value !== null && typeof value === "object") {
    Object.values(value).forEach(frozen);
    Object.freeze(value);
  }
  return value;
};
// The state after an action. `state` is given as what differs from the first state.
const after = (state, action) => reduce(frozen({ ...initial(), ...state }), frozen(action));

// The owner's message of a call, as the server sends it: it waits, then riddle declines it.
const asked = (request, more = { waiting: true }) => ({ by: "you", text: "Draw", at: "2026-01-05T09:00:00Z", request, call: "draw", ...more });
const answer = { by: "riddle", text: "Which list?", at: "2026-01-05T09:01:00Z" };
// A thought as the server sends one: it waits while a message of it does.
const thought = (id, messages = [], more = {}) => ({
  id, quote: `passage ${id}`, lines: "9", state: "open", here: true, waiting: messages.some((message) => message.waiting === true), ...more, messages,
});
const waiting = (id) => thought(id, [asked(`r${id}`)]);
// riddle has nothing to add: the message is marked, and the server dismisses the thought at once.
const declined = (id) => thought(id, [asked(`r${id}`, { none: true })], { state: "dismissed" });
const reply = (n, to) => ({ id: String(n).padStart(24, "0"), call: "reply", text: "p99 was 900", thought: to });
const GONE = "The thought you were replying to is gone. Your next message is on the whole note.";

describe("the calls riddle declined while the page watched", () => {
  // Each way thoughts reach the store: a live event, a re-render of the note, the answer to a press.
  const ARRIVALS = {
    "a live event": (thoughts) => ({ type: "thoughts", thoughts, rev: "r2" }),
    "the note drawn again": (thoughts) => ({ type: "doc", thoughts, thoughtsRev: "r2" }),
    "the answer to a request": (thoughts) => ({ type: "pressed", gen: 0, thoughts, rev: "r2" }),
  };

  for (const [name, arrive] of Object.entries(ARRIVALS)) {
    it(`are still shown when ${name} brings them dismissed`, () => {
      const next = after({ thoughts: [waiting(1), waiting(2)], rev: "r1" }, arrive([declined(1), waiting(2)]));

      assert.deepEqual(next.shown, [1]);
      // The server's truth is kept as it came: the thought is dismissed.
      assert.equal(next.thoughts[0].state, "dismissed");
    });
  }

  it("are the ones whose waiting message riddle marked, not one the owner dismissed by a press", () => {
    // A press dismisses the thought and leaves its message waiting.
    const pressed = thought(1, [asked("r1")], { state: "dismissed" });
    assert.deepEqual(after({ thoughts: [waiting(1)] }, { type: "pressed", gen: 0, thoughts: [pressed], rev: "r2", undo: { id: 1 } }).shown, []);
    // Nor one that holds a call declined long ago under the message that waits now.
    const again = [asked("r1", { none: true }), answer, asked("r2")];
    const held = { thoughts: [thought(1, again)] };
    assert.deepEqual(after(held, { type: "thoughts", thoughts: [thought(1, again, { state: "dismissed" })], rev: "r2" }).shown, []);
  });

  it("are never one that was dismissed before the page held it as waiting", () => {
    // The first thoughts of a load: the page watched nothing.
    assert.deepEqual(after({}, { type: "loaded", gen: 0, layout: "riddle", thoughts: [declined(1)], rev: "r1", setup: {} }).shown, []);
    // The owner dismissed it while it waited, and riddle declined it after.
    const dismissed = { thoughts: [thought(1, [asked("r1")], { state: "dismissed" })] };
    assert.deepEqual(after(dismissed, { type: "thoughts", thoughts: [declined(1)], rev: "r2" }).shown, []);
    // An answer that came late replaces no thought, so it shows none either.
    assert.deepEqual(after({ thoughts: [waiting(1)], gen: 2 }, { type: "pressed", gen: 1, thoughts: [declined(1)], rev: "r2" }).shown, []);
  });

  it("stay shown as other thoughts arrive, until one comes back open or is no longer there", () => {
    const held = { thoughts: [declined(1), declined(2), waiting(3)], shown: [1, 2] };
    const more = after(held, { type: "thoughts", thoughts: [declined(1), declined(2), thought(3, [asked("r3", {}), answer])], rev: "r2" });
    assert.deepEqual(more.shown, [1, 2]);
    // The owner replied to the first, which opened it again on the server; the second left the file.
    const reopened = thought(1, [asked("r1", { none: true }), asked("r9")]);
    assert.deepEqual(reduce(more, frozen({ type: "thoughts", thoughts: [reopened], rev: "r3" })).shown, []);
  });

  it("are shown no more after unshow, which takes that one alone", () => {
    const state = frozen({ ...initial(), thoughts: [declined(1), declined(2)], shown: [1, 2] });
    const next = reduce(state, { type: "unshow", id: 1 });

    assert.deepEqual(next.shown, [2]);
    assert.equal(next.thoughts, state.thoughts);
    // One that is not shown changes nothing: the state is the one given, and no listener is told.
    assert.equal(reduce(state, { type: "unshow", id: 7 }), state);
  });

  it("count as there for what the bar is on and for a reply that waits, until they are shown no more", () => {
    const target = { kind: "thought", id: 1 };
    const held = { thoughts: [waiting(1)], target, drafts: [reply(1, 1)], status: "Sent 1." };
    const shown = after(held, { type: "thoughts", thoughts: [declined(1)], rev: "r2" });
    assert.deepEqual([shown.target, shown.drafts, shown.status], [target, [reply(1, 1)], "Sent 1."]);
    // A reply made now, or one read back from storage, can still go.
    const drafted = reduce(shown, frozen({ type: "draft", draft: reply(2, 1), limit: 50 }));
    assert.deepEqual(drafted.drafts, [reply(1, 1), reply(2, 1)]);
    assert.deepEqual(reduce(shown, frozen({ type: "drafts", drafts: [reply(3, 1)], target })).drafts, [reply(3, 1)]);

    // Put away, it is dismissed and nothing more: the bar falls back and says so, and the replies do not go.
    const hidden = reduce(drafted, frozen({ type: "unshow", id: 1 }));
    assert.deepEqual([hidden.target, hidden.status], [{ kind: "note" }, GONE]);
    assert.deepEqual(hidden.drafts, [{ ...reply(1, 1), gone: true }, { ...reply(2, 1), gone: true }]);
  });

  it("are kept in the page alone: the same thought at the next load is dismissed and nothing more", () => {
    const target = { kind: "thought", id: 1 };
    const kept = after({}, { type: "drafts", drafts: [reply(1, 1)], target });
    const loaded = reduce(kept, frozen({ type: "loaded", gen: 0, layout: "riddle", thoughts: [declined(1)], rev: "r1", setup: {} }));

    assert.deepEqual([loaded.shown, loaded.target, loaded.status], [[], { kind: "note" }, GONE]);
    assert.deepEqual(loaded.drafts, [{ ...reply(1, 1), gone: true }]);
  });

  it("tell a listener once, with a list that is new and the one before as it was", () => {
    const first = frozen({ ...initial(), thoughts: [waiting(1)], rev: "r1" });
    const page = store(reduce, first);
    const told = [];
    page.listen((state, before) => told.push([state.shown, before.shown]));

    page.send(frozen({ type: "thoughts", thoughts: [declined(1)], rev: "r2" }));

    assert.deepEqual(told, [[[1], []]]);
    assert.deepEqual(first.shown, []);
  });
});

describe("the thoughts riddle answered outside the window", () => {
  const HELD = { thoughts: [thought(1), thought(2), thought(3)] };

  it("are listed once each, in the order they came", () => {
    const first = after(HELD, { type: "fresh", id: 2 });
    const second = reduce(first, frozen({ type: "fresh", id: 1 }));

    assert.deepEqual([first.fresh, second.fresh], [[2], [2, 1]]);
    // Said again of one that is listed, the state is the one given.
    assert.equal(reduce(second, frozen({ type: "fresh", id: 2 })), second);
  });

  it("are only thoughts that have a card: one the page holds, not dismissed unless it is still shown", () => {
    const pressed = thought(4, [], { state: "dismissed" });
    const state = frozen({ ...initial(), thoughts: [thought(1), pressed, declined(5)], shown: [5] });

    assert.equal(reduce(state, { type: "fresh", id: 9 }), state);
    assert.equal(reduce(state, { type: "fresh", id: 4 }), state);
    assert.deepEqual(reduce(state, { type: "fresh", id: 5 }).fresh, [5]);
  });

  it("leave the list when the owner has seen them", () => {
    const state = frozen({ ...initial(), ...HELD, fresh: [2, 1] });

    assert.deepEqual(reduce(state, { type: "seen", id: 2 }).fresh, [1]);
    assert.equal(reduce(state, { type: "seen", id: 3 }), state);
  });

  it("leave the list when thoughts arrive without them, or with them dismissed", () => {
    const held = { thoughts: [thought(1), waiting(2), thought(3), waiting(4)], fresh: [1, 2, 3, 4] };
    // The first left the file, the owner dismissed the second by a press, riddle declined the fourth.
    const pressed = thought(2, [asked("r2")], { state: "dismissed" });
    const next = after(held, { type: "thoughts", thoughts: [pressed, thought(3), declined(4)], rev: "r2" });

    assert.deepEqual([next.fresh, next.shown], [[3, 4], [4]]);
    // The declined one is fresh while its card stays, and no longer once the card is put away.
    assert.deepEqual(reduce(next, frozen({ type: "unshow", id: 4 })).fresh, [3]);
  });
});
