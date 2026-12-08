// The setup bar of a riddle note's page, drawn alone: what the note's riddle block sets, who answers,
// and Export. The theme and the help's button are the shell's header's; the help's dialog is Help.jsx's. More of Export, its menu by the
// keyboard and every way a copy ends, is in Setup2.test.jsx.
import { act, within } from "@testing-library/react";

import { Setup } from "./Setup.jsx";
import { BASE, renderView } from "./testing.jsx";

// A setup as the server sends one: the values the block sets, and why it could not be read.
const setup = (values = {}, why = "") => ({ setup: { values, editable: true, why } });
const ALL = { goal: "Ship the search rewrite", tell: "Be blunt", persona: "A staff engineer", voice: "Plain", eagerness: "eager" };
const NO_SETUP = "No setup. Add keys under riddle: in the note's front matter.";

// Each value shown, as its label and its text.
const shown = (container) => [...container.querySelectorAll(".rd-setup-value")].map((value) => [value.querySelector("dt").textContent, value.querySelector("dd").textContent]);

// The keys the document hears pressed from now on, a list that grows. The page's and the shell's own
// shortcuts listen there. The document outlives a test, so the listening ends with the test.
function keysHeard() {
  const heard = [];
  const hear = ({ key: name }) => heard.push(name);
  document.addEventListener("keydown", hear);
  onTestFinished(() => document.removeEventListener("keydown", hear));
  return heard;
}

describe("the setup bar", () => {
  it("shows each value the note sets as a label and its text, in the page's order", () => {
    // Handed over last key first: the order shown is the page's, not the order they came in.
    const { container } = renderView(Setup, { state: setup(Object.fromEntries(Object.entries(ALL).reverse())) });

    const shown = [...container.querySelectorAll(".rd-setup-value")].map((value) => [value.querySelector("dt").textContent, value.querySelector("dd").textContent]);
    expect(shown).toEqual([
      ["Goal", "Ship the search rewrite"], ["Tell", "Be blunt"], ["Persona", "A staff engineer"], ["Voice", "Plain"], ["Speaks up", "eager"],
    ]);
  });

  it("leaves out a value the note does not set, and shows one as the text it is", () => {
    const written = "<b>مرحبا</b> & 🚀 `code`";
    const { container, getByText, queryByText } = renderView(Setup, { state: setup({ goal: written, tell: "", voice: 3 }) });

    expect(getByText(written)).toBeVisible();
    // The whole of it is in the title too: a long one is cut at the edge of its box.
    expect(getByText(written)).toHaveAttribute("title", written);
    expect(container.querySelector("b")).toBeNull();
    expect([queryByText("Tell"), queryByText("Voice"), queryByText("Persona")]).toEqual([null, null, null]);
  });

  it("has no field to edit a value in", () => {
    const { container, queryByRole } = renderView(Setup, { state: setup(ALL) });

    expect(container.querySelectorAll("input, textarea, select, [contenteditable]")).toHaveLength(0);
    expect([queryByRole("textbox"), queryByRole("combobox")]).toEqual([null, null]);
  });

  it("says where the keys go when the note sets none", () => {
    const { getByText, container } = renderView(Setup, { state: setup({}) });

    expect(getByText(NO_SETUP)).toBeVisible();
    expect(container.querySelector(".rd-setup-values")).toBeNull();
  });

  it("says why the setup could not be read, in place of its values", () => {
    const why = "The riddle block is not a mapping: line 3.";
    const { getByText, queryByText } = renderView(Setup, { state: setup(ALL, why) });

    expect(getByText(why)).toBeVisible();
    expect([queryByText("Goal"), queryByText(ALL.goal), queryByText(NO_SETUP)]).toEqual([null, null, null]);
  });

  it("shows nothing of the setup before it was read", () => {
    const { container, queryByText } = renderView(Setup);

    expect(container.querySelector(".rd-setup-what")).toBeEmptyDOMElement();
    expect(queryByText(NO_SETUP)).toBeNull();
  });

  it("says who answers once the page knows, and nothing before", () => {
    const { store, getByRole } = renderView(Setup, { state: setup(ALL) });
    const answers = () => getByRole("status").textContent;

    expect(answers()).toBe("");
    act(() => store.send({ type: "thread", agentConnected: true }));
    expect(answers()).toBe("Answers: at the agent's next turn");
    act(() => store.send({ type: "thread", agentConnected: false }));
    expect(answers()).toBe("Answers: no agent has this note open");
    act(() => store.send({ type: "thread", agentConnected: undefined }));
    expect(answers()).toBe("");
  });

  it("shows bound session and harness", () => {
    const { getByText } = renderView(Setup, { state: { ...setup(ALL), boundSession: "session-1", harness: "claude" } });

    expect(getByText("Session session-1, answered by claude")).toBeVisible();
    // The id is long and cut at the edge of its box: the whole of it is in the title.
    expect(getByText("Session session-1, answered by claude")).toHaveAttribute("title", "session-1");
  });

  it("says nothing of a session when the note is bound to none", () => {
    const { container } = renderView(Setup, { state: setup(ALL) });

    expect(container.querySelector(".rd-setup-bound")).toBeNull();
  });

  it("opens Export with two copies and two downloads, each download a link to the note's export", async () => {
    const { user, getByRole, queryByRole, findAllByRole } = renderView(Setup, { state: setup(ALL) });
    expect(queryByRole("menu")).toBeNull();

    await user.click(getByRole("button", { name: "Export" }));

    const items = await findAllByRole("menuitem");
    expect(items.map((item) => item.textContent)).toEqual(["Copy as Markdown", "Copy as Markdown, with thoughts", "Download .md", "Download .md, with thoughts"]);
    // A copy is a press; a download is a link the browser follows, without the thoughts and with them.
    expect(items.map((item) => [item.getAttribute("href"), item.hasAttribute("download")])).toEqual([
      [null, false], [null, false], [`${BASE}/export?thoughts=0`, true], [`${BASE}/export?thoughts=1`, true],
    ]);
    expect(items.slice(2).map((item) => item.tagName)).toEqual(["A", "A"]);
  });

  it("copies the note as the server exports it, and says so", async () => {
    const { user, api, store, getByRole, findByRole } = renderView(Setup, { state: setup(ALL), api: { exported: { ok: true, text: "# The note\n" } } });

    await user.click(getByRole("button", { name: "Export" }));
    await user.click(await findByRole("menuitem", { name: "Copy as Markdown, with thoughts" }));

    expect(api.exported.mock.calls).toEqual([[true]]);
    await vi.waitFor(() => expect(store.get().status).toBe("Copied."));
    expect(await navigator.clipboard.readText()).toBe("# The note\n");
  });

});

