// The drafts, the field's text and what that text is on, kept by a page in the browser's storage so
// a reload loses none of them. The storage is handed in, so node can stand in for it; neither
// function throws, whatever the storage does or holds. What comes back is not trusted to be drafts
// or a target: the store takes only what is.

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

/** What `keep` left under `key`: {drafts, text, target}, each empty (the target null) when there is none or it cannot be read. */
export function kept(storage, key) {
  try {
    const held = JSON.parse(storage.getItem(key) ?? "null");
    return {
      drafts: Array.isArray(held?.drafts) ? held.drafts : [],
      text: typeof held?.text === "string" ? held.text : "",
      target: held?.target ?? null,
    };
  } catch {
    return { drafts: [], text: "", target: null };
  }
}
