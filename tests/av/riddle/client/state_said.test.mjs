// What the page's store says in the bar's status line: each sentence is counted as it is said, so
// one said twice in a row is told twice, and a dismiss is said by the margin alone. The rest of the
// store is in state.test.mjs. Every state and action handed to the reducer here is frozen all the
// way down, so a reducer that wrote into either would throw.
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

const thought = (id, more = {}) => ({
  id, quote: `passage ${id}`, lines: "9", state: "open", messages: [], here: true, waiting: false, ...more,
});
const chat = (n) => ({ id: String(n).padStart(24, "0"), call: "chat", text: "read it all" });
const NOTE = { kind: "note" };
const GONE = "The thought you were replying to is gone. Your next message is on the whole note.";
const SENT = "Sent 1. riddle answers at its next turn.";

describe("what the status line says", () => {
  it("is counted each time it is said, though the sentence is the one held", () => {
    const once = after({}, { type: "say", status: "Copied." });
    assert.deepEqual([once.status, once.saidAt], ["Copied.", 1]);
    const twice = reduce(frozen(once), frozen({ type: "say", status: "Copied." }));
    assert.deepEqual([twice.status, twice.saidAt], ["Copied.", 2]);
    assert.notEqual(twice, once);
    // Another sentence is counted as well: the count says how many were said, not which.
    assert.deepEqual(after(twice, { type: "say", status: "Could not copy." }).saidAt, 3);
  });

  it("gives way to a Send, whose outcome is the newer one", () => {
    assert.equal(after({ status: "Copied.", saidAt: 1, drafts: [chat(1)] }, { type: "sending" }).status, "");
  });

  it("is counted for a turn that was filed, the second of two alike too", () => {
    const sent = { type: "sent", gen: 0, thoughts: [], rev: "", ids: [chat(1).id], agentConnected: true };
    const first = after({ drafts: [chat(1)], sending: true }, sent);
    assert.deepEqual([first.status, first.saidAt], [SENT, 1]);
    const second = after({ ...first, drafts: [chat(2)], sending: true }, { ...sent, ids: [chat(2).id] });
    assert.deepEqual([second.status, second.saidAt, second.drafts], [SENT, 2, []]);
    // One whose thoughts came late says so all the same.
    assert.deepEqual(after({ gen: 4, saidAt: 7 }, sent).saidAt, 8);
  });

  it("is counted once when the bar's thought is gone, with whatever the action said beside it", () => {
    const on = { thoughts: [thought(3)], rev: "r1", target: { kind: "thought", id: 3 } };
    const lost = after(on, { type: "thoughts", thoughts: [], rev: "r2" });
    assert.deepEqual([lost.target, lost.status, lost.saidAt], [NOTE, GONE, 1]);
    const sent = { type: "sent", gen: 0, thoughts: [], rev: "r2", ids: [chat(1).id], agentConnected: true };
    const both = after({ ...on, drafts: [chat(1)] }, sent);
    assert.deepEqual([both.status, both.saidAt], [`${SENT} ${GONE}`, 1]);
    const unshown = after({ ...on, thoughts: [thought(3, { state: "dismissed" })], shown: [3] }, { type: "unshow", id: 3 });
    assert.deepEqual([unshown.status, unshown.saidAt], [GONE, 1]);
  });

  it("is not counted when it is taken back, and an empty line taken back again is no change", () => {
    const said = frozen({ ...initial(), status: "Copied.", saidAt: 4 });
    const back = reduce(said, frozen({ type: "say", status: "" }));
    assert.deepEqual([back.status, back.saidAt], ["", 4]);
    assert.equal(reduce(frozen(back), frozen({ type: "say", status: "" })), back);
  });

  it("says nothing of a dismiss: the margin says that, beside its Undo", () => {
    const before = { thoughts: [thought(1), thought(2)], rev: "r1", status: "Copied.", saidAt: 4 };
    const dismissed = [thought(1), thought(2, { state: "dismissed" })];
    const next = after(before, { type: "pressed", thoughts: dismissed, rev: "r2", gen: 0, undo: { id: 2 } });
    assert.deepEqual([next.undo, next.status, next.saidAt], [{ id: 2 }, "", 4]);
    // A dismiss of the thought the bar was on says where the bar went, and no more than that.
    const on = after({ ...before, target: { kind: "thought", id: 2 } }, { type: "pressed", thoughts: dismissed, rev: "r2", gen: 0, undo: { id: 2 } });
    assert.deepEqual([on.undo, on.target, on.status, on.saidAt], [{ id: 2 }, NOTE, GONE, 5]);
  });

  it("is told to a listener each time, the same sentence too", () => {
    const held = store(reduce, initial());
    const told = [];
    held.listen((state) => told.push([state.status, state.saidAt]));

    held.send({ type: "say", status: "Copied." });
    held.send({ type: "say", status: "Copied." });
    held.send({ type: "say", status: "" });
    held.send({ type: "say", status: "" });

    assert.deepEqual(told, [["Copied.", 1], ["Copied.", 2], ["", 2]]);
  });

  it("says why the thoughts could not be read, and counts no redraw of the note", () => {
    const held = { thoughts: [thought(1)], rev: "r1", drawn: 2 };
    const unread = after(held, { type: "unread", said: "The thoughts could not be read." });
    assert.deepEqual(unread, { ...initial(), ...held, said: "The thoughts could not be read." });
  });

  it("keeps the refusal's kind, so a foreign or newer file offers a way out, and clears it with the next thoughts", () => {
    const held = { thoughts: [thought(1)], rev: "r1" };
    assert.equal(after(held, { type: "unread", said: "Refused.", kind: "foreign" }).unreadKind, "foreign");
    assert.equal(after(held, { type: "unread", said: "Refused.", kind: "newer" }).unreadKind, "newer");
    assert.equal(after(held, { type: "unread", said: "No answer came." }).unreadKind, "");
    const refused = { ...held, unreadKind: "foreign" };
    assert.equal(after(refused, { type: "thoughts", thoughts: [thought(2)], rev: "r2" }).unreadKind, "");
  });
});
