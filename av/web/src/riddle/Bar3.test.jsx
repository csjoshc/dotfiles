// The bar of a riddle note's page, drawn alone in its region: what it keeps of what it is on, and
// the words it takes back once they no longer hold. Its field, Add and the drafts are in
// Bar.test.jsx; Send and the rest of what is kept for a reload are in Bar2.test.jsx.
import { act } from "@testing-library/react";

import { Bar } from "./Bar.jsx";
import { LIMITS, message, renderView, thought } from "./testing.jsx";

const PASSAGE = { kind: "passage", quote: "p50 latency dropped", prefix: "The ", suffix: " by 40%", lines: "9" };
// A draft as the store holds one: a message on the whole note.
const draft = (number) => ({ id: String(number).padStart(24, "0"), call: "chat", text: `Draft ${number}` });
const UNANSWERED = "No answer came. Your drafts are kept: send again, and nothing is filed twice.";

// The bar in the region the server sends for it, and its parts by the names a reader hears.
function bar(given = {}) {
  const drawn = renderView(Bar, { region: "rd-bar", ...given });
  return {
    ...drawn,
    field: drawn.getByRole("textbox", { name: "Message" }),
    add: drawn.getByRole("button", { name: "Add" }),
    // Looked for at each use: its name is how many drafts go, or that they are going.
    send: () => drawn.getByRole("button", { name: /^Send/ }),
  };
}

// A server that answers a turn when the test says so: `answer(value)` is the answer coming.
function later() {
  let come;
  const waited = new Promise((resolve) => (come = resolve));
  return { asked: () => waited, answer: (value) => act(async () => come(value)) };
}

describe("what the bar keeps of what it is on", () => {
  const KEY = "av-riddle:/p/kept";
  const kept = () => JSON.parse(localStorage.getItem(KEY));

  it("keeps it with the text typed on it, the moment the bar is pointed elsewhere, and not for the whole note", () => {
    const { store } = bar({ key: KEY, state: { target: PASSAGE }, keptText: "Half a question" });
    expect(kept()).toEqual({ drafts: [], text: "Half a question", target: PASSAGE });
    act(() => store.send({ type: "target", target: { kind: "thought", id: 4 } }));
    expect(kept()).toEqual({ drafts: [], text: "Half a question", target: { kind: "thought", id: 4 } });
    act(() => store.send({ type: "untarget" }));
    expect(kept()).toEqual({ drafts: [], text: "Half a question" });
  });

  it("keeps it no longer once the text typed on it is a draft", async () => {
    const { user, add } = bar({ key: KEY, state: { target: PASSAGE }, keptText: "Why?" });
    await user.click(add);

    expect(kept()).toEqual({ drafts: [expect.objectContaining({ call: "ask", text: "Why?", quote: PASSAGE.quote })], text: "" });
  });
});

describe("what the bar takes back", () => {
  // The note as it is once the server filed draft 1: the message it became is under the draft's id.
  const FILED = [thought({ id: 4, quote: null, messages: [message({ by: "you", text: "Draft 1", request: draft(1).id })] })];
  const NO_ANSWER = { ok: false, kind: "unanswered" };

  it("says that the turn was full beside what a Send sent without the typed text, until that text is added", async () => {
    const turn = { ok: true, thoughts: FILED, rev: "r2", agentConnected: true };
    const { user, field, add, send, getByRole, queryByRole } = bar({ limits: { ...LIMITS, requests: 2 }, state: { drafts: [draft(1), draft(2)] }, keptText: "a third", api: { turn } });
    await user.click(send());

    expect(getByRole("alert")).toHaveTextContent("This turn is full: it holds 2 drafts. Send them or remove one, then add this one.");
    expect(getByRole("status")).toHaveTextContent("Sent 2. riddle answers at its next turn.");
    expect(field).toHaveValue("a third");
    await user.click(add);

    expect(queryByRole("alert")).toBeNull();
    expect(send()).toHaveTextContent("Send 1");
  });

  it("takes back that the turn was full when a later Send leaves nothing out", async () => {
    const { user, field, add, send, getByRole, queryByRole } = bar({ limits: { ...LIMITS, requests: 2 }, state: { drafts: [draft(1), draft(2)] }, keptText: "a third" });
    await user.click(add);
    expect(getByRole("alert")).toHaveTextContent("This turn is full: it holds 2 drafts.");
    await user.clear(field);
    await user.click(send());

    expect(queryByRole("alert")).toHaveTextContent("No answer came.");
    expect(queryByRole("alert")).not.toHaveTextContent("This turn is full");
  });

  it("says nothing of a lost answer when the page heard, while the turn was under way, that it was filed", async () => {
    const server = later();
    const { store, user, send, queryByRole, queryAllByRole } = bar({ state: { drafts: [draft(1)] }, api: { turn: server.asked } });
    await user.click(send());
    act(() => store.send({ type: "thoughts", thoughts: FILED, rev: "r2" }));
    await server.answer(NO_ANSWER);

    expect(queryByRole("alert")).toBeNull();
    expect(queryAllByRole("listitem")).toEqual([]);
    expect(send()).toBeEnabled();
    expect(send()).toHaveTextContent(/^Send$/);
  });

  it("takes back that no answer came once the page hears that the turn was filed", async () => {
    const { store, user, send, getByRole, queryByRole, queryAllByRole } = bar({ state: { drafts: [draft(1)] }, api: { turn: NO_ANSWER } });
    await user.click(send());
    expect(getByRole("alert")).toHaveTextContent(UNANSWERED);
    act(() => store.send({ type: "thoughts", thoughts: FILED, rev: "r2" }));

    expect(queryByRole("alert")).toBeNull();
    expect(queryAllByRole("listitem")).toEqual([]);
  });
});
