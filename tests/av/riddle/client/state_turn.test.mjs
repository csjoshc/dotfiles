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
});
