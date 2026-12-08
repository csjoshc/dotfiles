// The board's own keys, one table and one listener. `KEYS` is what the help overlay lists; `useKeys`
// is App's keydown on the document, and also the owner of the board's tab order: each group of
// cards, rows or feed controls is one tab stop (ROVING), and the keys patrol it. A press with a
// modifier is the browser's — except Cmd or Ctrl with +, − or 0, which sizes the text and is kept
// from the page's zoom. A press inside a field is the owner's typing — except Esc, which leaves the
// field, and Enter in the filter, which opens the task it names. While av's comment mode
// is on, the board's Esc is the shell's: it leaves comment mode and touches nothing of the board.
// `c` is never here: it is av's comment key on every page, so the shell keeps it. While a drawer is
// open the drawer itself answers the arrows and Esc, so this table's move and close run only when
// none is.
import { useEffect, useLayoutEffect, useRef } from "react";
import { flushSync } from "react-dom";
import { typing } from "./components/focus.js";
import { arranged, order } from "./state/selectors.js";
import { closeDialog, openDialog, openDrawer, select, setView, setZoom } from "./state/store.js";
import { zoomStep } from "./zoom.js";

export { typing };

// The chord a reply sends on, printed in the box and in this table from the one word.
export const SEND_CHORD = "Cmd/Ctrl + Enter";

// The rows the help overlay shows, in order. `c` is last: the shell's own key, listed so the owner
// can read it beside the board's.
export const KEYS = [
  { press: "/", label: "Focus the filter" },
  { press: "n", label: "New task" },
  { press: "j or ↓", label: "Select the next task" },
  { press: "k or ↑", label: "Select the task before" },
  { press: "Page Down or Page Up", label: "Select a page on or back" },
  { press: "Home or End", label: "Select the first or last task" },
  { press: "Enter", label: "Open the selected task" },
  { press: SEND_CHORD, label: "Send the reply" },
  { press: "Esc", label: "Close the topmost thing" },
  { press: "1, 2, 3", label: "Board, List or Graph" },
  { press: "?", label: "This help" },
  { press: "Cmd/Ctrl + − 0", label: "Text larger, smaller, or its own size" },
  { press: "c", label: "av's comment key, on every page" },
];

export const MOVES = { j: 1, ArrowDown: 1, k: -1, ArrowUp: -1 };
// How many tasks a page jumps over. A page is a fixed span, not what a window happens to fit:
// the board orders tasks across lanes, so there is no single visible page to measure.
const PAGE = 10;
// The jumps beside the steps: a page either way, or the whole order's ends.
const JUMPS = { PageDown: PAGE, PageUp: -PAGE, Home: "first", End: "last" };
const VIEWS = { 1: "board", 2: "list", 3: "graph" };
// The element a task is drawn as, by view: the thing a move scrolls into sight.
export const DRAWN = { board: "card", list: "row", graph: "node" };

// Groups the keys keep to one tab stop: the board's cards, the list's rows, and the drawer feed's
// controls. One item of each group holds tabIndex 0 and the rest -1, so Tab reaches the group once
// and the keys (or the feed's own arrows) patrol it.
const FEED_ITEMS = ".feed-lines :is(button, [tabindex]), .feed > button";
const ROVING = [
  { root: ".board-canvas", items: ".card" },
  { root: "#list-table", items: ".list-row" },
  { root: ".feed", items: FEED_ITEMS },
];
// The feed's own patrol: the arrows and the jumps move focus between its controls, which are one
// tab stop together.
const FEED_MOVES = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1, PageDown: PAGE, PageUp: -PAGE };
const FEED_EDGES = { Home: "first", End: "last" };

/** The uid of the task an element draws, by the one id every card and row shares: `<group>-<short>`.
 * The short is matched whole, so a short that is a suffix of another (`4` in `1uf-4`) cannot win. */
const uidOf = (element, tasks) => {
  const id = element.id ?? "";
  const at = id.indexOf("-");
  return at < 0 ? undefined : tasks.find((task) => task.short === id.slice(at + 1))?.uid;
};

/**
 * Keep each roving group to one tab stop: the focused item, else the selected task's, else the
 * last active one, else the first. `lastActive` remembers one per group between calls.
 */
