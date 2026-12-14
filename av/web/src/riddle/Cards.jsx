// The thought cards of a riddle note, in the margin's region: one card a thought, in the order of
// their passages in the note. Narrow, the cards follow each other under the note. Wide, each
// stands beside its passage, and is moved, never drawn anew, when the note's text or a card's own
// height changes. A card that arrives is drawn at its place among the others and no other card is
// moved for it, so the keyboard stays on the button it is on. A thought's words are riddle's or
// the owner's and reach the page as text children; who spoke is the word a line starts with.
import "./Cards.css";

import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { place } from "../../../client/riddle/lib/margin.js";
import * as words from "../../../client/riddle/words.js";
import { note, starts } from "./blocks.js";
import { showPassage, thoughtInk, usePage, useRiddle } from "./page.jsx";
import { carded, cardOf, goneBy, kept, ThreadArea, useCellKeys, useOpenThreadEvents, useOpenThreadState, useThreadGuard } from "./CardsNav.jsx";
import { framed, topOf } from "./passages.js";
import { countOf, PANE, placeOf, refocus, usePress } from "./ThreadPane.jsx";
import { Whole } from "./Whole.jsx";

// av's words in the margin that words.js does not hold.
// SPIKE (Thread A): terse visible labels (open, show, close), full names for a reader who
// hears them: the passage and open buttons carry their long name as their aria-label.
const LABELS = {
  passage: "show", passageFull: "Show passage", reply: "Reply", resolve: "Resolve", reopen: "Reopen", dismiss: "Dismiss",
  show: "Show", hide: "Hide", undo: "Undo", restore: "Restore",
  openThread: "open", closeThread: "close", openFull: "Open thread", closeFull: "Close thread", newReply: "New reply",
};
const KEY_HINT = "j/k move · Enter open · r reply · Esc close";
const NOTHING = "Nothing to add."; // riddle's line under a call it declined
const NO_THOUGHTS = "No thoughts yet. Select a passage, or write below.";
// What stands in place of a card, or of a sketch in one, that cannot be drawn from what was sent.
const NO_CARD = "This thought could not be drawn.";
const ANSWERED = "riddle answered: ";
const dismissedCount = (count) => `${count} dismissed`;

// From this width the margin stands beside the note, as the frame's stylesheet has it.
const WIDE = "(min-width: 1000px)";
// The two bars that stand over the page, by the ids of their regions.
const SETUP = "rd-setup";
const BAR = "rd-bar";


// Keeps an element at least so long, written only when it changes: the page's body is watched for
// its size, and a length written again as it was is not to tell its watchers anything.
function long(el, length) {
  if (el.style.minHeight !== length) el.style.minHeight = length;
}

// The part of the window no bar covers, as its top and bottom edge: a card is read under the setup
// bar and the sticky filter (which would else clip over a scrolled card), and over the message bar.
function uncovered() {
  const setup = document.getElementById(SETUP)?.getBoundingClientRect().bottom ?? 0;
  const filter = document.querySelector(".rd-filter")?.getBoundingClientRect().bottom ?? 0;
  const top = Math.max(setup, filter);
  const bottom = document.getElementById(BAR)?.getBoundingClientRect().top ?? innerHeight;
  return { top: Math.max(0, top), bottom: Math.min(innerHeight, bottom) };
}

// The last message a collapsed cell previews, and how many the thread holds. A declined call's
// last real line is the owner's; riddle's "Nothing to add." is the cell's preview instead.
function lastOf(thought, declined) {
  const last = thought.messages.at(-1);
  if (declined || last?.none) return { by: "riddle", text: NOTHING, at: null };
  return last ?? { by: "riddle", text: "", at: null };
}


// The cell's pointer, focus and tap wiring, kept out of Card so its branches stay counted here:
// see the lighting comment where Card uses this.
function useCell(store, id, onOpen, onCursor) {
  const over = useRef(false);
  const light = (on) => {
    if (on) store.send({ type: "lit", id });
    else if (store.get().lit === id) store.send({ type: "lit", id: null });
  };
  useEffect(() => () => {
    if (store.get().lit === id) store.send({ type: "lit", id: null });
  }, [store, id]);
  return {
    onMouseEnter: () => {
      over.current = true;
      light(true);
    },
    onMouseLeave: (event) => {
      over.current = false;
      if (!event.currentTarget.contains(document.activeElement)) light(false);
    },
    onFocus: () => {
      light(true);
      onCursor(id);
    },
    onBlur: (event) => {
      if (!event.currentTarget.contains(event.relatedTarget) && !over.current) light(false);
    },
    // A tap (or click) on the cell itself opens its thread: touch has no hover and no lit.
    onClick: (event) => {
      if (!event.target.closest("button, a, input, textarea, summary")) onOpen(id, false);
    },
  };
}


