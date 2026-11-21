// The bar of a riddle note's page, drawn alone in its region: what it keeps of what it is on, the
// words it takes back once they no longer hold, and the line that counts the thoughts riddle
// answered outside the window. Its field, Add and the drafts are in Bar.test.jsx; Send and the
// rest of what is kept for a reload are in Bar2.test.jsx.
import { act, within } from "@testing-library/react";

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

describe("the text a full turn went without", () => {
  it("is still on what it was typed on once the turn is sent: Add makes it a question on that passage", async () => {
    const turn = { ok: true, thoughts: [], rev: "r2", agentConnected: true };
    const { store, user, field, add, send } = bar({ limits: { ...LIMITS, requests: 2 }, state: { drafts: [draft(1), draft(2)], target: PASSAGE }, keptText: "a third", api: { turn } });
    await user.click(send());

    expect(field).toHaveValue("a third");
    expect(field).toHaveAccessibleDescription("On: “p50 latency dropped”");
    await user.click(add);
    expect(store.get().drafts).toEqual([expect.objectContaining({ call: "ask", text: "a third", quote: PASSAGE.quote })]);
  });
});

describe("what the bar takes back", () => {
  // The note as it is once the server filed draft 1: the message it became is under the draft's id.
  const FILED = [thought({ id: 4, quote: null, messages: [message({ by: "you", text: "Draft 1", request: draft(1).id })] })];
  const NO_ANSWER = { ok: false, kind: "unanswered" };

  it("says that a turn is full while it goes without the typed text, and once it is sent says instead that the text was left out", async () => {
    const server = later();
    const { user, field, add, send, getByRole, queryByRole } = bar({ limits: { ...LIMITS, requests: 2 }, state: { drafts: [draft(1), draft(2)] }, keptText: "a third", api: { turn: server.asked } });
    await user.click(send());
    // Under way, the turn still holds its two drafts: that is why the text stayed.
    expect(getByRole("alert")).toHaveTextContent("This turn is full: it holds 2 drafts. Send them or remove one, then add this one.");
    await server.answer({ ok: true, thoughts: FILED, rev: "r2", agentConnected: true });

    // Sent, the list is empty: that the turn is full would be false beside it.
    expect(queryByRole("alert")).toBeNull();
    expect(queryByRole("list")).toBeNull();
    expect(getByRole("status")).toHaveTextContent(/^Sent 2\. riddle answers at its next turn\. The text in the field was left out: add it now\.$/);
    expect(field).toHaveValue("a third");
    await user.click(add);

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

  it.each([
    ["a text", { ...LIMITS, text: 5 }, { kind: "note" }, "123456", "This message is over 5 characters. Shorten it."],
    ["a passage", { ...LIMITS, args: { riddle: { ...LIMITS.args.riddle, selection: 18 } } }, PASSAGE, "Why?", "This passage is over 18 characters. Select less."],
  ])("takes back that %s was over av's cap once Add takes the text, and leaves what another view said", async (_what, limits, target, text, sentence) => {
    const { store, user, field, add, getByRole } = bar({ limits, state: { target }, keptText: text });
    await user.click(add);
    expect(getByRole("status")).toHaveTextContent(sentence);
    // Shortened by a character, and on the whole note: now av would take it.
    act(() => store.send({ type: "untarget" }));
    await user.type(field, "{Backspace}");
    await user.click(add);

    expect(store.get().drafts.map((one) => one.text)).toEqual([text.slice(0, -1)]);
    expect(getByRole("status")).toBeEmptyDOMElement();
    act(() => store.send({ type: "say", status: "Copied." }));
    await user.type(field, "more");
    await user.click(add);
    expect(getByRole("status")).toHaveTextContent("Copied.");
  });

  it("takes back that a text was over av's cap when Send takes the shortened text, though its turn gets no answer", async () => {
    const { user, field, send, getByRole } = bar({ limits: { ...LIMITS, text: 5 }, keptText: "123456" });
    await user.click(send());
    expect(getByRole("status")).toHaveTextContent("This message is over 5 characters. Shorten it.");
    await user.type(field, "{Backspace}");
    await user.click(send());

    expect(getByRole("status")).toBeEmptyDOMElement();
    expect(getByRole("alert")).toHaveTextContent(UNANSWERED);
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

describe("Esc in the field", () => {
  // A control of the page that is not the bar's, as the note or a card's button is.
  function elsewhere() {
    const other = document.body.appendChild(document.createElement("button"));
    other.textContent = "Elsewhere";
    return other;
  }

  it("gives the keyboard back to where / took it from, and keeps what was typed", async () => {
    const { user, field } = bar();
    const other = elsewhere();
    other.focus();

    await user.keyboard("/");
    expect(field).toHaveFocus();
    await user.keyboard("Kept for later{Escape}");

    expect(other).toHaveFocus();
    expect(field).toHaveValue("Kept for later");
  });

  it("leaves the keyboard in the field when a click put it there", async () => {
    const { user, field } = bar();
    elsewhere();

    await user.click(field);
    await user.keyboard("typed{Escape}");

    expect(field).toHaveFocus();
    expect(field).toHaveValue("typed");
  });

  it("forgets where / came from once the field has lost the keyboard", async () => {
    const { user, field } = bar();
    const other = elsewhere();
    other.focus();
    await user.keyboard("/");
    await user.click(other);

    await user.click(field);
    await user.keyboard("{Escape}");

    expect(field).toHaveFocus();
  });

  it("stays in the field when what / came from is gone from the page", async () => {
    const { user, field } = bar();
    const other = elsewhere();
    other.focus();
    await user.keyboard("/");
    other.remove();

    await user.keyboard("{Escape}");

    expect(field).toHaveFocus();
  });
});

describe("the thoughts riddle answered outside the window", () => {
  const ON_PASSAGE = thought({ id: 3 });
  const WHOLE = thought({ id: 4, quote: null });
  const KEY = "av-riddle:/p/kept";
  // What the view that holds the note's marks hears when the bar asks for a thought's passage.
  function asked() {
    const heard = vi.fn();
    const hear = (event) => heard(event.detail);
    document.addEventListener("rd:show", hear);
    onTestFinished(() => document.removeEventListener("rd:show", hear));
    return heard;
  }
  // A card of the margin as the cards view draws one, with a sketch's button before its own: the
  // bar finds it on the page by its thought.
  function cardOf(id) {
    const card = document.body.appendChild(document.createElement("article"));
    card.className = "rd-card";
    card.dataset.thought = id;
    card.innerHTML = '<button type="button">Next</button><div class="rd-acts"><button type="button">Reply</button></div>';
    card.scrollIntoView = vi.fn();
    return card;
  }

  it("are not told of while there are none", () => {
    const { queryByText, queryByRole } = bar({ state: { thoughts: [ON_PASSAGE] } });

    expect([queryByText(/new thought/), queryByRole("button", { name: /^Show/ })]).toEqual([null, null]);
  });

  it("are counted in a line beside the status, with a button named for what it shows", () => {
    const { store, getByText, getByRole } = bar({ state: { thoughts: [ON_PASSAGE, WHOLE], fresh: [3], status: "Copied." } });

    const line = getByText("1 new thought").parentElement;
    expect(getByRole("button", { name: "Show 1 new thought" })).toHaveTextContent(/^Show$/);
    expect(line.previousElementSibling).toBe(getByRole("status"));
    expect(getByRole("status")).toHaveTextContent(/^Copied\.$/);

    act(() => store.send({ type: "fresh", id: 4 }));
    expect(getByText("2 new thoughts")).toBeVisible();
    expect(getByRole("button", { name: "Show 2 new thoughts" })).toHaveClass("av-button");
  });

  it("are read out by the margin alone: the line is no alert and no live region", () => {
    const { getByText } = bar({ state: { thoughts: [ON_PASSAGE], fresh: [3], alert: "No answer came." } });

    expect(getByText("1 new thought").closest("[role], [aria-live]")).toBeNull();
  });

  it("are shown one a press, the first first: its passage is asked for, and it is counted no more", async () => {
    const heard = asked();
    const { store, user, getByRole } = bar({ state: { thoughts: [ON_PASSAGE, WHOLE], fresh: [3, 4] } });

    await user.click(getByRole("button", { name: "Show 2 new thoughts" }));

    expect(heard.mock.calls).toEqual([[{ id: 3 }]]);
    expect(store.get().fresh).toEqual([4]);
    expect(getByRole("button", { name: "Show 1 new thought" })).toBeVisible();
  });

  it("are shown by a press on the words as by one on the button", async () => {
    const heard = asked();
    const { store, user, getByText } = bar({ state: { thoughts: [ON_PASSAGE], fresh: [3] } });

    await user.click(getByText("1 new thought"));

    expect([heard.mock.calls, store.get().fresh]).toEqual([[[{ id: 3 }]], []]);
  });

  it.each([
    ["on the whole note", WHOLE],
    ["whose words are no longer in the note", thought({ id: 4, here: false })],
  ])("are shown by their card when it is one %s: the page scrolls to the card, and the keyboard goes to it", async (_, held) => {
    const heard = asked();
    const card = cardOf(4);
    const { store, user, getByRole, queryByText } = bar({ state: { thoughts: [held], fresh: [4] } });

    await user.click(getByRole("button", { name: "Show 1 new thought" }));

    expect(card.scrollIntoView.mock.calls).toEqual([[{ block: "nearest" }]]);
    expect(heard).not.toHaveBeenCalled();
    // The line went with the last one, and its button with it: the keyboard is in the card shown,
    // on the first button of the card's own.
    expect([store.get().fresh, queryByText(/new thought/)]).toEqual([[], null]);
    expect(within(card).getByRole("button", { name: "Reply" })).toHaveFocus();
  });

  it("leave the keyboard in the field after a press when the page holds no card of the one shown", async () => {
    const { user, field, getByRole } = bar({ state: { thoughts: [ON_PASSAGE], fresh: [3] } });

    getByRole("button", { name: "Show 1 new thought" }).focus();
    await user.keyboard("{Enter}");

    expect(field).toHaveFocus();
  });

  it("are not kept for a reload, and neither are the cards the page still shows", () => {
    const { store } = bar({ key: KEY, state: { thoughts: [ON_PASSAGE], drafts: [draft(1)], fresh: [3], shown: [5] } });
    expect(JSON.parse(localStorage.getItem(KEY))).toEqual({ drafts: [draft(1)], text: "" });

    act(() => store.send({ type: "seen", id: 3 }));
    act(() => store.send({ type: "unshow", id: 5 }));

    expect([localStorage.length, JSON.parse(localStorage.getItem(KEY))]).toEqual([1, { drafts: [draft(1)], text: "" }]);
  });
});

describe("what the bar says in its status line", () => {
  it("draws a sentence that is said again as a new element, so it is read out and seen again", () => {
    const { store, getByRole } = bar();
    act(() => store.send({ type: "say", status: "Copied." }));
    const first = getByRole("status").firstElementChild;
    expect(first).toHaveTextContent(/^Copied\.$/);
    act(() => store.send({ type: "say", status: "Copied." }));

    const again = getByRole("status").firstElementChild;
    expect([again === first, first.isConnected, again.textContent, getByRole("status").childElementCount]).toEqual([false, false, "Copied.", 1]);
  });

  it("keeps the element of a sentence while the page changes and nothing is said", () => {
    const { store, getByRole } = bar({ state: { thoughts: [thought({ id: 3 })] } });
    act(() => store.send({ type: "say", status: "Copied." }));
    const first = getByRole("status").firstElementChild;
    expect(first).toHaveTextContent(/^Copied\.$/);
    act(() => store.send({ type: "lit", id: 3 }));
    act(() => store.send({ type: "target", target: PASSAGE }));

    expect(getByRole("status").firstElementChild).toBe(first);
  });

  it("says nothing of a dismiss, which the margin says beside its Undo", () => {
    const { store, getByRole } = bar({ state: { thoughts: [thought({ id: 1 })], status: "Copied." } });
    act(() => store.send({ type: "pressed", gen: 0, thoughts: [thought({ id: 1, state: "dismissed" })], rev: "r2", undo: { id: 1 } }));

    expect(store.get().undo).toEqual({ id: 1 });
    expect(getByRole("status")).toBeEmptyDOMElement();
  });
});
