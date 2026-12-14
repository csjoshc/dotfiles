// A riddle note's threads: the one open thread's state, the keyboard that moves between cells and
// threads, and the pane the open thread is read and answered in. Split out of Cards.jsx so Cards
// itself gains no branches. At most one thread is open; every cell stays collapsed. `cursor` is the
// cell the keyboard is on.
import "./Cards.css";

import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

import * as turn from "../../../client/riddle/turn.js";
import * as words from "../../../client/riddle/words.js";
import { OPEN_THREAD, showPassage, thoughtInk, usePage } from "./page.jsx";
import { Sketch } from "./Sketch.jsx";
import { Whole } from "./Whole.jsx";

const NO_CARD = "This thought could not be drawn.";
const DOWN = new Set(["j", "ArrowDown"]);
const UP = new Set(["k", "ArrowUp"]);

export const cardOf = (list, id) => list.querySelector(`:scope > .rd-card[data-thought="${id}"]`);

// Whether the thought's words hold the text sought, all of them when none is.
const matches = (thought, sought) => !sought || [words.about(thought), thought.state, ...thought.messages.map((message) => message.text)]
  .join(" ").toLowerCase().includes(sought);

// A dismissed thought the page still shows (`shown`) is a card, and is not among the dismissed.
export const carded = (thought, shown) => thought.state !== "dismissed" || shown.includes(thought.id);

// The thought is drawn and the filter keeps it.
export const kept = (thought, shown, sought) => carded(thought, shown) && matches(thought, sought);

// The thought is dismissed (not drawn as a card) and the filter keeps it.
export const goneBy = (thought, shown, sought) => !carded(thought, shown) && matches(thought, sought);

// The ids a resolved thought surfaced with a new message since the page last drew: its cell
// gains "New reply" instead of folding the answer away. Cleared when its thread is opened.
export function useSurfaced(thoughts) {
  const [surfaced, setSurfaced] = useState([]);
  const seen = useRef(null);
  useEffect(() => {
    const held = seen.current;
    const now = new Map(thoughts.map((thought) => [thought.id, { count: thought.messages.length, state: thought.state }]));
    seen.current = now;
    if (!held) return;
    const freshIds = thoughts
      .filter((thought) => held.get(thought.id)?.state === "resolved" && thought.messages.length > held.get(thought.id).count)
      .map((thought) => thought.id);
    if (freshIds.length) setSurfaced((was) => [...new Set([...was, ...freshIds])]);
  }, [thoughts]);
  const clear = useCallback((id) => setSurfaced((was) => was.filter((one) => one !== id)), []);
  return [surfaced, clear];
}

export function useOpenThreadState(thoughts) {
  const [openId, setOpenId] = useState(null);
  const [cursorId, setCursorId] = useState(null);
  const pendingFocus = useRef(null);
  const [surfaced, clearSurfaced] = useSurfaced(thoughts);
  const openThread = useCallback((id, focusComposer = false) => {
    setOpenId((was) => {
      if (was === id && !focusComposer) {
        pendingFocus.current = { kind: "cell", id };
        return null;
      }
      // Opening puts the keyboard in the pane, never on the cell it covers: the composer when a
      // reply was asked for, the close button otherwise (the pane's first control, always there).
      pendingFocus.current = focusComposer ? { kind: "composer", id } : { kind: "pane", id };
      return id;
    });
    clearSurfaced(id);
    setCursorId(id);
  }, [clearSurfaced]);
  const closeThread = useCallback((focusCell) => {
    setOpenId((was) => {
      pendingFocus.current = focusCell && was !== null ? { kind: "cell", id: was } : null;
      return null;
    });
  }, []);
  return { openId, setOpenId, cursorId, setCursorId, pendingFocus, openThread, closeThread, surfaced };
}

