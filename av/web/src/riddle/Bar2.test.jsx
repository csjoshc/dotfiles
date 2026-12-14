// The bar of a riddle note's page, drawn alone in its region: Send and what comes of a turn, what is
// kept for a reload, and the room the bar takes. What it points at, its field and keys, Add, the
// drafts and its look are in Bar.test.jsx.
import { act, fireEvent } from "@testing-library/react";

import { Bar } from "./Bar.jsx";
import { LIMITS, message, renderView, thought } from "./testing.jsx";

const NOTE = { kind: "note" };
const PASSAGE = { kind: "passage", quote: "p50 latency dropped", prefix: "The ", suffix: " by 40%", lines: "9" };
// The form of the id a draft is made under.
const ID = /^[0-9a-f]{24}$/;
// A draft as the store holds one: a message on the whole note, unless `more` makes it another call.
const draft = (number, more = {}) => ({ id: String(number).padStart(24, "0"), call: "chat", text: `Draft ${number}`, ...more });
const onPassage = (number, call, text) => draft(number, { call, text, quote: PASSAGE.quote, lines: "9", prefix: "The ", suffix: " by 40%" });
const reply = (number, text, to) => draft(number, { call: "reply", text, thought: to });
// The call Send makes of a text typed in the field while the bar is on the whole note.
const typed = (text) => ({ id: expect.stringMatching(ID), call: "chat", text });
// What the server answers a turn it filed: the note's thoughts now, their revision, and whether an agent is there.
const FILED = [thought({ id: 4, quote: null, messages: [message({ by: "you", text: "Is it p50?" })] })];
const OK = { ok: true, thoughts: FILED, rev: "r2", agentConnected: true };
// A turn of two drafts that is as full as av takes, with a third text typed.
const FULL = { limits: { ...LIMITS, requests: 2 }, state: { drafts: [draft(1), draft(2)] }, keptText: "a third", api: { turn: OK } };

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
    // The actions the bar sent the store from here on, in order.
    actions: vi.spyOn(drawn.store, "send"),
  };
}

// A server that answers a turn when the test says so: `answer(value)` is the answer coming.
function later() {
  let come;
  const waited = new Promise((resolve) => (come = resolve));
  return { asked: () => waited, answer: (value) => act(async () => come(value)) };
}

// A storage that tells what was written to it, stood in for the page's for one test. happy-dom's own
// cannot be listened to: a spy put on it is not taken back, and answers in every test after.
function storage(refuse) {
  const held = new Map();
  const stood = {
    setItem: vi.fn(refuse ?? ((name, value) => held.set(name, value))),
    removeItem: vi.fn(refuse ?? ((name) => held.delete(name))),
    getItem: (name) => held.get(name) ?? null,
    clear: () => held.clear(),
  };
  vi.stubGlobal("localStorage", stood);
  return stood;
}

