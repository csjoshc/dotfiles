// The sentences of words.js, word for word: those more than one view of a riddle note's page says,
// or that name a state of the page. What is pinned here is what the owner reads. A view's own
// control names are constants of the view, and its component test pins them.
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import * as words from "../../../../av/client/riddle/words.js";

// A thought as the server sends one: about a passage, or about the whole note when its quote is null.
const thought = (more = {}) => ({
  id: 3, quote: "p50 latency dropped", lines: "9", state: "open", messages: [], here: true, waiting: false, ...more,
});

// 200 characters, no two of its ten-character groups alike, so a cut one character off shows.
const LONG = Array.from({ length: 20 }, (_, n) => `<group ${String(n).padStart(2, "0")}>`).join("");
const FIRST_80 = "<group 00><group 01><group 02><group 03><group 04><group 05><group 06><group 07>";

describe("the words of the page", () => {
  it("names who spoke a line", () => {
    assert.equal(words.speaker({ by: "riddle", text: "Which p50?" }), "riddle");
    assert.equal(words.speaker({ by: "you", text: "The search one." }), "You");
  });

  it("says what a thought is about", () => {
    assert.equal(words.about(thought()), "About “p50 latency dropped”");
    assert.equal(words.about(thought({ quote: null, lines: "" })), "About the whole note");
  });

  it("cuts a long quote to its first 80 characters and an ellipsis", () => {
    assert.equal(LONG.length, 200);
    assert.equal(FIRST_80.length, 80);
    assert.equal(words.about(thought({ quote: LONG })), `About “${FIRST_80}…”`);
    // A quote of exactly 80 is whole, and has no ellipsis.
    assert.equal(words.about(thought({ quote: FIRST_80 })), `About “${FIRST_80}”`);
    // The cut counts characters: an emoji is one, and is never cut in half.
    const emoji = "🚀".repeat(81);
    assert.equal(words.about(thought({ quote: emoji })), `About “${"🚀".repeat(80)}…”`);
  });

  it("says the states of a card, in order", () => {
    assert.deepEqual(words.states(thought()), []);
    assert.deepEqual(words.states(thought({ waiting: true })), ["Waiting for riddle"]);
    assert.deepEqual(words.states(thought({ waiting: true }), true), ["Waiting — no agent connected"]);
    assert.deepEqual(words.states(thought({ state: "resolved" }), true), ["Resolved"]);
    assert.deepEqual(words.states(thought({ state: "resolved" })), ["Resolved"]);
    assert.deepEqual(words.states(thought({ state: "dismissed" })), ["Dismissed"]);
    assert.deepEqual(words.states(thought({ here: false })), ["These words are no longer in the note"]);
    assert.deepEqual(words.states(thought({ waiting: true, state: "resolved", here: false })), [
      "Waiting for riddle",
      "Resolved",
      "These words are no longer in the note",
    ]);
  });

  it("says what the next message is about", () => {
    const thoughts = [thought(), thought({ id: 4, quote: null, lines: "" }), thought({ id: 5, quote: LONG })];
    assert.equal(words.targetOf({ kind: "note" }, thoughts), "On: the whole note");
    const passage = { kind: "passage", quote: "any list", prefix: "works on ", suffix: ".", lines: "12" };
    assert.equal(words.targetOf(passage, thoughts), "On: “any list”");
    assert.equal(words.targetOf({ ...passage, quote: LONG }, thoughts), `On: “${FIRST_80}…”`);
    assert.equal(words.targetOf({ kind: "thought", id: 3 }, thoughts), "Reply to thought 3: “p50 latency dropped”");
    assert.equal(words.targetOf({ kind: "thought", id: 5 }, thoughts), `Reply to thought 5: “${FIRST_80}…”`);
    // A thought on the whole note has no words to quote, and one the page does not hold has only its number.
    assert.equal(words.targetOf({ kind: "thought", id: 4 }, thoughts), "Reply to thought 4: the whole note");
    assert.equal(words.targetOf({ kind: "thought", id: 9 }, thoughts), "Reply to thought 9");
  });

  it("labels Send with how many drafts go", () => {
    const draft = (more = {}) => ({ id: "0123456789abcdef01234567", call: "chat", text: "hello", ...more });
    assert.equal(words.sendLabel([], false), "Send");
    assert.equal(words.sendLabel([draft()], false), "Send 1");
    assert.equal(words.sendLabel([draft(), draft(), draft()], false), "Send 3");
    assert.equal(words.sendLabel([draft(), draft(), draft()], true), "Sending…");
    assert.equal(words.sendLabel([], true), "Sending…");
    // A draft whose thought is gone is left out of the turn, so it is not counted.
    const gone = draft({ call: "reply", thought: 3, gone: true });
    assert.equal(words.sendLabel([draft(), gone], false), "Send 1");
    assert.equal(words.sendLabel([gone], false), "Send");
  });

  it("says what was sent, and whether an agent is there to answer", () => {
    assert.equal(words.sent(2, true), "Sent 2. riddle answers at its next turn.");
    assert.equal(words.sent(2, false), "Sent 2. They're answered when an agent opens this note.");
    assert.equal(words.sent(1, true), "Sent 1. riddle answers at its next turn.");
    assert.equal(words.sent(1, false), "Sent. It's answered when an agent opens this note.");
    // Not known: it says what it knows.
    assert.equal(words.sent(2, null), "Sent 2.");
  });

  it("says of a full turn that was sent that the text in the field was left out", () => {
    const left = "The text in the field was left out: add it now.";
    assert.equal(words.sentWithout(50, true), `Sent 50. riddle answers at its next turn. ${left}`);
    assert.equal(words.sentWithout(50, false), `Sent 50. They're answered when an agent opens this note. ${left}`);
    assert.equal(words.sentWithout(2, null), `Sent 2. ${left}`);
  });

  it("says who answers, for the setup bar", () => {
    assert.equal(words.answers(true), "Answers: at the agent's next turn");
    assert.equal(words.answers(false), "Answers: no agent has this note open");
    assert.equal(words.answers(null), "");
    assert.equal(words.answers(undefined), "");
  });

  it("says which step of a drawing is shown", () => {
    assert.equal(words.stepOf(2, 4), "Step 2 of 4");
    assert.equal(words.stepOf(1, 1), "Step 1 of 1");
  });

  it("says in the margin that a thought was dismissed", () => {
    assert.equal(words.dismissed(), "Dismissed.");
  });

  it("says what went wrong or changed, for the bar's two lines", () => {
    assert.equal(words.full(50), "This turn is full: it holds 50 drafts. Send them or remove one, then add this one.");
    assert.equal(words.unanswered(), "No answer came. Your drafts are kept: send again, and nothing is filed twice.");
    assert.equal(words.targetGone(), "The thought you were replying to is gone. Your next message is on the whole note.");
    assert.equal(words.textOver(10000), "This message is over 10,000 characters. Shorten it.");
    assert.equal(words.quoteOver(3000), "This passage is over 3,000 characters. Select less.");
  });

  it("counts the thoughts riddle answered outside the window, one or many", () => {
    assert.equal(words.fresh(1), "1 new thought");
    assert.equal(words.fresh(2), "2 new thoughts");
    assert.equal(words.fresh(3), "3 new thoughts");
    assert.equal(words.fresh(1200), "1,200 new thoughts");
  });

  it("says that a press on a thought got no answer, in words of its own and none of Send's", () => {
    assert.equal(words.pressUnanswered(), "No answer came. If the thought is as it was, press again.");
    assert.ok(!/draft|send|filed/i.test(words.pressUnanswered()));
    // Each of the three says first what happened, in the same words.
    for (const said of [words.unanswered(), words.pressUnanswered(), words.unread()]) assert.ok(said.startsWith("No answer came. "), said);
  });

  it("says that a copy got no answer, in words of its own and none of Send's", () => {
    assert.equal(words.copyUnanswered(), "No answer came, so nothing was copied. Try again.");
    assert.ok(!/draft|send|filed/i.test(words.copyUnanswered()));
  });

  it("says in the margin that the thoughts could not be read, in words of its own and none of Send's", () => {
    assert.equal(words.unread(), "No answer came. This note's thoughts could not be read: the page tries again, or reload it.");
    assert.ok(!/draft|send/i.test(words.unread()));
  });

  it("says how to use the page in one sentence of 15 to 25 words", () => {
    const help = words.help();
    const count = help.split(/\s+/).length;
    assert.ok(count >= 15 && count <= 25, `${count} words`);
    // One sentence: its only full stop ends it.
    assert.equal(help.indexOf("."), help.length - 1);
    assert.equal(help, "Select words in the note to call riddle on them, or type in the bottom bar; one press of Send sends every draft.");
  });

  it("explains the page in sections, the keys among them", () => {
    const sections = words.helpSections();
    assert.deepEqual(sections.map(({ title }) => title), ["Calls", "Thoughts", "Answers", "Setup", "Drawings", "Export", "Keys"]);
    for (const section of sections) {
      assert.deepEqual(Object.keys(section), ["title", "text"]);
      assert.ok(typeof section.text === "string" && section.text.endsWith("."), section.title);
    }
    const text = Object.fromEntries(sections.map((one) => [one.title, one.text]));
    // The keys are all there: those of the note, of the field and back from it, of Send, and of the menu.
    assert.equal(text.Keys, [
      "With the keyboard, Tab to the note, move between passages with the arrow keys, and press Enter for the calls.",
      "Press / to go to the field in the bar, and Esc to go back to where you were.",
      "Cmd or Ctrl with Enter sends.",
      "Esc closes the menu.",
    ].join(" "));
    // Each call of the menu is named as its button names it, and so is every setup value.
    for (const label of ["Riddle this", "Ask", "Draw", "Add", "Send"]) assert.ok(text.Calls.includes(label), label);
    for (const label of ["Reply", "Resolve", "Reopen", "Dismiss", "Show passage"]) assert.ok(text.Thoughts.includes(label), label);
    // The bar's line for the thoughts answered out of view is named in the words the bar shows.
    assert.ok(text.Thoughts.endsWith("When riddle answers out of view, the bar says “1 new thought”, and its Show goes to it."));
    // What a card says while no agent has the note open is named, and so is how to connect one.
    assert.ok(text.Answers.includes(`“${words.UNHEARD}”`) && text.Answers.includes("av doc"));
    for (const label of ["Goal", "Tell", "Persona", "Voice", "Speaks up"]) assert.ok(text.Setup.includes(label), label);
    assert.ok(text.Drawings.includes("Back") && text.Drawings.includes("Next"));
    assert.ok(text.Export.includes("Markdown"));
    // Each section stays short enough to read at a glance.
    for (const section of sections) {
      const count = section.text.split(/\s+/).length;
      assert.ok(count <= 120, `${section.title}: ${count} words`);
    }
  });
});
