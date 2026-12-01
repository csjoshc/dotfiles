// The attention panel drawn over the real store, beside the toasts, with the server stood in for:
// what a fix's press posts, and where its refusal is told.
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useReducer } from "react";

import * as api from "../api.js";
import { bindActions } from "../actions.js";
import { initialState, openDialog, reducer, snapshot } from "../state/store.js";
import { Attention } from "./Attention.jsx";
import { Toasts } from "./Toasts.jsx";

vi.mock("../api.js", () => ({ post: vi.fn() }));

const SAID = "The lease is held by another session";
const finding = { uid: "r1/a", rule: "stale_lease", verb: "release", what: "A lease outlived its agent", command: "bd release a" };
const board = {
  version: 1,
  repos: [{ key: "r1", name: "dotfiles", error: "", findings: [finding] }],
  tasks: [{ uid: "r1/a", repo: "r1", id: "a", short: "a", title: "Task a", column: "todo", request: null }],
  epics: [],
};

// The page's part of it: the tool that opens the panel, the panel while open, and the toasts.
function Page() {
  const [state, dispatch] = useReducer(reducer, undefined, () => reducer(initialState(), snapshot(board)));
  bindActions(dispatch);
  return (
    <>
      <button type="button" id="header-attention" onClick={() => dispatch(openDialog("attention"))}>
        Attention
      </button>
      {state.dialog?.name === "attention" && <Attention state={state} dispatch={dispatch} />}
      <Toasts state={state} dispatch={dispatch} />
    </>
  );
}

// A post the test answers when it chooses.
function held() {
  let answer;
  api.post.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
  return (said) => act(async () => answer({ done: false, said }));
}

const fix = () => screen.findByRole("button", { name: /^Release|^Releasing/ });
const closePanel = (user) => user.click(screen.getByRole("button", { name: "Close the attention panel" }));
const openPanel = (user) => user.click(screen.getByRole("button", { name: "Attention" }));

describe("Attention", () => {
  beforeEach(() => api.post.mockReset());

  it("posts a fix once while its press is out, the panel closed and opened again between", async () => {
    const answer = held();
    const user = userEvent.setup();
    render(<Page />);
    await openPanel(user);
    await user.click(await fix());
    await closePanel(user);
    await openPanel(user);
    expect(await fix()).toHaveTextContent("Releasing…");
    await user.click(await fix());
    expect(api.post).toHaveBeenCalledTimes(1);
    await answer(SAID);
  });

  it("tells a refusal answered while the panel was closed in the row once it opens", async () => {
    const answer = held();
    const user = userEvent.setup();
    render(<Page />);
    await openPanel(user);
    await user.click(await fix());
    await closePanel(user);
    await answer(SAID);
    await openPanel(user);
    const panel = await screen.findByRole("dialog", { name: "Needs attention" });
    expect(within(panel).getByRole("alert")).toHaveTextContent(SAID);
  });

  it("tells a refused fix once, in its row, and raises no toast", async () => {
    const answer = held();
    const user = userEvent.setup();
    render(<Page />);
    await openPanel(user);
    await user.click(await fix());
    await answer(SAID);
    expect(screen.getAllByText(SAID)).toHaveLength(1);
    expect(screen.getByText(SAID).closest(".attention-row")).not.toBeNull();
    expect(document.querySelectorAll("#toasts .toast")).toHaveLength(0);
  });
});
