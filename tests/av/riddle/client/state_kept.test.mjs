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

  it("are held to what a kept target is: a passage's lines are lines, and the words around it are within av's caps", () => {
    const fitting = [ask(1, "any list"), { ...ask(2, "any list"), prefix: "", suffix: "", lines: "" }, { ...ask(3, "any list"), lines: "12-14" }];
    const over = [{ ...ask(4, "any list"), prefix: "one " }, { ...ask(5, "any list"), suffix: " ok." }, { ...ask(6, "any list"), lines: "twelve" }];
    const next = after({}, { type: "drafts", drafts: [...over, ...fitting], limits: LIMITS });

    assert.deepEqual(next.drafts, fitting);
    assert.deepEqual(after({}, { type: "drafts", drafts: [over[2]] }).drafts, []);
  });

  it("are taken whatever their length when the action names no caps: the store holds none of its own", () => {
    const long = [chat(1, "123456"), ask(2, "any lists")];
    assert.deepEqual(after({}, { type: "drafts", drafts: long }).drafts, long);
  });
});

describe("the target a page kept", () => {
  const PASSAGE = { kind: "passage", quote: "any list", prefix: "on ", suffix: " ok", lines: "12" };
  // The bar is on a thought, so a target that is taken shows as a change and one that is not as none.
  const ON = { kind: "thought", id: 9 };
  const restored = (target, limits) => after({ target: ON }, { type: "drafts", drafts: [], target, limits }).target;

  it("is a passage whose quote and the words around it are within av's caps", () => {
    // Each at its cap: eight characters of quote, three before and three after. An emoji is one character.
    for (const passage of [PASSAGE, { ...PASSAGE, quote: "😀 a list" }, { ...PASSAGE, prefix: "😀n " }, { ...PASSAGE, prefix: "", suffix: "" }]) {
      assert.deepEqual(restored(passage, LIMITS), passage, JSON.stringify(passage));
    }
    const over = { quote: "any lists", prefix: "one ", suffix: " ok." };
    for (const [part, text] of Object.entries(over)) {
      assert.deepEqual(restored({ ...PASSAGE, [part]: text }, LIMITS), ON, part);
      // One of two megabytes is refused as one of a character too many is.
      assert.deepEqual(restored({ ...PASSAGE, [part]: "x".repeat(2_000_000) }, LIMITS), ON, part);
    }
  });

  it("is a passage whose lines are none, one line or a run of them, as av names lines", () => {
    for (const lines of ["", "7", "12-14", "123456789-123456789"]) {
      assert.deepEqual(restored({ ...PASSAGE, lines }), { ...PASSAGE, lines }, lines);
    }
    // Whatever else storage held there is no lines of a note, with the page's caps or with none.
    for (const lines of ["12-", "-14", "1-2-3", " 12", "12\n", "twelve", "１２", "1234567890", "x".repeat(2_000_000)]) {
      assert.deepEqual(restored({ ...PASSAGE, lines }), ON, lines.slice(0, 20));
      assert.deepEqual(restored({ ...PASSAGE, lines }, LIMITS), ON, lines.slice(0, 20));
    }
  });

  it("is a thought whose id is a positive whole number", () => {
    for (const id of [1, 3, 2 ** 40]) assert.deepEqual(restored({ kind: "thought", id }), { kind: "thought", id }, String(id));
    for (const id of [0, -7, -0, 1.5, 2 ** 60, NaN, Infinity, "3", null]) assert.deepEqual(restored({ kind: "thought", id }), ON, String(id));
  });

  it("is held to no cap of length when the action names none: the store holds none of its own", () => {
    const long = { ...PASSAGE, quote: "any lists", prefix: "one ", suffix: " ok." };
    assert.deepEqual(restored(long), long);
  });

  it("is the other tab's when a shared page wrote it: none becomes the whole note, and a draft is taken as it was", () => {
    // A tab on the whole note wrote no target: this page goes back to the note too, where the
    // load-time action would have kept what it was on.
    const onThought = after({ target: ON }, { type: "drafts", exact: true, drafts: [], target: null, limits: LIMITS });
    assert.deepEqual(onThought.target, { kind: "note" });
    assert.deepEqual(onThought.drafts, []);
    // What the other tab kept is taken up to the caps, as any kept draft is.
    const shared = after({ target: ON }, { type: "drafts", exact: true, drafts: [chat(1, "12345"), chat(2, "123456")], target: PASSAGE, limits: LIMITS });
    assert.deepEqual(shared.drafts, [chat(1, "12345")]);
    assert.deepEqual(shared.target, PASSAGE);
  });
});
