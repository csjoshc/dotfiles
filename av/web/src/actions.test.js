// A press is dropped while the same one is still out; the slot is freed when the post answers or
// throws, so a failed post leaves the button working rather than dead.
import { bindActions, runAction } from "./actions.js";
import * as api from "./api.js";

vi.mock("./api.js", () => ({ post: vi.fn() }));

describe("runAction", () => {
  it("frees the slot when the post throws, so the same verb can be pressed again", async () => {
    const dispatch = vi.fn();
    bindActions(dispatch);
    const task = { uid: "r/1", repo: "r", id: "1" };

    api.post.mockRejectedValueOnce(new Error("the network went away"));
    await expect(runAction(task, "close")).rejects.toThrow("the network went away");
    api.post.mockResolvedValueOnce({ done: true });
    await expect(runAction(task, "close")).resolves.toEqual({ done: true });

    expect(api.post).toHaveBeenCalledTimes(2);
  });

  it("drops a second press of the same verb while the first is out", async () => {
    bindActions(vi.fn());
    const task = { uid: "r/2", repo: "r", id: "2" };
    let answer;
    api.post.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));

    const first = runAction(task, "close");
    await expect(runAction(task, "close")).resolves.toBeUndefined();
    answer({ done: true });
    await expect(first).resolves.toEqual({ done: true });
    expect(api.post).toHaveBeenCalledTimes(1);
  });
});
