// The bar of a riddle note's page, drawn alone in its region: what it says the next message is on,
// its one field and the keys, Add, the drafts that wait, and the room it takes. Send, the two lines
// of words and what is kept for a reload are in Bar2.test.jsx.
import { act, fireEvent, within } from "@testing-library/react";

import { Bar } from "./Bar.jsx";
import { LIMITS, renderView, thought } from "./testing.jsx";

const NOTE = { kind: "note" };
const PASSAGE = { kind: "passage", quote: "p50 latency dropped", prefix: "The ", suffix: " by 40%", lines: "9" };
const BACK = { name: "Back to the whole note" };
const REMOVE = { name: "Remove draft" };
// The form of the id a draft is made under.
const ID = /^[0-9a-f]{24}$/;
// A draft as the store holds one: a message on the whole note, unless `more` makes it another call.
const draft = (number, more = {}) => ({ id: String(number).padStart(24, "0"), call: "chat", text: `Draft ${number}`, ...more });
const onPassage = (number, call, text) => draft(number, { call, text, quote: PASSAGE.quote, lines: "9", prefix: "The ", suffix: " by 40%" });
const reply = (number, text, to) => draft(number, { call: "reply", text, thought: to });

// The bar in the region the server sends for it, and its parts by the names a reader hears.
function bar(given = {}) {
  const drawn = renderView(Bar, { region: "rd-bar", ...given });
  return {
    ...drawn,
    field: drawn.getByRole("textbox", { name: "Message" }),
    add: drawn.getByRole("button", { name: "Add" }),
    // Looked for at each use: its name is how many drafts go.
    send: () => drawn.getByRole("button", { name: /^Send/ }),
    // What each draft's row says: its call's name, then its words.
    said: () => drawn.queryAllByRole("listitem").map((row) => row.querySelector(".rd-bar-said").textContent),
  };
}

// A listener for one test, taken off when the test ends however it ends: the page outlives a test.
function listen(target, type, heard) {
  target.addEventListener(type, heard);
  onTestFinished(() => target.removeEventListener(type, heard));
}

describe("what the bar says the next message is on", () => {
  it("says the whole note, with no button back to it", () => {
    const { field, getByText, queryByRole } = bar();

    expect(getByText("On: the whole note")).toBeVisible();
    // A reader hears it as the field takes focus.
    expect(field).toHaveAccessibleDescription("On: the whole note");
    expect(queryByRole("button", BACK)).toBeNull();
  });

  it("names a passage in quotation marks as the text it is, and a long one by its first 80 characters", () => {
    const written = "<b>مرحبا</b> & `🚀`";
    const { store, container, field } = bar({ state: { target: { ...PASSAGE, quote: written } } });

    expect(field).toHaveAccessibleDescription(`On: “${written}”`);
    expect(container.querySelector("b")).toBeNull();
    // Counted in characters: the 80th is an emoji, shown whole.
    act(() => store.send({ type: "target", target: { ...PASSAGE, quote: `${"a".repeat(79)}🚀 and more` } }));
    expect(field).toHaveAccessibleDescription(`On: “${"a".repeat(79)}🚀…”`);
  });

  it("names a thought by its number and what it is about, or by its number alone when the page does not hold it", () => {
    const { store, field } = bar({ state: { thoughts: [thought(), thought({ id: 2, quote: null })], target: { kind: "thought", id: 1 } } });
    const pointAt = (id) => act(() => store.send({ type: "target", target: { kind: "thought", id } }));
    expect(field).toHaveAccessibleDescription("Reply to thought 1: “p50 latency dropped”");
    pointAt(2);
    expect(field).toHaveAccessibleDescription("Reply to thought 2: the whole note");
    pointAt(7);
    expect(field).toHaveAccessibleDescription("Reply to thought 7");
  });

  it.each([["a passage", PASSAGE], ["a thought", { kind: "thought", id: 1 }]])("goes back from %s to the whole note by its button, with the typed text kept and focus in the field", async (_from, target) => {
    const { store, user, field, getByRole, queryByRole } = bar({ state: { thoughts: [thought()], target }, keptText: "half a question" });
    await user.click(getByRole("button", BACK));

    expect(store.get().target).toEqual(NOTE);
    expect(field).toHaveAccessibleDescription("On: the whole note");
    expect(queryByRole("button", BACK)).toBeNull();
    expect(field).toHaveValue("half a question");
    expect(field).toHaveFocus();
  });

  it("goes back to the whole note when the thought it pointed at is gone, and says so", () => {
    const { store, field, getByRole } = bar({ state: { thoughts: [thought()], target: { kind: "thought", id: 1 } } });
    act(() => store.send({ type: "thoughts", thoughts: [], rev: "r2" }));

    expect(field).toHaveAccessibleDescription("On: the whole note");
    expect(getByRole("status")).toHaveTextContent("The thought you were replying to is gone. Your next message is on the whole note.");
  });
});

