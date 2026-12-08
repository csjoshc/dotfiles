// The one module that talks to the page's server: the doc's source is asked once at start, a save is
// posted each time the box enters `saving`, and a restore each time it enters `restoring`, while
// none is in flight. Every answer, and every way a post can end without one, becomes exactly one
// action; whatever reaches a save after that is dropped. The module names no browser global:
// `io.fetch` (a promise of a response with `status`, `json()` and `text()`), `io.clock`
// (`setTimeout` and `clearTimeout`), `io.id` (makes a save's id), `io.page` (the page's signed id)
// and `io.drawn` (the revision the page had drawn at load) are handed in.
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
// tells a save that landed from a fresh one. A save also makes one `id` of its own, sent with its
// every post: one whose answer never came back is answered again, not written again (#538).
// A restore is posted as {restore, rev}: the point's name and the revision the page drew.

import { restorePoint } from "../state/block.js";

const NO_RESTORE = "Not restored: the page server did not answer.";

// `answer` is the object `source` answers: the file's path, its text or null, its revision, whether
// it may be edited and why not, and its restore points when it has any. Anything else a GET brought
// back is not read.
const points = (history) =>
  Array.isArray(history)
    ? history.filter((point) => point && typeof point.name === "string" && typeof point.at === "string")
      .map(({ name, at }) => ({ name, at }))
    : undefined;

const arrived = (answer) =>
  answer !== null && typeof answer === "object" && !Array.isArray(answer)
  && typeof answer.path === "string"
  && (typeof answer.text === "string" || answer.text === null)
  && typeof answer.rev === "string"
  && typeof answer.editable === "boolean"
  && typeof answer.why === "string";

// What a save's answer becomes, whichever of section 6's two it is; anything else the page cannot
// read is told as a server that did not answer.
function saveAction(store, failed, body) {
  if (body !== null && typeof body === "object" && !Array.isArray(body)) {
    if (body.ok === true && typeof body.lines === "string" && typeof body.rev === "string") {
      return store.actions.blockSaved(body.lines);
    }
    // A refusal, {done: false, said}: `changed` tells a save the file outran from one it refused.
    if (body.done === false && typeof body.said === "string") {
      return body.changed === true ? store.actions.blockRefused() : failed(body.said);
    }
  }
  return failed("the page server did not answer");
}

// A save's response read: its status decides how it is read further, and `settle` gets the one
// action it makes and whether the route answered the save — ok, or a refusal out of {done, said},
// which a 4xx always is, sent before the file is looked at, so no landed save can hide behind one.
// Every other end of a post (a 5xx, a body the page cannot read, no server at all) is a post with
// no answer.
function readSave(r, settle, store, failed) {
  if (r.status === 200 || (r.status >= 400 && r.status < 500)) {
    const four = r.status !== 200;
    r.json().then(
      (body) => {
        const answered = four || (body !== null && typeof body === "object" && (body.ok === true || body.done === false));
        settle(saveAction(store, failed, body), answered);
      },
      () => settle(four ? failed(`the server answered ${r.status}`) : failed("the page server did not answer"), four),
    );
    return;
  }
  settle(failed(`the server answered ${r.status}`), false);
}

// What a restore's answer becomes: the point is back, the revision moved under it, or the server
// could not be read. A refusal is {done: false, said}, and `changed` says the file outran the page.
function restoreAction(store, status, answer) {
  const object = answer !== null && typeof answer === "object" && !Array.isArray(answer);
  if (status === 200 && object && answer.ok === true) return { action: store.actions.restoreSaved(), answered: true };
  if (object && answer.done === false && typeof answer.said === "string") {
    const action = answer.changed === true
      ? store.actions.restoreRefused(answer.said)
      : store.actions.restoreFailed(`Not restored: ${answer.said}.`);
    return { action, answered: true };
  }
  return { action: store.actions.restoreFailed(NO_RESTORE), answered: false };
}

function readRestore(r, settle, store) {
  if (r.status !== 200 && !(r.status >= 400 && r.status < 500)) {
    settle(store.actions.restoreFailed(`Not restored: the server answered ${r.status}.`), false);
    return;
  }
  r.json().then(
    (answer) => {
      const { action, answered } = restoreAction(store, r.status, answer);
      settle(action, answered);
    },
    () => settle(store.actions.restoreFailed(NO_RESTORE), false),
  );
}

// One post of `body` to the save route. `finish` hears the one action its end makes and whether the
// route answered; an end after the first is dropped, and the timer's 10,000 ms is an end too.
function post(io, body, finish, timeout, read) {
  let ended = false;
  const settle = (action, answered) => {
    if (ended) return;
    ended = true;
    io.clock.clearTimeout(timer);
    finish(action, answered);
  };
  const timer = io.clock.setTimeout(() => settle(timeout(), false), 10000);
  io.fetch(`/p/${io.page}/save`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
  }).then(
    (r) => read(r, settle),
    () => settle(timeout(), false),
  );
}

// A save in flight: its body is kept while posts of it are unanswered, so a retry names the same
// revision and id as the first.
function postSave(store, io, state, flight) {
  const failed = (reason) => store.actions.blockFailed(`Not saved: ${reason}. Your text is kept.`);
  const { lines, was, draft: text } = state.block;
  if (!flight.pending || flight.pending.lines !== lines || flight.pending.was !== was || flight.pending.text !== text) {
    flight.pending = { lines, was, text, rev: state.file.rev, id: io.id() };
  }
  post(
    io, JSON.stringify(flight.pending),
    (action, answered) => {
      flight.flying = false;
      if (answered) flight.pending = null;
      store.dispatch(action);
    },
    () => failed("the page server did not answer"),
    (r, settle) => readSave(r, settle, store, failed),
  );
}

// A restore in flight: {restore, rev}, kept while its posts go unanswered.
function postRestore(store, io, state, flight) {
  const name = restorePoint(state.block);
  if (!flight.pendingRestore || flight.pendingRestore.restore !== name || flight.pendingRestore.rev !== state.file.rev) {
    flight.pendingRestore = { restore: name, rev: state.file.rev };
  }
  post(
    io, JSON.stringify(flight.pendingRestore),
    (action, answered) => {
      flight.flying = false;
      if (answered) flight.pendingRestore = null;
      store.dispatch(action);
    },
    () => store.actions.restoreFailed(NO_RESTORE),
    (r, settle) => readRestore(r, settle, store),
  );
}

export function start(store, io) {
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
      const history = points(answer.history);
      store.dispatch(store.actions.fileArrived({ path: answer.path, text, rev, editable, why, drawn, history }));
    }, () => {});
  }, () => {});

  const flight = { pending: null, pendingRestore: null, flying: false };
  store.subscribe(() => {
    const state = store.getState();
    if (state.block === null) {
      flight.pending = null;
      flight.pendingRestore = null;
    }
    if (flight.flying || state.block === null) return;
    if (state.block.phase === "restoring") {
      flight.flying = true;
      postRestore(store, io, state, flight);
    } else if (state.block.phase === "saving") {
      flight.flying = true;
      postSave(store, io, state, flight);
    }
  });
}