// Another view (a menu call on a passage that already has a thought) asks for its pane; the body
// carries the open thought's id as its flag; an open or close puts the keyboard where it was asked
// to go, once the pane has drawn.
export function useOpenThreadEvents({ openId, pendingFocus, list, openThread }) {
  useEffect(() => {
    const hear = (event) => {
      const { id, focus } = event.detail ?? {};
      if (Number.isSafeInteger(id)) openThread(id, Boolean(focus));
    };
    document.addEventListener(OPEN_THREAD, hear);
    return () => document.removeEventListener(OPEN_THREAD, hear);
  }, [openThread]);
  useEffect(() => {
    document.body.dataset.riddleOpen = openId === null ? "" : String(openId);
    return () => {
      document.body.dataset.riddleOpen = "";
    };
  }, [openId]);
  useEffect(() => {
    const pending = pendingFocus.current;
    if (!pending) return;
    pendingFocus.current = null;
    if (pending.kind === "composer") document.getElementById("rd-pane-field")?.focus();
    else if (pending.kind === "pane") document.querySelector(`#${PANE} button[aria-label="Close thread"]`)?.focus();
    else if (list.current) cardOf(list.current, pending.id)?.querySelector(".rd-cell-open")?.focus();
  }, [openId, pendingFocus, list]);
}

// A pane whose thought is filtered out, dismissed or gone closes itself.
export function useThreadGuard({ openId, thoughts, shown, sought, setOpenId }) {
  useEffect(() => {
    if (openId !== null && !thoughts.some((thought) => thought.id === openId && kept(thought, shown, sought))) setOpenId(null);
  }, [openId, thoughts, shown, sought, setOpenId]);
}

function navAllowed(event, ids) {
  const target = event.target;
  const typing = target instanceof Element && Boolean(target.closest("input, textarea, select, [contenteditable]"));
  const chrome = target === document.body || (target instanceof Element && Boolean(target.closest("#rd-margin, .rd-cards, .rd-pane")));
  return !typing && chrome && ids.length > 0;
}

const hereId = (cardId, cursorId, openId, ids) => cardId || cursorId || openId || ids[0];

function moveStep(event, target, cardEl) {
  const down = DOWN.has(event.key);
  const up = UP.has(event.key);
  if (!down && !up) return 0;
  if (event.key.startsWith("Arrow") && target !== cardEl) return 0;
  return down ? 1 : -1;
}

const isReplyKey = (event) => event.key === "r" && !event.ctrlKey && !event.metaKey && !event.altKey;

function actionFor(event, { cardEl, ids, here, openId }) {
  if (!navAllowed(event, ids)) return null;
  if (event.key === "Escape") return openId === null ? null : { type: "close" };
  const step = moveStep(event, event.target, cardEl);
  if (step) return { type: "move", id: ids[Math.min(ids.length - 1, Math.max(0, ids.indexOf(here) + step))] };
  if (event.target === cardEl && (event.key === "Enter" || event.key === " ")) return { type: "open", here };
  if (isReplyKey(event)) return { type: "reply", here };
  return null;
}

function gotoCell(list, id, setCursorId) {
  setCursorId(id);
  if (list.current) cardOf(list.current, id)?.focus();
}

// Keyboard-first thread navigation, in the margin and the pane only: the note's own keys
// (arrows between its blocks, Enter for its calls) are the menu's and are never taken here.
export function useCellKeys({ list, order, thoughts, shown, sought, cursorId, openId, openThread, closeThread, setCursorId }) {
  useEffect(() => {
    const keyed = (event) => {
      const ids = order.length ? order : thoughts.filter((thought) => kept(thought, shown, sought)).map((thought) => thought.id);
      const cardEl = event.target instanceof Element ? event.target.closest(".rd-card") : null;
      const here = hereId(Number(cardEl?.dataset.thought), cursorId, openId, ids);
      const action = actionFor(event, { cardEl, ids, here, openId });
      if (!action) return;
      event.preventDefault();
      if (action.type === "close") closeThread(true);
      // With a thread open the keyboard is in the pane: j/k moves the open thought, never the
      // cells it covers (the cell is behind the pane, and focusing it would hide the focus).
      else if (action.type === "move" && openId !== null) {
        if (action.id !== openId) openThread(action.id);
      } else if (action.type === "move") gotoCell(list, action.id, setCursorId);
      else openThread(action.here, action.type === "reply");
    };
    document.addEventListener("keydown", keyed);
    return () => document.removeEventListener("keydown", keyed);
  }, [list, order, thoughts, shown, sought, cursorId, openId, openThread, closeThread, setCursorId]);
}