describe("the field", () => {
  it("is the bar's one field, of one row, and holds the text kept from before", () => {
    const kept = "half a thought\nand a second line 🚀";
    const { field, container } = bar({ keptText: kept });

    expect(field).toHaveValue(kept);
    expect(container.querySelectorAll("textarea, input, select, [contenteditable]")).toHaveLength(1);
    // Other views reach the field by this id (page.jsx).
    expect(field).toHaveAttribute("id", "rd-field");
    expect(field).toHaveAttribute("rows", "1");
  });

  it("is empty when nothing was kept, and takes Enter as a new line that sends nothing", async () => {
    const { store, api, user, field } = bar();
    expect(field).toHaveValue("");
    await user.type(field, "one{Enter}two");

    expect(field).toHaveValue("one\ntwo");
    expect(api.turn).not.toHaveBeenCalled();
    expect(store.get().drafts).toEqual([]);
  });

  it.each([["Cmd", "Meta"], ["Ctrl", "Control"]])("sends what it holds on %s+Enter, and keeps focus", async (_name, held) => {
    const { api, user, field } = bar();
    await user.type(field, `Is it p50?{${held}>}{Enter}{/${held}}`);

    expect(api.turn.mock.calls).toEqual([[[{ id: expect.stringMatching(ID), call: "chat", text: "Is it p50?" }]]]);
    expect(field).toHaveValue("");
    expect(field).toHaveFocus();
  });

  it("keeps every key typed in it from the page's own listeners, but Esc", async () => {
    const heard = [];
    listen(document, "keydown", ({ key }) => heard.push(key));
    const { user, field } = bar({ state: { target: PASSAGE } });
    await user.type(field, "a/{Enter}{Escape}");

    expect(heard).toEqual(["Escape"]);
    // Esc is the page's to act on: the bar keeps its text and what it points at.
    expect(field).toHaveValue("a/\n");
    expect(field).toHaveAccessibleDescription("On: “p50 latency dropped”");
  });
});

describe("the / key", () => {
  it("goes to the field from the page and from a button, and is not typed there", async () => {
    const { user, field, add } = bar();
    await user.keyboard("/");
    expect(field).toHaveFocus();
    add.focus();
    await user.keyboard("/");
    expect(field).toHaveFocus();
    expect(field).toHaveValue("");
  });

  it("is left to be typed in another field, a select or editable text", async () => {
    const { user, field } = bar();
    const others = ["input", "textarea", "select", "div"].map((tag) => document.body.appendChild(document.createElement(tag)));
    others[3].contentEditable = "true";
    // True: nothing took the key from where it was pressed.
    expect(others.map((other) => fireEvent.keyDown(other, { key: "/" }))).toEqual([true, true, true, true]);
    await user.type(others[0], "a/b");

    expect(others[0]).toHaveValue("a/b");
    expect(field).not.toHaveFocus();
    expect(field).toHaveValue("");
  });

  it("is left alone with Ctrl, Cmd or Alt held and when another listener took it, as is any other key", () => {
    const { field } = bar();
    const press = (key, held = {}) => fireEvent.keyDown(document.body, { key, ...held });
    // True: the bar took nothing.
    expect([press("/", { ctrlKey: true }), press("/", { metaKey: true }), press("/", { altKey: true }), press("a")]).toEqual([true, true, true, true]);
    listen(document.body, "keydown", (event) => event.preventDefault());
    press("/");

    expect(field).not.toHaveFocus();
  });

  it("goes to the field with Shift held and from the page itself, and nowhere once the bar is gone", () => {
    const { field, unmount } = bar();
    // A layout that needs Shift for the key still names it "/". False: the key was taken, so it is not typed.
    expect(fireEvent.keyDown(document.body, { key: "/", shiftKey: true })).toBe(false);
    expect(field).toHaveFocus();
    field.blur();
    // The page itself is no element to ask whether it is a field.
    expect(fireEvent.keyDown(document, { key: "/" })).toBe(false);
    expect(field).toHaveFocus();
    unmount();
    expect(fireEvent.keyDown(document.body, { key: "/" })).toBe(true);
  });
});

