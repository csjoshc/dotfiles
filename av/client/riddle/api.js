// What a riddle note's page asks of its server, each as a function that never throws. `base` is the
// page's own address (/p/<signed id>) and `fetch` is the browser's, handed in so node can stand in
// for it. Every answer is {ok: true, ...} as the server sent it, a refusal {ok: false, kind, said},
// or {ok: false, kind: "unanswered"} when no answer came or it could not be read.

const UNANSWERED = { ok: false, kind: "unanswered" };

// A POST is sent as the page's own shell sends one: JSON, from the page's origin. The browser adds
// the origin headers the server checks.
async function ask(fetch, address, body) {
  try {
    const sent = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    const answer = await fetch(address, sent);
    const text = await answer.text();
    try {
      const said = JSON.parse(text);
      if (said && typeof said === "object" && typeof said.ok === "boolean") return said;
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
        const answer = await fetch(`${base}/export?thoughts=${withThoughts ? 1 : 0}`);
        const text = await answer.text();
        return answer.status === 200 ? { ok: true, text } : { ok: false, kind: "invalid", said: text.trim() };
      } catch {
        return UNANSWERED;
      }
    },
    exportUrl: (withThoughts) => `${base}/export?thoughts=${withThoughts ? 1 : 0}`,
    drawingUrl: (src) => `${base}/${src}`,
  };
}
