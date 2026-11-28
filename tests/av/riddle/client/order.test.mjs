// Two of the page's own requests begun before either is answered: the store cannot order two
// answers begun at one `gen` (state.js, `answered`), so the page sends one request at a time and
// each answer says the `gen` its request went out at (`inTurn` in api.js). The two sequences here
// are the ones that left the page wrong while two requests could be out at once: each ends on what
// the note holds. The callers below do what the page's own do (main.jsx `reading`, Cards.jsx
// `press`): read `gen`, ask, and hand the answer to the store as soon as it comes.
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { inTurn } from "../../../../av/client/riddle/api.js";
import { initial, reduce, store } from "../../../../av/client/riddle/state.js";

const thought = (id, state = "open") => ({ id, quote: `passage ${id}`, lines: "9", state, messages: [], here: true, waiting: false });
// A revision is a hash of the file: the same thoughts are the same revision, whatever came between.
const revOf = (thoughts) => JSON.stringify(thoughts);
const ACTS = { resolve: "resolved", reopen: "open", dismiss: "dismissed", restore: "open" };

// A server that handles each request as it arrives and holds its answer until the test lets it
// go. `between` runs once, after the first request is handled: another page's write, whose live
// event has not reached this page yet.
function server(thoughts, between = () => {}) {
  const note = { thoughts };
  const held = [];
  let handled = 0;
  const answer = (made) => new Promise((resolve) => {
    held.push(() => resolve(made));
    if (++handled === 1) between(note);
  });
  const snapshot = () => ({ ok: true, thoughts: note.thoughts, rev: revOf(note.thoughts) });
  return {
    note,
    api: {
      thoughts: () => answer({ ...snapshot(), layout: "riddle", setup: null }),
      press: (id, act) => {
        note.thoughts = note.thoughts.map((one) => (one.id === id ? { ...one, state: ACTS[act] } : one));
        return answer(snapshot());
      },
    },
    // Lets the newest held answer go first, as a network may, and every answer that comes after it.
    async drain() {
      const tick = () => new Promise((next) => setTimeout(next, 0));
      for (await tick(); held.length; await tick()) held.pop()();
    },
  };
}

function page(thoughts, between) {
  const made = server(thoughts, between);
  const held = store(reduce, { ...initial(), thoughts, rev: revOf(thoughts), gen: 3 });
  return { store: held, api: inTurn(made.api, () => held.get().gen), server: made };
}

async function press({ store: held, api }, id, act) {
  const gen = held.get().gen;
  const answer = await api.press(id, act);
  held.send({ type: "pressed", gen: answer.gen ?? gen, thoughts: answer.thoughts, rev: answer.rev, undo: act === "dismiss" ? { id } : null });
}

async function read({ store: held, api }) {
  const gen = held.get().gen;
  const answer = await api.thoughts();
  held.send({ type: "loaded", gen: answer.gen ?? gen, layout: answer.layout, thoughts: answer.thoughts, rev: answer.rev, setup: answer.setup });
}

describe("two of the page's own requests out at once", () => {
  it("end on the note's thoughts after Resolve then Undo of one thought, the second handled last and answered first", async () => {
    const shown = page([thought(1)]);
    const both = Promise.all([press(shown, 1, "resolve"), press(shown, 1, "restore")]);
    await shown.server.drain();
    await both;
    assert.deepEqual(shown.store.get().thoughts, shown.server.note.thoughts);
  });

  it("end on the note's thoughts after a press and a read, another page reopening between them", async () => {
    const reopen = (note) => {
      note.thoughts = note.thoughts.map((one) => ({ ...one, state: "open" }));
    };
    const shown = page([thought(1)], reopen);
    const both = Promise.all([press(shown, 1, "resolve"), read(shown)]);
    await shown.server.drain();
    await both;
    assert.deepEqual(shown.store.get().thoughts, shown.server.note.thoughts);
  });

  it("sends the second only once the first was answered", async () => {
    const shown = page([thought(1), thought(2)]);
    const first = shown.api.press(1, "resolve");
    const second = shown.api.press(2, "resolve");
    await new Promise((next) => setTimeout(next, 0));
    // The server holds one request: the second waits for the first's answer.
    assert.equal(shown.server.note.thoughts[1].state, "open");
    await shown.server.drain();
    await Promise.all([first, second]);
    assert.deepEqual(shown.server.note.thoughts.map((one) => one.state), ["resolved", "resolved"]);
  });
});
