// The drafts, the field's text and what that text is on, kept by a page in the browser's storage so
// a reload loses none of them, and shared with the other tabs on the note so none of them shows a
// draft the others lost. The storage is handed in, so node can stand in for it; nothing here throws,
// whatever the storage does or holds. What comes back is not trusted to be drafts or a target: the
// store takes only what is. A note has one key, whichever of its tabs writes: two tabs of one note
// share what is kept, and a reload reads what the last of them wrote.

// Every tab of a note speaks on a channel of this name, its storage key after it: a write the browser
// does not carry as a storage event (site data allowed in one tab and not another, or none at all)
// reaches the other tabs this way, and the event carries it where there is no channel.
const CHANNEL = "av-riddle-drafts";
const spoken = new Map(); // the channel this page speaks on, by the key it speaks of

function speaking(key) {
  if (spoken.has(key)) return spoken.get(key);
  let made = null;
  try {
    if (typeof BroadcastChannel === "function") made = new BroadcastChannel(`${CHANNEL}:${key}`);
    made?.unref?.(); // node's channel holds its process open; a page has no such call and none to make
  } catch {
    made = null; // no channel, or not allowed: the storage event is then the only word
  }
  spoken.set(key, made);
  return made;
}

/**
 * Keeps `drafts`, the field's `text` and the `target` the bar is on under `key`, and says `key` on the
 * channel so the note's other tabs read what is kept now. The target is kept for the text typed on
 * it: with no text, or on the whole note, there is none to keep. A storage that refuses is left alone.
 */
export function keep(storage, key, drafts, text, target, saying = speaking(key)) {
  try {
    const on = text && target && target.kind !== "note" ? { target } : {};
    if (drafts.length || text) storage.setItem(key, JSON.stringify({ drafts, text, ...on }));
    else storage.removeItem(key);
  } catch {
    // Full, or not allowed: the page works on without it, and the channel still carries the word.
  }
  try {
    saying?.postMessage(key);
  } catch {
    // A channel that closed under it says nothing; the storage event still does.
  }
}

// A text's first characters, as many as av takes in a message. Counted in whole characters, as the
// server counts them, so half of an emoji is never left.
function within(text, limit) {
  const characters = [...text];
  return characters.length > limit ? characters.slice(0, limit).join("") : text;
}

/**
 * What `keep` left under `key`: {drafts, text, target}, each empty (the target null) when there is
 * none or it cannot be read. With `limits`, the caps the page carries, the text is cut to the
 * longest message av takes: storage may hold a text of any size, and the field is given no more
 * than could be sent.
 */
export function kept(storage, key, limits) {
  try {
    const held = JSON.parse(storage.getItem(key) ?? "null");
    const text = typeof held?.text === "string" ? held.text : "";
    return {
      drafts: Array.isArray(held?.drafts) ? held.drafts : [],
      text: limits ? within(text, limits.text) : text,
      target: held?.target ?? null,
    };
  } catch {
    return { drafts: [], text: "", target: null };
  }
}

/**
 * Calls `heard` for each write under `key` another tab makes: once for the `storage` event `view`
 * gets in every tab but the writer, and once for the word on `saying`, the channel the writer posts
 * to. `heard` reads what is kept now with `kept`; it is told nothing of the write itself, since two
 * tabs may both have written since. Answers the function that stops listening, and neither listener
 * throws.
 */
export function watch(key, heard, view = globalThis, saying = speaking(key)) {
  const wrote = (event) => {
    if (event?.key == null || event.key === key) heard(); // null: the storage was cleared
  };
  const said = (event) => {
    if (event?.data === key) heard();
  };
  try {
    view?.addEventListener?.("storage", wrote);
  } catch {
    // A view without listeners is one this page cannot be told by; the channel still may.
  }
  try {
    saying?.addEventListener?.("message", said);
  } catch {
    // A channel that refuses its listener is no word at all.
  }
  return () => {
    try {
      view?.removeEventListener?.("storage", wrote);
    } catch {
      // Nothing to take back from a view that never took it.
    }
    try {
      saying?.removeEventListener?.("message", said);
    } catch {
      // As above, for the channel.
    }
  };
}
