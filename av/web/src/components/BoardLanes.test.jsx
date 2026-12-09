// The Board view's lanes over a long board: which epics start folded, the per-column cap, the empty
// columns' rails, the lane's one band (progress, Done's fold, the add), short ids and what a card
// waits on, and the relation bar in the slot the page keeps for it.
import { act, cleanup, fireEvent, render, within } from "@testing-library/react";
import { useReducer } from "react";

import * as api from "../api.js";
import { useKeys } from "../keys.js";
import { initialState, reducer, select, setFilter, setQuery, snapshot } from "../state/store.js";
import { RULES as rules, view as makeView } from "../test-views.js";
import { BoardView } from "./BoardView.jsx";

vi.mock("../api.js", () => ({ post: vi.fn() }));

const NOW = Date.parse("2026-11-30T12:00:00Z");
const day = (n) => new Date(NOW - n * 86_400_000).toISOString();

// A task view as the server sends it; `id` is the bead id, `epic` the lane's key.
const view = (id, over = {}) =>
  makeView(`r1/${id}`, {
    short: id.replace(/^dotfiles-/, "").replace(".", "-"),
    primary: null,
    created: day(3),
    updated: day(1),
    ...over,
  });
const done = (id, over = {}) => view(id, { state: "done", label: "Done", column: "done", closed: day(1), ...over });
const epic = (key, title) => ({ key, title, repos: ["r1"], uids: [`r1/${key}`] });
const REPO = { key: "r1", name: "dotfiles", error: "", findings: [] };

function draw(tasks, epics, { repos = [REPO], actions = [] } = {}) {
  const heads = epics.map(({ key, title }) => view(key, { title, is_epic: true }));
  const board = { version: 1, repos, tasks: [...heads, ...tasks], epics, rules };
  const start = [snapshot(board), ...actions].reduce(reducer, initialState());
  const dispatch = vi.fn();
  const foot = document.createElement("div");
  document.body.append(foot);
  // The search stand-in: any of its "|"-parted words in the title.
  const shown = (s) =>
    s.tasks.filter(
      (task) =>
        (!s.filters.repo || task.repo === s.filters.repo) &&
        (!s.query || s.query.split("|").some((word) => task.title.includes(word))),
    );
  let send;
  function Harness() {
    const [state, raw] = useReducer(reducer, start);
    send = raw;
    const wrapped = (action) => {
      dispatch(action);
      raw(action);
    };
    return <BoardView state={state} dispatch={wrapped} tasks={shown(state)} now={NOW} foot={foot} />;
  }
  const drawn = render(<Harness />);
  const redo = (...more) => {
    act(() => {
      for (const action of more) send(action);
    });
  };
  return { ...drawn, dispatch, foot, redo };
}

const lane = (key) => document.getElementById(`lane-${key}`);
const cards = (el) => el.querySelectorAll(".card");
const isOpen = (key) => document.getElementById(`lane-${key}-toggle`).getAttribute("aria-expanded") === "true";

beforeEach(() => {
  localStorage.clear();
  api.post.mockReset();
});
afterEach(() => {
  cleanup();
  document.body.replaceChildren();
});