describe("Send", () => {
  const WAITING = [onPassage(1, "challenge", "Riddle this"), onPassage(2, "ask", "Which p50?"), reply(3, "Search.", 1), draft(4)];

  it.each([
    ["the typed text alone, as a message on the note", NOTE, [], "Is it p50?", [typed("Is it p50?")]],
    ["text typed on a passage, as a question on it", PASSAGE, [], "Why?", [{ ...typed("Why?"), call: "ask", quote: "p50 latency dropped", lines: "9", prefix: "The ", suffix: " by 40%" }]],
    ["text typed on a thought, as a reply in it", { kind: "thought", id: 1 }, [], "Search.", [{ ...typed("Search."), call: "reply", thought: 1 }]],
    ["every draft, each with the keys its call takes", NOTE, WAITING, "", WAITING],
    ["the drafts and then the typed text", NOTE, [draft(1)], "and this", [draft(1), typed("and this")]],
  ])("sends %s, as one turn; then the list, the field and what was kept are empty, and the bar is on the whole note with focus in its field", async (_what, target, drafts, text, calls) => {
    const { api, store, user, field, send, said, getByRole } = bar({ state: { thoughts: [thought({ quote: "another passage" })], target, drafts }, keptText: text, api: { turn: OK } });
    await user.click(send());

    expect(api.turn.mock.calls).toEqual([[calls]]);
    expect(said()).toEqual([]);
    expect(field).toHaveValue("");
    expect(field).toHaveFocus();
    expect(field).toHaveAccessibleDescription("On: the whole note");
    expect(send()).toHaveTextContent(/^Send$/);
    expect(getByRole("status")).toHaveTextContent(`Sent ${calls.length}. riddle answers at its next turn.`);
    expect([store.get().thoughts, store.get().rev]).toEqual([FILED, "r2"]);
    expect(localStorage).toHaveLength(0);
  });

  it.each([
    ["nothing typed and no draft", [], ""],
    ["white space alone", [], " \n "],
    ["only a reply whose thought is gone", [{ ...reply(1, "Search.", 7), gone: true }], ""],
  ])("asks nothing and changes nothing with %s", async (_what, drafts, text) => {
    const { api, store, user, field, send } = bar({ state: { drafts }, keptText: text });
    const before = store.get();
    await user.click(send());

    expect(api.turn).not.toHaveBeenCalled();
    expect(store.get()).toBe(before);
    expect(send()).toHaveTextContent(/^Send$/);
    expect(field).toHaveFocus();
  });

  it("says it is sending before it asks, then files the answer under the ids it sent and the count of arrivals it read before asking", async () => {
    const server = later();
    let sendingAsItAsked;
    const turn = () => {
      sendingAsItAsked = drawn.store.get().sending;
      return server.asked();
    };
    const drawn = bar({ state: { gen: 3, drafts: [draft(1)] }, keptText: "and this", api: { turn } });
    const { store, api, user, send, actions } = drawn;
    await user.click(send());
    // Thoughts that arrive while the turn is under way are newer than its answer.
    const newer = [thought({ id: 9 })];
    act(() => store.send({ type: "thoughts", thoughts: newer, rev: "r9" }));
    await server.answer(OK);

    expect(sendingAsItAsked).toBe(true);
    const ids = api.turn.mock.calls[0][0].map((call) => call.id);
    expect(ids).toEqual([draft(1).id, expect.stringMatching(ID)]);
    expect(actions.mock.calls.map(([action]) => action)).toEqual([
      { type: "draft", draft: typed("and this"), limit: 50 },
      { type: "sending", left: false },
      { type: "thoughts", thoughts: newer, rev: "r9" },
      { type: "sent", gen: 3, ids, left: false, thoughts: FILED, rev: "r2", agentConnected: true },
    ]);
    // The late answer replaced no thought, and its turn is done with all the same.
    expect([store.get().thoughts, store.get().drafts, store.get().sending]).toEqual([newer, [], false]);
  });

  it.each([
    [true, "Sent 2. riddle answers at its next turn."],
    [false, "Sent 2. They're answered when an agent opens this note."],
    [undefined, "Sent 2."],
  ])("says how many it filed and who answers, when the server says of an agent being there: %s", async (agentConnected, sentence) => {
    const { store, user, send, getByRole, queryByRole } = bar({ state: { drafts: [draft(1), draft(2)], alert: "An older refusal." }, api: { turn: { ...OK, agentConnected } } });
    await user.click(send());

    expect(getByRole("status")).toHaveTextContent(sentence);
    expect(queryByRole("alert")).toBeNull();
    // Whether an agent is there is the thread event's to keep: a late answer would roll a newer one back.
    expect(store.get().agentConnected).toBeNull();
  });

  it("says why a turn was refused, as the text it is, keeps its drafts, and sends them again under the same ids", async () => {
    const answers = [{ ok: false, kind: "invalid", said: "Draft 2 is <b>not</b> a call av knows." }, OK];
    const { api, user, field, send, said, actions, getByRole, queryByRole } = bar({ state: { drafts: [draft(1)] }, keptText: "and this", api: { turn: async () => answers.shift() } });
    await user.click(send());

    const alert = getByRole("alert");
    expect(alert).toHaveTextContent("Draft 2 is <b>not</b> a call av knows.");
    expect(alert.querySelector("b")).toBeNull();
    // What was typed went into the turn, so it waits with the drafts and not in the field.
    expect(said()).toEqual(["Chat Draft 1", "Chat and this"]);
    expect(field).toHaveValue("");
    expect(send()).toBeEnabled();
    expect(send()).toHaveTextContent("Send 2");
    expect(JSON.parse(localStorage.getItem("av-riddle:/p/test")).drafts.map((kept) => kept.text)).toEqual(["Draft 1", "and this"]);

    await user.click(send());

    expect(api.turn.mock.calls[1]).toEqual(api.turn.mock.calls[0]);
    expect(actions.mock.calls.map(([action]) => action.type)).toEqual(["draft", "sending", "refused", "sending", "sent"]);
    // The alert stayed until this Send, and went with it.
    expect(queryByRole("alert")).toBeNull();
    expect(said()).toEqual([]);
  });

  it.each([["none came", undefined], ["a refusal gave no reason", { ok: false, kind: "invalid" }]])("says no answer came when %s, keeps the drafts, and sends them again under the same ids", async (_when, answer) => {
    const { api, user, send, said, actions, getByRole } = bar({ state: { drafts: [draft(1), draft(2)] }, api: { turn: answer } });
    await user.click(send());

    expect(getByRole("alert")).toHaveTextContent("No answer came. Your drafts are kept: send again, and nothing is filed twice.");
    expect(getByRole("status")).toBeEmptyDOMElement();
    expect(said()).toEqual(["Chat Draft 1", "Chat Draft 2"]);
    expect(send()).toBeEnabled();

    await user.click(send());

    expect(api.turn.mock.calls).toEqual([[[draft(1), draft(2)]], [[draft(1), draft(2)]]]);
    const unanswered = { type: "unanswered", ids: [draft(1).id, draft(2).id] };
    expect(actions.mock.calls.map(([action]) => action)).toEqual([{ type: "sending", left: false }, unanswered, { type: "sending", left: false }, unanswered]);
  });

  it("is disabled, busy and named Sending… while its turn is under way, and a second press or Cmd+Enter asks nothing more", async () => {
    const server = later();
    const { api, user, field, send } = bar({ state: { drafts: [draft(1)] }, api: { turn: server.asked } });
    await user.click(send());

    expect(send()).toBeDisabled();
    expect(send()).toHaveAttribute("aria-busy", "true");
    expect(send()).toHaveTextContent("Sending…");
    // Not left on a button that takes no press.
    expect(field).toHaveFocus();

    await user.click(send());
    await user.type(field, "more{Meta>}{Enter}{/Meta}");

    expect(api.turn).toHaveBeenCalledTimes(1);
    // Neither made a draft nor broken by a new line: it waits for the next Send.
    expect(field).toHaveValue("more");
    await server.answer(OK);
    expect(send()).toBeEnabled();
    expect(send()).toHaveAttribute("aria-busy", "false");
    expect(send()).toHaveTextContent(/^Send$/);
  });

  it("keeps, after the answer, a draft added while the turn was under way and what the bar was pointed at meanwhile", async () => {
    const server = later();
    const { store, user, field, add, send, said, getByRole } = bar({ state: { drafts: [draft(1)] }, api: { turn: server.asked } });
    await user.click(send());
    act(() => store.send({ type: "target", target: PASSAGE }));
    await user.type(field, "Why?");
    await user.click(add);
    await server.answer(OK);

    expect(said()).toEqual(["Ask Why?"]);
    expect(send()).toHaveTextContent("Send 1");
    expect(field).toHaveAccessibleDescription("On: “p50 latency dropped”");
    expect(getByRole("status")).toHaveTextContent("Sent 1. riddle answers at its next turn.");
  });

  it("sends nothing, not even the drafts that wait, while the typed text is over av's cap, and says why", async () => {
    const { api, user, field, send, said, getByRole } = bar({ limits: { ...LIMITS, text: 5 }, state: { drafts: [draft(1)] }, keptText: "123456" });
    await user.click(send());

    expect(api.turn).not.toHaveBeenCalled();
    expect(getByRole("status")).toHaveTextContent("This message is over 5 characters. Shorten it.");
    expect(field).toHaveValue("123456");
    expect(said()).toEqual(["Chat Draft 1"]);
    expect(send()).toBeEnabled();
  });

  it("sends a full turn's drafts and keeps in the field the typed text that found no room in it", async () => {
    const { api, user, field, send, said } = bar(FULL);
    await user.click(send());

    expect(api.turn.mock.calls).toEqual([[[draft(1), draft(2)]]]);
    expect(field).toHaveValue("a third");
    expect(said()).toEqual([]);
  });

  it("tells the store that a full turn went without the typed text, as it begins and as it is answered", async () => {
    const { user, send, actions, getByRole, queryByRole } = bar(FULL);
    await user.click(send());

    expect(actions.mock.calls.map(([action]) => [action.type, action.left])).toEqual([["draft", undefined], ["sending", true], ["sent", true]]);
    expect(getByRole("status")).toHaveTextContent("The text in the field was left out: add it now.");
    expect(queryByRole("alert")).toBeNull();
  });

  it("leaves a reply whose thought is gone out of the turn, and in the list after it", async () => {
    const drafts = [draft(1), { ...reply(2, "Search.", 7), gone: true }, draft(3)];
    const { api, user, send, said, getByRole } = bar({ state: { drafts }, api: { turn: OK } });
    await user.click(send());

    expect(api.turn.mock.calls).toEqual([[[draft(1), draft(3)]]]);
    expect(said()).toEqual(["Reply Search."]);
    expect(getByRole("listitem")).toHaveTextContent("its thought is gone");
    expect(send()).toHaveTextContent(/^Send$/);
  });
});

