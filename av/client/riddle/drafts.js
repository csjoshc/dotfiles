// The drafts and the field's text a page keeps in the browser's storage, so a reload loses neither.
// The storage is handed in, so node can stand in for it; neither function throws, whatever the
// storage does or holds. What comes back is not trusted to be drafts: the store takes only what is.

/** Keeps `drafts` and the field's `text` under `key`. A storage that refuses is left alone. */
export function keep(storage, key, drafts, text) {
  try {
    if (drafts.length || text) storage.setItem(key, JSON.stringify({ drafts, text }));
    else storage.removeItem(key);
  } catch {
    // Full, or not allowed: the page works on without it.
  }
}

/** What `keep` left under `key`: {drafts, text}, each empty when there is none or it cannot be read. */
export function kept(storage, key) {
  try {
    const held = JSON.parse(storage.getItem(key) ?? "null");
    return { drafts: Array.isArray(held?.drafts) ? held.drafts : [], text: typeof held?.text === "string" ? held.text : "" };
  } catch {
    return { drafts: [], text: "" };
  }
}
