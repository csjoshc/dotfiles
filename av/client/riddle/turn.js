// What a turn sends. The owner makes a call (challenge, ask, draw, reply or chat) on what the bar
// points at: a passage, a thought or the whole note. A call waits as a draft until Send, and a turn
// is every draft sent at once. Each draft goes under an id its page made, so a turn sent twice is
// filed once. This file makes a draft, says whether av would take it, and builds the turn's body.
// It touches no page, and the bytes of an id are handed in, so node runs it.

import * as words from "./words.js";

/** What each call's button says. A call made with nothing typed is sent with these words as its text. */
export const LABELS = { challenge: "Riddle this", ask: "Ask", draw: "Draw", reply: "Reply", chat: "Chat" };

// What each call is made on, and the keys it carries past `id`, `call` and `text`.
const ON_A_PASSAGE = { on: "passage", carries: ["quote", "lines", "prefix", "suffix"] };
const CALLS = {
  challenge: ON_A_PASSAGE,
  ask: ON_A_PASSAGE,
  draw: ON_A_PASSAGE,
  reply: { on: "thought", carries: ["thought"] },
  chat: { on: "note", carries: [] },
};
// The form av takes for an id (`_ID` in av/avlib/kinds.py).
const ID = /^[0-9a-f]{24}$/;

const isText = (value) => typeof value === "string";
// Not `in`: every object answers to "constructor".
const isCall = (value) => isText(value) && Object.hasOwn(CALLS, value);
// How many characters av counts in a text: whole characters, as the server does, where a string
// here holds an emoji as two units.
const characters = (text) => [...text].length;

/** Twelve bytes as an id: 24 lower-case hex characters. The caller draws the bytes. */
export function newId(bytes) {
  // Array.from, not bytes.map: a typed array's map would turn each pair of digits back into a number.
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** The call Add makes on what the bar points at: a question on a passage, a reply in a thought, a message on the note. */
export function callFor(target) {
  if (target.kind === "passage") return "ask";
  return target.kind === "thought" ? "reply" : "chat";
}

/** The draft of a call on a target, or null when the call is not one made on that kind of target. */
export function draftOf(id, call, text, target) {
  if (!isCall(call) || CALLS[call].on !== target.kind) return null;
  const draft = { id, call, text: text.trim() || LABELS[call] };
  if (call === "reply") return { ...draft, thought: target.id };
  if (call === "chat") return draft;
  return { ...draft, quote: target.quote, lines: target.lines, prefix: target.prefix, suffix: target.suffix };
}

/** Whether a value is a draft as `draftOf` makes one: what storage held is checked with this before it is used. */
export function isDraft(value) {
  if (value === null || typeof value !== "object" || !isCall(value.call)) return false;
  if (!isText(value.id) || !ID.test(value.id) || !isText(value.text) || !value.text.trim()) return false;
  if (value.call === "reply") return Number.isSafeInteger(value.thought);
  if (value.call === "chat") return true;
  return isText(value.quote) && value.quote.trim() !== "" && [value.lines, value.prefix, value.suffix].every(isText);
}

/** Null, or the sentence that says why av would refuse the draft: `limits` are the caps the page carries. */
export function fits(draft, limits) {
  if (characters(draft.text) > limits.text) return words.textOver(limits.text);
  const longest = limits.args.riddle.selection;
  return isText(draft.quote) && characters(draft.quote) > longest ? words.quoteOver(longest) : null;
}

/** The body of a turn: a call for each draft whose thought is still there, with the keys its call takes and no other. */
export function bodyOf(drafts) {
  const going = drafts.filter((draft) => !draft.gone);
  return {
    calls: going.map((draft) => {
      const call = { id: draft.id, call: draft.call, text: draft.text };
      for (const key of CALLS[draft.call].carries) call[key] = draft[key];
      return call;
    }),
  };
}
