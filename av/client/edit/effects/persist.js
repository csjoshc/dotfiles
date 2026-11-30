// The client's part of a page across a reload: the mode and the open box, kept in the tab's session
// storage under "av-edit:" and the page's signed id, read back after the first arrival. Never the
// file's text, which the server has, and never a comment draft, which is the shell's. The module
// names no browser global: `io.storage` (`getItem` and `setItem`) and `io.page` (the page's signed
// id) are handed in. The shell reloads the page on the stream's return with no say for the client,
// which is why every change is stored.

// `value` is a state of this page when it is an object whose `mode` is an object with a string
// `name` and whose `block` is null or an object. What is kept from it is those two keys alone.
const readable = (value) =>
  value !== null && typeof value === "object" && !Array.isArray(value)
  && value.mode !== null && typeof value.mode === "object" && !Array.isArray(value.mode)
  && typeof value.mode.name === "string"
  && (value.block === null || (typeof value.block === "object" && !Array.isArray(value.block)));

export function start(store, io) {
  const key = `av-edit:${io.page}`;

  // What the storage held for this page, or null for anything this page cannot read back: text
  // that is not JSON, JSON of another shape, a missing key, another page's key, a getItem that
  // throws. All the same to it: it opens as a new page.
  let kept = null;
  try {
    const held = io.storage.getItem(key);
    const value = held === null ? null : JSON.parse(held);
    if (readable(value)) kept = { mode: value.mode, block: value.block };
  } catch {}

  let sent = kept === null; // `restored` was sent, or there is nothing to send
  let told = false; // a refused write of a boxed state was told already
  let wroteMode; // the mode the last written value held (undefined until one is written)
  let wroteBlock; // the box it held

  // `restored` goes once, at start when the store holds a file already, else at the first change
  // after which `file.rev` is not null: the box can be placed only against a file the store holds.
  // A dispatch that throws on it is caught, and the page opens as a new page.
  const restore = () => {
    if (sent || store.getState().file.rev === null) return;
    sent = true;
    try {
      store.dispatch(store.actions.restored({ mode: kept.mode, block: kept.block }));
    } catch {}
  };

  store.subscribe(() => {
    restore();
    if (!sent) return; // nothing is written before a stored state is restored, or it clobbers it
    const state = store.getState();
    if (state.mode === wroteMode && state.block === wroteBlock) return;
    try {
      io.storage.setItem(key, JSON.stringify({ mode: state.mode, block: state.block }));
      wroteMode = state.mode;
      wroteBlock = state.block;
    } catch {
      // A refused write throws nothing further and stops no later write; the first one of a state
      // that holds a box tells the page the draft is not kept across a reload, once.
      if (state.block !== null && !told) {
        told = true;
        store.dispatch(store.actions.draftNotKept());
      }
    }
  });
  restore();
}
