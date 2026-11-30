// The board's text size: the root's font size as a per cent, 80 to 150 in steps of 10, kept in the
// board origin's localStorage. Every size of the board is in rem, so they all follow, while av's
// panel — sized in px — is left alone.
import { useEffect } from "react";
import { setZoom } from "./state/store.js";

const KEY = "av-board-zoom";
export const ZOOM_MIN = 80;
export const ZOOM_MAX = 150;
const STEP = 10;
const BASE = 100;

/** The zoom a press on A− or A+ moves to: one step `by` (-1 or 1), never past an end. */
export const zoomStep = (zoom, by) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, zoom + by * STEP));

/** Whether `kept` is a size the board would set itself: a whole step between the ends. */
const known = (kept) => Number.isInteger(kept) && kept >= ZOOM_MIN && kept <= ZOOM_MAX && kept % STEP === 0;

/**
 * One of App's effects: at load the kept size reaches the store; from then on the store's zoom is
 * applied to the root's font size and written back. A kept value the board would not set, and a
 * storage that cannot be read or written, are both ignored: the board opens at its own size and the
 * buttons still work.
 */
export function useZoom(state, dispatch) {
  useEffect(() => {
    let kept;
    try {
      kept = localStorage.getItem(KEY);
    } catch {
      return;
    }
    const zoom = Number.parseInt(kept, 10);
    if (known(zoom)) dispatch(setZoom(zoom));
  }, [dispatch]);

  useEffect(() => {
    document.documentElement.style.fontSize = state.zoom === BASE ? "" : `${state.zoom}%`;
    try {
      localStorage.setItem(KEY, String(state.zoom));
    } catch {
      // A storage that cannot be written forgets the size; the board still draws.
    }
  }, [state.zoom]);
}