// Not drawn again while another card is hovered: `lit` changes with every card the pointer crosses.
// `declined`: riddle had nothing to add to the call, which dismissed the thought in the note. Its
// card stays until the next load, so the owner reads that answer: it says nothing of a state, and
// has Reply, which opens the thought again, and Hide, which puts the card away. `unheard`: no agent
// has the note open, so a card that waits says so.
const Card = memo(function Card({ thought, lit, watch, declined, clicks, unheard, open, cursor, surfaced, onOpen, onCursor }) {
  const { store } = usePage();
  const [busy, press] = usePress(clicks);
  const { id } = thought;
  const resolved = thought.state === "resolved";
  const states = [...words.states(declined ? { ...thought, state: "open" } : thought, unheard), ...(surfaced && !open ? [LABELS.newReply] : [])];
  const last = lastOf(thought, declined);

  // The card's passage is lit while the pointer or the focus is in the card: the one leaving does
  // not put the light out while the other is still there. So a passage stays lit after Show
  // passage, though the page scrolls the card out from under the pointer. Leaving puts out only
  // this card's own light: another card may hold the focus meanwhile. A card that is taken away
  // (a dismiss) is left too, though no pointer or focus says so.
  const cell = useCell(store, id, onOpen, onCursor);
  // Reply composes in the thread pane, on this thought: it opens the pane and puts the
  // keyboard in its composer, never in the global bar at the bottom of the window.
  const reply = () => onOpen(id, true);
  // The card is gone at once, and the keyboard goes where it does after a dismiss.
  const hide = (event) => {
    const from = placeOf(event.currentTarget);
    flushSync(() => store.send({ type: "unshow", id }));
    refocus(from, id, event.detail > 0);
  };
  const button = (label, act, more) => (
    <button type="button" className="av-button" disabled={busy} onClick={act} {...more}>{label}</button>
  );

  const classes = ["rd-card", lit && "rd-lit", cursor && "rd-cursor", open && "rd-open"].filter(Boolean).join(" ");
  return (
    <article
      className={classes} data-thought={id} aria-label={words.about(thought)} ref={watch} tabIndex={-1}
      style={{ "--rd-ink": thoughtInk(id) }}
      {...cell}
    >
      <h2 className="rd-about">{words.about(thought)}</h2>
      {states.length > 0 && (
        <p className="rd-states">
          {states.map((state) => <span key={state} title={state === words.UNHEARD ? words.unheardHow() : undefined}>{state}</span>)}
        </p>
      )}
      {/* Collapsed by default: the last message previewed, the thread's count, nothing more.
          The whole thread, with its sketches, is in the pane this cell opens. */}
      <p className="rd-line rd-last" title={last.at ?? undefined}>
        <span className="rd-who">{words.speaker(last)}</span>: {last.text}
      </p>
      <p className="rd-meta">{countOf(thought)}{last.sketch ? " · sketch" : ""}</p>
      <button
        type="button" className="av-button rd-cell-open" aria-expanded={open} aria-controls={PANE} disabled={busy}
        aria-label={open ? LABELS.closeFull : LABELS.openFull}
        onClick={() => onOpen(id, false)}
      >
        {open ? LABELS.closeThread : LABELS.openThread}
      </button>
      {/* Resolve and Reopen are one button at one place, so the focus stays on it as the state changes. */}
      <div className="rd-acts">
        {!declined && thought.here && thought.quote !== null && button(LABELS.passage, () => showPassage(id), { "aria-label": LABELS.passageFull })}
        {button(LABELS.reply, reply)}
        {!declined && button(resolved ? LABELS.reopen : LABELS.resolve, (event) => press(event, id, resolved ? "reopen" : "resolve"))}
        {!declined && button(LABELS.dismiss, (event) => press(event, id, "dismiss"))}
        {declined && button(LABELS.hide, hide)}
      </div>
    </article>
  );
});

// What stands for the card of a thought that cannot be drawn: a part of the margin as its card is,
// so it is placed among the cards, and no more than the sentence.
function Undrawn({ id, watch }) {
  return (
    <article className="rd-card" data-thought={id} ref={watch}>
      <p role="alert" className="av-status">{NO_CARD}</p>
    </article>
  );
}

