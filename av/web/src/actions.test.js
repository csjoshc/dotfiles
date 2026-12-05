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
});
