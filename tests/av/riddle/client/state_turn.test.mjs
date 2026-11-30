// A Send of a turn that is full, in the page's store: the turn goes without the text typed, which
// stays in the field. Where the bar points then, and what the page says of it once the turn is
// sent. The rest of the store is in state.test.mjs. Every state and action handed to the reducer
// here is frozen all the way down, so a reducer that wrote into either would throw.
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
// The state after an action. `state` is given as what differs from the first state.
const after = (state, action) => reduce(frozen({ ...initial(), ...state }), frozen(action));

const thought = (id, more = {}) => ({
  id, quote: `passage ${id}`, lines: "9", state: "open", messages: [], here: true, waiting: false, ...more,
});
const id = (n) => String(n).padStart(24, "0");
const chat = (n) => ({ id: id(n), call: "chat", text: "read it all" });
const NOTE = { kind: "note" };
const PASSAGE = { kind: "passage", quote: "any list", prefix: "works on ", suffix: ".", lines: "12" };
// What a draft is refused with when the turn holds as many as av takes: two, in these tests.
const FULL = "This turn is full: it holds 2 drafts. Send them or remove one, then add this one.";
const LEFT = "The text in the field was left out: add it now.";
// A turn of two drafts, as full as the limit makes it, and a third that found no room.
const full = () => after({ drafts: [chat(1), chat(2)] }, { type: "draft", draft: chat(3), limit: 2 });
// The answer to that turn: filed. `left` says its Send went without the text typed.
const sent = (more = {}) => ({ type: "sent", gen: 0, thoughts: [], rev: "", ids: [id(1), id(2)], agentConnected: true, ...more });

describe("a Send of a turn that is full", () => {
  it("leaves the bar on what the text left in the field was typed on", () => {
    for (const target of [PASSAGE, { kind: "thought", id: 3 }]) {
      const going = after({ thoughts: [thought(3)], drafts: [chat(1), chat(2)], target }, { type: "sending", left: true });
      assert.deepEqual([going.sending, going.target], [true, target], target.kind);
      // The answer leaves it there too: the text is still to be added on it.
      const sent = after(going, { type: "sent", gen: 0, thoughts: [thought(3)], rev: "r2", ids: [id(1), id(2)], agentConnected: true });
      assert.deepEqual([sent.drafts, sent.target], [[], target], target.kind);
    }
    // A Send that took the text typed puts the bar back on the whole note.
    assert.deepEqual(after({ drafts: [chat(1)], target: PASSAGE }, { type: "sending", left: false }).target, NOTE);
    assert.deepEqual(after({ drafts: [chat(1)], target: PASSAGE }, { type: "sending" }).target, NOTE);
  });

  it("says while it is under way that it is full, and once it is sent that the text in the field was left out", () => {
    const going = after(full(), { type: "sending", left: true });
    assert.deepEqual([going.alert, going.sending, going.drafts.length], [FULL, true, 2]);
    // Sent, the turn holds no draft: that it is full would be false. What is true is said with what was sent.
    const filed = after(going, sent({ left: true }));
    assert.deepEqual([filed.drafts, filed.alert, filed.status], [[], "", `Sent 2. riddle answers at its next turn. ${LEFT}`]);
    const held = after(going, sent({ left: true, agentConnected: false }));
    assert.deepEqual([held.alert, held.status], ["", `Filed 2. No agent has this note open; it is answered when one does. ${LEFT}`]);
    // An answer whose thoughts come late says so all the same.
    const late = after({ ...going, gen: 4 }, sent({ left: true }));
    assert.deepEqual([late.drafts, late.alert, late.status], [[], "", `Sent 2. riddle answers at its next turn. ${LEFT}`]);
  });

  it("says only what was sent when its Send took the text typed", () => {
    const going = after({ drafts: [chat(1), chat(2)] }, { type: "sending", left: false });
    for (const answer of [sent({ left: false }), sent()]) {
      const filed = after(going, answer);
      assert.deepEqual([filed.alert, filed.status], ["", "Sent 2. riddle answers at its next turn."]);
    }
  });

  it("takes back, once it is sent, that it was full for a draft made while it was under way", () => {
    const going = after({ drafts: [chat(1), chat(2)] }, { type: "sending", left: false });
    const refused = after(going, { type: "draft", draft: chat(3), limit: 2 });
    assert.equal(refused.alert, FULL);
    // That draft came from elsewhere than this Send's field: nothing is said of a text left out.
    const filed = after(refused, sent({ left: false }));
    assert.deepEqual([filed.drafts, filed.alert, filed.status], [[], "", "Sent 2. riddle answers at its next turn."]);
  });
});
