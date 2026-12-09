// The attention panel drawn over the real store, beside the toasts, with the server stood in for:
// what a fix's press posts, and where its refusal is told. Then drawn alone over a store state:
// findings of one rule fold into one row, ids show short and paths are cut in their middle.
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect, useReducer } from "react";

import * as api from "../api.js";
import { bindActions } from "../actions.js";
import { initialState, openDialog, reducer, repo, snapshot } from "../state/store.js";
import { RULES as rules, view as makeView } from "../test-views.js";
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

  it("keys busy state, refusals and in-flight guards per finding row when two findings share a task and verb", async () => {
    const f1 = { uid: "r1/a", rule: "stale-claim", verb: "release", what: "Stale claim.", command: "bd release a" };
    const f2 = { uid: "r1/a", rule: "orphan-lease", verb: "release", what: "Orphan lease.", command: "bd release a" };
    const two = { ...board, repos: [{ key: "r1", name: "dotfiles", error: "", findings: [f1, f2] }] };
    function TwoPage() {
      const [state, dispatch] = useReducer(reducer, undefined, () => reducer(initialState(), snapshot(two)));
      bindActions(dispatch);
      return <Attention state={state} dispatch={dispatch} />;
    }
    const answer1 = held();
    const answer2 = held();
    const user = userEvent.setup();
    render(<TwoPage />);

    const fix1 = document.getElementById("attention-a-stale-claim-fix");
    const fix2 = document.getElementById("attention-a-orphan-lease-fix");
    await user.click(fix1);
    expect(fix1).toHaveTextContent("Releasing…");
    expect(fix2).toHaveTextContent("Release");

    // Pressing the second row is NOT blocked by the first row's in-flight guard.
    await user.click(fix2);
    expect(api.post).toHaveBeenCalledTimes(2);
    expect(fix2).toHaveTextContent("Releasing…");

    // Refusing the first row shows its refusal only in the first row.
    await answer1("First refused");
    expect(fix1.closest(".attention-row")).toHaveTextContent("First refused");
    expect(fix2.closest(".attention-row")).not.toHaveTextContent("First refused");
    await answer2("Second refused");
    expect(fix2.closest(".attention-row")).toHaveTextContent("Second refused");
  });
});

// A page with the real store and a press that drops every finding, for what the panel does when
// its last row leaves: it stays open, empty, and focus stays where it was.
function Live({ board: shown = board }) {
  const [state, dispatch] = useReducer(reducer, undefined, () => reducer(initialState(), snapshot(shown)));
  bindActions(dispatch);
  // A server event, not a press: it reaches the store without touching focus or dismissing the panel.
  useEffect(() => {
    window.dropFindings = () => dispatch(repo({ repo: { key: "r1", name: "dotfiles", error: "", findings: [] } }));
    return () => delete window.dropFindings;
  }, []);
  return (
    <>
      <button type="button" id="header-attention" onClick={() => dispatch(openDialog("attention"))}>
        Attention
      </button>
      {state.dialog?.name === "attention" && <Attention state={state} dispatch={dispatch} />}
    </>
  );
}

const view = (n) => makeView(`r1/north-${n}`, { title: `Task ${n}` });
const missing = (n) => ({
  uid: `r1/north-${n}`,
  rule: "missing-ticket",
  what: `Its ticket, .agent-local/tickets/board-ux-2/R-${n}-a-very-long-ticket-name.md, names no file in the project.`,
  command: "",
  verb: "",
});
const stale = { uid: "r1/north-9", rule: "stale-claim", what: "Claimed, with no update for 3 days.", command: "bd reclaim --id north-9", verb: "reclaim" };

function drawn(findings) {
  const tasks = [1, 2, 3, 4, 9].map(view);
  const board = { version: 1, repos: [{ key: "r1", name: "north", error: "", findings }], tasks, epics: [], rules };
  const state = [snapshot(board), openDialog("attention")].reduce(reducer, initialState());
  render(<Attention state={state} dispatch={vi.fn()} />);
  return document.getElementById("attention-panel");
}