describe("epic lanes on a long board", () => {
  const board = () => [
    // "busy" has a card at work; "idle" only waits in To do; "over" is all done.
    view("busy-1", { epic: "busy", state: "working", label: "Working", column: "working" }),
    ...Array.from({ length: 9 }, (_, n) => view(`busy-t${n}`, { epic: "busy" })),
    view("idle-1", { epic: "idle" }),
    done("idle-2", { epic: "idle" }),
    done("over-1", { epic: "over" }),
    done("over-2", { epic: "over" }),
  ];
  const epics = [epic("busy", "Busy epic"), epic("idle", "Idle epic"), epic("over", "Finished epic")];

  it("starts finished and idle epics folded to their band, which keeps name, progress and open count", () => {
    draw(board(), epics);
    expect(lane("busy").querySelector(".lane-cols").hidden).toBe(false);
    for (const key of ["idle", "over"]) expect(lane(key).querySelector(".lane-cols").hidden).toBe(true);
    const head = lane("idle").querySelector(".lane-head");
    expect(within(head).getByText("Idle epic")).toBeTruthy();
    expect(head.querySelector('[role="progressbar"]')).toBeTruthy();
    expect(head.querySelector(".lane-meta").textContent).toBe("1/2 done · 1 open");
  });

  it("opens the New task dialog seeded with the lane's repo and epic from its add button", () => {
    const { dispatch } = draw(board(), epics);
    fireEvent.click(document.getElementById("lane-busy-add"));

    expect(dispatch).toHaveBeenCalledWith({
      type: "openDialog",
      name: "new-task",
      uid: null,
      seed: { repo: "r1", parent: "busy" },
    });
    expect(api.post).not.toHaveBeenCalled();
    expect(document.querySelector(".quick-add")).toBeNull();
    expect(document.querySelector(".quick-add input")).toBeNull();
  });

  it("shows six cards a column, then Show N more and Show fewer", () => {
    draw(board(), epics);
    const todo = document.getElementById("lane-busy-col-todo");
    expect(cards(todo)).toHaveLength(6);
    fireEvent.click(within(lane("busy")).getByRole("button", { name: "Show 3 more" }));
    expect(cards(todo)).toHaveLength(9);
    fireEvent.click(within(lane("busy")).getByRole("button", { name: "Show fewer" }));
    expect(cards(todo)).toHaveLength(6);
  });

  it("expands and collapses every lane from the column-head strip, and keeps each lane's fold", () => {
    const { unmount } = draw(board(), epics);
    const strip = document.querySelector(".col-heads");
    fireEvent.click(within(strip).getByRole("button", { name: "Expand all" }));
    for (const key of ["busy", "idle", "over"]) expect(isOpen(key)).toBe(true);
    fireEvent.click(within(strip).getByRole("button", { name: "Collapse all" }));
    for (const key of ["busy", "idle", "over"]) expect(isOpen(key)).toBe(false);
    fireEvent.click(document.getElementById("lane-idle-toggle"));
    unmount();
    draw(board(), epics);
    expect(isOpen("idle")).toBe(true);
    expect(isOpen("busy")).toBe(false);
  });

  it.each(["5", '"x"', "true", "[1,2]", "{bad"])(
    "ignores non-object or malformed lane folds in localStorage (%s) without crashing",
    (raw) => {
      localStorage.setItem("av-board-lanes", raw);
      expect(() => draw(board(), epics)).not.toThrow();
      expect(isOpen("busy")).toBe(true);
      expect(isOpen("idle")).toBe(false);
    },
  );

  it("draws a column with no card as a slim labelled rail, and Done with every card folded too", () => {
    draw(board(), epics);
    const rails = [...document.querySelectorAll(".col-heads .col-head.rail")].map((head) => head.dataset.col);
    expect(rails).toEqual(["needs_you", "in_review", "done"]);
    const head = document.getElementById("col-done-head");
    expect(head.textContent).toContain("Done");
    expect(head.getAttribute("aria-description")).toBeTruthy();
    expect(document.querySelector(".board-canvas").style.getPropertyValue("--lane-cols")).toBe(
      "minmax(var(--col-min), var(--col-max)) minmax(var(--col-min), var(--col-max)) 2.5rem 2.5rem 2.5rem",
    );
  });

  it("holds Done's fold and the add in the band; neither on a lane that has no use for it", () => {
    const { dispatch } = draw(board(), epics);
    fireEvent.click(document.getElementById("lane-idle-toggle"));
    const idle = lane("idle").querySelector(".lane-head");
    expect(within(idle).getByRole("button", { name: "Show" }).closest(".lane-done").textContent).toBe("1 done · Show");
    const busy = lane("busy").querySelector(".lane-head");
    expect(busy.querySelector(".lane-done")).toBeNull();
    expect(within(busy).getByRole("button", { name: "+ Add task" })).toBeTruthy();
    fireEvent.click(within(busy).getByRole("button", { name: "+ Add task" }));
    expect(dispatch).toHaveBeenCalledWith({
      type: "openDialog",
      name: "new-task",
      uid: null,
      seed: { repo: "r1", parent: "busy" },
    });
    expect(within(busy).queryByRole("textbox")).toBeNull();
    expect(document.querySelector(".quick-add")).toBeNull();
    expect(document.querySelector(".quick-add input")).toBeNull();
    expect(document.querySelector(".lane-cols .quick-add")).toBeNull();
    fireEvent.click(document.getElementById("lane-over-toggle"));
    expect(within(lane("over")).queryByRole("button", { name: "+ Add task" })).toBeNull();
    // One repo shown: the band does not name it.
    expect(document.body.textContent).not.toContain("· dotfiles");
  });

  it("draws an open lane with no card to show as its band alone", () => {
    draw(board(), epics);
    fireEvent.click(document.getElementById("lane-over-toggle"));
    expect(isOpen("over")).toBe(true);
    expect(lane("over").querySelector(".lane-cols").hidden).toBe(true);
  });

  it("shows the column state key and captions older done work in a grouped lane", () => {
    // Both closed outside the rules' Done window: the lane's Done holds them as older work.
    draw(
      [
        view("idle-0", { epic: "idle" }),
        done("idle-1", { epic: "idle", closed: day(10) }),
        done("idle-2", { epic: "idle", closed: day(9) }),
      ],
      [epic("idle", "Idle epic")],
    );
    expect(document.getElementById("col-todo-head").querySelector(".col-states").textContent).toBe(
      "Ready · Waiting · Held",
    );
    fireEvent.click(document.getElementById("lane-idle-toggle"));
    fireEvent.click(within(lane("idle").querySelector(".lane-head")).getByRole("button", { name: "Show" }));
    expect(lane("idle").querySelector(".lane-done").textContent).toContain("2 older in the List");
  });

  it("unfolding a lane's Done draws its cards and the Done column leaves its rail", () => {
    draw(board(), epics);
    fireEvent.click(document.getElementById("lane-idle-toggle"));
    fireEvent.click(within(lane("idle").querySelector(".lane-head")).getByRole("button", { name: "Show" }));
    expect(cards(document.getElementById("lane-idle-col-done"))).toHaveLength(1);
    expect(document.getElementById("col-done-head").classList.contains("rail")).toBe(false);
  });

  it("under a search opens every lane that holds a match, idle ones too, and folds them again after", () => {
    const { redo } = draw(board(), epics);
    // "busy" is busy only through its Working card, which this search leaves out; "idle" starts folded.
    redo(setQuery("busy-t1|idle-1"));
    const shownCards = [...document.querySelectorAll(".lane-cols:not([hidden]) .card")].map((el) => el.id);
    expect(shownCards).toEqual(["card-busy-t1", "card-idle-1"]);
    expect(isOpen("busy") && isOpen("idle")).toBe(true);
    redo(setQuery(""));
    expect(isOpen("busy")).toBe(true);
    expect(isOpen("idle")).toBe(false);
  });

  it("keeps a lane's default fold from its whole set of tasks, not the ones the repo filter leaves", () => {
    // busy's Working card is in another repo than the one the page shows.
    const tasks = board().map((task) => (task.uid === "r1/busy-1" ? { ...task, uid: "r2/busy-1", repo: "r2" } : task));
    const r2 = { key: "r2", name: "south", error: "", findings: [] };
    draw(tasks, epics, { repos: [REPO, r2], actions: [setFilter("repo", "r1")] });
    expect(isOpen("busy")).toBe(true);
  });

  it("says the loose lane's open and done counts as the epic bands do", () => {
    draw([view("loose-1"), done("loose-2"), done("loose-3"), view("e-1", { epic: "e", state: "working", column: "working" })], [epic("e", "Epic")]);
    expect(lane("none").querySelector(".lane-meta").textContent).toBe("1 open · 2 done");
  });

  it("under a search hides the lanes with no card that matches, the loose lane too", () => {
    const { redo } = draw(board(), epics);
    expect(lane("none")).toBeTruthy();
    redo(setQuery("idle-1"));
    expect([...document.querySelectorAll(".lane")].map((el) => el.id)).toEqual(["lane-idle"]);
  });
});

