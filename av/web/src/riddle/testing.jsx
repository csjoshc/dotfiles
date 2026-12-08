// How to test one view of a riddle note's page, with no server and no browser:
//   1. Write av/web/src/riddle/<View>.test.jsx: `describe`, `it`, `expect`, `vi` are globals; import { renderView, thought, message } from "./testing.jsx".
//   2. const { store, api, user, container, getByRole } = renderView(Cards, {
//        state: { setup: {}, thoughts: [thought()] }, api: { press: { ok: true, thoughts: [], rev: "r2" } } });
//      `state` is laid over the store's initial(). An `api` answer is a value, or a function of the call's
//      arguments; one not given answers {ok: false, kind: "unanswered"}. Also: `note` (the HTML of the note's
//      text, blocks with data-sourcepos), `region` (the id the view is drawn in: "rd-bar"), `limits`, `key`, `keptText`.
//   3. Act as the owner does, `await user.click(getByRole("button", { name: "Resolve" }))`, or as the page does,
//      `act(() => store.send({...}))` (`act` and `within` are "@testing-library/react"'s). Assert what is shown
//      (`await findByText(...)`), asked (`expect(api.press).toHaveBeenCalledWith(1, "resolve")`) and held
//      (`store.get()`). A query searches the whole body, where a menu or dialog is drawn: `within(container)` is the view.
//   4. Nothing is laid out and no stylesheet applies: a box is 0 by 0 until a test spies on what measures it, as in
//      `vi.spyOn(Range.prototype, "getClientRects").mockReturnValue([...])`. test-setup.js says what is stood in.
//   5. One file: `av/web/test-components.sh av/web/src/riddle/<View>.test.jsx`, and -t "<name>" for one test. Coverage:
//      `AV_WEB_COVERAGE=/tmp/cover av/web/test-components.sh --coverage` writes coverage.txt and coverage-summary.json there.
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { api as realApi } from "../../../client/riddle/api.js";
import { initial, reduce, store as makeStore } from "../../../client/riddle/state.js";
import { heldStorage, Page } from "./page.jsx";

/** The address of the page under test, as the server names a page. */
export const BASE = "/p/test";
/** av's caps as the page has them when the server sent none (main.jsx). */
export const LIMITS = { text: 10000, requests: 50, args: { riddle: { selection: 3000, prefix: 60, suffix: 60 } } };
const UNANSWERED = { ok: false, kind: "unanswered" };

// The page's requests as spies. A request answers what the test gave for it, or that no answer came.
// The two addresses are the real ones for BASE: they ask nothing of a server.
function standIn(given = {}) {
  const real = realApi(BASE, () => Promise.reject(new Error("a component test reaches no server")));
  const asked = (answer) => vi.fn(typeof answer === "function" ? answer : async () => answer ?? UNANSWERED);
  return {
    thoughts: asked(given.thoughts),
    turn: asked(given.turn),
    press: asked(given.press),
    setup: asked(given.setup),
    exported: asked(given.exported),
    exportUrl: vi.fn(given.exportUrl ?? real.exportUrl),
    thoughtsFileUrl: vi.fn(given.thoughtsFileUrl ?? real.thoughtsFileUrl),
    startFresh: asked(given.startFresh),
    drawingUrl: vi.fn(given.drawingUrl ?? real.drawingUrl),
  };
}

/**
 * Draws one view as the page does: inside the Page context, over a real store seeded with `state`,
 * on a page that has the note's region. `note` is the HTML the shell drew there (blocks that carry
 * data-sourcepos), unless the test put a `.av-doc` on the page itself; `region` is the id of the
 * element the view is drawn in (the bar measures "rd-bar").
 * Answers {store, api, user, page} and what Testing Library's render answers: `container`, the
 * element the view is drawn in, and every query, bound to the whole body.
 */
export function renderView(View, { state = {}, api = {}, limits = LIMITS, key = `av-riddle:${BASE}`, keptText = "", note = "", region } = {}) {
  const page = { store: makeStore(reduce, { ...initial(), ...state }), api: standIn(api), limits, storage: heldStorage(), key, keptText };
  if (!document.querySelector(".av-doc")) {
    const doc = document.body.appendChild(document.createElement("main"));
    doc.className = "av-doc";
    doc.innerHTML = note;
  }
  let container;
  if (region) {
    container = document.body.appendChild(document.createElement("div"));
    container.id = region;
  }
  // A press waits a moment between its events; under `vi.useFakeTimers()` that moment has to be moved past.
  const user = userEvent.setup({ advanceTimers: (wait) => vi.isFakeTimers() && vi.advanceTimersByTime(wait) });
  const drawn = render(<Page.Provider value={page}><View /></Page.Provider>, { container, baseElement: document.body });
  return { store: page.store, api: page.api, user, page, ...drawn };
}

/** A message as the server sends one: riddle's unless `by` is "you". */
export function message(more = {}) {
  return { by: "riddle", text: "Which p50, search or checkout?", at: "2026-01-05T09:00:00Z", ...more };
}

/** A thought as the server sends one: open, on a passage of line 9, holding one message of riddle's. `quote: null` is the whole note. */
export function thought(more = {}) {
  const messages = more.messages ?? [message()];
  const quote = more.quote === undefined ? "p50 latency dropped" : more.quote;
  return {
    // A thought on the whole note has no lines, and one waits while a message of it does.
    id: 1, lines: quote === null ? "" : "9", state: "open", here: true,
    waiting: messages.some((said) => said.waiting === true), ...more, quote, messages,
  };
}