describe("Add", () => {
  it.each([
    ["the whole note", NOTE, "Chat", { call: "chat" }],
    ["a passage", PASSAGE, "Ask", { call: "ask", quote: "p50 latency dropped", lines: "9", prefix: "The ", suffix: " by 40%" }],
    ["a thought", { kind: "thought", id: 1 }, "Reply", { call: "reply", thought: 1 }],
  ])("makes a draft on %s of the text without the space around it, and asks nothing of the server", async (_on, target, label, made) => {
    const { store, api, user, field, add, said } = bar({ state: { thoughts: [thought({ quote: "another passage" })], target } });
    await user.type(field, "  Which p50? مرحبا 🚀 ");
    await user.click(add);

    expect(store.get().drafts).toEqual([{ id: expect.stringMatching(ID), text: "Which p50? مرحبا 🚀", ...made }]);
    expect(said()).toEqual([`${label} Which p50? مرحبا 🚀`]);
    expect(api.turn).not.toHaveBeenCalled();
  });

  it("empties the field, leaves focus in it and what it points at as it was, and gives each draft its own id", async () => {
    const { store, user, field, add } = bar({ state: { target: PASSAGE } });
    await user.type(field, "one");
    await user.click(add);
    expect(field).toHaveValue("");
    expect(field).toHaveFocus();
    expect(store.get().target).toEqual(PASSAGE);
    await user.type(field, "two");
    await user.click(add);

    const [one, two] = store.get().drafts;
    expect([one.text, two.text]).toEqual(["one", "two"]);
    expect(one.id).not.toBe(two.id);
  });

  it.each([["nothing", ""], ["white space alone", "  \n\t "]])("does nothing with %s in the field", async (_what, text) => {
    const { store, user, field, add, getByRole, queryByRole } = bar({ keptText: text });
    await user.click(add);

    expect(store.get().drafts).toEqual([]);
    expect([queryByRole("list"), queryByRole("alert")]).toEqual([null, null]);
    expect(getByRole("status")).toBeEmptyDOMElement();
    expect(field).toHaveValue(text);
    expect(field).toHaveFocus();
  });

  it.each([
    ["10,001 letters", LIMITS, "x".repeat(10001), "This message is over 10,000 characters. Shorten it."],
    ["six characters over a cap of five", { ...LIMITS, text: 5 }, `${"🚀".repeat(5)}!`, "This message is over 5 characters. Shorten it."],
  ])("says why it keeps a text one character over av's cap, and takes it once shortened: %s", async (_what, limits, text, sentence) => {
    const { store, user, field, add, getByRole, queryByRole } = bar({ limits, keptText: text });
    await user.click(add);

    expect(getByRole("status")).toHaveTextContent(sentence);
    expect(queryByRole("alert")).toBeNull();
    expect(field).toHaveValue(text);
    expect(field).toHaveFocus();
    expect(store.get().drafts).toEqual([]);

    await user.type(field, "{Backspace}");
    await user.click(add);

    expect(store.get().drafts.map((one) => one.text)).toEqual([text.slice(0, -1)]);
    expect(field).toHaveValue("");
  });

  it("says why it keeps a text on a passage longer than av takes", async () => {
    const limits = { ...LIMITS, args: { riddle: { ...LIMITS.args.riddle, selection: 18 } } };
    const { store, user, field, add, getByRole } = bar({ limits, state: { target: PASSAGE }, keptText: "Why?" });
    await user.click(add);

    expect(getByRole("status")).toHaveTextContent("This passage is over 18 characters. Select less.");
    expect(field).toHaveValue("Why?");
    expect(store.get().drafts).toEqual([]);
  });

  it("says in an alert that the turn is full and keeps the text, then takes it once a draft is removed", async () => {
    const { user, field, add, getByRole, getAllByRole, queryByRole, said } = bar({ limits: { ...LIMITS, requests: 2 }, state: { drafts: [draft(1), draft(2)] }, keptText: "a third" });
    await user.click(add);

    expect(getByRole("alert")).toHaveTextContent("This turn is full: it holds 2 drafts. Send them or remove one, then add this one.");
    expect(getByRole("status")).toBeEmptyDOMElement();
    expect(field).toHaveValue("a third");
    expect(said()).toEqual(["Chat Draft 1", "Chat Draft 2"]);

    await user.click(getAllByRole("button", REMOVE)[0]);
    await user.click(add);

    expect(said()).toEqual(["Chat Draft 2", "Chat a third"]);
    expect(field).toHaveValue("");
    expect(queryByRole("alert")).toBeNull();
  });

  it("makes no draft and keeps the text while the bar points at what is no note, passage or thought", async () => {
    // Nothing on the page points the bar there, but the store takes any target.
    const { store, user, field, add } = bar({ state: { target: { kind: "sketch" } }, keptText: "kept" });
    await user.click(add);

    expect(store.get().drafts).toEqual([]);
    expect(field).toHaveValue("kept");
    expect(field).toHaveFocus();
  });
});

