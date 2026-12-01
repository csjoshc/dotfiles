// The board's text size: the root's font size as a per cent, 80 to 150 in steps of 10, kept in the
// board origin's localStorage. Every size of the board is in rem, so they all follow, while av's
// panel — sized in px — is left alone.
import { useLayoutEffect } from "react";
import { keep, kept } from "./state/kept.js";

const KEY = "av-board-zoom";
export const ZOOM_MIN = 80;
export const ZOOM_MAX = 150;
const STEP = 10;
const BASE = 100;

/** The zoom a press on A− or A+ moves to: one step `by` (-1 or 1), never past an end. */
export const zoomStep = (zoom, by) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, zoom + by * STEP));

/** Whether `value` is a size the board would set itself: a whole step between the ends. */
const known = (value) => Number.isInteger(value) && value >= ZOOM_MIN && value <= ZOOM_MAX && value % STEP === 0;

/** Read the kept text size from localStorage, falling back to 100%. */
export const readZoom = () =>
  kept(
    KEY,
    (raw) => {
      const zoom = Number(raw);
      return known(zoom) ? zoom : undefined;
    },
    BASE,
  );

/**
 * One of App's effects: applies the store's zoom to the root's font size before paint and writes
 * it back to localStorage. Storage errors are ignored.
 */
export function useZoom(state) {
  useLayoutEffect(() => {
    document.documentElement.style.fontSize = state.zoom === BASE ? "" : `${state.zoom}%`;
    keep(KEY, String(state.zoom));
  }, [state.zoom]);
}
