// The board's HTTP calls: reads and posts time out so a hung server never traps a view on
// "Loading…", and honor a caller's own AbortSignal when given.
import { TIMEOUT_MS, board, build, post, task } from "./api.js";

describe("api transport timeouts and caller signals", () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("passes an AbortSignal to fetch on board, task, build and post", async () => {
    const signals = [];
    globalThis.fetch = vi.fn(async (_url, init) => {
      signals.push(init?.signal);
      return { ok: true, json: async () => ({ done: true }), text: async () => "stamp" };
    });

    await board();
    await task({ repo: "r1", id: "b1" });
    await build();
    await post("/act", { task: { repo: "r1", id: "b1" }, verb: "start" });

    expect(TIMEOUT_MS).toBeGreaterThan(0);
    expect(signals).toHaveLength(4);
    for (const signal of signals) expect(signal).toBeInstanceOf(AbortSignal);
  });

  it("aborts a read when the caller's signal aborts", async () => {
    const controller = new AbortController();
    globalThis.fetch = vi.fn(
      (_url, { signal }) =>
        new Promise((_resolve, reject) => {
          signal.addEventListener("abort", () => reject(signal.reason ?? new Error("aborted")));
        }),
    );

    const pending = board({ signal: controller.signal });
    controller.abort(new Error("cancelled"));
    await expect(pending).rejects.toThrow("cancelled");
  });

  it("returns the server's refusal body when a post is refused", async () => {
    globalThis.fetch = vi.fn(async () => ({
      ok: false,
      status: 403,
      text: async () => JSON.stringify({ done: false, said: "not allowed here" }),
    }));

    await expect(post("/act", { verb: "start" })).resolves.toEqual({ done: false, said: "not allowed here" });
  });

  it("returns the refusal shape when a post is aborted or times out", async () => {
    const controller = new AbortController();
    globalThis.fetch = vi.fn(
      (_url, { signal }) =>
        new Promise((_resolve, reject) => {
          signal.addEventListener("abort", () => reject(signal.reason ?? new Error("aborted")));
        }),
    );

    const pending = post("/create", { repo: "r1", title: "Hi" }, { signal: controller.signal });
    controller.abort(new Error("timed out"));
    await expect(pending).resolves.toEqual({ done: false, said: "The server did not answer" });
  });
});
