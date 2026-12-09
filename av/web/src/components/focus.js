// Shared focus and keyboard-target helpers: tab-stop queries, text-entry detection, button
// activation for controls that are no native button, and focus preservation when one unmounts.
import { useCallback, useLayoutEffect, useRef } from "react";

const FOCUSABLE = "a[href],button,input,select,textarea,summary,[tabindex]";
// A key press inside one of these is the owner's typing, not a board or page shortcut.
const TYPED = 'input, textarea, select, [contenteditable="true"]';

/** Visible, enabled tab stops inside `root` (defaults to `document`). */
export const focusables = (root = document) =>
  [...root.querySelectorAll(FOCUSABLE)].filter((el) => el.tabIndex >= 0 && !el.disabled && el.checkVisibility());

/** The page's own tab stops, in order, excluding Base UI focus guards and card summaries. */
export const pageStops = () =>
  focusables(document).filter((el) => !el.closest("[data-base-ui-focus-guard], .card-summary"));

/** The tab stop after `el` in the page's own order (before it, with `shiftKey`), or undefined at either end. */
export const tabAfter = (el, shiftKey = false) => {
  const stops = pageStops();
  return stops[stops.indexOf(el) + (shiftKey ? -1 : 1)];
};

/** Whether `target` is inside a text-entry control where printable keys belong to typing. */
export const typing = (target) => Boolean(target?.closest?.(TYPED) || target?.isContentEditable);

/**
 * Runs `press` for a button's activation key, Enter or Space, on a control that is not a native
 * button (the browser activates those itself), and takes the key so Space scrolls nothing.
 * Returns whether it took the key.
 */
export function activate(event, press) {
  if (event.repeat || event.target !== event.currentTarget) return false;
  if (event.key !== "Enter" && event.key !== " ") return false;
  if (event.currentTarget.tagName === "BUTTON" || typing(event.target)) return false;
  event.preventDefault();
  press();
  return true;
}

/**
 * Keeps focus off the page when a focused control leaves it: returns a ref callback for each
 * control, and moves focus to `root` after the draw that removed one.
 */
export function useFocusKept(root) {
  const lost = useRef(false);
  useLayoutEffect(() => {
    if (!lost.current) return;
    lost.current = false;
    if (document.activeElement === document.body) root.current?.focus();
  });
  // React detaches a ref before it takes the element off the page, while it still holds focus.
  return useCallback(
    (element) => () => {
      if (document.activeElement === element) lost.current = true;
    },
    [],
  );
}
