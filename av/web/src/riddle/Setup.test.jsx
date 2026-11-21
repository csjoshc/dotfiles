// The setup bar of a riddle note's page, drawn alone: what the note's riddle block sets, who answers,
// Export and Theme. The help's own button and dialog are Help.jsx's. More of Export, its menu by the
// keyboard and every way a copy ends, is in Setup2.test.jsx.
import { act, within } from "@testing-library/react";

import { Setup } from "./Setup.jsx";
import { BASE, renderView } from "./testing.jsx";

// A setup as the server sends one: the values the block sets, and why it could not be read.
const setup = (values = {}, why = "") => ({ setup: { values, editable: true, why } });
const ALL = { goal: "Ship the search rewrite", tell: "Be blunt", persona: "A staff engineer", voice: "Plain", eagerness: "eager" };
const NO_SETUP = "No setup. Add keys under riddle: in the note's front matter.";
const root = document.documentElement;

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

// The shell's own theme button, as the shell's panel holds it: a press of it turns the root's theme.
function shellButton() {
  const shell = document.body.appendChild(document.createElement("button"));
  shell.id = "av-theme";
  shell.addEventListener("click", () => {
    root.dataset.avTheme = root.dataset.avTheme === "dark" ? "light" : "dark";
  });
  return shell;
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

  it("presses the shell's own theme button, and does nothing on a page without one", async () => {
    const { user, getByRole } = renderView(Setup, { state: setup(ALL) });
    const theme = getByRole("button", { name: "Switch theme" });
    await user.click(theme);

    const shell = document.body.appendChild(document.createElement("button"));
    shell.id = "av-theme";
    const pressed = vi.fn();
    shell.addEventListener("click", pressed);
    await user.click(theme);

    expect(pressed).toHaveBeenCalledTimes(1);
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
    // Who answers stands before the three controls, each a button of the shell's look.
    expect(bar.lastElementChild.firstElementChild).toBe(getByRole("status"));
    expect(getByRole("status")).toHaveClass("av-status", "rd-setup-answers");
    expect(within(container).getAllByRole("button").map((control) => [control.textContent, control.className, control.type])).toEqual([
      ["Export", "av-button rd-setup-control", "button"], ["Theme", "av-button rd-setup-control", "button"], ["?", "av-button rd-setup-control", "button"],
    ]);
    await user.click(getByRole("button", { name: "Export" }));
    const menu = getByRole("menu");
    expect([menu.className, menu.parentElement.className]).toEqual(["rd-export-menu", "rd-export-place"]);
    expect(within(menu).getAllByRole("menuitem").map((item) => item.className)).toEqual(Array(4).fill("rd-export-item"));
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

describe("Theme, in the setup bar", () => {
  it.each([
    ["light", "Switch to the dark theme"], ["dark", "Switch to the light theme"],
    // With no choice on the root, or one the page does not know, a press may go either way.
    [null, "Switch theme"], ["", "Switch theme"], ["sepia", "Switch theme"],
  ])("on a root whose theme is %j, is named %s", (theme, name) => {
    if (theme !== null) root.dataset.avTheme = theme;
    const { getByRole } = renderView(Setup);

    expect(getByRole("button", { name }).textContent).toBe("Theme");
  });

  it("is named anew each time the root's theme changes", async () => {
    const { getByRole, findByRole } = renderView(Setup);
    const theme = getByRole("button", { name: "Switch theme" });

    root.dataset.avTheme = "dark";
    expect(await findByRole("button", { name: "Switch to the light theme" })).toBe(theme);
    root.dataset.avTheme = "light";
    expect(await findByRole("button", { name: "Switch to the dark theme" })).toBe(theme);
    root.removeAttribute("data-av-theme");
    expect(await findByRole("button", { name: "Switch theme" })).toBe(theme);
  });

  it.each([
    ["a press", (user, theme) => user.click(theme)],
    ["Enter", (user) => user.keyboard("{Enter}")],
    ["Space", (user) => user.keyboard(" ")],
  ])("at %s presses the shell's button once, and is named by the theme the shell set", async (_, press) => {
    const pressed = vi.fn();
    shellButton().addEventListener("click", pressed);
    const { user, store, getByRole, findByRole } = renderView(Setup);
    const before = store.get();
    const theme = getByRole("button", { name: "Switch theme" });
    act(() => theme.focus());

    await press(user, theme);
    expect(await findByRole("button", { name: "Switch to the light theme" })).toBe(theme);
    await press(user, theme);
    expect(await findByRole("button", { name: "Switch to the dark theme" })).toBe(theme);

    expect(pressed).toHaveBeenCalledTimes(2);
    // The theme is the shell's alone: the page's store holds nothing of it, and the keyboard stays.
    expect(store.get()).toBe(before);
    expect(theme).toHaveFocus();
  });

  it("on a page without the shell's button fails at nothing and changes nothing: no theme is set, nothing is said", async () => {
    const { user, store, getByRole } = renderView(Setup, { state: setup(ALL) });
    const before = store.get();
    // A press whose handler throws fails no test by itself: the window is told, as a browser's console is.
    const thrown = [];
    const hear = ({ error }) => thrown.push(error);
    window.addEventListener("error", hear);
    onTestFinished(() => window.removeEventListener("error", hear));

    await user.click(getByRole("button", { name: "Switch theme" }));
    await user.keyboard("{Enter} ");

    expect(thrown).toEqual([]);
    expect([root.hasAttribute("data-av-theme"), store.get() === before]).toEqual([false, true]);
    expect(getByRole("button", { name: "Switch theme" })).toHaveFocus();
  });
});

describe("the keyboard on the setup bar's controls", () => {
  const CONTROLS = ["Export", "Switch theme", "How to use this page"];

  it("reaches the three controls with Tab, in their order", async () => {
    const { user, getByRole } = renderView(Setup, { state: setup(ALL) });

    for (const name of CONTROLS) {
      await user.tab();
      expect(getByRole("button", { name })).toHaveFocus();
    }
  });

  it.each(CONTROLS.flatMap((name) => [[name, "Enter", "{Enter}"], [name, "Space", " "]]))("keeps %s's %s from the document, and the control acts on it", async (name, _, pressed) => {
    const shell = vi.fn();
    shellButton().addEventListener("click", shell);
    const { user, getByRole, queryByRole } = renderView(Setup, { state: setup(ALL) });
    act(() => getByRole("button", { name }).focus());
    const heard = keysHeard();

    await user.keyboard(pressed);

    expect(heard).toEqual([]);
    // Export opened its menu, Theme pressed the shell's button, the help opened its dialog: one each.
    expect([queryByRole("menu") !== null, shell.mock.calls.length === 1, queryByRole("dialog") !== null]).toEqual(CONTROLS.map((control) => control === name));
  });

  it.each(CONTROLS)("lets any other key pressed on %s through to the document", async (name) => {
    const { user, getByRole } = renderView(Setup, { state: setup(ALL) });
    act(() => getByRole("button", { name }).focus());
    const heard = keysHeard();

    await user.keyboard("/x{ArrowLeft}");

    expect(heard).toEqual(["/", "x", "ArrowLeft"]);
  });
});

describe("how tall the setup bar is", () => {
  it("tells the page while it is drawn, so text starts under it and a focused control is scrolled clear, and no longer after", () => {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue({ height: 48 });
    const root = document.documentElement;

    const { unmount } = renderView(Setup, { region: "rd-setup" });
    expect(root.style.getPropertyValue("--rd-setup")).toBe("48px");
    expect(root.style.scrollPaddingTop).toBe("48px");

    unmount();
    expect(root.style.getPropertyValue("--rd-setup")).toBe("");
    expect(root.style.scrollPaddingTop).toBe("");
  });

  it("tells nothing on a page that has no region for it", () => {
    renderView(Setup);

    expect(document.documentElement.style.getPropertyValue("--rd-setup")).toBe("");
  });
});
