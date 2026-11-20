// The one store of a riddle note's page: everything the page decides on is held here once, and a
// view draws what it holds. `reduce` answers the state an action makes of a state, and writes into
// neither. `store` holds a state, takes actions and tells its listeners when the state changed.
// It touches no page, so node runs it. A sentence it sets is one of words.js.
//
// The state:
//   layout          the layout the server named when the page loaded
//   thoughts, rev   the thoughts as the server sent them last, and the revision of their file
//   setup           the note's setup values, or null
//   said            why the thoughts could not be read, "" when they were
//   agentConnected  whether an agent has the note open; null while not known
//   target          what the next message is about: {kind: "note"},
//                   {kind: "passage", quote, prefix, suffix, lines} or {kind: "thought", id}
//   drafts          the calls that wait for Send, as turn.js makes them
//   sending         a turn is under way
//   alert           what went wrong; it stays until the next Send
//   status          everything else av says; the two never share a line
//   undo            {id} of the thought a dismiss can still be undone for, or null
//   lit             the id of the thought whose passage is lit, or null

import { isDraft } from "./turn.js";
import * as words from "./words.js";

const NOTE = Object.freeze({ kind: "note" });

/** The state of a page that has loaded nothing yet. */
export function initial() {
  return {
    layout: "riddle", thoughts: [], rev: "", setup: null, said: "", agentConnected: null,
    target: NOTE, drafts: [], sending: false, alert: "", status: "", undo: null, lit: null,
  };
}

// Whether two values are as each other: the same value, or lists or objects whose parts are.
// Thoughts arrive as new objects each time, so this is how an answer that changed nothing is known.
function same(one, other) {
  if (one === other) return true;
  if (one === null || other === null || typeof one !== "object" || typeof other !== "object") return false;
  if (Array.isArray(one) !== Array.isArray(other)) return false;
  const keys = Object.keys(one);
  if (keys.length !== Object.keys(other).length) return false;
  return keys.every((key) => Object.hasOwn(other, key) && same(one[key], other[key]));
}

// The state with `changes`. A value that is as the one held is no change, and with none the answer
// is the state it was given: a listener is told of a change and of nothing else.
function put(state, changes) {
  const differing = Object.entries(changes).filter(([key, value]) => !same(state[key], value));
  return differing.length ? { ...state, ...Object.fromEntries(differing) } : state;
}

// The ids of the thoughts a reply can join: those the page holds that are not dismissed.
function thereIn(thoughts) {
  return new Set(thoughts.filter((thought) => thought.state !== "dismissed").map((thought) => thought.id));
}

// The drafts as the thoughts leave them. A reply to a thought that is not there is `gone`, so it is
// left out of a turn that would be refused whole over it, and is not `gone` once the thought is back.
function marked(drafts, there) {
  return drafts.map(({ gone, ...draft }) => {
    return draft.call === "reply" && !there.has(draft.thought) ? { ...draft, gone: true } : draft;
  });
}

// The state when thoughts arrive, with the `changes` their action makes beside them. They were
// read, so nothing says they could not be. A bar that pointed at a thought that is not there
// points at the whole note, and the status says so after what the action itself says.
function arrived(state, thoughts, rev, changes = {}) {
  const there = thereIn(thoughts);
  const target = changes.target ?? state.target;
  const lost = target.kind === "thought" && !there.has(target.id);
  return put(state, {
    ...changes,
    thoughts,
    rev,
    said: "",
    drafts: marked(changes.drafts ?? state.drafts, there),
    ...(lost && { target: NOTE, status: [changes.status, words.targetGone()].filter(Boolean).join(" ") }),
  });
}

/** The state after an action {type, ...}. One of a type it does not know, or that changes nothing, answers the state given. */
export function reduce(state, action) {
  switch (action.type) {
    case "loaded":
      return arrived(state, action.thoughts, action.rev, { layout: action.layout, setup: action.setup ?? null });
    case "thoughts":
      return arrived(state, action.thoughts, action.rev);
    case "doc":
      // A re-render of the note comes with its thoughts, or with null and why they could not be
      // read: the ones shown then stay. One that comes with neither is of no riddle note.
      if (action.thoughts === null) return put(state, { said: action.said });
      return Array.isArray(action.thoughts) ? arrived(state, action.thoughts, action.thoughtsRev) : state;
    case "thread":
      return put(state, { agentConnected: action.agentConnected ?? null });
    case "target":
      return put(state, { target: action.target });
    case "untarget":
      return put(state, { target: NOTE });
    case "draft":
      // The most drafts of a turn is the caller's number: this file holds no cap of its own.
      if (state.drafts.length >= action.limit) return put(state, { alert: words.full(action.limit) });
      return put(state, { drafts: marked([...state.drafts, action.draft], thereIn(state.thoughts)) });
    case "undraft":
      return put(state, { drafts: state.drafts.filter((draft) => draft.id !== action.id) });
    case "drafts": {
      // What storage held may be anything: only what is a draft is taken.
      const held = Array.isArray(action.drafts) ? action.drafts.filter(isDraft) : [];
      return put(state, { drafts: marked(held, thereIn(state.thoughts)) });
    }
    case "sending":
      return put(state, { sending: true, alert: "" });
    case "sent":
      return arrived(state, action.thoughts, action.rev, {
        agentConnected: action.agentConnected ?? null,
        drafts: [],
        sending: false,
        target: NOTE,
        status: words.sent(action.count, action.agentConnected),
      });
    case "refused":
      return put(state, { sending: false, alert: action.said });
    case "unanswered":
      return put(state, { sending: false, alert: words.unanswered() });
    case "pressed":
      // The status is this press's: "Dismissed." stays until the next press and no longer.
      return arrived(state, action.thoughts, action.rev, {
        undo: action.undo ?? null,
        status: action.undo ? words.dismissed() : "",
      });
    case "press-refused":
      return put(state, { alert: action.said });
    case "lit":
      return put(state, { lit: action.id ?? null });
    case "say":
      return put(state, { status: action.status });
    default:
      return state;
  }
}

/** A store of `state` under `reduce`: {get, send, listen}. `listen(fn)` answers the function that stops it. */
export function store(reduce, state) {
  // An entry a listen, so the same function listening twice is told twice and stopped one at a time.
  const listeners = new Set();
  return {
    get: () => state,
    send(action) {
      const before = state;
      state = reduce(state, action);
      if (state === before) return;
      for (const listener of listeners) listener.fn(state, before);
    },
    listen(fn) {
      const listener = { fn };
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}
