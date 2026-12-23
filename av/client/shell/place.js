// The reader's place across a reload of the same address: the scroll, and the focused field with its
// caret. The page reloads itself at times (a layout change, a stream reopened without one), and the
// owner may reload too; neither should throw away where they were.
const PLACE = "av:place";

export function keepPlace() {
  const active = document.activeElement;
  const caret = active && typeof active.selectionStart === "number" ? active.selectionStart : null;
  try {
    sessionStorage.setItem(PLACE, JSON.stringify({ href: location.href, y: scrollY, focus: active?.id || "", caret }));
  } catch {
    /* storage refused: the reload goes without the place */
  }
}

export function restorePlace() {
  let place = null;
  try {
    place = JSON.parse(sessionStorage.getItem(PLACE) || "null");
    sessionStorage.removeItem(PLACE);
  } catch {
    /* nothing kept */
  }
  if (!place || place.href !== location.href) return;
  requestAnimationFrame(() => scrollTo(0, place.y));
  // The page draws itself again after this script runs, so the field may arrive a moment later: look
  // for it over a bounded window rather than once, and never fight a focus set afterwards.
  const settle = (tries) => {
    const active = place.focus && document.getElementById(place.focus);
    if (!active) {
      if (tries > 0) requestAnimationFrame(() => settle(tries - 1));
      return;
    }
    active.focus();
    if (place.caret === null || typeof active.setSelectionRange !== "function") return;
    try {
      active.setSelectionRange(place.caret, place.caret);
    } catch {
      /* no longer a text field */
    }
  };
  settle(120);
}
