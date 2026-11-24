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
// What went wrong as a state holds it: each alert that stands, oldest first, and the sentence the bar shows.
const alerted = (...alerts) => ({ alerts, alert: alerts.at(-1)?.said ?? "" });

describe("the state of the page", () => {
  it("starts with nothing loaded and the bar on the whole note", () => {
    assert.deepEqual(initial(), {
      thoughts: [], rev: "", gen: 0, drawn: 0, setup: null, said: "", agentConnected: null,
      target: { kind: "note" }, drafts: [], sending: false, alert: "", alerts: [], status: "", saidAt: 0, undo: null, lit: null, shown: [], fresh: [],
    });
  });

  it("takes what the page loaded", () => {
    const setup = { goal: "Ship login by Friday", persona: "engineer" };
    const loaded = { type: "loaded", layout: "doc", thoughts: [thought(1)], rev: "r1", gen: 0, setup };
    const next = after({ said: "The thoughts could not be read." }, loaded);
    // The read names the layout as well. The store keeps none of it: no view draws by it, and the
    // shell loads the page again when the layout changes.
    assert.deepEqual(next, { ...initial(), thoughts: [thought(1)], rev: "r1", gen: 1, setup, said: "" });
  });

  it("replaces the thoughts when they arrive", () => {
    const before = { thoughts: [thought(1)], rev: "r1", said: "The thoughts could not be read." };
    const next = after(before, { type: "thoughts", thoughts: [thought(2), thought(3)], rev: "r2" });
    assert.deepEqual(next, { ...initial(), thoughts: [thought(2), thought(3)], rev: "r2", gen: 1, said: "" });
  });

  it("takes the thoughts a re-render of the note came with, or the sentence that says why it came with none", () => {
    const held = { thoughts: [thought(1)], rev: "r1" };
    const unreadBefore = { ...held, said: "The thoughts could not be read." };
    const read = after(unreadBefore, { type: "doc", thoughts: [thought(1), thought(2)], thoughtsRev: "r2" });
    assert.deepEqual(read, { ...initial(), thoughts: [thought(1), thought(2)], rev: "r2", gen: 1, drawn: 1, said: "" });
    // Not read: the thoughts shown stay, at the revision they were read at, and nothing replaced them.
    const unread = after(held, { type: "doc", thoughts: null, said: "launch.md.riddle.json is not a file av wrote." });
    assert.deepEqual(unread, { ...initial(), ...held, drawn: 1, said: "launch.md.riddle.json is not a file av wrote." });
  });

  it("counts each time the note is drawn again, though the thoughts it came with are the ones held", () => {
    const state = frozen({ ...initial(), thoughts: [thought(1)], rev: "r1", gen: 3, drawn: 7, said: "not read" });
    // A passage may stand elsewhere now, so a view is told: the state is a new one each time.
    // Thoughts it came with are counted in `gen` though they are the ones held; one that came with
    // none leaves it. Beside each action: what `said` and `gen` hold after it.
    const again = {
      "the thoughts held": [{ type: "doc", thoughts: [thought(1)], thoughtsRev: "r1" }, "", 4],
      "no thoughts": [{ type: "doc", thoughts: null, said: "not a file av wrote" }, "not a file av wrote", 3],
      "a note that is no riddle note": [{ type: "doc" }, "not read", 3],
    };
    for (const [what, [action, said, gen]] of Object.entries(again)) {
      const next = reduce(state, frozen(action));
      assert.deepEqual(next, { ...state, drawn: 8, said, gen }, what);
      assert.equal(next.thoughts, state.thoughts, what);
    }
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
    const said = "This turn is full: it holds 2 drafts. Send them or remove one, then add this one.";
    assert.deepEqual(full, { ...two, ...alerted({ of: "draft", said }) });
    // The limit is the one the action names: the same list takes a third draft under a limit of 3,
    // and a draft that is taken answers the alert of the one that found no room.
    assert.deepEqual(after(full, { type: "draft", draft: chat(3), limit: 3 }), { ...two, drafts: [chat(1), ask(2), chat(3)] });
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

  it("puts the bar back on what storage held it on, a passage or a thought, with the keys of a target and no other", () => {
    const onPassage = after({}, { type: "drafts", drafts: [chat(1)], target: { ...PASSAGE, drafts: "x", id: 3 } });
    assert.deepEqual(onPassage, { ...initial(), drafts: [chat(1)], target: PASSAGE });
    // Before the first read the page holds no thought: one that is named stays named until thoughts arrive.
    const onThought = after({}, { type: "drafts", drafts: [], target: { kind: "thought", id: 3, quote: "x" } });
    assert.deepEqual(onThought, { ...initial(), target: { kind: "thought", id: 3 } });
    assert.deepEqual(after(onThought, { type: "thoughts", thoughts: [thought(3)], rev: "r1" }).target, { kind: "thought", id: 3 });
    const gone = after(onThought, { type: "loaded", layout: "riddle", setup: null, thoughts: [thought(1)], rev: "r1", gen: 0 });
    assert.deepEqual([gone.target, gone.status], [NOTE, GONE]);
  });

  it("leaves the bar where it is when what storage held it on is no target", () => {
    const none = [
      undefined, null, "passage", 7, [], {}, NOTE, { kind: "sketch", id: 1 }, { kind: "thought" }, { kind: "thought", id: "3" },
      { kind: "thought", id: 1.5 }, { ...PASSAGE, quote: " " }, { ...PASSAGE, quote: 3 }, { ...PASSAGE, lines: 12 },
      { kind: "passage", quote: "any list" }, { ...PASSAGE, kind: "constructor" },
    ];
    for (const target of none) {
      const state = frozen({ ...initial(), target: PASSAGE });
      assert.equal(reduce(state, frozen({ type: "drafts", drafts: [], target })), state, JSON.stringify(target));
    }
  });

  it("holds that a turn is under way, clears what went wrong with the last one, and puts the bar on the whole note", () => {
    const next = after({ drafts: [chat(1)], ...alerted({ of: "turn", said: "No answer came.", ids: [id(1)] }), target: PASSAGE }, { type: "sending" });
    assert.deepEqual(next, { ...initial(), drafts: [chat(1)], sending: true });
    // From a thought too, and nothing says that thought is gone.
    const replying = after({ thoughts: [thought(3)], target: { kind: "thought", id: 3 } }, { type: "sending" });
    assert.deepEqual([replying.target, replying.status], [NOTE, ""]);
  });

  it("keeps while its turn is under way what a Send itself left out of a full turn, and no alert from before it", () => {
    const full = { drafts: [chat(1), ask(2)], ...alerted({ of: "draft", said: "This turn is full: it holds 2 drafts." }) };
    const going = after(full, { type: "sending", left: true });
    assert.deepEqual(going, { ...initial(), ...full, sending: true });
    // What stood before this Send goes with it: only the Send's own is left.
    const older = { ...full, ...alerted({ of: "press", said: "An older refusal." }, ...full.alerts) };
    assert.deepEqual(after(older, { type: "sending", left: true }), going);
    // Once the turn is filed it is full no longer, and the alert goes: state_turn.test.mjs has what is said then.
    const filed = after(going, { type: "sent", thoughts: [thought(1)], rev: "r1", gen: 0, ids: [id(1), id(2)], agentConnected: true });
    assert.deepEqual([filed.drafts, filed.alert, filed.alerts], [[], "", []]);
    // A Send that left nothing out takes it, as it takes any alert.
    assert.deepEqual(after(full, { type: "sending", left: false }), { ...initial(), drafts: full.drafts, sending: true });
    assert.deepEqual(after(full, { type: "sending" }), { ...initial(), drafts: full.drafts, sending: true });
  });

  it("clears the drafts once a turn is filed, and says what was sent", () => {
    const before = {
      thoughts: [thought(1)], rev: "r1", drafts: [chat(1), ask(2)], sending: true,
      said: "The thoughts could not be read.",
    };
    const filed = [thought(1), thought(2, { waiting: true })];
    const sent = { type: "sent", thoughts: filed, rev: "r2", gen: 0, ids: [id(1), id(2)] };
    const next = after(before, { ...sent, agentConnected: true });
    assert.deepEqual(next, {
      ...initial(), thoughts: filed, rev: "r2", gen: 1,
      agentConnected: true,
      status: "Sent 2. riddle answers at its next turn.", saidAt: 1,
    });
    const held = after(before, { ...sent, agentConnected: false });
    assert.deepEqual(held, {
      ...initial(), thoughts: filed, rev: "r2", gen: 1,
      agentConnected: false,
      status: "Filed 2. No agent has this note open; it is answered when one does.", saidAt: 1,
    });
  });

  it("keeps the drafts when a turn is refused or nothing answers, and says why", () => {
    const before = { drafts: [chat(1), ask(2)], sending: true, target: PASSAGE, status: "Copied." };
    const ids = [id(1), id(2)];
    const refused = after(before, { type: "refused", said: "a turn lists at most 50 calls", ids });
    assert.deepEqual(refused, { ...initial(), ...before, sending: false, ...alerted({ of: "turn", said: "a turn lists at most 50 calls", ids }) });
    const unanswered = after(before, { type: "unanswered", ids });
    assert.deepEqual(unanswered, {
      ...initial(), ...before, sending: false,
      ...alerted({ of: "turn", said: "No answer came. Your drafts are kept: send again, and nothing is filed twice.", ids }),
    });
    // The alert stays until the next Send, whatever is said, added or pressed meanwhile.
    const pressed = after(refused, { type: "pressed", thoughts: [thought(1)], rev: "r1", gen: 0, undo: null });
    assert.deepEqual(pressed.alert, "a turn lists at most 50 calls");
    assert.equal(after(refused, { type: "say", status: "Copied." }).alert, "a turn lists at most 50 calls");
    assert.equal(after(refused, { type: "draft", draft: chat(3), limit: 50 }).alert, "a turn lists at most 50 calls");
    assert.equal(after(refused, { type: "sending" }).alert, "");
  });

  it("replaces the thoughts after a press, and offers to undo a dismiss", () => {
    const before = { thoughts: [thought(1), thought(2)], rev: "r1", status: "Copied.", said: "The thoughts could not be read." };
    const dismissed = [thought(1), thought(2, { state: "dismissed" })];
    const next = after(before, { type: "pressed", thoughts: dismissed, rev: "r2", gen: 0, undo: { id: 2 } });
    // The status says nothing of it, and what it said is taken back: the margin says "Dismissed." beside its Undo.
    assert.deepEqual(next, { ...initial(), thoughts: dismissed, rev: "r2", gen: 1, undo: { id: 2 } });
    // Any other press: nothing to undo.
    const restored = after(next, { type: "pressed", thoughts: [thought(1), thought(2)], rev: "r3", gen: 1, undo: null });
    assert.deepEqual(restored, { ...initial(), thoughts: [thought(1), thought(2)], rev: "r3", gen: 2 });
    const resolved = after(next, { type: "pressed", thoughts: [thought(1, { state: "resolved" }), thought(2)], rev: "r3", gen: 1 });
    assert.deepEqual([resolved.undo, resolved.status], [null, ""]);
  });

  it("does not offer to undo another page's later dismissal of the same thought", () => {
    const dismissed = [thought(1, { state: "dismissed" })];
    const mine = after({}, { type: "pressed", thoughts: dismissed, rev: "B", gen: 0, undo: { id: 1 } });
    const restored = after(mine, { type: "thoughts", thoughts: [thought(1)], rev: "C" });
    const theirs = after(restored, { type: "thoughts", thoughts: dismissed, rev: "B" });
    assert.equal(theirs.undo, null);
  });

  it("says why a press was refused", () => {
    const held = { thoughts: [thought(1)], rev: "r1" };
    const next = after(held, { type: "press-refused", said: "the thoughts changed since the page read them" });
    assert.deepEqual(next, { ...initial(), ...held, ...alerted({ of: "press", said: "the thoughts changed since the page read them" }) });
  });

  it("takes back what a press was refused with once a press works, whether or not its thoughts are taken", () => {
    const refused = { thoughts: [thought(1)], rev: "r1", gen: 3, ...alerted({ of: "press", said: "search.md.riddle.json is not a file av wrote" }) };
    const resolved = [thought(1, { state: "resolved" })];
    const onTime = after(refused, { type: "pressed", thoughts: resolved, rev: "r2", gen: 3, undo: null });
    assert.deepEqual(onTime, { ...initial(), thoughts: resolved, rev: "r2", gen: 4 });
    const late = after(refused, { type: "pressed", thoughts: resolved, rev: "r2", gen: 2, undo: null });
    assert.deepEqual(late, { ...initial(), thoughts: [thought(1)], rev: "r1", gen: 3 });
    // A draft the turn had no room for is not a press's to answer for.
    const full = { ...refused, ...alerted({ of: "draft", said: "This turn is full: it holds 2 drafts." }) };
    const kept = after(full, { type: "pressed", thoughts: resolved, rev: "r2", gen: 3, undo: null });
    assert.deepEqual([kept.alert, kept.alerts], [full.alert, full.alerts]);
  });

  it("holds which thought's passage is lit", () => {
    assert.deepEqual(after({}, { type: "lit", id: 3 }), { ...initial(), lit: 3 });
    assert.deepEqual(after({ lit: 3 }, { type: "lit", id: null }), initial());
  });

  it("says what a view asks it to", () => {
    const refused = alerted({ of: "press", said: "No answer came." });
    const next = after(refused, { type: "say", status: "Copied." });
    assert.deepEqual(next, { ...initial(), ...refused, status: "Copied.", saidAt: 1 });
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
      target: PASSAGE, status: "Copied.", ...alerted({ of: "draft", said: full }),
    };
    const ids = [id(1), id(2)];
    // Each action carries values that are as the ones held, in objects of its own.
    const again = () => [thought(1), thought(3)];
    const nothing = {
      loaded: [held, { type: "loaded", layout: "riddle", thoughts: again(), rev: "r1", gen: 0, setup: { goal: "Ship" } }],
      thread: [held, { type: "thread", agentConnected: true }],
      target: [held, { type: "target", target: { ...PASSAGE } }],
      untarget: [{ ...held, target: NOTE }, { type: "untarget" }],
      "draft at the limit": [held, { type: "draft", draft: chat(3), limit: 2 }],
      undraft: [held, { type: "undraft", id: id(7) }],
      drafts: [held, { type: "drafts", drafts: [chat(1), ask(2)] }],
      sending: [{ ...held, sending: true, ...alerted(), target: NOTE }, { type: "sending" }],
      refused: [{ ...held, ...alerted({ of: "turn", said: full, ids }) }, { type: "refused", said: full, ids }],
      unanswered: [{ ...held, ...alerted({ of: "turn", said: unanswered, ids }) }, { type: "unanswered", ids }],
      pressed: [{ ...held, status: "" }, { type: "pressed", thoughts: again(), rev: "r1", gen: 0, undo: null }],
      "a late answer": [{ ...held, status: "" }, { type: "pressed", thoughts: [], rev: "r0", gen: 9, undo: null }],
      "press-refused": [{ ...held, ...alerted({ of: "press", said: full }) }, { type: "press-refused", said: full }],
      lit: [held, { type: "lit", id: 3 }],
    };
    // A sentence said is a change though it is the one held (`say`, `sent`): state_said.test.mjs.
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
      ...initial(), thoughts: [thought(1)], rev: "r2", gen: 1, target: NOTE, status: GONE, saidAt: 1,
      drafts: [{ ...reply(1, 3), gone: true }, reply(2, 1), ask(3), chat(4)],
    });
    // Thought 3 is back: its reply goes with the next turn again. The bar stays where it was put.
    const back = after(without, { type: "thoughts", thoughts: [thought(1), thought(3)], rev: "r3" });
    assert.deepEqual(back, { ...without, thoughts: [thought(1), thought(3)], rev: "r3", gen: 2, drafts });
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
      loaded: { type: "loaded", layout: "riddle", thoughts: [thought(1)], rev: "r2", gen: 0, setup: null },
      thoughts: { type: "thoughts", thoughts: [thought(1)], rev: "r2" },
      doc: { type: "doc", thoughts: [thought(1)], thoughtsRev: "r2" },
    };
    for (const [what, action] of Object.entries(bringing)) {
      // A `doc` is the note drawn again as well, and is counted as that.
      const drawn = what === "doc" ? 1 : 0;
      const next = { ...initial(), thoughts: [thought(1)], rev: "r2", gen: 1, drawn, ...lost, status: GONE, saidAt: 1 };
      assert.deepEqual(after(before, action), next, what);
    }
    // A dismiss of the thought the bar was on says where the bar went: that it is dismissed is the margin's to say.
    const dismissed = [thought(1), thought(3, { state: "dismissed" })];
    const pressed = after(before, { type: "pressed", thoughts: dismissed, rev: "r2", gen: 0, undo: { id: 3 } });
    assert.deepEqual(pressed, {
      ...initial(), thoughts: dismissed, rev: "r2", gen: 1, ...lost, undo: { id: 3 }, status: GONE, saidAt: 1,
    });
  });

  it("marks a reply to a thought that is not there when it is added or read from storage", () => {
    const thoughts = [thought(1)];
    const stored = after({ thoughts }, { type: "drafts", drafts: [reply(1, 3), { ...reply(2, 1), gone: true }] });
    assert.deepEqual(stored.drafts, [{ ...reply(1, 3), gone: true }, reply(2, 1)]);
    const added = after({ thoughts }, { type: "draft", draft: reply(1, 3), limit: 50 });
    assert.deepEqual(added.drafts, [{ ...reply(1, 3), gone: true }]);
  });
});

