// The client's side of the seam between the shell and a doc page's editor: it hears the shell's
// two events on the document it is handed and sends the one back when Edit turns on, and it names
// no other. Every action comes from the store's own creators; the module writes none by hand.

// A draw arrives as one arrival: the text and the revision the shell drew, whether the file may
// be edited and why not, and as `drawn` the revision of this very render. The rendered markup is
// the shell's and goes no further. A payload that lacks the revision the draw is of, or whose
// text is neither the file's nor the marker that it cannot be read, is no arrival, and null is
// answered. The box reduces this same answer as the shell asks it to take its place, ahead of
// the draw the store then hears.
export function arrival(store, detail) {
  const readable = typeof detail.text === "string" || detail.text === null;
  if (typeof detail.rev !== "string" || !readable) return null;
  return store.actions.fileArrived({
    text: detail.text,
    rev: detail.rev,
    editable: detail.editable,
    why: detail.why,
    drawn: detail.rev,
    history: detail.history,
  });
}

export function start(store, io) {
  io.document.addEventListener("av:doc", (event) => {
    const action = arrival(store, event.detail ?? {});
    if (action !== null) store.dispatch(action);
  });
  // The Comment toggle is the shell's; the mode mirrors it here. The shell says it at every call
  // of its setter, changed or not, so a repeat of the value last heard is no change.
  let picking;
  io.document.addEventListener("av:picking", (event) => {
    const on = event.detail?.on;
    if (on === picking) return;
    picking = on;
    store.dispatch(store.actions.modeMirrored(on));
  });
  // Edit turning on asks the shell to turn Comment off, once for each time it turns on: a change
  // that leaves it on, or turns it off, sends nothing.
  let editing = store.getState().mode.name === "edit";
  store.subscribe(() => {
    const now = store.getState().mode.name === "edit";
    if (now && !editing) io.document.dispatchEvent(new CustomEvent("av:edit"));
    editing = now;
  });
}
