// The bar of a riddle note's page, drawn alone in its region: its alert line when more than one
// thing went wrong, and when each is taken back. What one alert says is in Bar.test.jsx and
// Bar2.test.jsx; what the bar takes back of its status is in Bar3.test.jsx.
import { act } from "@testing-library/react";

import { Bar } from "./Bar.jsx";
import { LIMITS, message, renderView, thought } from "./testing.jsx";

// A draft as the store holds one: a message on the whole note.
const draft = (number) => ({ id: String(number).padStart(24, "0"), call: "chat", text: `Draft ${number}` });
const UNANSWERED = "No answer came. Your drafts are kept: send again, and nothing is filed twice.";
const FULL = "This turn is full: it holds 2 drafts. Send them or remove one, then add this one.";
const NO_ANSWER = { ok: false, kind: "unanswered" };
// The note as it is once the server filed `drafts`: the message each became is under its draft's id.
const filed = (...drafts) => [thought({ id: 4, quote: null, messages: drafts.map((one) => message({ by: "you", text: one.text, request: one.id })) })];
const REMOVE = { name: "Remove draft" };

// The bar in the region the server sends for it, and its parts by the names a reader hears.
function bar(given = {}) {
  const drawn = renderView(Bar, { region: "rd-bar", ...given });
  return {
    ...drawn,
    field: drawn.getByRole("textbox", { name: "Message" }),
    add: drawn.getByRole("button", { name: "Add" }),
    // Looked for at each use: its name is how many drafts go, or that they are going.
    send: () => drawn.getByRole("button", { name: /^Send/ }),
    // What each draft's row says: its call's name, then its words.
    said: () => drawn.queryAllByRole("listitem").map((row) => row.querySelector(".rd-bar-said").textContent),
  };
}

describe("what the bar's alert says of a turn", () => {
  it("stays while a draft of the refused turn waits, though thoughts arrive that hold another of its drafts as filed", async () => {
    const refusal = { ok: false, kind: "invalid", said: "Draft 2 is not a call av knows." };
    const { store, user, send, said, getByRole, queryByRole } = bar({ state: { drafts: [draft(1), draft(2)] }, api: { turn: refusal } });
    await user.click(send());
    expect(getByRole("alert")).toHaveTextContent(refusal.said);
    act(() => store.send({ type: "thoughts", thoughts: filed(draft(1)), rev: "r2" }));

    expect(said()).toEqual(["Chat Draft 2"]);
    expect(getByRole("alert")).toHaveTextContent(refusal.said);
    act(() => store.send({ type: "thoughts", thoughts: filed(draft(1), draft(2)), rev: "r3" }));

    expect([said(), queryByRole("alert")]).toEqual([[], null]);
  });

  it("goes once the owner has removed every draft of the turn that got no answer", async () => {
    const { user, send, getByRole, getAllByRole, queryByRole } = bar({ state: { drafts: [draft(1), draft(2)] }, api: { turn: NO_ANSWER } });
    await user.click(send());
    expect(getByRole("alert")).toHaveTextContent(UNANSWERED);
    await user.click(getAllByRole("button", REMOVE)[0]);

    // One of them is still kept, to be sent again.
    expect(getByRole("alert")).toHaveTextContent(UNANSWERED);
    await user.click(getByRole("button", REMOVE));

    expect(queryByRole("alert")).toBeNull();
    expect(send()).toHaveTextContent(/^Send$/);
  });

  it("is said again once the press that was refused over it works: the drafts still wait", async () => {
    const { store, user, send, said, getByRole } = bar({ state: { thoughts: [thought()], rev: "r1", drafts: [draft(1)] }, api: { turn: NO_ANSWER } });
    await user.click(send());
    act(() => store.send({ type: "press-refused", said: "The thoughts changed since the page read them." }));
    // One line: the newest of what went wrong.
    expect(getByRole("alert")).toHaveTextContent(/^The thoughts changed since the page read them\.$/);
    act(() => store.send({ type: "pressed", gen: store.get().gen, thoughts: [thought({ state: "resolved" })], rev: "r2", undo: null }));

    expect(getByRole("alert")).toHaveTextContent(UNANSWERED);
    expect(said()).toEqual(["Chat Draft 1"]);
  });
});

describe("what the bar's alert says of a full turn", () => {
  const TWO = { limits: { ...LIMITS, requests: 2 }, state: { drafts: [draft(1), draft(2)] }, keptText: "a third" };

  it("goes the moment a draft is removed: the text typed is still in the field, and there is room for it", async () => {
    const { user, field, add, said, getByRole, getAllByRole, queryByRole } = bar(TWO);
    await user.click(add);
    expect(getByRole("alert")).toHaveTextContent(FULL);
    await user.click(getAllByRole("button", REMOVE)[0]);

    expect(queryByRole("alert")).toBeNull();
    expect([said(), field.value]).toEqual([["Chat Draft 2"], "a third"]);
  });

  it("gives way to what its Send was answered with, and neither is left once the page hears that the turn was filed", async () => {
    const { store, user, field, send, getByRole, queryByRole } = bar({ ...TWO, api: { turn: NO_ANSWER } });
    await user.click(send());
    // One line: the newest of what went wrong.
    expect(getByRole("alert").textContent).toBe(UNANSWERED);
    expect(field).toHaveValue("a third");
    act(() => store.send({ type: "thoughts", thoughts: filed(draft(1), draft(2)), rev: "r2" }));

    expect(queryByRole("alert")).toBeNull();
    expect(field).toHaveValue("a third");
  });
});

describe("a browser that refuses the page its storage", () => {
  // Blocking site data makes the read of `localStorage` itself throw, before any of its methods is called.
  const refuse = () => {
    const was = Object.getOwnPropertyDescriptor(window, "localStorage");
    Object.defineProperty(window, "localStorage", { configurable: true, get: () => { throw new DOMException("denied", "SecurityError"); } });
    return () => Object.defineProperty(window, "localStorage", was);
  };

  it("still draws the bar, and a draft is made and sent", async () => {
    const back = refuse();
    try {
      const { user, field, add, send, said, api } = bar({ api: { turn: { ok: true, thoughts: [], rev: "r2", agentConnected: true } } });
      await user.type(field, "read it all");
      await user.click(add);
      expect(said()).toEqual(["Chat read it all"]);
      await user.click(send());
      expect(api.turn).toHaveBeenCalledTimes(1);
    } finally {
      back();
    }
  });
});
