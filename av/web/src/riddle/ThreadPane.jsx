// SPIKE (Thread A, issue #1212): the open thread beside the note. Its passage header is pinned
// at the top, every message stands indented under a rule in the order it was said, and the reply
// composer sits at the pane's foot. Composing here sends one reply call for this thought through
// the page's own turn, as the bar sends its drafts. Moved out of Cards.jsx so the pane's branches
// are scored there, not in the cells' file.
import "./Cards.css";

import { useState } from "react";
import { flushSync } from "react-dom";

import * as turn from "../../../client/riddle/turn.js";
import * as words from "../../../client/riddle/words.js";
import { showPassage, thoughtInk, usePage } from "./page.jsx";
import { Sketch } from "./Sketch.jsx";
import { Whole } from "./Whole.jsx";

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