// Puts each part of the margin where it stands and answers the ids of `thoughts`, the ones that
// have a card, in the order of their passages in the note; one with no passage to stand by (words
// that are gone with their lines, and narrow, a thought on the whole note) comes last. A thought
// whose card is not drawn yet has its place in that order, and no part to put. Narrow, the parts
// follow each other and nothing is set. Wide, what is said above the cards starts level with the
// note's text, and so do the cards on the whole note, first: they belong to no passage, and at the
// top of the margin they are read before the rest. Each other card is at its passage or under the
// part before it, and the dismissed list comes under the last card, or level with the note's text
// when no part is before it: the setup bar is over what stands higher.
function arranged(list, thoughts) {
  const drawn = new Map([...list.querySelectorAll(":scope > .rd-card")].map((el) => [el.dataset.thought, el]));
  // The note's blocks are read once for all the thoughts, and not at all for none.
  const held = thoughts.length ? starts() : [];
  const wide = matchMedia(WIDE).matches;
  const doc = wide ? note() : null;
  const box = doc?.getBoundingClientRect();
  const frame = doc && getComputedStyle(doc);
  // Where the note's text starts, on a wide window: no passage stands higher.
  const start = doc ? box.top + scrollY + (parseFloat(frame.paddingTop) || 0) : null;
  const cards = thoughts
    .map((thought) => ({ el: drawn.get(String(thought.id)), id: thought.id, top: thought.quote === null ? start : topOf(thought, held) }))
    .sort((one, other) => (one.top ?? Infinity) - (other.top ?? Infinity) || one.id - other.id);
  const ids = cards.map((card) => card.id);
  const region = list.parentElement;
  if (!wide) {
    for (const el of list.children) el.style.top = "";
    long(region, "");
    long(document.body, "");
    return ids;
  }
  // The note ends with room for the bar fixed at the bottom. The margin gets the same room, so its
  // last card is not left under the bar, and a card whose words are gone stands where the text ends.
  const room = parseFloat(frame.paddingBottom) || 0;
  const head = list.querySelector(":scope > .rd-head:not(.rd-idle)");
  const foot = list.querySelector(":scope > .rd-gone");
  const parts = [
    ...(head ? [{ el: head, top: start }] : []),
    ...cards.filter((card) => card.el).map((card) => ({ el: card.el, top: card.top ?? box.bottom + scrollY - room })),
    ...(foot ? [{ el: foot, top: start }] : []),
  ];
  const gap = parseFloat(getComputedStyle(list).rowGap) || 0;
  const placed = place(parts.map((part, at) => ({ id: at, top: part.top, height: part.el.getBoundingClientRect().height })), gap);
  placed.cards.forEach((card, at) => {
    parts[at].el.style.top = `${card.top}px`;
  });
  long(region, `${placed.bottom + room}px`);
  // The column stands outside the page's own box, which ends where the note does. The box is kept
  // as long as the column, so the setup bar, sticky in that box, stays in view to the last card.
  long(document.body, region.style.minHeight);
  return ids;
}

const byRiddle = (thought) => thought.messages.filter((message) => message.by === "riddle").length;

// The filter over the thoughts, and the handle that opens them as a drawer on a narrow window.
function Handle({ drawer, setDrawer, query, setQuery, count }) {
  return (
    <div
      className={drawer ? "rd-filter rd-filter-open" : "rd-filter"}
      onKeyDown={(event) => {
        if (drawer && event.key === "Escape") {
          setDrawer(false);
          event.stopPropagation();
        }
      }}
    >
      <button type="button" className="av-button rd-drawer" aria-expanded={drawer} onClick={() => setDrawer((was) => !was)}>
        {drawer ? "Close thoughts" : `Thoughts (${count})`}
      </button>
      <input
        type="search"
        className="av-field"
        aria-label="Filter thoughts"
        placeholder="Filter thoughts"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      {/* The keyboard hint, on hover/focus only: a tooltip of the info button, never a
          permanent line over the cells. */}
      <div className="rd-key">
        <button type="button" className="av-button rd-keyinfo" aria-label="Keyboard shortcuts" aria-describedby="rd-key-hint">i</button>
        <span id="rd-key-hint" role="tooltip" className="rd-keyhint">{KEY_HINT}</span>
      </div>
    </div>
  );
}