// What stands under the cells: the open thread's pane, when one is open. (The key hint
// is the filter row's info button in Cards.jsx: hover or focus only, never drawn permanently.)
export function ThreadArea({ thoughts, openId, shown, sought, clicks, unheard, harness, connected, onClose }) {
  const openThought = thoughts.find((thought) => thought.id === openId) ?? null;
  return (
    <>
      {openThought && kept(openThought, shown, sought) && (
        <Whole of={openThought} instead={<p role="alert" className="av-status">{NO_CARD}</p>}>
          <ThreadPane
            thought={openThought} declined={openThought.state === "dismissed"} clicks={clicks}
            unheard={unheard} harness={harness} connected={connected} onClose={onClose}
          />
        </Whole>
      )}
    </>
  );
}


// The open thread beside the note. Its passage header is pinned at the top, every message stands
// indented under a rule in the order it was said, and the reply composer sits at the pane's foot.
// Composing here sends one reply call for this thought through the page's own turn, as the bar
// sends its drafts.
export const PANE = "rd-thread-pane";
const NOTHING = "Nothing to add."; // riddle's line under a call it declined
const LABELS = {
  passage: "show", passageFull: "Show passage", resolve: "Resolve", reopen: "Reopen", dismiss: "Dismiss",
  closeThread: "close", closeFull: "Close thread", sendReply: "Send reply", replyTo: "Reply to this thought",
};
const SAME_BUTTON = { resolve: "reopen", reopen: "resolve" };

export const countOf = (thought) => `${thought.messages.length} ${thought.messages.length === 1 ? "message" : "messages"}`;

/**
 * A press on a thought (resolve, reopen, dismiss or restore), and whether one is under way.
 * `clicks` holds the page's two newest clicks, the one being handled (`last`) and the one `before`
 * it: each is {id, act} when it pressed a thought's button, and {} when it did anything else.
 * Moved verbatim from Cards.jsx, whose press semantics the pane shares.
 */
export function usePress(clicks) {
  const { store, api } = usePage();
  const [busy, setBusy] = useState(false);
  async function press(event, id, act) {
    const { before, last } = clicks.current;
    const again = before?.id === id && (before.act === act || SAME_BUTTON[before.act] === act);
    if (event.detail > 1 && !again) return;
    if (last) Object.assign(last, { id, act });
    const from = placeOf(event.currentTarget);
    const still = event.detail > 0;
    const gen = store.get().gen;
    setBusy(true);
    const answer = await api.press(id, act);
    flushSync(() => {
      setBusy(false);
      if (answer.ok) store.send({ type: "pressed", gen: answer.gen ?? gen, thoughts: answer.thoughts, rev: answer.rev, undo: act === "dismiss" ? { id } : null });
      else store.send({ type: "press-refused", said: answer.kind === "unanswered" ? words.pressUnanswered() : answer.said });
    });
    refocus(from, id, still);
  }
  return [busy, press];
}

// Where the keyboard goes when a press is over and the focus was left on the page's body.
export function placeOf(button) {
  return document.activeElement === button && {
    button, margin: button.closest(".rd-cards"), followed: button.closest(".rd-card")?.nextElementSibling, listed: Boolean(button.closest(".rd-gone")),
  };
}

function standsFor(from, id) {
  if (from.button.isConnected) return from.button;
  const list = from.margin.querySelector(":scope > .rd-gone");
  const back = from.margin.querySelector(`:scope > .rd-card[data-thought="${id}"]`);
  const part = [from.followed, from.listed && list, back, list].find((one) => one?.isConnected);
  return part?.querySelector(".rd-acts button, summary");
}

export function refocus(from, id, still) {
  if (from && document.activeElement === document.body) standsFor(from, id)?.focus({ preventScroll: still });
}

// One message: who spoke, then its text as it was written, and its sketch under it.
function Said({ message }) {
  return (
    <>
      <p className="rd-line" title={message.at}>
        <span className="rd-who">{words.speaker(message)}</span>: {message.text}
      </p>
      {message.sketch && (
        <Whole of={message.sketch} instead={<p role="alert" className="rd-line av-status">This part of the thought could not be drawn.</p>}>
          <Sketch sketch={message.sketch} />
        </Whole>
      )}
      {message.none && (
        <p className="rd-line">
          <span className="rd-who">{words.speaker({ by: "riddle" })}</span>: {NOTHING}
        </p>
      )}
    </>
  );
}

// What a waiting call says under its thread: how long it has waited, and what unblocks it.
function Wait({ thought, harness, connected }) {
  const waited = thought.messages.find((message) => message.waiting);
  if (!waited) return null;
  return <p className="rd-wait av-status">{words.waiting(waited.at, harness, connected)}</p>;
}