describe("the values of the setup bar", () => {
  it.each([["goal", "Goal"], ["tell", "Tell"], ["persona", "Persona"], ["voice", "Voice"], ["eagerness", "Speaks up"]])("shows %s alone, as %s and its text", (key, label) => {
    const { container } = renderView(Setup, { state: setup({ [key]: ALL[key] }) });

    expect(shown(container)).toEqual([[label, ALL[key]]]);
  });

  it("holds the whole of a very long value, as its text and as its title, for the stylesheet to cut", () => {
    const long = "the rewrite of search, shard by shard; ".repeat(260).trim(); // just over 10,000 characters
    const { container } = renderView(Setup, { state: setup({ goal: long, voice: "Plain" }) });

    const [goal, voice] = container.querySelectorAll("dd");
    expect([goal.textContent, goal.title, goal.childNodes.length]).toEqual([long, long, 1]);
    expect(voice).toHaveAttribute("title", "Plain");
  });

  it("shows why as the text it is, markup and all", () => {
    const why = `<img src=x onerror="alert(1)"> & <script>1</script> שלום`;
    const { container, getByText } = renderView(Setup, { state: setup(ALL, why) });

    expect(getByText(why)).toHaveClass("av-status", "rd-setup-said");
    expect(container.querySelector("img, script")).toBeNull();
  });

  it.each([["empty", ""], ["a number", 404], ["null", null], ["a list", ["line 3"]]])("shows the values when why is %s, which is no sentence", (_, why) => {
    const { container, queryByText } = renderView(Setup, { state: setup({ goal: ALL.goal }, why) });

    expect(shown(container)).toEqual([["Goal", ALL.goal]]);
    expect(queryByText(NO_SETUP)).toBeNull();
  });

  it.each([
    ["has no values", {}],
    ["has null for its values", { values: null }],
    ["has a sentence for its values", { values: "goal" }],
    ["sets only a key the page does not know", { values: { mood: "dry" } }],
    ["sets every key to something that is no text", { values: { goal: 7, tell: null, persona: ["x"], voice: { a: 1 }, eagerness: true } }],
  ])("says where the keys go when the setup %s", (_, held) => {
    const { container, getByText } = renderView(Setup, { state: { setup: held } });

    expect(getByText(NO_SETUP)).toHaveClass("av-status", "rd-setup-said");
    expect(container.querySelector("dl, dt, dd")).toBeNull();
  });

  it("draws the setup when it arrives after the page, and each time it arrives", () => {
    const { store, container, getByText } = renderView(Setup);
    const arrives = (held) => act(() => store.send({ type: "loaded", layout: "riddle", setup: held }));

    arrives({ values: { goal: "First" }, why: "" });
    expect(shown(container)).toEqual([["Goal", "First"]]);
    arrives({ values: { voice: "Dry", goal: "Second" }, why: "" });
    expect(shown(container)).toEqual([["Goal", "Second"], ["Voice", "Dry"]]);
    arrives({ values: { goal: "Second" }, why: "The riddle block is a list." });
    expect(getByText("The riddle block is a list.")).toBeVisible();
    expect(shown(container)).toEqual([]);
    arrives(undefined);
    expect(container.querySelector(".rd-setup-what")).toBeEmptyDOMElement();
  });

  it("carries the classes its stylesheet and the shell's place and style it by", async () => {
    const { user, container, getByRole } = renderView(Setup, { state: setup(ALL) });
    const bar = container.firstElementChild;

    expect(bar).toHaveClass("rd-setup");
    expect([...bar.children].map((half) => half.className)).toEqual(["rd-setup-what", "rd-setup-controls"]);
    expect([...bar.querySelectorAll("dl.rd-setup-values > *")].map((value) => `${value.tagName} ${value.className}`)).toEqual(Array(5).fill("DIV rd-setup-value"));
    // Who answers stands before Export, a button of the shell's look.
    expect(bar.lastElementChild.firstElementChild).toBe(getByRole("status"));
    expect(getByRole("status")).toHaveClass("av-status", "rd-setup-answers");
    expect(within(container).getAllByRole("button").map((control) => [control.textContent, control.className, control.type])).toEqual([
      ["Export", "av-button rd-setup-control", "button"],
    ]);
    await user.click(getByRole("button", { name: "Export" }));
    const menu = getByRole("menu");
    expect([menu.className, menu.parentElement.className]).toEqual(["rd-export-menu", "rd-export-place"]);
    expect(within(menu).getAllByRole("menuitem").map((item) => item.className)).toEqual(Array(4).fill("av-button rd-export-item"));
  });
});

