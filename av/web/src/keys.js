// The board's own keys, one table and one listener. `KEYS` is what the help overlay lists; `useKeys`
// is App's keydown on the document. A press with a modifier is the browser's — except Cmd or Ctrl
// with +, − or 0, which sizes the text and is kept from the page's zoom. A press inside a field is
// the owner's typing — except Esc, which leaves the field. While av's comment mode is on, the
// board's Esc is the shell's: it leaves comment mode and touches nothing of the board.
// `c` is never here: it is av's comment key on every page, so the shell keeps it. While a drawer is
// open the drawer itself answers the arrows and Esc, so this table's move and close run only when
// none is.
import { useEffect, useRef } from "react";
import { flushSync } from "react-dom";
import { typing } from "./components/focus.js";
import { arranged, order } from "./state/selectors.js";
import { closeDialog, openDialog, openDrawer, select, setView, setZoom } from "./state/store.js";
import { zoomStep } from "./zoom.js";

export { typing };

// The rows the help overlay shows, in order. `c` is last: the shell's own key, listed so the owner
// can read it beside the board's.
export const KEYS = [
  { press: "/", label: "Focus the filter" },
  { press: "n", label: "New task" },
  { press: "j or ↓", label: "Select the next task" },
  { press: "k or ↑", label: "Select the task before" },
  { press: "Enter", label: "Open the selected task" },
  { press: "Esc", label: "Close the topmost thing" },
  { press: "1, 2, 3", label: "Board, List or Graph" },
  { press: "?", label: "This help" },
  { press: "Cmd/Ctrl + − 0", label: "Text larger, smaller, or its own size" },
  { press: "c", label: "av's comment key, on every page" },
];

export const MOVES = { j: 1, ArrowDown: 1, k: -1, ArrowUp: -1 };
const VIEWS = { 1: "board", 2: "list", 3: "graph" };
// The element a task is drawn as, by view: the thing a move scrolls into sight.
export const DRAWN = { board: "card", list: "row", graph: "node" };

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
 * App's one keydown listener, installed once and reading the latest board props through a ref.
 * `board` is the store's state, its dispatch, the tasks the filter leaves and the time the order reads.
 */
export function useKeys(board) {
  const latest = useRef(board);
  latest.current = board;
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
      // Cmd or Ctrl with +, − or 0: the text's size, kept from the page's own zoom.
      if (event.metaKey || event.ctrlKey) {
        if (!["=", "+", "-", "0"].includes(event.key)) return;
        event.preventDefault();
        dispatch(event.key === "0" ? setZoom(100) : setZoom(zoomStep(state.zoom, event.key === "-" ? -1 : 1)));
        return;
      }
      // Any other modifier's press is the browser's, a letter with Shift the typing's own.
      if (event.altKey || (event.shiftKey && event.key !== "?")) return;
      const field = typing(event.target);
      if (event.key === "Escape") {
        if (field) {
          // Esc leaves the field first and its text stays; the next one acts on what is open.
          event.target.blur();
        } else if (!shells(event)) {
          // The topmost thing: a dialog, then — the open drawer's own key takes it — the selection.
          if (state.dialog) dispatch(closeDialog());
          else if (!state.drawer && state.selected) dispatch(select(null));
        }
        return;
      }
      if (field) return;
      if (state.dialog) {
        // Only Esc is answered while a dialog is open — and ?, which closes the help it opened.
        if (state.dialog.name === "help" && event.key === "?") dispatch(closeDialog());
        return;
      }
      const step = MOVES[event.key];
      if (step) {
        if (state.drawer) return; // an open drawer moves itself
        const next = stepFrom(state, tasks, now, state.selected, step, { enter: true });
        if (next === undefined) return;
        event.preventDefault();
        // Drawn first: a lane draws a card past its cap, or opens its fold, only for the selection.
        flushSync(() => dispatch(select(next)));
        const short = tasks.find((task) => task.uid === next)?.short;
        document.getElementById(`${DRAWN[state.view]}-${short}`)?.scrollIntoView({ block: "nearest" });
        return;
      }
      switch (event.key) {
        case "Enter":
          // Only the page's own press: a focused element's Enter is that element's own doing.
          if (!state.drawer && state.selected && event.target === document.body) {
            dispatch(openDrawer(state.selected));
          }
          break;
        case "/":
          event.preventDefault();
          document.getElementById("filter-input")?.focus();
          break;
        case "n":
          if (state.repos.length) dispatch(openDialog("new-task"));
          break;
        case "?":
          dispatch(openDialog("help"));
          break;
        default:
          if (VIEWS[event.key]) dispatch(setView(VIEWS[event.key]));
      }
    };
    document.addEventListener("keydown", pressed);
    return () => {
      window.removeEventListener("keydown", mark, true);
      document.removeEventListener("keydown", pressed);
    };
  }, []);
}