function rove(state, tasks, lastActive) {
  for (const { root, items: selector } of ROVING) {
    for (const group of document.querySelectorAll(root)) {
      const items = [...group.querySelectorAll(selector)];
      if (!items.length) continue;
      const focused = items.find((element) => element === document.activeElement);
      const chosen = items.find((element) => uidOf(element, tasks) === state.selected);
      const last = lastActive.get(group);
      const active = focused ?? chosen ?? (items.includes(last) ? last : items[0]);
      lastActive.set(group, active);
      for (const element of items) {
        const value = element === active ? 0 : -1;
        if (element.tabIndex !== value) element.tabIndex = value;
      }
    }
  }
}

/** Whether av's comment mode is on: the shell's toggle shares the board's document. */
export const picking = () => document.getElementById("av-pick")?.getAttribute("aria-pressed") === "true";

/**
 * Whether the press was the shell's: an Esc while comment mode is on leaves it, and closes nothing
 * of the board. It is marked from the window's capture phase, ahead of the shell's own keydown on
 * this document — which turns comment mode off first, so a handler reading the toggle after it
 * would see off. `useKeys` marks it; the drawer's own handler honours it.
 */
export const shells = (event) => event.avShell === true;

/**
 * Step `by` (+1 or -1) from task uid `from` in the current view's order.
 * When `from` is absent from the order: returns the first/last uid if `enter` is true, else
 * `undefined` (so an open drawer on a task outside the order moves nothing).
 */
export function stepFrom(state, tasks, now, from, by, { enter = false } = {}) {
  const uids = order(state.view, state.group, tasks, state.epics, now, state.rules, arranged(state));
  const at = uids.indexOf(from);
  if (at < 0) return enter ? uids[by > 0 ? 0 : uids.length - 1] : undefined;
  return uids[at + by];
}

/**
 * The task a jump lands on from `from`: `to` tasks forward or back (a page, clamped to the order's
 * ends), or "first"/"last". With nothing selected it enters at the end the jump points to.
 */
export function jumpFrom(state, tasks, now, from, to) {
  const uids = order(state.view, state.group, tasks, state.epics, now, state.rules, arranged(state));
  if (!uids.length) return undefined;
  if (to === "first") return uids[0];
  if (to === "last") return uids[uids.length - 1];
  const at = uids.indexOf(from);
  if (at < 0) return uids[to > 0 ? 0 : uids.length - 1];
  return uids[Math.max(0, Math.min(uids.length - 1, at + to))];
}

// A press any other handler leaves to the browser (tab switch, history, page keys) or to the field
// (a shifted letter): only a bare press, `?` and the zoom keys above are the board's.
const browserPress = (event) =>
  event.metaKey || event.ctrlKey || event.altKey || (event.shiftKey && event.key !== "?");

// Cmd or Ctrl with +, − or 0 sizes the text, kept from the page's own zoom.
function zoomed(event, state, dispatch) {
  if (!(event.metaKey || event.ctrlKey) || !["=", "+", "-", "0"].includes(event.key)) return false;
  event.preventDefault();
  dispatch(event.key === "0" ? setZoom(100) : setZoom(zoomStep(state.zoom, event.key === "-" ? -1 : 1)));
  return true;
}

// Enter in the filter is a goto: it opens the task whose id it names exactly, even one the filter
// hides, or the one task it leaves. A wider search may match more, so an exact id wins.
function named(event, all, shown, dispatch) {
  if (event.target?.id !== "filter-input" || event.key !== "Enter") return false;
  const text = event.target.value.trim();
  const target = all.find((task) => task.id === text) ?? (shown.length === 1 ? shown[0] : null);
  if (!target) return false;
  event.preventDefault();
  dispatch(select(target.uid));
  dispatch(openDrawer(target.uid));
  event.target.blur();
  return true;
}

// The feed's controls are one tab stop together: its arrows and jumps move the focus between
// them, and `reconcile` makes the focused one the stop.
function feedPatrol(event, reconcile) {
  const feed = event.target?.closest?.(".feed");
  const move = FEED_MOVES[event.key];
  const edge = FEED_EDGES[event.key];
  if (!feed || (move === undefined && !edge)) return false;
  const items = [...feed.querySelectorAll(FEED_ITEMS)];
  const at = items.indexOf(event.target);
  if (at < 0) return false;
  const to = edge === "first" ? 0 : edge === "last" ? items.length - 1 : Math.max(0, Math.min(items.length - 1, at + move));
  event.preventDefault();
  items[to].focus();
  reconcile();
  return true;
}

