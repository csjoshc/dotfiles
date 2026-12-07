// What a riddle note's page asks of its server, each as a function that never throws. `base` is the
// page's own address (/p/<signed id>) and `fetch` is the browser's, handed in so node can stand in
// for it. Every answer is {ok: true, ...} as the server sent it, a refusal {ok: false, kind, said},
// or {ok: false, kind: "unanswered"} when no answer came in time or it could not be read. An answer
// that says it worked is read only when it holds thoughts the page's store can take (`areThoughts`).

const UNANSWERED = { ok: false, kind: "unanswered" };
// How long a request may take, in milliseconds. One that is never answered would leave a Send
// under way, and its button disabled, until the page is loaded again.
const LIMIT = 20000;

// The one address a drawing step's image may have, after the page's own: its thought, its message,
// its step and the theme, as the server makes it and serves it (`_FRAME`, av/avlib/routes/riddle.py).
// Anything else could leave the page's drawings: a browser takes `..`, `%2e%2e` and `\` as a step up,
// so the image would be a GET of any address on the page's origin.
const STEP = /^drawing\/[0-9]{1,16}\/[0-9]{1,16}\/[0-9]{1,16}\.(light|dark)\.svg$/;

const isPart = (value) => value !== null && typeof value === "object";

/**
 * Whether `thoughts` is what the page's store can take: a list of thoughts, each with a list of
 * messages. The store reads those of every thought and message with no check of its own
 * (state.js), so this is asked once, where thoughts come in: of an answer here, of an event in main.jsx.
 */
export function areThoughts(thoughts) {
  return Array.isArray(thoughts) && thoughts.every((thought) => isPart(thought) && Array.isArray(thought.messages) && thought.messages.every(isPart));
}

// What cuts a request off after LIMIT, where the browser can make it: the request then fails as
// one that reached no server.
const limited = () => (typeof AbortSignal.timeout === "function" ? { signal: AbortSignal.timeout(LIMIT) } : {});

// A POST is sent as the page's own shell sends one: JSON, from the page's origin. The browser adds
// the origin headers the server checks.
async function ask(fetch, address, body) {
  try {
    const sent = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    const answer = await fetch(address, { ...sent, ...limited() });
    const text = await answer.text();
    try {
      const said = JSON.parse(text);
      // The one refusal, {done: false, said, ...}: read as the answer this module has always made.
      if (said && typeof said === "object" && said.done === false && typeof said.said === "string") {
        return { ok: false, kind: typeof said.kind === "string" ? said.kind : "invalid", said: said.said };
      }
      if (said && typeof said === "object" && typeof said.ok === "boolean") return !said.ok || areThoughts(said.thoughts) ? said : UNANSWERED;
    } catch {
      // Not JSON: a sentence of the server's, read below.
    }
    // A 4xx the route answered in words still reads as one.
    if (answer.status >= 400 && answer.status < 500 && text.trim()) return { ok: false, kind: "invalid", said: text.trim() };
    return UNANSWERED;
  } catch {
    return UNANSWERED;
  }
}

// A setup save is not a thoughts answer: it answers the save and the setup as it reads after it,
// or the one refusal, {done: false, said, kind}. `rev` is the revision of the note the page drew.
async function saveSetup(fetch, address, key, value, rev) {
  try {
    const body = key === null ? { rev } : { rev, key, value };
    const answer = await fetch(address, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), ...limited(),
    });
    const said = JSON.parse(await answer.text());
    if (said?.done === false) return { ok: false, kind: said.kind ?? "invalid", said: said.said };
    return said?.ok === true ? said : UNANSWERED;
  } catch {
    return UNANSWERED;
  }
}

export function api(base, fetch) {
  return {
    thoughts: () => ask(fetch, `${base}/thoughts`),
    turn: (calls) => ask(fetch, `${base}/turn`, { calls }),
    press: (id, act) => ask(fetch, `${base}/thought`, { id, act }),
    // The refused thoughts file as it is, for the owner to keep: a read, of no thought.
    thoughtsFileUrl: () => `${base}/thoughts-file`,
    // Sets the refused file aside as a backup and writes an empty one in its place.
    startFresh: () => ask(fetch, `${base}/start-fresh`, {}),
    // `key` null discovers a riddle block on a plain note; otherwise one key of the setup is set.
    setup: (key, value, rev) => saveSetup(fetch, `${base}/setup`, key, value, rev),
    exported: async (withThoughts) => {
      try {
        const answer = await fetch(`${base}/export?thoughts=${withThoughts ? 1 : 0}`, limited());
        const text = await answer.text();
        if (answer.status === 200) return { ok: true, text };
        // A refusal is a 4xx with av's sentence, as for `ask`; a server error's page is no sentence.
        return answer.status >= 400 && answer.status < 500 && text.trim() ? { ok: false, kind: "invalid", said: text.trim() } : UNANSWERED;
      } catch {
        return UNANSWERED;
      }
    },
    exportUrl: (withThoughts) => `${base}/export?thoughts=${withThoughts ? 1 : 0}`,
    // undefined for any `src` but a step address, so an image given it has no src and loads nothing.
    drawingUrl: (src) => (typeof src === "string" && STEP.test(src) ? `${base}/${src}` : undefined),
  };
}

/**
 * `api` with its requests that read or change the thoughts (`thoughts`, `turn`, `press`) sent one at
 * a time, and each answer carrying `gen`: what `now()` said as its request went out. Two answers
 * begun at one `gen` cannot be ordered by the store (state.js, `answered`); one at a time, they come
 * in the order the server handled them. The next request goes out a step after an answer resolves,
 * so the caller that awaited it has handed it to the store first. An export reads no thought, and
 * waits for none.
 */
export function inTurn(api, now) {
  let last = Promise.resolve();
  const queued = (ask) => (...args) => {
    const asked = last.then(() => {
      const gen = now();
      return ask(...args).then((answer) => ({ ...answer, gen }));
    });
    // Settled a step after the answer, so the caller's own await of it runs in between.
    last = asked.then(() => undefined, () => undefined);
    return asked;
  };
  return { ...api, thoughts: queued(api.thoughts), turn: queued(api.turn), press: queued(api.press), startFresh: queued(api.startFresh) };
}
