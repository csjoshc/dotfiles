// What every view of a riddle note's page shares: the page's one store, its requests, its limits
// and its storage key, handed down by context, and the one way a view reads the store.
import { createContext, useContext, useSyncExternalStore } from "react";

export const Page = createContext(null);

/** {store, api, limits, key, keptText}: the page's store, its requests, av's caps, its storage key, the field's kept text. */
export function usePage() {
  return useContext(Page);
}

/** The store's state now; the view draws again when it changes. No view keeps a copy of it. */
export function useRiddle() {
  const { store } = usePage();
  return useSyncExternalStore(store.listen, store.get);
}

// What one view asks of another without importing it: a card asks for its passage to be shown, and
// a call asks for the field. Each is a DOM event on the document, as the shell's own are.
export const SHOW = "rd:show"; // detail {id}: scroll the note to this thought's passage
export const FIELD = "rd-field"; // the id of the bar's one field

export function showPassage(id) {
  document.dispatchEvent(new CustomEvent(SHOW, { detail: { id } }));
}

export function focusField() {
  document.getElementById(FIELD)?.focus();
}
