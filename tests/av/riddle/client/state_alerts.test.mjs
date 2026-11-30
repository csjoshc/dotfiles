// What went wrong, in the page's store: an alert stays while what it is of still stands, goes when
// that went right after all, and takes no alert of another kind with it. Each case here is driven
// by the actions the page sends and reads the sentence the bar shows. The rest of the store is in
// state.test.mjs. Every state and action handed to the reducer is frozen all the way down, so a
// reducer that wrote into either would throw.
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { initial, reduce } from "../../../../av/client/riddle/state.js";

const frozen = (value) => {
  if (value !== null && typeof value === "object") {
    Object.values(value).forEach(frozen);
    Object.freeze(value);
  }
  return value;
};
// The state after each of `actions` in turn. `state` is given as what differs from the first state.
const after = (state, ...actions) => actions.reduce((held, action) => reduce(frozen(held), frozen(action)), { ...initial(), ...state });

const id = (n) => String(n).padStart(24, "0");
const chat = (n) => ({ id: id(n), call: "chat", text: `message ${n}` });
const reply = (n, to) => ({ id: id(n), call: "reply", text: `reply ${n}`, thought: to });
// A thought as the server sends one, holding the message each of `drafts` became once filed: it is
// under the draft's id.
const thought = (number, drafts = [], more = {}) => ({
  id: number, quote: `passage ${number}`, lines: "9", state: "open", here: true, waiting: false, ...more,
  messages: drafts.map((draft) => ({ by: "you", text: draft.text, request: draft.id, call: draft.call })),
});

const UNANSWERED = "No answer came. Your drafts are kept: send again, and nothing is filed twice.";
const REFUSED = "thought 3 takes no reply";
const PRESS = "the thoughts changed since the page read them";
const FULL = "This turn is full: it holds 2 drafts. Send them or remove one, then add this one.";

// The actions of a Send of `drafts` that got no answer, and of one the server refused.
const lost = (...drafts) => [{ type: "sending" }, { type: "unanswered", ids: drafts.map((draft) => draft.id) }];
const refused = (...drafts) => [{ type: "sending" }, { type: "refused", said: REFUSED, ids: drafts.map((draft) => draft.id) }];
const arrive = (thoughts, rev) => ({ type: "thoughts", thoughts, rev });
const worked = (state, thoughts) => ({ type: "pressed", gen: state.gen, thoughts, rev: "pressed", undo: null });

describe("what a Send was answered with", () => {
  it("stays while a draft of that turn still waits, though another draft of it is filed", () => {
    // The first turn lost its answer and was filed all the same. Its draft went again with a reply,
    // and that turn was refused over the reply.
    const held = after({ thoughts: [thought(3)], rev: "r1", drafts: [chat(1)] }, ...lost(chat(1)), { type: "draft", draft: reply(2, 3), limit: 50 }, ...refused(chat(1), reply(2, 3)));
    assert.deepEqual([held.drafts, held.alert], [[chat(1), reply(2, 3)], REFUSED]);
    // Thoughts arrive that hold the first draft as filed. The reply still waits, and so does the word about it.
    const heard = after(held, arrive([thought(1, [chat(1)]), thought(3)], "r2"));
    assert.deepEqual([heard.drafts, heard.alert], [[reply(2, 3)], REFUSED]);
    // Once the reply is filed too, or removed, no draft of the turn waits and the alert goes.
    const filed = after(heard, arrive([thought(1, [chat(1)]), thought(3, [reply(2, 3)])], "r3"));
    assert.deepEqual([filed.drafts, filed.alert], [[], ""]);
    assert.equal(after(heard, { type: "undraft", id: id(2) }).alert, "");
  });

  it("goes once every draft of that turn was removed by hand, and not before", () => {
    const held = after({ drafts: [chat(1), chat(2)] }, ...lost(chat(1), chat(2)));
    assert.equal(held.alert, UNANSWERED);
    const one = after(held, { type: "undraft", id: id(1) });
    assert.deepEqual([one.drafts, one.alert], [[chat(2)], UNANSWERED]);
    const none = after(one, { type: "undraft", id: id(2) });
    assert.deepEqual([none.drafts, none.alert], [[], ""]);
    // A draft made since is of no turn that failed: with only that one left, nothing is to be sent again.
    const other = after(held, { type: "draft", draft: chat(3), limit: 50 }, { type: "undraft", id: id(1) }, { type: "undraft", id: id(2) });
    assert.deepEqual([other.drafts, other.alert], [[chat(3)], ""]);
  });

  it("is not said of a turn none of whose drafts waits when the answer comes", () => {
    // Removed by hand while the turn was under way: there is nothing to send again.
    for (const answer of [lost(chat(1))[1], refused(chat(1))[1]]) {
      const held = after({ drafts: [chat(1)] }, { type: "sending" }, { type: "undraft", id: id(1) }, answer);
      assert.deepEqual([held.sending, held.alert], [false, ""], answer.type);
    }
  });

  it("shows again once a press that was refused over it works", () => {
    const held = after({ thoughts: [thought(1)], rev: "r1", drafts: [chat(1)] }, ...lost(chat(1)));
    const over = after(held, { type: "press-refused", said: PRESS });
    // The newest is the one the bar shows.
    assert.equal(over.alert, PRESS);
    const pressed = after(over, worked(over, [thought(1, [], { state: "resolved" })]));
    // The press went right. The turn did not: its draft still waits, and the page says so again.
    assert.deepEqual([pressed.thoughts[0].state, pressed.drafts, pressed.alert], ["resolved", [chat(1)], UNANSWERED]);
    // Had the draft been filed meanwhile, there would be nothing left to say.
    const filed = after(over, arrive([thought(1, [chat(1)])], "r2"));
    assert.deepEqual([filed.drafts, filed.alert], [[], PRESS]);
    assert.equal(after(filed, worked(filed, [thought(1, [chat(1)], { state: "resolved" })])).alert, "");
  });
});

