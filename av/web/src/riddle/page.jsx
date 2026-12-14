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
 * Spelled out, not built from the id: a style scanner can only check a name it can read.
 */
const INKS = [
  "var(--rd-c0)",
  "var(--rd-c1)",
  "var(--rd-c2)",
  "var(--rd-c3)",
  "var(--rd-c4)",
  "var(--rd-c5)",
  "var(--rd-c6)",
  "var(--rd-c7)",
  "var(--rd-c8)",
  "var(--rd-c9)",
  "var(--rd-c10)",
  "var(--rd-c11)",
  "var(--rd-c12)",
  "var(--rd-c13)",
  "var(--rd-c14)",
  "var(--rd-c15)",
  "var(--rd-c16)",
  "var(--rd-c17)",
  "var(--rd-c18)",
  "var(--rd-c19)",
  "var(--rd-c20)",
  "var(--rd-c21)",
  "var(--rd-c22)",
  "var(--rd-c23)",
  "var(--rd-c24)",
  "var(--rd-c25)",
  "var(--rd-c26)",
  "var(--rd-c27)",
  "var(--rd-c28)",
  "var(--rd-c29)",
  "var(--rd-c30)",
  "var(--rd-c31)",
];

export function thoughtInk(id) {
  return INKS[(id - 1) % INKS.length];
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