describe("what the bar keeps for a reload", () => {
  const KEY = "av-riddle:/p/kept";
  const kept = () => JSON.parse(localStorage.getItem(KEY));

  it("keeps a draft the moment it is added, with the field's text, under the page's own key", async () => {
    const { user, add } = bar({ key: KEY, keptText: "first" });
    expect(kept()).toEqual({ drafts: [], text: "first" });
    await user.click(add);

    expect(kept()).toEqual({ drafts: [typed("first")], text: "" });
    expect(localStorage).toHaveLength(1);
  });

  it("keeps the field's text in one write a pause after the last key, not in a write a key", async () => {
    vi.useFakeTimers();
    const { setItem } = storage();
    const { user, field } = bar({ key: KEY });
    await user.type(field, "a");
    vi.advanceTimersByTime(200);
    await user.type(field, "b");
    vi.advanceTimersByTime(249);
    expect(setItem).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);

    expect(setItem.mock.calls).toEqual([[KEY, JSON.stringify({ drafts: [], text: "ab" })]]);
  });

  it("keeps the last words typed when the page is left inside the pause, and writes nothing once the bar is gone", async () => {
    vi.useFakeTimers();
    const { user, field, unmount } = bar({ key: KEY });
    await user.type(field, "last words");
    expect(kept()).toBeNull();
    window.dispatchEvent(new Event("pagehide"));
    expect(kept()).toEqual({ drafts: [], text: "last words" });
    await user.type(field, " and more");
    unmount();
    window.dispatchEvent(new Event("pagehide"));
    vi.advanceTimersByTime(1000);
    expect(kept()).toEqual({ drafts: [], text: "last words" });
  });

  it("draws a draft another tab kept, without writing this tab's copy back over it", () => {
    const { said } = bar({ key: KEY, keptText: "theirs" });
    // The other tab adds a draft and keeps it: this tab hears the storage event, none of its own hands.
    localStorage.setItem(KEY, JSON.stringify({ drafts: [draft(1)], text: "theirs" }));
    act(() => window.dispatchEvent(new Event("storage")));

    expect(said()).toEqual(["Chat Draft 1"]);
    // Not written back: two tabs would then keep each other's field's text, each write starting the other.
    expect(kept()).toEqual({ drafts: [draft(1)], text: "theirs" });
  });

  it("forgets what it kept once no draft waits and the field is empty", async () => {
    vi.useFakeTimers();
    const { user, field, getByRole } = bar({ key: KEY, state: { drafts: [draft(1)] }, keptText: "a call" });
    expect(kept()).toEqual({ drafts: [draft(1)], text: "a call" });
    await user.click(getByRole("button", { name: "Remove draft" }));
    expect(kept()).toEqual({ drafts: [], text: "a call" });
    // Emptied as the menu empties it: through the DOM, said by an `input` event.
    field.value = "";
    fireEvent.input(field);
    vi.advanceTimersByTime(250);

    expect(localStorage).toHaveLength(0);
  });

  it("works on when the storage refuses to keep or to forget anything", async () => {
    const { setItem, removeItem } = storage(() => {
      throw new Error("The quota has been exceeded.");
    });
    const { user, field, add, said, getByRole, queryByRole } = bar({ key: KEY });
    await user.type(field, "still a draft");
    await user.click(add);
    expect(said()).toEqual(["Chat still a draft"]);
    await user.click(getByRole("button", { name: "Remove draft" }));

    expect([setItem.mock.calls.length > 0, removeItem.mock.calls.length > 0]).toEqual([true, true]);
    expect(said()).toEqual([]);
    expect(queryByRole("alert")).toBeNull();
  });
});