describe("that a turn is full", () => {
  const full = () => after({ drafts: [chat(1), chat(2)] }, { type: "draft", draft: chat(3), limit: 2 });

  it("is taken back once a draft is removed, and stays when none was", () => {
    assert.equal(full().alert, FULL);
    const roomy = after(full(), { type: "undraft", id: id(1) });
    assert.deepEqual([roomy.drafts, roomy.alert], [[chat(2)], ""]);
    // An id the turn does not hold removes nothing: the turn is as full as it was.
    const held = frozen(full());
    assert.equal(reduce(held, frozen({ type: "undraft", id: id(9) })), held);
  });

  it("is taken back once thoughts arrive that hold one of its drafts as filed", () => {
    const heard = after(full(), arrive([thought(1, [chat(2)])], "r2"));
    assert.deepEqual([heard.drafts, heard.alert], [[chat(1)], ""]);
    // Thoughts that hold none of them leave the turn full.
    assert.equal(after(full(), arrive([thought(1)], "r2")).alert, FULL);
  });

  it("shows again under what a refused press said, and gives way again to what a turn was answered with", () => {
    const over = after(full(), { type: "press-refused", said: PRESS });
    assert.equal(over.alert, PRESS);
    assert.equal(after(over, worked(over, [])).alert, FULL);
    // A turn that got no answer, then a draft that finds no room: a draft removed leaves the turn's alert.
    const both = after({ drafts: [chat(1), chat(2)] }, ...lost(chat(1), chat(2)), { type: "draft", draft: chat(3), limit: 2 });
    assert.equal(both.alert, FULL);
    const roomy = after(both, { type: "undraft", id: id(2) });
    assert.deepEqual([roomy.drafts, roomy.alert], [[chat(1)], UNANSWERED]);
  });
});

describe("the alerts together", () => {
  it("all go at the next Send, but the one that Send itself raised for its full turn", () => {
    const held = after({ thoughts: [thought(1)], drafts: [chat(1), chat(2)] }, ...lost(chat(1), chat(2)), { type: "press-refused", said: PRESS });
    const going = after(held, { type: "sending" });
    assert.deepEqual([going.sending, going.alert], [true, ""]);
    // Nothing comes back from under it either.
    assert.equal(after(going, worked(going, [thought(1)])).alert, "");
    // A Send whose turn is full says so, and that alone is left of what stood.
    const left = after(held, { type: "draft", draft: chat(3), limit: 2 }, { type: "sending", left: true });
    assert.equal(left.alert, FULL);
    assert.equal(after(left, worked(left, [thought(1)])).alert, FULL);
  });

  it("hold one of a kind: the second refusal of a press replaces the first, and one press that works answers both", () => {
    const twice = after({ thoughts: [thought(1)] }, { type: "press-refused", said: PRESS }, { type: "press-refused", said: "search.md is not there" });
    assert.equal(twice.alert, "search.md is not there");
    assert.equal(after(twice, worked(twice, [thought(1)])).alert, "");
  });

  it("take a press's alert back when it is said again with no sentence, and show the one under it", () => {
    const held = after({ drafts: [chat(1)] }, ...lost(chat(1)), { type: "press-refused", said: PRESS }, { type: "press-refused", said: "" });
    assert.equal(held.alert, UNANSWERED);
    assert.equal(after({}, { type: "press-refused", said: PRESS }, { type: "press-refused", said: "" }).alert, "");
  });
});
