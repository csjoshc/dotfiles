// The one store of a riddle note's page: everything the page decides on is held here once, and a
// view draws what it holds. `reduce` answers the state an action makes of a state, and writes into
// neither. `store` holds a state, takes actions and tells its listeners when the state changed.
// It touches no page, so node runs it. A sentence it sets is one of words.js.
//
// The state:
//   thoughts, rev   the newest thoughts the server sent, and the revision of their file
//   gen             how many times thoughts arrived by a live event or an answer's replaced them:
//                   what tells an answer that is late
//   drawn           how many times the note's text was drawn again: a view places its marks at each
//   setup           the note's setup values, or null
//   noteRev         the revision of the note the page drew, which a setup save is guarded by
//   said            why the thoughts could not be read, "" when they were
//   unreadKind      the refusal's kind for that read: a foreign or newer file offers a way out, "" for none
//                   (the recovery is Bar.jsx's, and a thought that arrives clears both)
//   agentConnected  whether an agent has the note open; null while not known
//   harness         the harness answering there ("claude", "codex", ...), or null
//   boundSession    the session the note is bound to, or null
//   target          what the next message is about: {kind: "note"},
//                   {kind: "passage", quote, prefix, suffix, lines} or {kind: "thought", id}
//   drafts          the calls that wait for Send, as turn.js makes them
//   sending         a turn is under way
//   alerts          what went wrong and still stands, oldest first, one of a kind at most:
//                   {of, said}, where `of` is "turn" (a Send, with the `ids` of the drafts it
//                   posted), "press" (a press on a thought, or an export) or "draft" (a draft the
//                   turn had no room for)
//   alert           the sentence the bar shows: the newest of `alerts`, "" with none. When that
//                   one is taken back, the one before it shows again
//   status          everything else av says; the two never share a line
//   saidAt          how many sentences the status has said: one said twice in a row is counted
//                   twice, so a view can tell it was said again
//   undo            {id} of the thought a dismiss can still be undone for, or null
//   lit             the id of the thought whose passage is lit, or null
//   shown           the ids of the dismissed thoughts still drawn as cards: those riddle declined
//                   while this page watched. Never kept: at the next load they are dismissed only
//   fresh           the ids of the thoughts riddle answered while their card was outside the
//                   window, in the order they came, until the owner has seen each. Never kept
//
// Thoughts come from live events (`thoughts`, `doc`) and from the answers to the page's own requests
// (`loaded`, `sent`, `pressed`). A live event that arrives while a request is under way is newer
// than its answer, and a revision cannot tell: it is a hash, which says equal or not and never
// which is newer. So a caller puts in the answer's action as `gen` what `store.get().gen` was as its
// request went out; the page sends one request at a time (`inTurn`, api.js), since no rule here can
// order two answers begun at one `gen`. An answer whose `gen` is no longer the state's replaces
// no thought, and the rest of it is taken. `sent`, `refused` and `unanswered` name in `ids` the
// drafts their turn posted.
// A live event counts though its thoughts are as the ones held, so `thoughts` and `doc` always
// answer a new state.
//
// An alert goes with the next Send, and before that when what it is of stands no longer: a
// press's when a press works, a draft's when a draft is taken or the turn holds fewer than it did,
// a turn's when no draft of that turn waits any more (each was filed, as thoughts that arrive
// show, or removed). Alerts of different kinds are held apart, so one that goes takes no other
// with it: what a Send was answered with shows again once the press that was refused over it
// works. The one alert a Send leaves is its own: `sending` says in `left` that its turn was full
// and goes without the text typed, and the alert that says so stays while the turn is under way.
// Sent, the turn is full no longer: the alert goes with its drafts and, with `left`, `sent` says
// in the status that the text in the field was left out.

import { fits, isDraft } from "./turn.js";
import * as words from "./words.js";

const NOTE = Object.freeze({ kind: "note" });

