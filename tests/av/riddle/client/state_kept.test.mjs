// What the page's store takes of what a page kept in storage: the drafts and the bar's target,
// each only when it is one av would take. Storage may hold anything: a text edited by hand, or
// what an older page wrote. The caps are the page's, handed in with the action; the store holds
// none of its own. The rest of the store is in state.test.mjs. Every state and action handed to
// the reducer here is frozen all the way down, so a reducer that wrote into either would throw.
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

const id = (n) => String(n).padStart(24, "0");
const chat = (n, text) => ({ id: id(n), call: "chat", text });
const ask = (n, quote) => ({ id: id(n), call: "ask", text: "why?", quote, lines: "12", prefix: "on ", suffix: "." });
// The page's caps, small enough to write a text at each and one past it.
const LIMITS = { text: 5, requests: 50, args: { riddle: { selection: 8, prefix: 3, suffix: 3 } } };

describe("the drafts a page kept", () => {
  it("are taken up to av's caps, and one over a cap is dropped with nothing said", () => {
    // A text of five characters and a quote of eight are the longest av takes here. An emoji is one character.
    const fitting = [chat(1, "12345"), chat(2, "😀😀😀😀😀"), ask(3, "any list"), ask(4, "😀 a list")];
    const over = [chat(5, "123456"), chat(6, "😀😀😀😀😀!"), ask(7, "any lists"), chat(8, "x".repeat(2_000_000))];
    const next = after({}, { type: "drafts", drafts: [over[0], fitting[0], over[1], fitting[1], fitting[2], over[2], fitting[3], over[3]], limits: LIMITS });

    assert.deepEqual(next.drafts, fitting);
    assert.deepEqual([next.alert, next.status, next.saidAt], ["", "", 0]);
  });

  it("are taken whatever their length when the action names no caps: the store holds none of its own", () => {
    const long = [chat(1, "123456"), ask(2, "any lists")];
    assert.deepEqual(after({}, { type: "drafts", drafts: long }).drafts, long);
  });
});