// j/k, the arrows and the jumps: move the selection, and the focus when a card or row holds it.
function moved(event, state, tasks, now, dispatch, reconcile) {
  const step = MOVES[event.key];
  const jump = JUMPS[event.key];
  if (!step && jump === undefined) return false;
  if (state.drawer) return true; // an open drawer moves itself
  // A focused card or row is where the move starts, even before it is selected.
  const from = uidOf(document.activeElement ?? {}, tasks) ?? state.selected;
  const next = jump !== undefined
    ? jumpFrom(state, tasks, now, from, jump)
    : stepFrom(state, tasks, now, from, step, { enter: true });
  if (next === undefined) return true;
  event.preventDefault();
  // Drawn first: a lane draws a card past its cap, or opens its fold, only for the selection.
  flushSync(() => dispatch(select(next)));
  const short = tasks.find((task) => task.uid === next)?.short;
  const drawn = document.getElementById(`${DRAWN[state.view]}-${short}`);
  // Elsewhere the drawn element is only scrolled into sight.
  if (drawn && document.activeElement?.matches?.(".card, .list-row")) {
    drawn.focus({ preventScroll: true });
    drawn.scrollIntoView({ block: "nearest" });
    // After the focus, not in the draw above: the stop follows the focused card, not the old one.
    reconcile();
  } else {
    drawn?.scrollIntoView({ block: "nearest" });
  }
  return true;
}

// The board's single-key shortcuts, after the moves and the feed's own keys.
function shortcut(event, state, dispatch) {
  switch (event.key) {
    case "Enter":
      // Only the page's own press: a focused element's Enter is that element's own doing.
      if (!state.drawer && state.selected && event.target === document.body) dispatch(openDrawer(state.selected));
      return;
    case "/":
      event.preventDefault();
      document.getElementById("filter-input")?.focus();
      return;
    case "n":
      if (state.repos.length) dispatch(openDialog("new-task"));
      return;
    case "?":
      dispatch(openDialog("help"));
      return;
    default:
      if (VIEWS[event.key]) dispatch(setView(VIEWS[event.key]));
  }
}

/**
 * App's one keydown listener, installed once and reading the latest board props through a ref.
 * `board` is the store's state, its dispatch, the tasks the filter leaves and the time the order reads.
 */
export function useKeys(board) {
  const latest = useRef(board);
  latest.current = board;
  // The roving reconcile, shared by the draw that just happened and the observer of a later one.
  const reconcile = useRef(() => {});
  useLayoutEffect(() => {
    reconcile.current();
  });
  useEffect(() => {
    const lastActive = new WeakMap();
    reconcile.current = () => rove(latest.current.state, latest.current.tasks, lastActive);
    reconcile.current();
    // Card and ListView hardcode tabIndex 0 on every item, and React writes it on mount and leaves
    // it: the observer puts the group's one stop back whenever an item asserts itself.
    let scheduled = false;
    const observer = new MutationObserver(() => {
      if (scheduled) return;
      scheduled = true;
      queueMicrotask(() => {
        scheduled = false;
        reconcile.current();
      });
    });
    observer.observe(document.body, { subtree: true, attributes: true, attributeFilter: ["tabindex"] });
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    // On the way down, ahead of the shell's own keydown: an Esc pressed while comment mode is on is
    // marked the shell's, so the board's handlers — this one's and the drawer's — leave it alone.
    const mark = (event) => {
      if (event.key === "Escape" && picking()) event.avShell = true;
    };
    window.addEventListener("keydown", mark, true);
    const pressed = (event) => {
      if (event.defaultPrevented) return;
      const { state, dispatch, tasks, now } = latest.current;
      if (zoomed(event, state, dispatch)) return;
      if (browserPress(event)) return;
      const field = typing(event.target);
      if (event.key === "Escape") {
        // Esc leaves the field first and its text stays; the next one acts on what is open.
        if (field) event.target.blur();
        // The topmost thing: a dialog, then — the open drawer's own key takes it — the selection.
        else if (!shells(event)) {
          if (state.dialog) dispatch(closeDialog());
          else if (!state.drawer && state.selected) dispatch(select(null));
        }
        return;
      }
      if (named(event, state.tasks, tasks, dispatch)) return;
      if (field) return;
      if (state.dialog) {
        // Only Esc is answered while a dialog is open — and ?, which closes the help it opened.
        if (state.dialog.name === "help" && event.key === "?") dispatch(closeDialog());
        return;
      }
      if (feedPatrol(event, reconcile.current)) return;
      if (moved(event, state, tasks, now, dispatch, reconcile.current)) return;
      shortcut(event, state, dispatch);
    };
    document.addEventListener("keydown", pressed);
    return () => {
      window.removeEventListener("keydown", mark, true);
      document.removeEventListener("keydown", pressed);
    };
  }, []);
}
