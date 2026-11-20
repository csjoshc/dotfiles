// The one store of a riddle note's page: what each action makes of the state, and who is told.
// Every state and action handed to the reducer here is frozen all the way down, so a reducer that
// wrote into either would throw: the state before an action is the state after it was reduced.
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

// A thought as the server sends one.
const thought = (id, more = {}) => ({
  id, quote: `passage ${id}`, lines: "9", state: "open", messages: [], here: true, waiting: false, ...more,
});
// Drafts as turn.js makes them: an id of 24 hex characters, a call, a text, and what the call is on.
const id = (n) => String(n).padStart(24, "0");
const chat = (n) => ({ id: id(n), call: "chat", text: "read it all" });
const ask = (n) => ({ id: id(n), call: "ask", text: "why?", quote: "any list", lines: "12", prefix: "works on ", suffix: "." });
const reply = (n, to) => ({ id: id(n), call: "reply", text: "p99 was 900", thought: to });
const NOTE = { kind: "note" };
const PASSAGE = { kind: "passage", quote: "any list", prefix: "works on ", suffix: ".", lines: "12" };
const GONE = "The thought you were replying to is gone. Your next message is on the whole note.";

describe("the state of the page", () => {
  it("starts with nothing loaded and the bar on the whole note", () => {
    assert.deepEqual(initial(), {
      layout: "riddle", thoughts: [], rev: "", setup: null, said: "", agentConnected: null,
      target: { kind: "note" }, drafts: [], sending: false, alert: "", status: "", undo: null, lit: null,
    });
  });

  it("takes what the page loaded", () => {
    const setup = { goal: "Ship login by Friday", persona: "engineer" };
    const loaded = { type: "loaded", layout: "doc", thoughts: [thought(1)], rev: "r1", setup };
    const next = after({ said: "The thoughts could not be read." }, loaded);
    assert.deepEqual(next, { ...initial(), layout: "doc", thoughts: [thought(1)], rev: "r1", setup, said: "" });
  });

  it("replaces the thoughts when they arrive", () => {
    const before = { thoughts: [thought(1)], rev: "r1", said: "The thoughts could not be read." };
    const next = after(before, { type: "thoughts", thoughts: [thought(2), thought(3)], rev: "r2" });
    assert.deepEqual(next, { ...initial(), thoughts: [thought(2), thought(3)], rev: "r2", said: "" });
  });

  it("takes the thoughts a re-render of the note came with, or the sentence that says why it came with none", () => {
    const held = { thoughts: [thought(1)], rev: "r1" };
    const unreadBefore = { ...held, said: "The thoughts could not be read." };
    const read = after(unreadBefore, { type: "doc", thoughts: [thought(1), thought(2)], thoughtsRev: "r2" });
    assert.deepEqual(read, { ...initial(), thoughts: [thought(1), thought(2)], rev: "r2", said: "" });
    // Not read: the thoughts shown stay, at the revision they were read at.
    const unread = after(held, { type: "doc", thoughts: null, said: "launch.md.riddle.json is not a file av wrote." });
    assert.deepEqual(unread, { ...initial(), ...held, said: "launch.md.riddle.json is not a file av wrote." });
  });

  it("holds whether an agent is there to answer", () => {
    assert.equal(after({}, { type: "thread", agentConnected: true }).agentConnected, true);
    assert.equal(after({ agentConnected: true }, { type: "thread", agentConnected: false }).agentConnected, false);
    assert.deepEqual(after({}, { type: "thread", agentConnected: false }), { ...initial(), agentConnected: false });
  });

  it("points the bar at a passage or a thought, and back at the whole note", () => {
    assert.deepEqual(after({}, { type: "target", target: PASSAGE }), { ...initial(), target: PASSAGE });
    const thoughts = [thought(3)];
    const onThought = after({ thoughts }, { type: "target", target: { kind: "thought", id: 3 } });
    assert.deepEqual(onThought, { ...initial(), thoughts, target: { kind: "thought", id: 3 } });
    assert.deepEqual(after({ target: PASSAGE }, { type: "untarget" }), initial());
  });

  it("adds a draft, and at the turn's limit adds none and says why", () => {
    const one = after({}, { type: "draft", draft: chat(1), limit: 2 });
    assert.deepEqual(one, { ...initial(), drafts: [chat(1)] });
    const two = after(one, { type: "draft", draft: ask(2), limit: 2 });
    assert.deepEqual(two.drafts, [chat(1), ask(2)]);
    assert.equal(two.alert, "");
    const full = after(two, { type: "draft", draft: chat(3), limit: 2 });
    assert.deepEqual(full, { ...two, alert: "This turn is full: it holds 2 drafts. Send them or remove one, then add this one." });
    // The limit is the one the action names: the same list takes a third draft under a limit of 3.
    assert.deepEqual(after(two, { type: "draft", draft: chat(3), limit: 3 }).drafts, [chat(1), ask(2), chat(3)]);
  });

  it("removes a draft by its id", () => {
    const next = after({ drafts: [chat(1), ask(2), chat(3)] }, { type: "undraft", id: id(2) });
    assert.deepEqual(next, { ...initial(), drafts: [chat(1), chat(3)] });
  });

  it("takes from storage only the drafts that are well formed", () => {
    const thoughts = [thought(3)];
    const stored = [
      chat(1),
      null,
      { id: "not an id", call: "chat", text: "x" },
      ask(2),
      { ...chat(4), call: "shout" },
      "chat",
      reply(5, 3),
    ];
    const next = after({ thoughts, drafts: [chat(9)] }, { type: "drafts", drafts: stored });
    assert.deepEqual(next, { ...initial(), thoughts, drafts: [chat(1), ask(2), reply(5, 3)] });
    // What storage held is no list: there are no drafts.
    for (const held of [null, undefined, "drafts", { 0: chat(1) }]) {
      assert.deepEqual(after({ drafts: [chat(9)] }, { type: "drafts", drafts: held }), initial(), String(held));
    }
  });

  it("holds that a turn is under way, and clears what went wrong with the last one", () => {
    const next = after({ drafts: [chat(1)], alert: "No answer came." }, { type: "sending" });
    assert.deepEqual(next, { ...initial(), drafts: [chat(1)], sending: true });
  });

  it("clears the drafts once a turn is filed, and says what was sent", () => {
    const before = {
      thoughts: [thought(1)], rev: "r1", drafts: [chat(1), ask(2)], sending: true, target: PASSAGE,
      said: "The thoughts could not be read.",
    };
    const filed = [thought(1), thought(2, { waiting: true })];
    const next = after(before, { type: "sent", thoughts: filed, rev: "r2", agentConnected: true, count: 2 });
    assert.deepEqual(next, {
      ...initial(), thoughts: filed, rev: "r2", agentConnected: true,
      status: "Sent 2. riddle answers at its next turn.",
    });
    const held = after(before, { type: "sent", thoughts: filed, rev: "r2", agentConnected: false, count: 2 });
    assert.deepEqual(held, {
      ...initial(), thoughts: filed, rev: "r2", agentConnected: false,
      status: "Filed 2. No agent has this note open; it is answered when one does.",
    });
    // The bar goes back to the whole note from a thought too, and nothing says that thought is gone.
    const replying = { ...before, thoughts: [thought(3)], target: { kind: "thought", id: 3 } };
    const replied = after(replying, { type: "sent", thoughts: [thought(3)], rev: "r2", agentConnected: true, count: 1 });
    assert.deepEqual(replied.target, NOTE);
    assert.equal(replied.status, "Sent 1. riddle answers at its next turn.");
  });

  it("keeps the drafts when a turn is refused or nothing answers, and says why", () => {
    const before = { drafts: [chat(1), ask(2)], sending: true, target: PASSAGE, status: "Copied." };
    const refused = after(before, { type: "refused", said: "a turn lists at most 50 calls" });
    assert.deepEqual(refused, { ...initial(), ...before, sending: false, alert: "a turn lists at most 50 calls" });
    const unanswered = after(before, { type: "unanswered" });
    assert.deepEqual(unanswered, {
      ...initial(), ...before, sending: false,
      alert: "No answer came. Your drafts are kept: send again, and nothing is filed twice.",
    });
    // The alert stays until the next Send.
    assert.equal(after(refused, { type: "say", status: "Copied." }).alert, "a turn lists at most 50 calls");
    assert.equal(after(refused, { type: "draft", draft: chat(3), limit: 50 }).alert, "a turn lists at most 50 calls");
    assert.equal(after(refused, { type: "sending" }).alert, "");
  });

  it("replaces the thoughts after a press, and offers to undo a dismiss", () => {
    const before = { thoughts: [thought(1), thought(2)], rev: "r1", status: "Copied.", said: "The thoughts could not be read." };
    const dismissed = [thought(1), thought(2, { state: "dismissed" })];
    const next = after(before, { type: "pressed", thoughts: dismissed, rev: "r2", undo: { id: 2 } });
    assert.deepEqual(next, { ...initial(), thoughts: dismissed, rev: "r2", undo: { id: 2 }, status: "Dismissed." });
    // Any other press: nothing to undo, and the line that said "Dismissed." is gone with it.
    const restored = after(next, { type: "pressed", thoughts: [thought(1), thought(2)], rev: "r3", undo: null });
    assert.deepEqual(restored, { ...initial(), thoughts: [thought(1), thought(2)], rev: "r3" });
    const resolved = after(next, { type: "pressed", thoughts: [thought(1, { state: "resolved" }), thought(2)], rev: "r3" });
    assert.deepEqual([resolved.undo, resolved.status], [null, ""]);
  });

  it("says why a press was refused", () => {
    const held = { thoughts: [thought(1)], rev: "r1" };
    const next = after(held, { type: "press-refused", said: "the thoughts changed since the page read them" });
    assert.deepEqual(next, { ...initial(), ...held, alert: "the thoughts changed since the page read them" });
  });

  it("holds which thought's passage is lit", () => {
    assert.deepEqual(after({}, { type: "lit", id: 3 }), { ...initial(), lit: 3 });
    assert.deepEqual(after({ lit: 3 }, { type: "lit", id: null }), initial());
  });

  it("says what a view asks it to", () => {
    const next = after({ alert: "No answer came." }, { type: "say", status: "Copied." });
    assert.deepEqual(next, { ...initial(), alert: "No answer came.", status: "Copied." });
  });

  it("answers the same state for an action of a type it does not know", () => {
    for (const type of ["shout", "", "constructor", "toString", undefined]) {
      const state = frozen({ ...initial(), drafts: [chat(1)] });
      assert.equal(reduce(state, frozen({ type, thoughts: [thought(1)], status: "x" })), state, String(type));
    }
  });

  it("answers the same state for an action that changes nothing", () => {
    const thoughts = [thought(1), thought(3)];
    const full = "This turn is full: it holds 2 drafts. Send them or remove one, then add this one.";
    const unanswered = "No answer came. Your drafts are kept: send again, and nothing is filed twice.";
    const held = {
      thoughts, rev: "r1", setup: { goal: "Ship" }, drafts: [chat(1), ask(2)], agentConnected: true, lit: 3,
      target: PASSAGE, status: "Copied.", alert: full,
    };
    // Each action carries values that are as the ones held, in objects of its own.
    const again = () => [thought(1), thought(3)];
    const nothing = {
      loaded: [held, { type: "loaded", layout: "riddle", thoughts: again(), rev: "r1", setup: { goal: "Ship" } }],
      thoughts: [held, { type: "thoughts", thoughts: again(), rev: "r1" }],
      "doc with thoughts": [held, { type: "doc", thoughts: again(), thoughtsRev: "r1" }],
      "doc with none": [{ ...held, said: "not read" }, { type: "doc", thoughts: null, said: "not read" }],
      "doc of a note that is no riddle note": [held, { type: "doc" }],
      thread: [held, { type: "thread", agentConnected: true }],
      target: [held, { type: "target", target: { ...PASSAGE } }],
      untarget: [{ ...held, target: NOTE }, { type: "untarget" }],
      "draft at the limit": [held, { type: "draft", draft: chat(3), limit: 2 }],
      undraft: [held, { type: "undraft", id: id(7) }],
      drafts: [held, { type: "drafts", drafts: [chat(1), ask(2)] }],
      sending: [{ ...held, sending: true, alert: "" }, { type: "sending" }],
      sent: [
        { ...held, drafts: [], target: NOTE, status: "Sent 0. riddle answers at its next turn." },
        { type: "sent", thoughts: again(), rev: "r1", agentConnected: true, count: 0 },
      ],
      refused: [held, { type: "refused", said: full }],
      unanswered: [{ ...held, alert: unanswered }, { type: "unanswered" }],
      pressed: [{ ...held, status: "" }, { type: "pressed", thoughts: again(), rev: "r1", undo: null }],
      "press-refused": [held, { type: "press-refused", said: full }],
      lit: [held, { type: "lit", id: 3 }],
      say: [held, { type: "say", status: "Copied." }],
    };
    for (const [what, [given, action]] of Object.entries(nothing)) {
      const state = frozen({ ...initial(), ...given });
      assert.equal(reduce(state, frozen(action)), state, what);
    }
  });

  it("moves the bar off a thought that is gone, and marks a reply to it until the thought is back", () => {
    const drafts = [reply(1, 3), reply(2, 1), ask(3), chat(4)];
    const before = { thoughts: [thought(1), thought(3)], rev: "r1", target: { kind: "thought", id: 3 }, drafts };
    const without = after(before, { type: "thoughts", thoughts: [thought(1)], rev: "r2" });
    assert.deepEqual(without, {
      ...initial(), thoughts: [thought(1)], rev: "r2", target: NOTE, status: GONE,
      drafts: [{ ...reply(1, 3), gone: true }, reply(2, 1), ask(3), chat(4)],
    });
    // Thought 3 is back: its reply goes with the next turn again. The bar stays where it was put.
    const back = after(without, { type: "thoughts", thoughts: [thought(1), thought(3)], rev: "r3" });
    assert.deepEqual(back, { ...without, thoughts: [thought(1), thought(3)], rev: "r3", drafts });
    assert.equal(Object.hasOwn(back.drafts[0], "gone"), false);
  });

  it("takes a dismissed thought for gone, and a resolved one for there", () => {
    const before = { thoughts: [thought(3)], rev: "r1", target: { kind: "thought", id: 3 }, drafts: [reply(1, 3)], status: "Copied." };
    const dismissed = after(before, { type: "thoughts", thoughts: [thought(3, { state: "dismissed" })], rev: "r2" });
    assert.deepEqual([dismissed.target, dismissed.status, dismissed.drafts], [NOTE, GONE, [{ ...reply(1, 3), gone: true }]]);
    const resolved = after(before, { type: "thoughts", thoughts: [thought(3, { state: "resolved" })], rev: "r2" });
    assert.deepEqual([resolved.target, resolved.status, resolved.drafts], [{ kind: "thought", id: 3 }, "Copied.", [reply(1, 3)]]);
    // A target on a passage, or on the whole note, is no thought to lose.
    const passage = after({ ...before, target: PASSAGE }, { type: "thoughts", thoughts: [], rev: "r2" });
    assert.deepEqual([passage.target, passage.status], [PASSAGE, "Copied."]);
  });

  it("does so whichever action brought the thoughts", () => {
    const before = { thoughts: [thought(1), thought(3)], rev: "r1", target: { kind: "thought", id: 3 }, drafts: [reply(1, 3)] };
    const lost = { target: NOTE, drafts: [{ ...reply(1, 3), gone: true }] };
    const bringing = {
      loaded: { type: "loaded", layout: "riddle", thoughts: [thought(1)], rev: "r2", setup: null },
      thoughts: { type: "thoughts", thoughts: [thought(1)], rev: "r2" },
      doc: { type: "doc", thoughts: [thought(1)], thoughtsRev: "r2" },
    };
    for (const [what, action] of Object.entries(bringing)) {
      assert.deepEqual(after(before, action), { ...initial(), thoughts: [thought(1)], rev: "r2", ...lost, status: GONE }, what);
    }
    // A dismiss of the thought the bar was on says both: that it is dismissed, and where the bar went.
    const dismissed = [thought(1), thought(3, { state: "dismissed" })];
    const pressed = after(before, { type: "pressed", thoughts: dismissed, rev: "r2", undo: { id: 3 } });
    assert.deepEqual(pressed, { ...initial(), thoughts: dismissed, rev: "r2", ...lost, undo: { id: 3 }, status: `Dismissed. ${GONE}` });
  });

  it("marks a reply to a thought that is not there when it is added or read from storage", () => {
    const thoughts = [thought(1)];
    const stored = after({ thoughts }, { type: "drafts", drafts: [reply(1, 3), { ...reply(2, 1), gone: true }] });
    assert.deepEqual(stored.drafts, [{ ...reply(1, 3), gone: true }, reply(2, 1)]);
    const added = after({ thoughts }, { type: "draft", draft: reply(1, 3), limit: 50 });
    assert.deepEqual(added.drafts, [{ ...reply(1, 3), gone: true }]);
  });
});