describe("a card's id and what it waits on", () => {
  const twins = [
    view("dotfiles-839.7", { title: "P-4: The owner makes a call" }),
    view("dotfiles-839.4", { title: "P-4: The owner makes a call" }),
    view("dotfiles-839.3", { title: "Blocker A" }),
    view("dotfiles-839.2", { title: "Blocker B" }),
    view("dotfiles-839.6", {
      state: "waiting",
      label: "Waiting on 839.3 +1",
      needs: ["r1/dotfiles-839.3", "r1/dotfiles-839.2", "r1/dotfiles-839.1"],
    }),
    done("dotfiles-839.1", { title: "Closed blocker" }),
  ];

  it("shows the short id whole with one repo, so two cards of one title differ", () => {
    draw(twins, []);
    const ids = [...document.querySelectorAll(".card-id")].map((el) => el.textContent);
    expect(ids).toContain("839.7");
    expect(ids).toContain("839.4");
    const id = document.querySelector("#card-839-7 .card-id");
    expect(id.title).toBe("dotfiles-839.7");
  });

  it("shows the full id when several repos are shown", () => {
    draw(twins, [], { repos: [REPO, { key: "r2", name: "south", error: "", findings: [] }] });
    expect(document.querySelector("#card-839-7 .card-id").textContent).toBe("dotfiles-839.7");
  });

  it("drops a hyphenated repo prefix using the server's short id", () => {
    draw([view("web-app-a3f2", { short: "a3f2" })], []);
    expect(document.querySelector("#card-a3f2 .card-id").textContent).toBe("a3f2");
  });

  it("keys stopped card chips off substate rather than label wording", () => {
    draw(
      [
        view("dotfiles-1", { state: "stopped", substate: "behind", label: "Custom wording", column: "needs_you" }),
        view("dotfiles-2", { state: "stopped", substate: "handed", label: "Other wording", column: "working" }),
        view("dotfiles-3", { state: "stopped", substate: "", label: "Stopped, behind main", column: "needs_you" }),
      ],
      [],
    );
    expect(document.querySelector("#card-1 .card-sub").textContent).toBe("Behind main");
    expect(document.querySelector("#card-2 .card-sub").textContent).toBe("In a terminal");
    expect(document.querySelector("#card-3 .card-sub").textContent).toBe("Stopped");
  });

  it("puts ready cards first and names the first open blocker by its short id, with how many more", () => {
    draw(twins, []);
    const todo = document.querySelector('[id$="col-todo"]');
    expect([...cards(todo)].at(-1).id).toBe("card-839-6");
    expect(document.querySelector("#card-839-6 .card-sub").textContent).toBe("Waiting on 839.3 +1");
  });

  it("says the state once in the summary and names each open blocker by short id and title", async () => {
    draw(twins.map((task) => (task.state === "waiting" ? { ...task, line: task.label } : task)), []);
    await act(async () => fireEvent.focus(document.getElementById("card-839-6")));
    const summary = document.getElementById("summary-839-6");
    expect(summary.textContent.match(/Waiting on/g)).toHaveLength(1);
    const rows = [...summary.querySelectorAll(".summary-blocker")].map((row) => row.textContent);
    expect(rows).toEqual(["839.3Blocker A", "839.2Blocker B"]);
  });
});