describe("an answer to a request of the page's own", () => {
  // Thoughts at revision A, and a turn under way that began at the `gen` the state had then.
  const A = [thought(1)];
  const B = [thought(1), thought(2)];
  const turn = { thoughts: A, rev: "A", gen: 3, drafts: [chat(1), ask(2)], sending: true };
  const sent = { type: "sent", gen: 3, ids: [id(1), id(2)], agentConnected: true };
  // The page once that turn is filed and the thoughts shown are B, which replaced A.
  const SENT = "Sent 2. riddle answers at its next turn.";
  const settled = { ...initial(), thoughts: B, rev: "B", gen: 4, agentConnected: true, status: SENT, saidAt: 1 };

  it("does not roll the thoughts back when a live event came while its turn was under way", () => {
    const live = after(turn, { type: "thoughts", thoughts: B, rev: "B" });
    assert.deepEqual(after(live, { ...sent, thoughts: A, rev: "A" }), settled);
  });

  it("keeps a thought open that another page reopened while its press was under way", () => {
    // The press that resolves thought 1 began here. Another page then reopened the thought, so the
    // event that says so comes with thoughts as the ones shown before the press: no byte differs.
    const shown = frozen({ ...initial(), thoughts: A, rev: "A", gen: 3 });
    const reopened = frozen(reduce(shown, frozen({ type: "thoughts", thoughts: [thought(1)], rev: "A" })));
    const resolved = [thought(1, { state: "resolved" })];
    const late = reduce(reopened, frozen({ type: "pressed", thoughts: resolved, rev: "A1", gen: 3, undo: null }));
    assert.deepEqual(late, { ...shown, gen: 4 });
    // The event was counted, so it answered a new state; the thoughts in it are the ones held.
    assert.notEqual(reopened, shown);
    assert.equal(reopened.thoughts, shown.thoughts);
  });

  it("removes the drafts its turn sent and no other: one made while the turn was under way stays", () => {
    const made = after(turn, { type: "draft", draft: reply(3, 1), limit: 50 });
    const next = after(made, { ...sent, thoughts: B, rev: "B" });
    assert.deepEqual(next, { ...settled, drafts: [reply(3, 1)] });
  });

  it("replaces the thoughts when nothing came since its request began, and keeps them when something did", () => {
    const held = { thoughts: A, rev: "A", gen: 3 };
    const C = [thought(1), thought(3)];
    const answers = {
      loaded: { type: "loaded", layout: "riddle", setup: null },
      sent: { type: "sent", ids: [], agentConnected: true },
      pressed: { type: "pressed", undo: null },
    };
    for (const [what, answer] of Object.entries(answers)) {
      const onTime = after(held, { ...answer, thoughts: B, rev: "B", gen: 3 });
      assert.deepEqual([onTime.thoughts, onTime.rev, onTime.gen], [B, "B", 4], what);
      // A live event since: the answer is of an older note than the one shown, and counts nothing.
      const live = after(held, { type: "thoughts", thoughts: C, rev: "C" });
      const late = after(live, { ...answer, thoughts: B, rev: "B", gen: 3 });
      assert.deepEqual([late.thoughts, late.rev, late.gen], [C, "C", 4], what);
      // One that does not say when its request began is taken for late.
      assert.equal(after(held, { ...answer, thoughts: B, rev: "B" }).rev, "A", what);
    }
    // An answer of another revision of the same thoughts is counted too: one from before it is late.
    const moved = after(held, { type: "pressed", thoughts: [thought(1)], rev: "C", gen: 3, undo: null });
    assert.deepEqual([moved.rev, moved.gen], ["C", 4]);
  });

  it("takes the answer of a request begun with one whose answer changed nothing and handled after it", () => {
    // The first read of a note with no thoughts answers what the first state holds. A turn sent
    // before that answer came is handled after it: its thoughts are the note's, and are shown.
    const going = after({ drafts: [chat(1)] }, { type: "sending" });
    const read = after(going, { type: "loaded", layout: "riddle", setup: null, thoughts: [], rev: "", gen: 0 });
    const filed = [thought(1, { quote: null, messages: [{ by: "you", text: "read it all", request: id(1), call: "chat" }] })];
    const sentAfter = after(read, { type: "sent", ids: [id(1)], agentConnected: true, thoughts: filed, rev: "B", gen: 0 });
    assert.deepEqual([sentAfter.thoughts, sentAfter.rev, sentAfter.gen, sentAfter.drafts], [filed, "B", 1, []]);
    // A read made again, then a press, begun at one count and answered in the order they were handled.
    const again = after({ thoughts: A, rev: "A", gen: 3 }, { type: "loaded", layout: "riddle", setup: null, thoughts: [thought(1)], rev: "A", gen: 3 });
    const resolved = [thought(1, { state: "resolved" })];
    const pressed = after(again, { type: "pressed", thoughts: resolved, rev: "A1", gen: 3, undo: null });
    assert.deepEqual([pressed.thoughts, pressed.rev, pressed.gen], [resolved, "A1", 4]);
  });

  it("keeps the setup from the initial read but not Undo for a dismiss that was restored", () => {
    // What is shown came by a live event, and a re-render after it could not read the thoughts.
    const shown = { thoughts: B, rev: "B", gen: 4, said: "The thoughts could not be read.", status: "Copied." };
    const setup = { goal: "Ship login by Friday" };
    const loaded = after(shown, { type: "loaded", layout: "doc", thoughts: A, rev: "A", gen: 3, setup });
    assert.deepEqual(loaded, { ...initial(), ...shown, setup });
    const dismissed = [thought(1, { state: "dismissed" })];
    const pressed = after(shown, { type: "pressed", thoughts: dismissed, rev: "A2", gen: 3, undo: { id: 1 } });
    assert.deepEqual(pressed, { ...initial(), ...shown });
  });

  it("removes a draft the thoughts that arrive hold as filed, whichever action brought them", () => {
    // Draft 2 was filed and its answer never came: the message it became is under the draft's id.
    const messages = [{ by: "riddle", text: "It is." }, { by: "you", text: "why?", request: id(2), call: "ask" }];
    const filed = [thought(1, { messages })];
    const before = { thoughts: A, rev: "A", gen: 3, drafts: [chat(1), ask(2), reply(3, 1)] };
    const bringing = {
      loaded: { type: "loaded", thoughts: filed, rev: "B", gen: 3, layout: "riddle", setup: null },
      thoughts: { type: "thoughts", thoughts: filed, rev: "B" },
      doc: { type: "doc", thoughts: filed, thoughtsRev: "B" },
      sent: { type: "sent", thoughts: filed, rev: "B", gen: 3, ids: [], agentConnected: true },
      pressed: { type: "pressed", thoughts: filed, rev: "B", gen: 3, undo: null },
    };
    for (const [what, action] of Object.entries(bringing)) {
      assert.deepEqual(after(before, action).drafts, [chat(1), reply(3, 1)], what);
    }
  });

  const UNANSWERED = "No answer came. Your drafts are kept: send again, and nothing is filed twice.";

  it("takes back the alert of a turn once thoughts arrive that hold its draft as filed, and not what a press was refused with", () => {
    const filed = [thought(1, { messages: [{ by: "you", text: "why?", request: id(2), call: "ask" }] })];
    const arriving = {
      thoughts: { type: "thoughts", thoughts: filed, rev: "B" },
      doc: { type: "doc", thoughts: filed, thoughtsRev: "B" },
      pressed: { type: "pressed", thoughts: filed, rev: "B", gen: 3, undo: null },
    };
    const unanswered = after({ ...turn, drafts: [ask(2)] }, { type: "unanswered", ids: [id(2)] });
    const ofTurn = { of: "turn", said: UNANSWERED, ids: [id(2)] };
    assert.deepEqual([unanswered.alert, unanswered.alerts], [UNANSWERED, [ofTurn]]);
    for (const [what, action] of Object.entries(arriving)) {
      const next = reduce(frozen(unanswered), frozen(action));
      assert.deepEqual([next.drafts, next.alert, next.alerts], [[], "", []], what);
      // Thoughts that hold no draft as filed leave it: the turn is still to be sent again.
      const other = reduce(frozen(unanswered), frozen({ ...action, thoughts: B, thoughtsRev: "B" }));
      assert.deepEqual([other.drafts, other.alert, other.alerts], [[ask(2)], UNANSWERED, [ofTurn]], what);
    }
    // What a press was refused with says nothing of the turn, and stays. The rest is in state_alerts.test.mjs.
    const ofPress = { of: "press", said: "Another matter." };
    const kept = reduce(frozen({ ...unanswered, ...alerted(ofTurn, ofPress) }), frozen(arriving.thoughts));
    assert.deepEqual([kept.drafts, kept.alert, kept.alerts], [[], "Another matter.", [ofPress]]);
  });

  it("says nothing of a lost answer when the thoughts that came while its turn was under way hold its drafts as filed", () => {
    const filed = [thought(1, { messages: [{ by: "you", text: "read it all", request: id(1), call: "chat" }, { by: "you", text: "why?", request: id(2), call: "ask" }] })];
    const heard = after(turn, { type: "thoughts", thoughts: filed, rev: "B" });
    const lost = after(heard, { type: "unanswered", ids: [id(1), id(2)] });
    assert.deepEqual(lost, { ...initial(), thoughts: filed, rev: "B", gen: 4 });
    // One of its drafts that still waits is to be sent again, and is said to be.
    const half = [thought(1, { messages: [{ by: "you", text: "read it all", request: id(1), call: "chat" }] })];
    const partly = after(after(turn, { type: "thoughts", thoughts: half, rev: "B" }), { type: "unanswered", ids: [id(1), id(2)] });
    assert.deepEqual([partly.drafts, partly.alert, partly.sending], [[ask(2)], UNANSWERED, false]);
  });

  it("leaves the bar where the owner put it while the turn was under way", () => {
    const going = after({ thoughts: A, rev: "A", gen: 3, drafts: [chat(1), ask(2)], target: PASSAGE }, { type: "sending" });
    assert.deepEqual(going.target, NOTE);
    const pointed = after(going, { type: "target", target: { kind: "thought", id: 1 } });
    const next = after(pointed, { ...sent, thoughts: B, rev: "B" });
    assert.deepEqual(next, { ...settled, target: { kind: "thought", id: 1 } });
  });

  it("keeps every draft under its id when a turn is refused or unanswered, and removes them once it is sent again", () => {
    for (const failure of [{ type: "refused", said: "a turn lists at most 50 calls", ids: [id(1), id(2)] }, { type: "unanswered", ids: [id(1), id(2)] }]) {
      const failed = after(turn, failure);
      assert.deepEqual([failed.drafts, failed.sending], [[chat(1), ask(2)], false], failure.type);
      const again = after(failed, { type: "sending" });
      assert.deepEqual([again.drafts, again.sending], [[chat(1), ask(2)], true], failure.type);
      // Nothing of the turn that failed is left: its alert went when Send was pressed again.
      assert.deepEqual(after(again, { ...sent, thoughts: B, rev: "B" }), settled, failure.type);
    }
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
