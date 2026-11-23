// What a riddle note's page asks of its server, each as a function that never throws. `base` is the
// page's own address (/p/<signed id>) and `fetch` is the browser's, handed in so node can stand in
// for it. Every answer is {ok: true, ...} as the server sent it, a refusal {ok: false, kind, said},
// or {ok: false, kind: "unanswered"} when no answer came in time or it could not be read. An answer
// that says it worked is read only when it holds thoughts the page's store can take (`areThoughts`).

const UNANSWERED = { ok: false, kind: "unanswered" };
// How long a request may take, in milliseconds. One that is never answered would leave a Send
// under way, and its button disabled, until the page is loaded again.
const LIMIT = 20000;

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
      if (said && typeof said === "object" && typeof said.ok === "boolean") return !said.ok || areThoughts(said.thoughts) ? said : UNANSWERED;
    } catch {
      // Not JSON: a sentence of the server's, read below.
    }
    // The server answers a malformed request with 400 and one sentence of text.
    if (answer.status >= 400 && answer.status < 500 && text.trim()) return { ok: false, kind: "invalid", said: text.trim() };
    return UNANSWERED;
  } catch {
    return UNANSWERED;
  }
}

export function api(base, fetch) {
  return {
    thoughts: () => ask(fetch, `${base}/thoughts`),
    turn: (calls) => ask(fetch, `${base}/turn`, { calls }),
    press: (id, act) => ask(fetch, `${base}/thought`, { id, act }),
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
    drawingUrl: (src) => `${base}/${src}`,
  };
}