describe("a key that steps onto a card the lanes do not draw", () => {
  const busy = (n) => [
    view("busy-1", { epic: "busy", state: "working", label: "Working", column: "working" }),
    ...Array.from({ length: n }, (_, i) => view(`busy-t${i}`, { epic: "busy" })),
  ];
  const epics = [epic("busy", "Busy epic"), epic("idle", "Idle epic")];

  // The board as App holds it: its own reducer, and the page's keys over it.
  function Keyed({ tasks }) {
    const heads = epics.map(({ key, title }) => view(key, { title, is_epic: true }));
    const board = { version: 1, repos: [REPO], tasks: [...heads, ...tasks], epics, rules };
    const [state, dispatch] = useReducer(reducer, undefined, () => reducer(initialState(), snapshot(board)));
    const shown = { state, dispatch, tasks: state.tasks, facets: {}, now: NOW };
    useKeys(shown);
    return <BoardView {...shown} />;
  }
  // The cards a scroll could bring into sight: a browser does not scroll to one under a hidden lane.
  let scrolled;
  beforeEach(() => {
    scrolled = [];
    vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(function () {
      if (!this.closest("[hidden]")) scrolled.push(this.id);
    });
  });
  afterEach(() => vi.restoreAllMocks());
  const press = (key, times = 1) => {
    for (let i = 0; i < times; i++) act(() => fireEvent.keyDown(document.body, { key }));
  };

  it("scrolls the card past the cap into sight", () => {
    render(<Keyed tasks={busy(8)} />);
    press("j", 7);
    expect(scrolled.at(-1)).toBe("card-busy-t6");
  });

  it("scrolls a card of a folded lane into sight once the lane opens", () => {
    render(<Keyed tasks={[...busy(1), view("idle-1", { epic: "idle" })]} />);
    press("j", 3);
    expect(isOpen("idle")).toBe(true);
    expect(scrolled.at(-1)).toBe("card-idle-1");
  });

  it("opens the lane again when the step stays in a lane the owner folded", () => {
    const { redo } = draw(busy(2), epics, { actions: [select("r1/busy-t0")] });
    fireEvent.click(document.getElementById("lane-busy-toggle"));
    expect(isOpen("busy")).toBe(false);
    redo(select("r1/busy-t1"));
    expect(isOpen("busy")).toBe(true);
  });
});

describe("the relation bar", () => {
  it("is drawn in the page's foot slot, not over the lanes", () => {
    const tasks = [view("a", { needs: ["r1/b"] }), view("b", { dependents: ["r1/a"] })];
    const { foot } = draw(tasks, [], { actions: [select("r1/a")] });
    expect(foot.querySelector("#selection-bar")).toBeTruthy();
    expect(document.querySelector(".board-canvas #selection-bar")).toBeNull();
  });
});
