// The reader's place across a reload of the same address: the window and named internal scrollers'
// scroll, and the focused field with its caret. The page reloads itself at times (a layout change, a
// stream reopened without one), and the owner may reload too; neither should throw away where they were.
const PLACE = "av:place";
// The scrollers a page of av's keeps its own scrolling in, by the class that names it.
const SCROLLERS = [".board-view", ".graph-view"];

export function keepPlace() {
  const active = document.activeElement;
  const caret = active && typeof active.selectionStart === "number" ? active.selectionStart : null;
  const scrollers = {};
  for (const selector of SCROLLERS) {
    const el = document.querySelector(selector);
    if (el) scrollers[selector] = { x: el.scrollLeft, y: el.scrollTop };
  }
  try {
    sessionStorage.setItem(
      PLACE,
      JSON.stringify({ href: location.href, y: scrollY, focus: active?.id || "", caret, scrollers }),
    );
  } catch {
    /* storage refused: the reload goes without the place */
  }
}

// One scroll attempt: put the window and each kept scroller back. An attempt that lands short
// (the page shrank since) counts as settled, not pending forever; a scroller not drawn yet does.
function restoreScroll(place) {
  let pending = false;
  if (scrollY !== place.y) scrollTo(0, place.y);
  for (const [selector, kept] of Object.entries(place.scrollers || {})) {
    const el = document.querySelector(selector);
    if (!el) {
      pending = true;
      continue;
    }
    if (el.scrollLeft !== kept.x || el.scrollTop !== kept.y) {
      el.scrollLeft = kept.x;
      el.scrollTop = kept.y;
    }
  }
  return pending;
}

// One focus attempt: focus the kept field (and its caret) only while nothing else has taken the
// focus meanwhile. Answers whether the field is still to come.
function restoreFocus(place, state) {
  if (!place.focus) return false;
  const active = document.getElementById(place.focus);
  if (!active) return true;
  if (state.focused) return false;
  if (document.activeElement !== document.body && document.activeElement !== active) return false;
  active.focus();
  state.focused = true;
  if (place.caret !== null && typeof active.setSelectionRange === "function") {
    try {
      active.setSelectionRange(place.caret, place.caret);
    } catch {
      /* no longer a text field */
    }
  }
  return false;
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
  // The page draws itself again after this script runs, so its scroll and its focus field may both
  // arrive a moment later: settle over a bounded window of frames until both hold.
  const state = { focused: false };
  const settle = (tries) => {
    // Both every frame: neither may starve the other by staying pending.
    const scrolled = restoreScroll(place);
    const focusedPending = restoreFocus(place, state);
    if ((scrolled || focusedPending) && tries > 0) requestAnimationFrame(() => settle(tries - 1));
  };
  settle(120);
}