describe("the room the bar takes", () => {
  const root = document.documentElement;
  const published = () => [root.style.getPropertyValue("--rd-bar"), root.style.scrollPaddingBottom];
  // The look the stylesheets give the field in a browser. None applies here, so a test writes it.
  const look = (sizing) => (document.body.appendChild(document.createElement("style")).textContent = `.rd-bar-field { box-sizing: ${sizing}; padding: 4px 8px; border: 1px solid; }`);

  it("publishes its region's height for the layout, again when the region changes size, and takes it back when the bar is gone", () => {
    let tall = 96;
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function measured() {
      return { height: this.id === "rd-bar" ? tall : 0 };
    });
    // Nothing is laid out here, so nothing tells a real one: the test tells this one itself.
    const watchers = [];
    vi.stubGlobal("ResizeObserver", function Watcher(told) {
      watchers.push(Object.assign(this, { told, observe: (element) => (this.watched = element), disconnect: () => (this.watched = null) }));
    });
    const { container, unmount } = bar();

    expect(published()).toEqual(["96px", "96px"]);
    expect(watchers.map((watcher) => watcher.watched)).toEqual([container]);
    tall = 141.5;
    watchers[0].told();
    expect(published()).toEqual(["141.5px", "141.5px"]);
    unmount();
    expect(published()).toEqual(["", ""]);
    expect(watchers[0].watched).toBeNull();
  });

  it("publishes nothing on a page without the bar's region", () => {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue({ height: 96 });
    renderView(Bar);
    expect(published()).toEqual(["", ""]);
  });

  it.each([
    // What scrolls counts the padding and not the border: a border box adds the border, any other takes the padding off.
    ["a border box", "border-box", ["42px", "62px", "82px"]],
    ["a content box", "content-box", ["32px", "52px", "72px"]],
  ])("has a field as tall as its text in %s: as it is drawn, as it is typed in, and when the window is another width", async (_box, sizing, [drawn, typedIn, resized]) => {
    look(sizing);
    const text = vi.spyOn(Element.prototype, "scrollHeight", "get").mockReturnValue(40);
    const { user, field } = bar({ keptText: "kept from before" });
    expect(field.style.height).toBe(drawn);
    text.mockReturnValue(60);
    await user.type(field, "{Enter}and more");
    expect(field.style.height).toBe(typedIn);
    // A window of another width wraps the text anew.
    text.mockReturnValue(80);
    window.happyDOM.setViewport({ width: 600, height: 800 });
    expect(field.style.height).toBe(resized);
  });

  it("keeps the field's one row while it is empty, and gives it back when Add or another view empties it", async () => {
    look("border-box");
    vi.spyOn(Element.prototype, "scrollHeight", "get").mockReturnValue(40);
    const { user, field, add } = bar();
    expect(field.style.height).toBe("auto");
    await user.type(field, "a draft");
    expect(field.style.height).toBe("42px");
    await user.click(add);
    expect(field.style.height).toBe("auto");
    await user.type(field, "a call");
    field.value = "";
    fireEvent.input(field);
    expect(field.style.height).toBe("auto");
  });
});
