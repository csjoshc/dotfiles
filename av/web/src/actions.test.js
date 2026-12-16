import { bindActions, runAction } from "./actions.js";
import * as api from "./api.js";

describe("runAction", () => {
  it("frees the slot when the post throws, so the same verb can be pressed again", async () => {
    bindActions(vi.fn());
    const task = { uid: "r/1", repo: "r", id: "1" };
    const post = vi.spyOn(api, "post")
      .mockRejectedValueOnce(new Error("the network went away"))
      .mockResolvedValueOnce({ done: true });

    await expect(runAction(task, "close")).rejects.toThrow("the network went away");
    await expect(runAction(task, "close")).resolves.toEqual({ done: true });

    expect(post).toHaveBeenCalledTimes(2);
  });

  it("drops duplicate Start presses without blocking another task", async () => {
    bindActions(vi.fn());
    const first = { uid: "r/1", repo: "r", id: "1" };
    const second = { uid: "r/2", repo: "r", id: "2" };
    const plan = { harnesses: [{ name: "claude", available: "" }], chosen: "claude", trust: {} };
    const reply = { ok: true, json: async () => ({ done: true }) };
    let answer;
    const fetch = vi.fn().mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)))
      .mockResolvedValue(reply);
    vi.stubGlobal("fetch", fetch);

    const started = runAction(first, "start", { plan: { ...plan, bead: first.id } });
    await expect(runAction(first, "start", { plan: { ...plan, bead: first.id } })).resolves.toBeUndefined();
    await expect(runAction(second, "start", { plan: { ...plan, bead: second.id } })).resolves.toEqual({ done: true });
    answer(reply);
    await expect(started).resolves.toEqual({ done: true });

    expect(fetch.mock.calls.map(([route, init]) => [route, JSON.parse(init.body)])).toEqual([
      [`${api.base}/act`, { repo: "r", bead: "1", verb: "start", harness: "claude" }],
      [`${api.base}/act`, { repo: "r", bead: "2", verb: "start", harness: "claude" }],
    ]);
  });

  it("hands a successful press its server sentence, so the press can confirm inline", async () => {
    const sent = [];
    bindActions((action) => sent.push(action));
    const task = { uid: "r/1", repo: "r", id: "1" };
    vi.spyOn(api, "post").mockResolvedValue({ done: true, said: "The agent on 1 was stopped." });

    await runAction(task, "resume");

    expect(sent.filter((action) => action.type === "settled")).toEqual([
      { type: "settled", uid: "r/1", verb: "resume", said: "The agent on 1 was stopped.", done: true, inline: false },
    ]);
  });

  it("window.open checked with fallback link", async () => {
    const sent = [];
    bindActions((action) => sent.push(action));
    const task = { uid: "r/1", repo: "r", id: "1" };
    const url = "http://localhost:9/p/abc/diff/x";
    vi.spyOn(api, "post").mockResolvedValue({ done: true, said: "Opened.", url });
    // View changes fires window.open; a blocked launch (null) must not read as success.
    window.open = vi.fn(() => null);

    await runAction(task, "diff");

    const settledDiff = sent.filter((action) => action.type === "settled" && action.verb === "diff");
    expect(settledDiff).toHaveLength(1);
    expect(settledDiff[0].done).toBe(false);
    expect(settledDiff[0].said).toContain(url);
    expect(settledDiff[0].said).toContain("blocked");
  });

  it("a launched diff window keeps the press successful", async () => {
    const sent = [];
    bindActions((action) => sent.push(action));
    const task = { uid: "r/1", repo: "r", id: "1" };
    vi.spyOn(api, "post").mockResolvedValue({ done: true, said: "Opened.", url: "http://localhost:9/p/abc/diff/x" });
    window.open = vi.fn(() => ({}));

    await runAction(task, "diff");

    const settledDiff = sent.filter((action) => action.type === "settled" && action.verb === "diff");
    expect(settledDiff).toEqual([
      { type: "settled", uid: "r/1", verb: "diff", said: "Opened.", done: true, inline: false },
    ]);
  });
});