describe("who answers, in the setup bar", () => {
  it.each([
    [true, "Answers: at the agent's next turn"], [false, "Answers: no agent has this note open"], [null, ""],
  ])("drawn while the page holds %s, says \"%s\"", (agentConnected, said) => {
    const { getByRole } = renderView(Setup, { state: { agentConnected } });

    expect(getByRole("status").textContent).toBe(said);
  });

  it("changes with a thread's news while the Export menu is open, and the menu stays", async () => {
    const { user, store, getByRole } = renderView(Setup, { state: { agentConnected: false } });
    await user.click(getByRole("button", { name: "Export" }));

    act(() => store.send({ type: "thread", agentConnected: true }));

    expect(getByRole("status").textContent).toBe("Answers: at the agent's next turn");
    expect(within(getByRole("menu")).getAllByRole("menuitem")).toHaveLength(4);
  });
});

describe("the keyboard on the setup bar's controls", () => {
  const CONTROLS = ["Export"];

  it("reaches its control with Tab", async () => {
    const { user, getByRole } = renderView(Setup, { state: setup(ALL) });

    for (const name of CONTROLS) {
      await user.tab();
      expect(getByRole("button", { name })).toHaveFocus();
    }
  });

  it.each(CONTROLS.flatMap((name) => [[name, "Enter", "{Enter}"], [name, "Space", " "]]))("keeps %s's %s from the document, and the control acts on it", async (name, _, pressed) => {
    const { user, getByRole, queryByRole } = renderView(Setup, { state: setup(ALL) });
    act(() => getByRole("button", { name }).focus());
    const heard = keysHeard();

    await user.keyboard(pressed);

    expect(heard).toEqual([]);
    // Export opened its menu.
    expect(queryByRole("menu") !== null).toBe(true);
  });

  it.each(CONTROLS)("lets any other key pressed on %s through to the document", async (name) => {
    const { user, getByRole } = renderView(Setup, { state: setup(ALL) });
    act(() => getByRole("button", { name }).focus());
    const heard = keysHeard();

    await user.keyboard("/x{ArrowLeft}");

    expect(heard).toEqual(["/", "x", "ArrowLeft"]);
  });
});

