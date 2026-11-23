// The drafts, the field's text and what that text is on, kept by a page in the browser's storage so
// a reload loses none of them. The storage is handed in, so node can stand in for it; neither
// function throws, whatever the storage does or holds. What comes back is not trusted to be drafts
// or a target: the store takes only what is. A note has one key, whichever of its tabs writes: two
// tabs of one note share what is kept, and a reload reads what the last of them wrote.

/**
 * Keeps `drafts`, the field's `text` and the `target` the bar is on under `key`. The target is kept
 * for the text typed on it: with no text, or on the whole note, there is none to keep. A storage
 * that refuses is left alone.
 */
export function keep(storage, key, drafts, text, target) {
  try {
    const on = text && target && target.kind !== "note" ? { target } : {};
    if (drafts.length || text) storage.setItem(key, JSON.stringify({ drafts, text, ...on }));
    else storage.removeItem(key);
  } catch {
    // Full, or not allowed: the page works on without it.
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
