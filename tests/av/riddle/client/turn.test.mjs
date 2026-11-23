// What a turn sends: a draft made from a call and what the bar points at, the body of the turn,
// and the id each draft goes under.
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { LABELS, bodyOf, callFor, draftOf, fits, isDraft, newId } from "../../../../av/client/riddle/turn.js";

const ID = "00010f107f80feffabcdef09";
// The three kinds of target the bar points at.
const PASSAGE = { kind: "passage", quote: "any list", prefix: "works on ", suffix: ", sorted", lines: "12-13" };
const THOUGHT = { kind: "thought", id: 3 };
const NOTE = { kind: "note" };
// The caps a page carries, cut to what a turn reads and made small enough to write a text over one.
const LIMITS = { text: 10, requests: 50, args: { riddle: { selection: 5, prefix: 60, suffix: 60 } } };

describe("a turn", () => {
  it("labels each call as its button does", () => {
    assert.deepEqual(LABELS, { challenge: "Riddle this", ask: "Ask", draw: "Draw", reply: "Reply", chat: "Chat" });
  });

  it("writes twelve bytes as an id of 24 lower-case hex characters", () => {
    // A byte under 16 keeps its leading zero, and a typed array is read as its numbers.
    const bytes = [0, 1, 15, 16, 127, 128, 254, 255, 0xab, 0xcd, 0xef, 9];
    assert.equal(newId(Uint8Array.from(bytes)), ID);
    assert.equal(newId(bytes), ID);
    assert.match(newId(new Uint8Array(12).fill(255)), /^[0-9a-f]{24}$/);
    assert.equal(newId(new Uint8Array(12)), "0".repeat(24));
  });

  it("names the call Add makes on each kind of target", () => {
    assert.equal(callFor(PASSAGE), "ask");
    assert.equal(callFor(THOUGHT), "reply");
    assert.equal(callFor(NOTE), "chat");
  });

  it("makes a draft of a call on the target it fits, with what the target holds", () => {
    const passage = { quote: "any list", prefix: "works on ", suffix: ", sorted", lines: "12-13" };
    for (const call of ["challenge", "ask", "draw"]) {
      assert.deepEqual(draftOf(ID, call, "why?", PASSAGE), { id: ID, call, text: "why?", ...passage }, call);
    }
    assert.deepEqual(draftOf(ID, "reply", "p99 was 900", THOUGHT), { id: ID, call: "reply", text: "p99 was 900", thought: 3 });
    assert.deepEqual(draftOf(ID, "chat", "read it all", NOTE), { id: ID, call: "chat", text: "read it all" });
  });

  it("answers null for a call that does not fit the target", () => {
    const fitting = { challenge: PASSAGE, ask: PASSAGE, draw: PASSAGE, reply: THOUGHT, chat: NOTE };
    for (const [call, fit] of Object.entries(fitting)) {
      for (const target of [PASSAGE, THOUGHT, NOTE]) {
        const draft = draftOf(ID, call, "words", target);
        if (target === fit) assert.equal(draft.call, call, `${call} on a ${target.kind}`);
        else assert.equal(draft, null, `${call} on a ${target.kind}`);
      }
    }
    // A call av does not have fits nothing, and neither does a name every object answers to.
    for (const target of [PASSAGE, THOUGHT, NOTE]) {
      assert.equal(draftOf(ID, "shout", "words", target), null);
      assert.equal(draftOf(ID, "constructor", "words", target), null);
    }
  });

  it("trims the text typed, and sends a call's label when nothing was typed", () => {
    assert.equal(draftOf(ID, "ask", "  why this\nand that?  \n", PASSAGE).text, "why this\nand that?");
    assert.equal(draftOf(ID, "challenge", "", PASSAGE).text, "Riddle this");
    assert.equal(draftOf(ID, "ask", " \n\t ", PASSAGE).text, "Ask");
    assert.equal(draftOf(ID, "draw", "", PASSAGE).text, "Draw");
    assert.equal(draftOf(ID, "reply", "", THOUGHT).text, "Reply");
    assert.equal(draftOf(ID, "chat", "", NOTE).text, "Chat");
  });

  it("names why av would refuse a draft, or null when it would not", () => {
    const ask = (text, quote) => draftOf(ID, "ask", text, { ...PASSAGE, quote });
    assert.equal(fits(ask("ten chars!", "five!"), LIMITS), null);
    assert.equal(fits(ask("eleven char", "five!"), LIMITS), "This message is over 10 characters. Shorten it.");
    assert.equal(fits(ask("ten chars!", "six!!!"), LIMITS), "This passage is over 5 characters. Select less.");
    // A reply and a message on the note have no passage to be over.
    assert.equal(fits(draftOf(ID, "reply", "ten chars!", THOUGHT), LIMITS), null);
    assert.equal(fits(draftOf(ID, "chat", "eleven char", NOTE), LIMITS), "This message is over 10 characters. Shorten it.");
    // av counts characters: ten emoji are ten, though a string holds each as two units.
    assert.equal(fits(ask("🚀".repeat(10), "🚀".repeat(5)), LIMITS), null);
    assert.equal(fits(ask("🚀".repeat(11), "five!"), LIMITS), "This message is over 10 characters. Shorten it.");
    assert.equal(fits(ask("ten chars!", "🚀".repeat(6)), LIMITS), "This passage is over 5 characters. Select less.");
  });

  it("sends each draft with the keys its call takes and no other", () => {
    const drafts = Object.freeze([
      Object.freeze({ ...draftOf(ID, "challenge", "", PASSAGE), thought: 3, kept: "by the page" }),
      Object.freeze({ ...draftOf("a".repeat(24), "reply", "p99 was 900", THOUGHT), quote: "any list", lines: "12", gone: false }),
      Object.freeze({ ...draftOf("b".repeat(24), "chat", "read it all", NOTE), thought: 3, prefix: "x", suffix: "y" }),
    ]);
    assert.deepEqual(bodyOf(drafts), {
      calls: [
        { id: ID, call: "challenge", text: "Riddle this", quote: "any list", lines: "12-13", prefix: "works on ", suffix: ", sorted" },
        { id: "a".repeat(24), call: "reply", text: "p99 was 900", thought: 3 },
        { id: "b".repeat(24), call: "chat", text: "read it all" },
      ],
    });
    assert.deepEqual(bodyOf([]), { calls: [] });
  });

  it("leaves out of a turn a draft whose thought is gone", () => {
    const kept = draftOf(ID, "chat", "read it all", NOTE);
    const gone = { ...draftOf("a".repeat(24), "reply", "p99 was 900", THOUGHT), gone: true };
    assert.deepEqual(bodyOf([gone, kept]), { calls: [{ id: ID, call: "chat", text: "read it all" }] });
    assert.deepEqual(bodyOf([gone]), { calls: [] });
  });

  it("takes for a draft what draftOf makes, and nothing malformed", () => {
    const made = [draftOf(ID, "challenge", "", PASSAGE), draftOf(ID, "reply", "more", THOUGHT), draftOf(ID, "chat", "hello", NOTE)];
    for (const draft of made) assert.equal(isDraft(draft), true, draft.call);
    // A passage with no lines, or with nothing before or after it, is still one.
    assert.equal(isDraft({ ...made[0], lines: "", prefix: "", suffix: "" }), true);
    assert.equal(isDraft({ ...made[1], gone: true }), true);
    const malformed = {
      "nothing": null,
      "a string": "chat",
      "a list": [made[2]],
      "no id": { call: "chat", text: "hello" },
      "an id of another form": { ...made[2], id: "ABCDEF0123456789ABCDEF01" },
      "an id too short": { ...made[2], id: "abc" },
      "an id that is no text": { ...made[2], id: 7 },
      "a call av does not have": { ...made[2], call: "shout" },
      "a call that is a name every object answers to": { ...made[2], call: "constructor" },
      "a call that is no text": { ...made[2], call: ["chat"] },
      "no text": { id: ID, call: "chat" },
      "a text of white space": { ...made[2], text: " \n" },
      "a passage call with no quote": { id: ID, call: "ask", text: "why?", lines: "12", prefix: "", suffix: "" },
      "a passage call with an empty quote": { ...made[0], quote: " " },
      "a passage call whose lines are no text": { ...made[0], lines: 12 },
      "a passage call with nothing before it": { id: ID, call: "draw", text: "Draw", quote: "any list", lines: "12", suffix: "" },
      "a reply to no thought": { id: ID, call: "reply", text: "more" },
      "a reply to a thought named in text": { ...made[1], thought: "3" },
      "a reply to a thought that is no whole number": { ...made[1], thought: 3.5 },
    };
    for (const [what, draft] of Object.entries(malformed)) assert.equal(isDraft(draft), false, what);
  });
});
