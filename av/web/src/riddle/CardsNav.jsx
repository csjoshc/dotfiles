// SPIKE (Thread A, issue #1212): the open thread's state and the keyboard that moves between
// cells, split out of Cards.jsx so Cards itself gains no branches. At most one thread is open,
// in the pane; every cell stays collapsed. `cursor` is the cell the keyboard is on.
import { useCallback, useEffect, useRef, useState } from "react";

import * as words from "../../../client/riddle/words.js";
import { OPEN_THREAD } from "./page.jsx";
import { PANE, ThreadPane } from "./ThreadPane.jsx";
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