function stateSpans(states) {
  if (!states.length) return null;
  return (
    <p className="rd-states">
      {states.map((state) => <span key={state} title={state === words.UNHEARD ? words.unheardHow() : undefined}>{state}</span>)}
    </p>
  );
}

// The pane's own acts: the passage, the state press that folds or reopens, dismiss, and close.
function paneButtons({ thought, declined, busy, act, onClose }) {
  const { id } = thought;
  const resolved = thought.state === "resolved";
  const button = (label, handler, ariaLabel) => (
    <button type="button" className="av-button" disabled={busy} onClick={handler} aria-label={ariaLabel}>{label}</button>
  );
  const acts = [];
  if (!declined && thought.here && thought.quote !== null) acts.push(button(LABELS.passage, () => showPassage(id), LABELS.passageFull));
  if (!declined) acts.push(button(resolved ? LABELS.reopen : LABELS.resolve, (event) => act(event, resolved ? "reopen" : "resolve")));
  if (!declined) acts.push(button(LABELS.dismiss, (event) => act(event, "dismiss")));
  acts.push(button(LABELS.closeThread, () => onClose(true), LABELS.closeFull));
  return acts;
}

// The reply composer at the pane's foot: one reply call on this thought, sent as its own turn.
function PaneComposer({ thoughtId, onClose }) {
  const { store, api, limits } = usePage();
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const sendReply = async () => {
    const typed = text.trim();
    if (!typed || sending) return;
    const draft = turn.draftOf(turn.newId(crypto.getRandomValues(new Uint8Array(12))), "reply", typed, { kind: "thought", id: thoughtId });
    const refused = turn.fits(draft, limits);
    if (refused) {
      store.send({ type: "say", status: refused });
      return;
    }
    const gen = store.get().gen;
    setSending(true);
    store.send({ type: "sending", left: false });
    const answer = await api.turn(turn.bodyOf([draft]).calls);
    setSending(false);
    if (answer.ok) {
      flushSync(() => store.send({ type: "sent", gen: answer.gen ?? gen, ids: [draft.id], thoughts: answer.thoughts, rev: answer.rev, agentConnected: answer.agentConnected }));
      setText("");
    } else if (answer.said) {
      store.send({ type: "refused", ids: [draft.id], blamedSaid: answer.said, said: answer.said, blamed: [draft.id] });
    } else {
      store.send({ type: "unanswered", ids: [draft.id] });
    }
  };
  return (
    <form
      className="rd-pane-composer"
      onSubmit={(event) => {
        event.preventDefault();
        sendReply();
      }}
    >
      <label className="rd-sr" htmlFor="rd-pane-field">{LABELS.replyTo}</label>
      <textarea
        id="rd-pane-field" className="av-field rd-pane-field" rows={2}
        placeholder={`Reply to thought ${thoughtId}`} value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.stopPropagation();
            onClose(true);
          }
          if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
            event.preventDefault();
            sendReply();
          }
        }}
      />
      <button type="submit" className="av-button rd-pane-send" data-variant="primary" disabled={!text.trim() || sending} aria-busy={sending}>
        {sending ? "Sending…" : LABELS.sendReply}
      </button>
      <p className="rd-meta rd-pane-hint">⌘/Ctrl+Enter sends · Esc closes</p>
    </form>
  );
}

export function ThreadPane({ thought, declined, clicks, unheard, harness, connected, onClose }) {
  const [busy, press] = usePress(clicks);
  const { id } = thought;
  const states = words.states(declined ? { ...thought, state: "open" } : thought, unheard);
  const act = async (event, what) => {
    await press(event, id, what);
    if (what === "dismiss") onClose(false);
  };
  return (
    <section id={PANE} className="rd-pane" data-thought={id} style={{ "--rd-ink": thoughtInk(id) }} aria-label={`${words.about(thought)} thread`}>
      <header className="rd-pane-head">
        <h2 className="rd-about">{words.about(thought)}</h2>
        {stateSpans(states)}
        <p className="rd-meta">{countOf(thought)}</p>
        <div className="rd-acts">{paneButtons({ thought, declined, busy, act, onClose })}</div>
      </header>
      <div className="rd-pane-messages">
        <Wait thought={thought} harness={harness} connected={connected} />
        {thought.messages.map((message, at) => <Said key={at} message={message} />)}
      </div>
      <PaneComposer thoughtId={id} onClose={onClose} />
    </section>
  );
}