describe("the drafts", () => {
  it("are a named list of each draft's call and its first words, in the order they were added, and no list when there are none", () => {
    const drafts = [onPassage(1, "challenge", "Is that right?"), onPassage(2, "ask", "Which p50?"), onPassage(3, "draw", "As a chart"), reply(4, "Search.", 1), draft(5)];
    const { store, getByRole, queryByRole, said } = bar({ state: { thoughts: [thought()], drafts } });

    expect(within(getByRole("list", { name: "Drafts" })).getAllByRole("listitem")).toHaveLength(5);
    expect(said()).toEqual(["Riddle this Is that right?", "Ask Which p50?", "Draw As a chart", "Reply Search.", "Chat Draft 5"]);

    act(() => store.send({ type: "drafts", drafts: [] }));
    expect(queryByRole("list")).toBeNull();
  });

  it.each([
    ["60 characters whole", "a".repeat(60), "a".repeat(60)],
    ["a longer text up to its last whole word", "Which of the two p50 figures is this one, search or checkout, and over what window?", "Which of the two p50 figures is this one, search or…"],
    ["a word longer than the row by its first 60 characters", "x".repeat(61), `${"x".repeat(60)}…`],
    ["60 emoji of 61, none of them halved", "🚀".repeat(61), `${"🚀".repeat(60)}…`],
    ["line breaks and runs of spaces as one space", " two\n\nlines \t here ", "two lines here"],
    ["right-to-left text and markup as the text they are", "<img src=x onerror=alert(1)> مرحبا & <b>", "<img src=x onerror=alert(1)> مرحبا & <b>"],
  ])("show %s", (_what, text, shown) => {
    const { container, said } = bar({ state: { drafts: [draft(1, { text })] } });

    expect(said()).toEqual([`Chat ${shown}`]);
    expect(container.querySelectorAll("img, b")).toHaveLength(0);
  });

  it("name what a call is on when it was made with nothing typed", () => {
    const drafts = [
      onPassage(1, "challenge", "Riddle this"), onPassage(2, "ask", "Ask"), onPassage(3, "draw", "Draw"),
      reply(4, "Reply", 1), reply(5, "Reply", 2), reply(6, "Reply", 7), draft(7, { text: "Chat" }),
    ];
    const { said } = bar({ state: { thoughts: [thought(), thought({ id: 2, quote: null })], drafts } });

    expect(said()).toEqual([
      "Riddle this On: “p50 latency dropped”", "Ask On: “p50 latency dropped”", "Draw On: “p50 latency dropped”",
      "Reply Reply to thought 1: “p50 latency dropped”", "Reply Reply to thought 2: the whole note", "Reply Reply to thought 7", "Chat On: the whole note",
    ]);
  });

  it("say of a reply whose thought is gone that it is, leave it out of Send's count, and take that back when the thought returns", () => {
    const { store, send, getAllByRole } = bar({ state: { thoughts: [thought()], drafts: [reply(1, "Search.", 1), draft(2)] } });
    const rows = () => getAllByRole("listitem");
    expect(rows()[0]).not.toHaveTextContent("its thought is gone");
    expect(send()).toHaveTextContent("Send 2");

    act(() => store.send({ type: "thoughts", thoughts: [thought({ state: "dismissed" })], rev: "r2" }));

    expect(within(rows()[0]).getByText("its thought is gone")).toBeVisible();
    expect(rows().map((row) => row.hasAttribute("data-gone"))).toEqual([true, false]);
    expect(send()).toHaveTextContent("Send 1");

    act(() => store.send({ type: "thoughts", thoughts: [thought()], rev: "r3" }));
    expect(rows()[0]).not.toHaveTextContent("its thought is gone");
    expect(send()).toHaveTextContent("Send 2");
  });

  it("are each removed by a button named for what it does and described by the draft's words", async () => {
    const { store, user, getAllByRole, said } = bar({ state: { drafts: [draft(1), draft(2), draft(3)] } });
    const removes = getAllByRole("button", REMOVE);
    // Each by its own row's words: an id two rows shared would describe both by the first row.
    expect(removes.map((remove) => document.getElementById(remove.getAttribute("aria-describedby")).textContent)).toEqual(["Chat Draft 1", "Chat Draft 2", "Chat Draft 3"]);

    await user.click(removes[1]);

    expect(said()).toEqual(["Chat Draft 1", "Chat Draft 3"]);
    expect(store.get().drafts).toEqual([draft(1), draft(3)]);
  });

  it("leave focus, after one is removed, on the next one's button, on the one before the last, and in the field when none is left", async () => {
    const { user, field, queryAllByRole, queryByRole } = bar({ state: { drafts: [draft(1), draft(2), draft(3)] } });
    const removes = () => queryAllByRole("button", REMOVE);

    await user.click(removes()[1]);
    expect(removes()[1]).toHaveFocus();
    expect(removes()[1]).toHaveAccessibleDescription("Chat Draft 3");

    await user.click(removes()[1]);
    expect(removes()).toHaveLength(1);
    expect(removes()[0]).toHaveFocus();

    await user.click(removes()[0]);
    expect(queryByRole("list")).toBeNull();
    expect(field).toHaveFocus();
  });
});

