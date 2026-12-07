// The header's text size on a page whose text is the shell's: the root's font size as a per cent,
// in the steps the board takes too (client/zoom_steps.js), kept in this origin's storage. Every size
// of a page's text is in rem, so it follows; the panel, in px, is left alone. The read and the step
// are here rather than in the binding, so a test drives them with no page.
import { ZOOM_BASE, ZOOM_MAX, ZOOM_MIN, knownZoom, zoomStep } from "../zoom_steps.js";

const TEXT_KEY = "av-text-size";

/** The text size to draw with: the kept one when the steps name it, else the text's own. */
export const textSize = (storage = localStorage) => {
  const size = Number.parseInt(storage.getItem(TEXT_KEY), 10);
  return knownZoom(size) ? size : ZOOM_BASE;
};

/** `size` as the root's font size: nothing at the text's own, which is what the sheet sets. */
export const fontSize = (size) => (size === ZOOM_BASE ? "" : `${size}%`);

/** Keep `size` for the next page, or forget it once it is the text's own again. */
export const keepTextSize = (size, storage = localStorage) => {
  if (size === ZOOM_BASE) storage.removeItem(TEXT_KEY);
  else storage.setItem(TEXT_KEY, String(size));
};

/** Draw the three buttons of the header's text size in `slot`, and wire them to the root. */
export function mountTextSize(slot) {
  let size = textSize();
  const button = (id, label, tip) => {
    const made = document.createElement("button");
    Object.assign(made, { id, type: "button", className: "av-icon", textContent: label, title: tip });
    made.setAttribute("aria-label", tip);
    slot.append(made);
    return made;
  };
  const smaller = button("zoom-out", "A−", "Make the text smaller");
  const reset = button("zoom-reset", "100%", "Back to the text's own size");
  const larger = button("zoom-in", "A+", "Make the text larger");
  const showSize = () => {
    document.documentElement.style.fontSize = fontSize(size);
    reset.textContent = `${size}%`;
    smaller.setAttribute("aria-disabled", String(size <= ZOOM_MIN));
    larger.setAttribute("aria-disabled", String(size >= ZOOM_MAX));
    keepTextSize(size);
  };
  const step = (by) => {
    size = zoomStep(size, by);
    showSize();
  };
  smaller.addEventListener("click", () => step(-1));
  larger.addEventListener("click", () => step(1));
  reset.addEventListener("click", () => {
    size = ZOOM_BASE;
    showSize();
  });
  showSize();
}
