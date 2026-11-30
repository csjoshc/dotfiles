// The one module that talks to the page's server: the doc's source is asked once at start, and a
// save is posted each time the box enters `saving` while none is in flight. Every answer, and every
// way a post can end without one, becomes exactly one action; whatever reaches a save after that is
// dropped. The module names no browser global: `io.fetch` (a promise of a response with `status`,
// `json()` and `text()`), `io.clock` (`setTimeout` and `clearTimeout`), `io.page` (the page's signed
// id) and `io.drawn` (the revision the page had drawn at load) are handed in.
//
// The shell may draw while `source` is on its way, and a draw wins over a read that began before
// it: such an answer brings the file's path and nothing else. The store must hear of every draw
// from the start of the read, so the page starts the seam before this module.
//
// The state keeps no revision for a box, so this module keeps the `file.rev` of a save's first post
// and sends it with every later post of that save. It is forgotten when the route answers — ok, a
// refusal, or a 4xx, which the route sends before it looks at the file — and when the box is gone:
// only a post with no answer (nothing back, a 5xx, a 200 the page cannot read) is sent again with
// it, so a "Try again" after a lost answer still names the revision the page drew, and the route
// tells a save that landed from a fresh one.

// `answer` is the object `source` answers: the file's path, its text or null, its revision, whether
// it may be edited and why not. Anything else a GET brought back is not read.
const arrived = (answer) =>
  answer !== null && typeof answer === "object" && !Array.isArray(answer)
  && typeof answer.path === "string"
  && (typeof answer.text === "string" || answer.text === null)
  && typeof answer.rev === "string"
  && typeof answer.editable === "boolean"
  && typeof answer.why === "string";

export function start(store, io) {
  const failed = (reason) => store.actions.blockFailed(`Not saved: ${reason}. Your text is kept.`);

  // The doc's source, once: it becomes one fileArrived. A source that fails — no server, a status
  // that is not 200, a body that is not that object — sends no action, and the page stays as it
  // loaded.
  // Noted before the read is made: a draw the store hears later makes another object of it.
  const before = store.getState().file;
  io.fetch(`/p/${io.page}/source`).then((r) => {
    if (r.status !== 200) return;
    r.json().then((answer) => {
      if (!arrived(answer)) return;
      // After such a draw the answer may be of an older file, and revisions never say which is
      // newer: it tells its path alone, as an arrival of the revision the store already holds.
      const held = store.getState().file;
      const { text, rev, editable, why } = held === before ? answer : held;
      // The shell shows its last draw's revision, and the page's at load until the store hears one.
      const drawn = held.drawn ?? io.drawn;
      store.dispatch(store.actions.fileArrived({ path: answer.path, text, rev, editable, why, drawn }));
    }, () => {});
  }, () => {});

  // What a save's answer becomes, whichever of the two `put_block` in av/avlib/edit.py gives;
  // anything else the page cannot read is told as a server that did not answer. `answered` says
  // whether the body was one of the route's own answers: only then is the kept revision forgotten.
  const actionOf = (body) => {
    if (body !== null && typeof body === "object" && !Array.isArray(body)) {
      if (body.ok === true && typeof body.lines === "string" && typeof body.rev === "string") {
        return { action: store.actions.blockSaved(body.lines), answered: true };
      }
      if (body.ok === false && typeof body.said === "string") {
        if (body.changed === true) return { action: store.actions.blockRefused(), answered: true };
        if (body.changed === false) return { action: failed(body.said), answered: true };
      }
    }
    return { action: failed("the page server did not answer"), answered: false };
  };

  // A response read: its status decides how it is read further, and `settle` gets the one action it
  // makes and whether the route answered the save — ok or a refusal out of a 200, or a 4xx, which
  // the route sends before it looks at the file, so no landed save can hide behind one. Every other
  // end of a post (a 5xx, a body the page cannot read, no server at all) is a post with no answer.
  const read = (r, settle) => {
    if (r.status === 200) {
      r.json().then(
        (body) => {
          const { action, answered } = actionOf(body);
          settle(action, answered);
        },
        () => settle(failed("the page server did not answer"), false),
      );
      return;
    }
    if (r.status >= 400 && r.status < 500) {
      r.text().then(
        (text) => settle(failed(text.trim() || `the server answered ${r.status}`), true),
        () => settle(failed(`the server answered ${r.status}`), true),
      );
      return;
    }
    settle(failed(`the server answered ${r.status}`), false);
  };

  let pending = null; // only an identical post retries the unanswered edit
  let flying = false; // a post is out whose end has not become its action yet
  store.subscribe(() => {
    const state = store.getState();
    if (state.block === null) pending = null;
    if (flying || state.block === null || state.block.phase !== "saving") return;
    flying = true;
    const { lines, was, draft: text } = state.block;
    if (!pending || pending.lines !== lines || pending.was !== was || pending.text !== text) {
      pending = { lines, was, text, rev: state.file.rev };
    }
    const body = JSON.stringify(pending);
    // The save's one action comes of whichever ends it first; the timer's 10,000 ms or the answer.
    // The flag is this post's own: an end that comes after it — a late answer, another timer's
    // turn — is dropped, not told as the next post's.
    let ended = false;
    const settle = (action, answered) => {
      if (ended) return;
      ended = true;
      flying = false;
      io.clock.clearTimeout(timer);
      if (answered) pending = null;
      store.dispatch(action);
    };
    const timer = io.clock.setTimeout(() => settle(failed("the page server did not answer"), false), 10000);
    io.fetch(`/p/${io.page}/save`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
    }).then(
      (r) => read(r, settle),
      () => settle(failed("the page server did not answer"), false),
    );
  });
}