export function Cards() {
  const { store } = usePage();
  const state = useRiddle();
  const { thoughts, undo, fresh, shown } = state;
  // Narrow windows read the thoughts as a drawer over the note when it is opened; wide ones always
  // have them beside it. The filter narrows the cards drawn, and what is placed for them.
  const [drawer, setDrawer] = useState(false);
  const [query, setQuery] = useState("");
  const sought = query.trim().toLowerCase();
  // Every click on the page as it begins, the newest and the one before it: what a press that
  // the browser counts as a later click of a double click is held against (`usePress`).
  const clicks = useRef({ before: null, last: null });
  useEffect(() => {
    const hear = () => {
      clicks.current = { before: clicks.current.last, last: {} };
    };
    document.addEventListener("click", hear, true);
    return () => document.removeEventListener("click", hear, true);
  }, []);
  const [busy, press] = usePress(clicks);
  const list = useRef(null);
  // The cards' ids in the order of their passages: measured on the page, so held from one drawing to the next.
  const [order, setOrder] = useState([]);
  // SPIKE (Thread A): the open thread's state, its events and the cell keys -- in CardsNav.jsx,
  // so this view gains no branches of its own. See useOpenThreadState there.
  const { openId, setOpenId, cursorId, setCursorId, pendingFocus, openThread, closeThread, surfaced } = useOpenThreadState(thoughts);
  useOpenThreadEvents({ openId, pendingFocus, list, openThread });
  useThreadGuard({ openId, thoughts, shown, sought, setOpenId });
  useCellKeys({ list, order, thoughts, shown, sought, cursorId, openId, openThread, closeThread, setCursorId });
  const [told, setTold] = useState({ count: 0, said: "" });
  // Whether the page was given the note's thoughts: by its first read (a riddle note's setup is null
  // until that read has come) or, when that read failed, by what arrived after the page said so.
  const [failed, setFailed] = useState(false);
  if (state.said && !failed) setFailed(true);
  const read = state.setup !== null || (failed && !state.said);

  const arrange = useCallback(() => {
    if (!list.current) return;
    const held = store.get();
    const ids = arranged(list.current, held.thoughts.filter((thought) => kept(thought, held.shown, sought)));
    setOrder((was) => (was.join() === ids.join() ? was : ids));
  }, [store, sought]);
  // One observer for every part of the margin: a card that grows (a fold, a step, an image that
  // loads) moves the ones under it. Many parts may tell of one change, and the page's own length is
  // set by the placing, so the parts are placed once, at the page's next frame, and never inside
  // the observer's own call: a size changed there is one the observer would have to tell of again.
  const soon = useMemo(() => framed(arrange), [arrange]);
  const observer = useMemo(() => new ResizeObserver(soon), [soon]);
  const watch = useCallback((el) => {
    observer.observe(el);
    return () => observer.unobserve(el);
  }, [observer]);

  // The thoughts changed, or the note's text was drawn again: placed before the page is painted.
  // And again when that changed the order: a card that is new is drawn then, and takes its room.
  useLayoutEffect(arrange, [arrange, thoughts, shown, state.drawn, order]);

  // A window of another width wraps the note's text anew, and a page that grew (the bar above the
  // note) moved every passage under what grew: the page's size tells both. The note's own size
  // (an image of it that loads, a part the owner opens) is watched for itself: the page's does
  // not tell of it while the column of cards, longer than the note, keeps the page as long as it
  // is. The shell draws into the note's region and never replaces it. The message bar is watched
  // too: the room the margin leaves under its last card is the bar's height, and a bar that grew
  // with drafts or lines would else stand over that card's buttons.
  useEffect(() => {
    const watched = [document.body, note(), document.getElementById(BAR)].filter(Boolean);
    for (const part of watched) observer.observe(part);
    return () => {
      for (const part of watched) observer.unobserve(part);
      soon.forget();
    };
  }, [observer, soon]);

  // An answer of riddle's is said in words, once, and the focus stays where it is. The first
  // thoughts the page is given are no answer, so the thoughts are compared from those on.
  const before = useRef(null);
  // The answers whose cards are not yet known to stand in the window or outside it.
  const unplaced = useRef([]);
  useEffect(() => {
    const held = before.current;
    if (held || read) before.current = thoughts;
    if (!held) return;
    const was = new Map(held.map((thought) => [thought.id, thought]));
    const answered = thoughts.filter((thought) => {
      const old = was.get(thought.id);
      return (old?.waiting && !thought.waiting) || byRiddle(thought) > (old ? byRiddle(old) : 0);
    });
    if (!answered.length) return;
    setTold((last) => ({ count: last.count + 1, said: ANSWERED + words.about(answered[0]) }));
    unplaced.current = [...new Set([...unplaced.current, ...answered.map((thought) => thought.id)])];
  }, [thoughts, read]);

  // An answer whose card stands outside the window is fresh: the bar, which is always in view,
  // tells of it. Where its card stands is read once the card is in its place among the others
  // (`order` has it): a new card is drawn a drawing after its thought arrives. An answer that has
  // no card is not waited for.
  useEffect(() => {
    if (!unplaced.current.length) return;
    const { top, bottom } = uncovered();
    const waits = [];
    for (const id of unplaced.current) {
      const thought = thoughts.find((one) => one.id === id);
      if (!thought || !carded(thought, shown)) continue;
      if (!order.includes(id)) {
        waits.push(id);
        continue;
      }
      const box = cardOf(list.current, id)?.getBoundingClientRect();
      if (box && (box.bottom < top || box.top > bottom)) store.send({ type: "fresh", id });
    }
    unplaced.current = waits;
  }, [store, thoughts, shown, order]);

  // A fresh card that comes into the window was seen: the page was scrolled to it, or what stood
  // over it left. The bars are measured as each list of fresh cards begins to be watched.
  useEffect(() => {
    if (!fresh.length) return undefined;
    const { top, bottom } = uncovered();
    const seen = new IntersectionObserver((entries) => {
      for (const entry of entries) if (entry.isIntersecting) store.send({ type: "seen", id: Number(entry.target.dataset.thought) });
    }, { rootMargin: `${-top}px 0px ${bottom - innerHeight}px 0px` });
    for (const id of fresh) {
      const card = cardOf(list.current, id);
      if (card) seen.observe(card);
    }
    return () => seen.disconnect();
  }, [store, fresh]);

  // A card is drawn once its place among the others is known (`order` has it): it is put there, and
  // no card is moved for it. An element that is moved in the page loses the focus, and though it is
  // given back when the page is drawn, a screen reader says the button a second time.
  const rank = new Map(order.map((id, at) => [id, at]));
  const cards = thoughts
    .filter((thought) => kept(thought, shown, sought) && rank.has(thought.id))
    .sort((one, other) => rank.get(one.id) - rank.get(other.id));
  const gone = thoughts.filter((thought) => goneBy(thought, shown, sought));
  // Undo is offered while the thought it would bring back is still dismissed.
  const undoable = undo !== null && gone.some((thought) => thought.id === undo.id);
  const quiet = read && !state.said && thoughts.length === 0;
  const restore = (id, label) => (
    <button type="button" className="av-button" disabled={busy} onClick={(event) => press(event, id, "restore")}>{label}</button>
  );

  return (
    <>
      {/* A new sentence is a new element, so the same sentence said twice is read twice. */}
      <p className="rd-told" aria-live="polite"><span key={told.count}>{told.said}</span></p>
      <div className="rd-cards" data-open={drawer} ref={list}>
        {/* The status line is there before it says anything, so that what it says is read out. */}
        <div className={state.said || undoable || quiet ? "rd-head" : "rd-head rd-idle"} ref={watch}>
          {state.said && <p role="alert" className="av-status">{state.said}</p>}
          {/* Undo stands by the sentence of its own dismiss, whatever another view says in the page's status since. */}
          <p role="status" className="av-status">{undoable && <>{words.dismissed()} {restore(undo.id, LABELS.undo)}</>}</p>
          {quiet && <p className="av-status">{NO_THOUGHTS}</p>}
        </div>
        {/* A card that cannot be drawn says so in its place, and is tried when its thought arrives anew. */}
        {cards.map((thought) => (
          <Whole key={thought.id} of={thought} instead={<Undrawn id={thought.id} watch={watch} />}>
            <Card
              thought={thought} lit={state.lit === thought.id} watch={watch} declined={thought.state === "dismissed"} clicks={clicks}
              unheard={state.agentConnected === false} harness={state.harness} connected={state.agentConnected}
              open={openId === thought.id} cursor={cursorId === thought.id} surfaced={surfaced.includes(thought.id)}
              onOpen={openThread} onCursor={setCursorId}
            />
          </Whole>
        ))}
        {gone.length > 0 && (
          <details className="rd-gone" ref={watch}>
            <summary>{dismissedCount(gone.length)}</summary>
            <ul>
              {gone.map((thought) => (
                <li key={thought.id}>
                  <span>{words.about(thought)}</span>
                  {restore(thought.id, LABELS.restore)}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
      {/* SPIKE: the key hint and the open thread's pane, over the margin's blank space. */}
      <ThreadArea
        thoughts={thoughts} openId={openId} shown={shown} sought={sought} clicks={clicks}
        unheard={state.agentConnected === false} harness={state.harness} connected={state.agentConnected}
        onClose={closeThread}
      />
      {/* Narrow, the thoughts are a drawer over the note: this opens it, and the filter narrows what it holds. */}
      <Handle drawer={drawer} setDrawer={setDrawer} query={query} setQuery={setQuery} count={thoughts.length} />
    </>
  );
}