describe("the bar's two lines of words", () => {
  it("are a status line that is always there and an alert line only for what went wrong, each with its own words and no markup", () => {
    const { store, getByRole, queryByRole } = bar();
    expect(getByRole("status")).toBeEmptyDOMElement();
    expect(queryByRole("alert")).toBeNull();
    act(() => store.send({ type: "say", status: "Copied <i>it</i>." }));
    act(() => store.send({ type: "press-refused", said: "The note changed <i>underneath</i>." }));

    const [alert, status] = [getByRole("alert"), getByRole("status")];
    expect([alert.textContent, status.textContent]).toEqual(["The note changed <i>underneath</i>.", "Copied <i>it</i>."]);
    expect([alert.contains(status), status.contains(alert), alert.querySelector("i"), status.querySelector("i")]).toEqual([false, false, null, null]);
  });
});

describe("a thoughts file the page cannot read", () => {
  const BACKUP = "search.md.riddle.json.20260101T000000Z.backup";

  it.each([
    ["foreign", "was not written by av"],
    ["newer", "written by a newer av"],
  ])("offers the download of a %s file and a start-fresh that keeps it as a backup", async (kind, says) => {
    const { store, api, user, getByRole, getByText } = bar({
      state: { unreadKind: kind, said: "The file was refused." },
      api: { startFresh: { ok: true, thoughts: [], rev: "r1", backup: BACKUP } },
    });

    const download = getByRole("link", { name: "Download the thoughts file" });
    expect(download).toHaveAttribute("href", "/p/test/thoughts-file");
    expect(download).toHaveAttribute("download");
    expect(getByText(new RegExp(says))).toBeVisible();

    await user.click(getByRole("button", { name: "Start fresh" }));

    expect(api.startFresh).toHaveBeenCalledTimes(1);
    expect(store.get().unreadKind).toBe("");
    expect(store.get().thoughts).toEqual([]);
    expect(getByRole("status")).toHaveTextContent(`Started fresh. The old file is kept as ${BACKUP}.`);
  });

  it("offers nothing for a refusal that is no file's, or a read that failed", () => {
    const { queryByRole, queryByText } = bar({ state: { unreadKind: "", said: "No answer came." } });

    expect(queryByRole("link", { name: "Download the thoughts file" })).toBeNull();
    expect(queryByText("Start fresh")).toBeNull();
  });
});