describe("Attention folds", () => {
  it("folds the findings of one rule into one row that lists their tasks", () => {
    const panel = drawn([missing(1), missing(2), missing(3), missing(4), stale]);
    const groups = panel.querySelectorAll(".attention-group");
    expect(groups).toHaveLength(1);
    const [group] = groups;
    expect(group.dataset.rule).toBe("missing-ticket");
    expect(group.open).toBe(false);
    expect(group.querySelector("summary").textContent).toBe("4 tasks: ticket names no file in the project — Needs a decision");
    expect(within(group).getAllByRole("listitem")).toHaveLength(4);
    // A rule with one finding keeps its own row, its fix at hand.
    expect(panel.querySelector('.attention-row[data-rule="stale-claim"]').closest(".attention-group")).toBeNull();
    expect(document.getElementById("attention-9-stale-claim-fix")).not.toBeNull();
  });

  it("starts a fold of many findings open while any has a command, its fixes at hand", () => {
    const panel = drawn([1, 2, 3, 4].map((n) => ({ ...stale, uid: `r1/north-${n}`, command: `bd reclaim --id north-${n}` })));
    const group = panel.querySelector(".attention-group");
    expect(group.open).toBe(true);
    for (const n of [1, 2, 3, 4]) expect(document.getElementById(`attention-${n}-stale-claim-fix`)).not.toBeNull();
  });

  it("says Needs a decision in a row of a fold where other rows have a command", () => {
    // A merged finding has no command while another task still holds the bead open.
    const merged = (n, command) => ({ uid: `r1/north-${n}`, rule: "merged", what: "Merged.", command, verb: command ? "finish" : "" });
    const panel = drawn([merged(1, "bd close north-1"), merged(2, "")]);
    const group = panel.querySelector(".attention-group");
    expect(group.querySelector("summary").textContent).not.toContain("Needs a decision");
    // The rows' own "Needs a decision." hides only in a fold that is all decisions.
    expect(group.dataset.decides).toBeUndefined();
    expect(group.querySelectorAll(".attention-decision")).toHaveLength(1);
    drawn([missing(1), missing(2)]); // a second panel, after the first in the page
    const decided = document.querySelectorAll(".attention-group")[1];
    expect(decided.dataset.decides).toBe("");
  });

  it("starts a fold of a few findings open, their fixes at hand", () => {
    const again = { ...stale, uid: "r1/north-1" };
    const panel = drawn([stale, again]);
    const group = panel.querySelector(".attention-group");
    expect(group.querySelector("summary").textContent).toBe("2 tasks: claimed, with no recent update");
    expect(group.open).toBe(true);
  });

  it("folds reattach findings as fixes, not decisions", () => {
    // Their press is Resume, from the rule, though the server gives no command: the fold starts open.
    const failed = (n) => ({ uid: `r1/north-${n}`, rule: "reattach-failed", what: "Its agent could not be reattached: x.", command: "", verb: "" });
    const panel = drawn([failed(1), failed(2)]);
    const group = panel.querySelector(".attention-group");
    expect(group.dataset.decides).toBeUndefined();
    expect(group.open).toBe(true);
    expect(group.querySelector("summary").textContent).not.toContain("Needs a decision");
  });

  it("reattach failure finding with reason", () => {    // The server keeps why a handover could not continue the agent; the row says it and offers the
    // one press that continues the task again, instead of calling it a decision.
    const failed = {
      uid: "r1/north-1",
      rule: "reattach-failed",
      what: "Its agent could not be reattached: the model refused.",
      command: "",
      verb: "",
    };
    const panel = drawn([failed]);
    expect(within(panel).getByText(/could not be reattached: the model refused\./)).toBeInTheDocument();
    expect(within(panel).getByRole("button", { name: "Resume" })).toBeInTheDocument();
    expect(within(panel).queryByText("Needs a decision.")).toBeNull();
  });

  it("shows a task by its short id and a path cut in its middle, whole in the tip", () => {
    const panel = drawn([missing(1), missing(2)]);
    const row = panel.querySelector('.attention-group .attention-row');
    expect(row.querySelector(".attention-id").textContent).toBe("1");
    const path = row.querySelector(".attention-path");
    expect(path.title).toBe(".agent-local/tickets/board-ux-2/R-1-a-very-long-ticket-name.md");
    expect(path.querySelector(".attention-path-tail").textContent).toBe("R-1-a-very-long-ticket-name.md");
    // The sentence reads whole: the text is the server's, only its path is drawn to fit.
    expect(row.querySelector(".attention-what").textContent).toBe(missing(1).what);
  });
});

describe("Attention stays open", () => {
  beforeEach(() => api.post.mockReset());

  it("keeps the panel open and empty, without moving focus, when the last finding leaves", async () => {
    const user = userEvent.setup();
    render(<Live />);
    await user.click(screen.getByRole("button", { name: "Attention" }));
    const close = screen.getByRole("button", { name: "Close the attention panel" });
    close.focus();

    act(() => window.dropFindings());

    expect(screen.getByRole("dialog", { name: "Needs attention" })).not.toBeNull();
    expect(screen.getByText("The trackers report nothing to fix.")).not.toBeNull();
    expect(document.activeElement).toBe(close);
    expect(document.activeElement.id).not.toBe("header-new-task");
  });

  it("irreversible fixes confirmed", async () => {
    const closing = {
      uid: "r1/a",
      rule: "parent-done",
      verb: "close",
      what: "All children closed and the task is not.",
      command: "bd close a --reason done",
    };
    const one = { ...board, repos: [{ key: "r1", name: "dotfiles", error: "", findings: [closing] }] };
    const user = userEvent.setup();
    render(<Live board={one} />);
    await user.click(screen.getByRole("button", { name: "Attention" }));

    await user.click(screen.getByRole("button", { name: "Finish" }));
    expect(api.post).not.toHaveBeenCalled();
    expect(screen.getByText("Finishing closes the task.")).not.toBeNull();

    // Keeping it open runs nothing and puts the fix back.
    await user.click(screen.getByRole("button", { name: "Keep" }));
    expect(api.post).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Finish" }));
    await user.click(screen.getByRole("button", { name: "Confirm finish" }));
    expect(api.post).toHaveBeenCalledTimes(1);
  });
});
