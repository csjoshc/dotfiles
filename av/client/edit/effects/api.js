// The one module that talks to the page's server: the doc's source is asked once at start, and a
// save is posted each time the box enters `saving` while none is in flight. Every answer, and every
// way a post can end without one, becomes exactly one action; whatever reaches a save after that is
// dropped. The module names no browser global: `io.fetch` (a promise of a response with `status`,
// `json()` and `text()`), `io.clock` (`setTimeout` and `clearTimeout`), `io.page` (the page's signed
// id) and `io.drawn` (the revision the page had drawn at load) are handed in.
//
// The state keeps no revision for a box, so this module keeps the `file.rev` of a save's first post
// and sends it with every later post of that save. It is forgotten when the route answers, with ok
// or with a refusal, and when the box is gone: only a post that got no answer is sent again with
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

  // The doc's source, once: it becomes the first fileArrived. A source that fails — no server, a
  // status that is not 200, a body that is not that object — sends no action, and the page stays
  // as it loaded.
  io.fetch(`/p/${io.page}/source`).then((r) => {
    if (r.status !== 200) return;
    r.json().then((answer) => {
      if (!arrived(answer)) return;
      const { path, text, rev, editable, why } = answer;
      store.dispatch(store.actions.fileArrived({ path, text, rev, editable, why, drawn: io.drawn }));
    }, () => {});
  }, () => {});

  // What a save's answer becomes, whichever of section 6's two it is; anything else the page
  // cannot read is told as a server that did not answer.
  const actionOf = (body) => {
    if (body !== null && typeof body === "object" && !Array.isArray(body)) {
      if (body.ok === true && typeof body.lines === "string" && typeof body.rev === "string") {
        return store.actions.blockSaved(body.lines);
      }
      if (body.ok === false && typeof body.said === "string") {
        if (body.changed === true) return store.actions.blockRefused();
        if (body.changed === false) return failed(body.said);
      }
    }
    return failed("the page server did not answer");
  };

  // A response read: its status decides how it is read further, and `settle` gets the one action it
  // makes. `answered` is true for every status the route returned, so the kept revision is dropped.
  const read = (r, settle) => {
    if (r.status === 200) {
      r.json().then(
        (body) => settle(actionOf(body), true),
        () => settle(failed("the page server did not answer"), true),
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
    settle(failed(`the server answered ${r.status}`), true);
  };

  let rev = null; // the revision this save's first post carried, until it is answered or the box is gone
  let flying = false; // a post is out whose end has not become its action yet
  store.subscribe(() => {
    const state = store.getState();
    if (state.block === null) rev = null;
    if (flying || state.block === null || state.block.phase !== "saving") return;
    flying = true;
    if (rev === null) rev = state.file.rev;
    const body = JSON.stringify({ lines: state.block.lines, was: state.block.was, text: state.block.draft, rev });
    // The save's one action comes of whichever ends it first; the timer's 10,000 ms or the answer.
    const settle = (action, answered) => {
      if (!flying) return;
      flying = false;
      io.clock.clearTimeout(timer);
      if (answered) rev = null;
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
