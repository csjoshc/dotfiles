// The text size both clients offer: the root's font size as a per cent, 80 to 150 in steps of 10,
// 100 being the text's own size. The board (web/src/zoom.js) and the shell (client/shell.js) set the
// same steps on the same root, so both draw one control over one value; each keeps its choice in its
// own origin's storage, since a page and the board are different origins.
export const ZOOM_MIN = 80;
export const ZOOM_MAX = 150;
export const ZOOM_STEP = 10;
export const ZOOM_BASE = 100;

/** `size` moved `by` steps (-1 or 1), never past an end. */
export const zoomStep = (size, by) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, size + by * ZOOM_STEP));

/** Whether `size` is one these steps name: a whole step between the ends. */
export const knownZoom = (size) => Number.isInteger(size) && size >= ZOOM_MIN && size <= ZOOM_MAX && size % ZOOM_STEP === 0;
