// The setup bar of a riddle note's page, drawn alone: what the note's riddle block sets, who answers,
// Export and Theme. The help's own button and dialog are Help.jsx's.
import { act } from "@testing-library/react";

import { Setup } from "./Setup.jsx";
import { BASE, renderView } from "./testing.jsx";

// A setup as the server sends one: the values the block sets, and why it could not be read.
const setup = (values = {}, why = "") => ({ setup: { values, editable: true, why } });
const ALL = { goal: "Ship the search rewrite", tell: "Be blunt", persona: "A staff engineer", voice: "Plain", eagerness: "eager" };
const NO_SETUP = "No setup. Add keys under riddle: in the note's front matter.";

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