/** The state of a page that has loaded nothing yet. */
export function initial() {
  return {
    thoughts: [], rev: "", gen: 0, drawn: 0, setup: null, noteRev: "", said: "", unreadKind: "", agentConnected: null, harness: null, boundSession: null,
    target: NOTE, drafts: [], sending: false, alert: "", alerts: [], status: "", saidAt: 0, undo: null, lit: null, shown: [], fresh: [],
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

// The change that sets `name` to `value` when it is text, and nothing for any other value.
const textChange = (name, value) => (typeof value === "string" ? { [name]: value } : {});

// The alerts but for the one of a kind.
const without = (alerts, of) => alerts.filter((one) => one.of !== of);

// The alerts with one more, {of, said} and for a turn's its `ids`: it is the newest, and takes the
// place of the one of its kind. One with no sentence only takes that one back.
function alerting(alerts, alert) {
  return alert.said ? [...without(alerts, alert.of), alert] : without(alerts, alert.of);
}

// The alerts that still stand when the drafts were `before` and are `drafts`. That a turn is full
// stands while it holds as many drafts as it did. What a Send was answered with stands while a
// draft of its turn waits: with each one filed or removed, nothing is left to send again.
function standing(alerts, before, drafts) {
  const waiting = new Set(drafts.map((draft) => draft.id));
  return alerts.filter((one) => {
    if (one.of === "draft") return drafts.length >= before.length;
    return one.of !== "turn" || one.ids.some((id) => waiting.has(id));
  });
}

// The state with `changes`. A value that is as the one held is no change, and with none the answer
// is the state it was given: a listener is told of a change and of nothing else. What follows
// from a change is set here, so no action can forget it: the alerts are those that still stand
// with the drafts as they are now, the bar shows the newest of them, and a sentence for the
// status is counted, so the one held said again is a change too.
function put(state, changes) {
  const next = { ...changes };
  if (changes.alerts || changes.drafts) {
    next.alerts = standing(changes.alerts ?? state.alerts, state.drafts, changes.drafts ?? state.drafts);
    next.alert = next.alerts.at(-1)?.said ?? "";
  }
  if (changes.status) next.saidAt = state.saidAt + 1;
  const differing = Object.entries(next).filter(([key, value]) => !same(state[key], value));
  return differing.length ? { ...state, ...Object.fromEntries(differing) } : state;
}

// The ids of the thoughts a reply can join: those the page holds that are not dismissed, and the
// dismissed ones it still draws as cards (`shown`).
function thereIn(thoughts, shown) {
  return new Set(thoughts.filter((thought) => thought.state !== "dismissed" || shown.includes(thought.id)).map((thought) => thought.id));
}

// Whether riddle declined a thought between `old`, as the page held it, and `now`: a message of it
// waited while it was not dismissed, and is marked `none`. The server dismisses such a thought at
// once. A press of the owner's dismisses one too, and leaves its message waiting.
function declined(old, now) {
  if (!old || old.state === "dismissed") return false;
  const waited = new Set(old.messages.filter((message) => message.waiting).map((message) => message.request));
  return now.messages.some((message) => message.none && waited.has(message.request));
}

// The dismissed thoughts that stay drawn as cards once `thoughts` arrive: the ones that were, and
// the ones riddle declined just now, so the owner sees the answer to their call. One that is open
// again, or that the first thoughts brought as dismissed already, is not among them.
function shownIn(state, thoughts) {
  const held = new Map(state.thoughts.map((thought) => [thought.id, thought]));
  const stays = (thought) => state.shown.includes(thought.id) || declined(held.get(thought.id), thought);
  return thoughts.filter((thought) => thought.state === "dismissed" && stays(thought)).map((thought) => thought.id);
}

// The drafts as the thoughts leave them. A reply to a thought that is not there is `gone`, so it is
// left out of a turn that would be refused whole over it, and is not `gone` once the thought is back.
function marked(drafts, there) {
  return drafts.map(({ gone, ...draft }) => {
    return draft.call === "reply" && !there.has(draft.thought) ? { ...draft, gone: true } : draft;
  });
}

// The ids the note holds a message under: a call is filed as a message whose `request` is the id of
// its draft, and the answer to it names the same.
function filedIn(thoughts) {
  return new Set(thoughts.flatMap((thought) => thought.messages.map((message) => message.request)));
}

// The drafts a refused turn leaves as they are, but for the ones its sentence is about: those carry
// it, so the owner sees which row to fix. No id given is every draft as it was.
function blaming(drafts, action) {
  if (!action.blamed?.length) return drafts;
  const said = action.blamedSaid ?? action.said;
  return drafts.map((draft) => (action.blamed.includes(draft.id) ? { ...draft, refused: said } : draft));
}

// The kind of a failed read, or "" when the answer named none.
const kindOf = (action) => action.kind ?? "";

// The drafts with a refused turn's sentence taken back, as a Send takes it: each is checked again.
function unchecked(drafts) {
  return drafts.map(({ refused, ...draft }) => draft);
}

// The lines of a note a passage is on, as av names them: none, "12" or "12-14" (`_LINES` in
// av/avlib/riddle/thoughts.py).
const LINES = /^(?:[0-9]{1,9}(?:-[0-9]{1,9})?)?$/;

// Whether a text is longer than a cap, counted in whole characters as the server counts them. One
// that has no cap is never over it.
const over = (text, cap) => cap !== undefined && [...text].length > cap;

// What storage held as the bar's target, as a target of the store's, or null when it is none: a
// passage with its words around it and its lines, or a thought by its id. The whole note is where
// the bar is anyway. Storage may hold anything, so a target is held to what the page itself would
// make: a thought's id is a positive whole number, a passage's lines are lines, and its quote and
// the words around it are within the caps `limits` names for a riddle call's, when it names any.
function targetKept(held, limits) {
  if (held === null || typeof held !== "object") return null;
  if (held.kind === "thought") return Number.isSafeInteger(held.id) && held.id > 0 ? { kind: "thought", id: held.id } : null;
  const { quote, prefix, suffix, lines } = held;
  if (held.kind !== "passage" || ![quote, prefix, suffix, lines].every((part) => typeof part === "string")) return null;
  const caps = limits?.args.riddle ?? {};
  const long = over(quote, caps.selection) || over(prefix, caps.prefix) || over(suffix, caps.suffix);
  return quote.trim() !== "" && LINES.test(lines) && !long ? { kind: "passage", quote, prefix, suffix, lines } : null;
}

// What storage held that is a draft this page takes: a draft over one of av's caps would have its
// whole turn refused, so it is left out and nothing is said. The caps are the caller's (`limits`):
// this file holds none of its own. A passage draft's lines and the words around its quote are held
// to what a kept target is.
function takenFrom(drafts, limits) {
  const onPassage = (one) => one.call === "chat" || one.call === "reply" || targetKept({ ...one, kind: "passage" }, limits);
  return Array.isArray(drafts) ? drafts.filter((one) => isDraft(one) && !(limits && fits(one, limits)) && onPassage(one)) : [];
}

// The changes a keep makes. A load puts the bar back only on a target that is one; a write of
// another tab of this note (`exact`) is taken as it was, the whole note when it named none, so this
// page shows what that tab showed.
function keptDrafts(state, action) {
  const drafts = marked(takenFrom(action.drafts, action.limits), thereIn(state.thoughts, state.shown));
  const target = targetKept(action.target, action.limits);
  return action.exact ? { drafts, target: target ?? NOTE } : { drafts, ...(target && { target }) };
}

// What is left of the fresh ids, the drafts and the bar's target when only the thoughts in `there`
// can be replied to. A bar that pointed at a thought that is not there points at the whole note,
// and the status says so after what the action itself `said`.
function leftBy(state, there, drafts = state.drafts, said = "") {
  const lost = state.target.kind === "thought" && !there.has(state.target.id);
  return {
    fresh: state.fresh.filter((id) => there.has(id)),
    drafts: marked(drafts, there),
    ...(lost && { target: NOTE, status: [said, words.targetGone()].filter(Boolean).join(" ") }),
  };
}

const stillDismissed = (thoughts, undo) => thoughts.some((thought) => thought.id === undo.id && thought.state === "dismissed");

// What a thread event says of the session answering the note, or nulls while the server says none.
function heard(action) {
  return {
    agentConnected: action.agentConnected ?? null,
    harness: action.harness ?? null,
    boundSession: action.boundSession ?? null,
  };
}

// The state when thoughts arrive, with the `changes` their action makes beside them. They were
// read, so nothing says they could not be. What pointed at a thought that is not there any more
// is left as `leftBy` says. A draft the note holds a message of was filed, though its answer never
// reached the page (a reload, a dropped connection), so it is not listed to be sent again. With
// the last draft of a turn gone that way, the alert that told the owner to send it again goes too.
function arrived(state, thoughts, rev, changes = {}) {
  const shown = shownIn(state, thoughts);
  const filed = filedIn(thoughts);
  const unfiled = (changes.drafts ?? state.drafts).filter((draft) => !filed.has(draft.id));
  const undo = state.undo && !stillDismissed(thoughts, state.undo) ? null : state.undo;
  return put(state, { undo, ...changes, thoughts, rev, said: "", unreadKind: "", shown, ...leftBy(state, thereIn(thoughts, shown), unfiled, changes.status) });
}

// The state after a live event brought thoughts. It is counted though they are as the ones held:
// the page presses Resolve, another page reopens the thought, and the event of the reopen comes
// with the thoughts shown before the press. Were it not counted, the answer to the press, which
// comes after it, would show the thought resolved while the note has it open.
function live(state, thoughts, rev, changes) {
  return { ...arrived(state, thoughts, rev, changes), gen: state.gen + 1 };
}

// The state after the answer to a request of the page's own, with the `changes` it makes whether
// or not its thoughts are taken. They are taken when nothing was counted since the request began:
// the answer's `gen` is still the state's. One that names no `gen` is late. Taken, they are
// counted when they or their revision are other than the ones held; an answer that changes
// nothing answers the state given, and no listener is told.
//
// Such an answer is not counted though the answer of a request begun with it may still come.
// Counted, it would make that one late when its request was handled after: a turn sent before the
// first read of a note with no thoughts came back, a press after a read made again. Not counted,
// it lets that one in when its request was handled before, and the two cases are the same actions
// in the same order: no rule here can tell them apart. So a view offers no press that changes
// nothing: Undo is drawn only for a thought that is still dismissed.
function answered(state, action, changes) {
  if (action.gen !== state.gen) return put(state, changes);
  const next = arrived(state, action.thoughts, action.rev, changes);
  return next.thoughts === state.thoughts && next.rev === state.rev ? next : { ...next, gen: state.gen + 1 };
}

/** The state after an action {type, ...}. One of a type it does not know, or that changes nothing, answers the state given. */
export function reduce(state, action) {
  switch (action.type) {
    case "loaded":
      // The read names the note's layout too. None of it is kept: the shell loads the page again
      // when the layout changes, and no view draws by it. `noteRev` is the revision a setup save
      // is guarded by.
      return answered(state, action, { setup: action.setup ?? null, ...textChange("noteRev", action.noteRev) });
    case "thoughts":
      return live(state, action.thoughts, action.rev);
    case "doc": {
      // A re-render of the note comes with its thoughts, or with null and why they could not be
      // read: the ones shown then stay. One that comes with neither is of no riddle note. Each is
      // counted whatever it came with: a passage may stand elsewhere in the text drawn now, though
      const drawn = { drawn: state.drawn + 1, ...textChange("noteRev", action.rev) };
      // A doc whose thoughts could not be read says why, and the kind it was refused with: a
      // foreign or newer file offers its recovery without a reload.
      if (action.thoughts === null) return put(state, { ...drawn, said: action.said, unreadKind: kindOf(action) });
      return Array.isArray(action.thoughts) ? live(state, action.thoughts, action.thoughtsRev, drawn) : put(state, drawn);
    }
    case "unread":
      // The page's own read failed: why is said, with the refusal's kind when the server named one
      // (a thoughts file that is foreign or of a newer av offers the owner a way out), and the note
      // was not drawn again.
      return put(state, { said: action.said, unreadKind: kindOf(action) });
    case "thread":
      return put(state, heard(action));
    case "target":
      return put(state, { target: action.target });
    case "untarget":
      return put(state, { target: NOTE });
    case "draft":
      // The most drafts of a turn is the caller's number: this file holds no cap of its own.
      if (state.drafts.length >= action.limit) return put(state, { alerts: alerting(state.alerts, { of: "draft", said: words.full(action.limit) }) });
      // One that is taken answers the alert of one that found no room.
      return put(state, {
        drafts: marked([...state.drafts, action.draft], thereIn(state.thoughts, state.shown)),
        alerts: without(state.alerts, "draft"),
      });
    case "undraft":
      // With one draft fewer the turn has room, and a turn none of whose drafts is left has
      // nothing to send again: `put` takes back the alert that said otherwise.
      return put(state, { drafts: state.drafts.filter((draft) => draft.id !== action.id) });
    case "drafts": {
      // What storage held may be anything: only what is a draft is taken, and the bar is put back
      // on what it was on only when that is a target. A thought it names may be gone: the thoughts
      // that arrive next say so, as for any target.
      return put(state, keptDrafts(state, action));
    }
    case "sending":
      // The bar goes back to the whole note here and not when the answer comes: what the owner
      // points at while the turn is under way is theirs to keep. A full turn went without the text
      // typed (`left`): the bar stays on what that text is on, for it is still in the field. What
      // went wrong before this Send is cleared, and so is what the status said before it (a copy's
      // "Copied."): the bar says what came of this Send. What this Send itself left out was said
      // just now, and stays.
      return put(state, {
        sending: true,
        status: "",
        // A draft sent again is checked again: what a turn refused it with is no longer the row's.
        drafts: unchecked(state.drafts),
        ...(action.left ? { alerts: state.alerts.filter((one) => one.of === "draft") } : { target: NOTE, alerts: [] }),
      });
    case "sent": {
      // The turn's drafts are gone from the list, so a turn that was full is full no longer and
      // `put` takes back the alert that said so. When this Send itself went without the text typed
      // (`left`), what is true now is said with what was sent: the text is still in the field.
      const ids = new Set(action.ids);
      const says = action.left ? words.sentWithout : words.sent;
      return answered(state, action, {
        drafts: state.drafts.filter((draft) => !ids.has(draft.id)),
        sending: false,
        status: says(action.ids.length, state.agentConnected ?? action.agentConnected),
      });
    }
    // What a Send was answered with is said while a draft of its turn still waits to be sent
    // again (`put`). Thoughts that arrived while the turn was under way may hold every one as
    // filed: the answer was lost and the turn was not.
    case "refused":
      return put(state, {
        sending: false,
        drafts: blaming(state.drafts, action),
        alerts: alerting(state.alerts, { of: "turn", said: action.said, ids: action.ids }),
      });
    case "unanswered":
      return put(state, { sending: false, alerts: alerting(state.alerts, { of: "turn", said: words.unanswered(), ids: action.ids }) });
    case "pressed":
      // A restore can reach this page before its own dismiss receipt.
      if (action.undo && action.gen !== state.gen && !stillDismissed(state.thoughts, action.undo)) return state;
      // A press says nothing in the status and takes back what was there. That a thought was
      // dismissed is said once, by the margin, beside the Undo that `undo` is for. What a press
      // before it was refused with goes too: the alert of a turn or of a draft is not its to take.
      return answered(state, action, { undo: action.undo ?? null, status: "", alerts: without(state.alerts, "press") });
    case "press-refused":
      return put(state, { alerts: alerting(state.alerts, { of: "press", said: action.said }) });
    case "lit":
      return put(state, { lit: action.id ?? null });
    case "unshow": {
      // The owner put away the card of a call riddle declined: it is dismissed and nothing more,
      // so what pointed at it is left as for any thought that is gone.
      const shown = state.shown.filter((id) => id !== action.id);
      return put(state, { shown, ...leftBy(state, thereIn(state.thoughts, shown)) });
    }
    case "fresh":
      // Once, and only of a thought that has a card.
      if (state.fresh.includes(action.id) || !thereIn(state.thoughts, state.shown).has(action.id)) return state;
      return put(state, { fresh: [...state.fresh, action.id] });
    case "seen":
      return put(state, { fresh: state.fresh.filter((id) => id !== action.id) });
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