describe("editing the setup", () => {
  const DEFAULTS = { persona: "a careful engineer", voice: "plain and direct", eagerness: "when it matters" };
  const SET = { values: { goal: "Ship the search rewrite", persona: "engineer" }, editable: true, why: "", defaults: DEFAULTS };

  it("shows effective defaults and edits them", async () => {
    const after = { values: { goal: "Ship the search rewrite", persona: "skeptic" }, editable: true, why: "", defaults: DEFAULTS };
    const { user, api, store, getByRole, getByLabelText } = renderView(Setup, {
      state: { setup: SET, noteRev: "r1" },
      api: { setup: { ok: true, lines: "3", rev: "r2", setup: after } },
    });

    // The bar keeps its one control: e opens the fields.
    await user.keyboard("e");

    // A key the note leaves out shows the default in effect; one it sets shows that value.
    expect(getByLabelText("Voice")).toHaveAttribute("placeholder", "plain and direct");
    expect(getByLabelText("Speaks up")).toHaveAttribute("placeholder", "when it matters");
    const persona = getByLabelText("Persona");
    expect(persona).toHaveValue("engineer");

    await user.clear(persona);
    await user.type(persona, "skeptic");
    await user.click(getByRole("button", { name: "Save Persona" }));

    // Saved against the revision the page drew, and the answer is what the page holds after it.
    expect(api.setup).toHaveBeenCalledWith("persona", "skeptic", "r1");
    await vi.waitFor(() => expect(store.get().setup).toBe(after));
    expect(store.get().noteRev).toBe("r2");
    expect(store.get().status).toBe("Saved.");
  });

  it("says a refusal in place of the values, and keeps the text typed", async () => {
    const { user, store, getByRole, getByLabelText } = renderView(Setup, {
      state: { setup: SET, noteRev: "r1" },
      api: { setup: { ok: false, kind: "stale", said: "search.md changed since the page drew it: reload the page" } },
    });

    await user.keyboard("e");
    const voice = getByLabelText("Voice");
    await user.type(voice, "dry");
    await user.click(getByRole("button", { name: "Save Voice" }));

    await vi.waitFor(() => expect(store.get().alert).toBe("search.md changed since the page drew it: reload the page"));
    expect(voice).toHaveValue("dry");
    expect(store.get().setup).toBe(SET);
  });

  it("offers no edit for a block av cannot read", async () => {
    const { user, queryByLabelText } = renderView(Setup, { state: { setup: { values: ALL, editable: false, why: "not a mapping" } } });

    await user.keyboard("e");

    expect(queryByLabelText("Persona")).toBeNull();
  });
});

describe("how tall the setup bar is", () => {
  it("tells the page while it is drawn, so a focused control is scrolled clear of it, and no longer after", () => {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue({ height: 48 });
    const root = document.documentElement;

    const { unmount } = renderView(Setup, { region: "rd-setup" });
    expect(root.style.getPropertyValue("--rd-setup")).toBe("48px");
    expect(root.style.scrollPaddingTop).toBe("48px");

    unmount();
    expect(root.style.getPropertyValue("--rd-setup")).toBe("");
    expect(root.style.scrollPaddingTop).toBe("");
  });

  it("tells the height of the shell's header when the region stands in it", () => {
    const header = document.body.appendChild(document.createElement("header"));
    header.id = "av-bar";
    onTestFinished(() => header.remove());
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function measured() {
      return { height: this === header ? 44 : 30 };
    });

    renderView(Setup, { region: "rd-setup" });
    expect(document.documentElement.style.getPropertyValue("--rd-setup")).toBe("44px");
  });

  it("tells nothing on a page that has no region for it", () => {
    renderView(Setup);

    expect(document.documentElement.style.getPropertyValue("--rd-setup")).toBe("");
  });
});
