// What every view of a riddle note's page shares: the page's one store, its requests, its limits
// and its storage key, handed down by context, and the one way a view reads the store.
import { createContext, useContext, useSyncExternalStore } from "react";

export const Page = createContext(null);

/** {store, api, limits, storage, key, keptText}: the page's store, its requests, av's caps, the browser's storage (or null), its storage key, the field's kept text. */
export function usePage() {
  return useContext(Page);
}

/** The store's state now; the view draws again when it changes. No view keeps a copy of it. */
export function useRiddle() {
  const { store } = usePage();
  return useSyncExternalStore(store.listen, store.get);
}

/**
 * The browser's storage, or null when it refuses the page: with site data blocked, reading
 * `localStorage` itself throws, before drafts.js can catch anything.
 */
export function heldStorage() {
  try {
    return localStorage;
  } catch {
    return null;
  }
}

// What one view asks of another without importing it: a card asks for its passage to be shown, and
// a call asks for the field. Each is a DOM event on the document, as the shell's own are.
export const SHOW = "rd:show"; // detail {id}: scroll the note to this thought's passage
export const FIELD = "rd-field"; // the id of the bar's one field
export const OPEN_THREAD = "rd:open-thread"; // detail {id, focus}: open this thought's thread pane

export function showPassage(id) {
  document.dispatchEvent(new CustomEvent(SHOW, { detail: { id } }));
}

/**
 * A thought's colour, as a CSS variable from riddle.css's thirty-two tones, cycled by id so a
 * cell, its passage mark and its pane always agree without sharing state. Redundant with the
 * quote text and the state words: the colour only associates, it never carries meaning alone.
 */
export function thoughtInk(id) {
  return `var(--rd-c${(id - 1) % 32})`;
}

export function openThread(id, focus = false) {
  document.dispatchEvent(new CustomEvent(OPEN_THREAD, { detail: { id, focus } }));
}

/**
 * The open thought on these exact words, or null: a second comment on a passage joins it
 * instead of opening a second card on the same words.
 */
export function openThoughtFor(thoughts, quote) {
  return thoughts.find((thought) => thought.quote === quote && thought.state === "open") ?? null;
}

export function focusField() {
  document.getElementById(FIELD)?.focus();
}