describe("a store", () => {
  it("tells a listener once of a send that changed the state, with the state and the one before", () => {
    const held = store(reduce, initial());
    const first = held.get();
    const told = [];
    held.listen((state, before) => told.push([state, before]));

    held.send({ type: "lit", id: 3 });

    assert.equal(held.get().lit, 3);
    assert.equal(told.length, 1);
    assert.equal(told[0][0], held.get());
    assert.equal(told[0][1], first);
  });

  it("does not tell a listener of a send that changed nothing", () => {
    const held = store(reduce, initial());
    let told = 0;
    held.listen(() => (told += 1));

    held.send({ type: "lit", id: 3 });
    const state = held.get();
    held.send({ type: "lit", id: 3 });
    held.send({ type: "shout" });

    assert.equal(told, 1);
    assert.equal(held.get(), state);
  });

  it("does not tell a listener that was stopped, and still tells the others", () => {
    const held = store(reduce, initial());
    const told = { one: 0, other: 0 };
    const stop = held.listen(() => (told.one += 1));
    held.listen(() => (told.other += 1));

    held.send({ type: "lit", id: 3 });
    stop();
    held.send({ type: "lit", id: 4 });
    stop(); // a second stop is nothing

    assert.deepEqual(told, { one: 1, other: 2 });
    // The state changed all the same.
    assert.equal(held.get().lit, 4);
  });

  it("holds each listen apart, though the function is the same", () => {
    const held = store(reduce, initial());
    let told = 0;
    const count = () => (told += 1);
    const stop = held.listen(count);
    held.listen(count);

    held.send({ type: "lit", id: 3 });
    assert.equal(told, 2);
    stop();
    held.send({ type: "lit", id: 4 });
    assert.equal(told, 3);
  });

  it("runs any reducer over any state", () => {
    const held = store((sum, action) => (action.type === "add" ? sum + action.by : sum), 1);
    const told = [];
    held.listen((sum, before) => told.push([sum, before]));

    held.send({ type: "add", by: 2 });
    held.send({ type: "add", by: 0 });
    held.send({ type: "add", by: 4 });

    assert.equal(held.get(), 7);
    assert.deepEqual(told, [[3, 1], [7, 3]]);
  });
});