describe("a refused turn", () => {
  it("names the draft the server's sentence is about, in the alert and on its row", async () => {
    const said = "launch.md: no thought 1";
    const { user, getByRole, send } = bar({
      state: { thoughts: [thought()], drafts: [reply(1, "And then?", 1)] },
      api: { turn: { ok: false, kind: "invalid", said } },
    });
    await user.click(send());

    expect(getByRole("alert")).toHaveTextContent(`And then?: ${said}`);
    expect(document.querySelector(".rd-bar-refused")).toHaveTextContent(said);
  });

  it("blames thought 11 and not thought 1 when the sentence names 11 whole", async () => {
    const said = "launch.md: no thought 11";
    const { user, getByRole, send } = bar({
      state: { thoughts: [thought()], drafts: [reply(1, "And then?", 1), reply(2, "Later?", 11)] },
      api: { turn: { ok: false, kind: "invalid", said } },
    });
    await user.click(send());

    expect(getByRole("alert")).toHaveTextContent(`Later?: ${said}`);
    expect(getByRole("alert")).not.toHaveTextContent("And then?");
    expect(document.querySelectorAll(".rd-bar-refused")).toHaveLength(1);
  });

  it("says the sentence alone when it names no draft", async () => {
    const said = "a turn must list one call or more";
    const { user, getByRole, send } = bar({ state: { drafts: [draft(1)] }, api: { turn: { ok: false, kind: "invalid", said } } });
    await user.click(send());

    expect(getByRole("alert")).toHaveTextContent(said);
    expect(document.querySelector(".rd-bar-refused")).toBeNull();
  });
});

describe("the look of the bar", () => {
  it("is made of av's own button, field and line of words, with Send its one primary action", () => {
    const { container, field, send, getAllByRole, getByRole } = bar({ state: { target: PASSAGE, drafts: [draft(1)], alert: "No answer came.", status: "Copied." } });
    const buttons = getAllByRole("button");

    expect(buttons.map((button) => button.getAttribute("aria-label") ?? button.textContent)).toEqual(["Back to the whole note", "Add", "Send 1", "Remove draft"]);
    for (const button of buttons) {
      expect(button).toHaveClass("av-button");
      // Never a submit: nothing here is a form.
      expect(button).toHaveAttribute("type", "button");
    }
    expect(field).toHaveClass("av-field");
    expect([...container.querySelectorAll("[data-variant='primary']")]).toEqual([send()]);
    expect(getByRole("alert")).toHaveClass("av-status");
    expect(getByRole("status")).toHaveClass("av-status");
  });
});
