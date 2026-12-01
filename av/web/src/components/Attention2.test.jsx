// The attention panel drawn alone over a store state: findings of one rule fold into one row, ids
// show short and paths are cut in their middle.
import { render, within } from "@testing-library/react";

import { initialState, openDialog, reducer, snapshot } from "../state/store.js";
import { Attention } from "./Attention.jsx";

vi.mock("../api.js", () => ({ post: vi.fn() }));

const rules = { columns: ["todo", "working", "needs_you", "in_review", "done"], done_days: 7, text_cap: 10_000 };
const view = (n) => ({ uid: `r1/north-${n}`, id: `north-${n}`, short: String(n), repo: "r1", title: `Task ${n}`, column: "todo", request: null });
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

describe("Attention", () => {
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

  it("starts a fold of a few findings open, their fixes at hand", () => {
    const again = { ...stale, uid: "r1/north-1" };
    const panel = drawn([stale, again]);
    const group = panel.querySelector(".attention-group");
    expect(group.querySelector("summary").textContent).toBe("2 tasks: claimed, with no recent update");
    expect(group.open).toBe(true);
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
