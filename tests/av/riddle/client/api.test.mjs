// The page's requests against a stand-in for the browser's fetch: where each goes, what it carries,
// and what each kind of answer becomes.
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { api } from "../../../../av/client/riddle/api.js";

const BASE = "/p/abc.def";
const UNANSWERED = { ok: false, kind: "unanswered" };

// A fetch that records what it was asked and answers `status` with `body` as text. The signal that
// cuts a request off is no part of what was asked: the tests of the time limit look at it.
function standIn(status, body) {
  const asked = [];
  const fetch = async (address, { signal, ...sent } = {}) => {
    asked.push({ address, ...sent });
    return { status, text: async () => body };
  };
  return { asked, fetch };
}

describe("the page's requests", () => {
  it("reads the thoughts with a plain GET of the page's own address", async () => {
    const { asked, fetch } = standIn(200, JSON.stringify({ ok: true, thoughts: [], rev: "" }));
    assert.deepEqual(await api(BASE, fetch).thoughts(), { ok: true, thoughts: [], rev: "" });
    assert.deepEqual(asked, [{ address: "/p/abc.def/thoughts" }]);
  });

  it("posts a turn and a press as JSON", async () => {
    const { asked, fetch } = standIn(200, JSON.stringify({ ok: true }));
    const page = api(BASE, fetch);
    await page.turn([{ id: "a".repeat(24), call: "chat", text: "hello" }]);
    await page.press(3, "resolve");
    assert.deepEqual(asked, [
      { address: "/p/abc.def/turn", method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ calls: [{ id: "a".repeat(24), call: "chat", text: "hello" }] }) },
      { address: "/p/abc.def/thought", method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: 3, act: "resolve" }) },
    ]);
  });

  it("names the refused thoughts file and starts fresh with a POST", async () => {
    const { asked, fetch } = standIn(200, JSON.stringify({ ok: true, thoughts: [], rev: "r1", backup: "a.riddle.json.20260101T000000Z.backup" }));
    const page = api(BASE, fetch);
    assert.equal(page.thoughtsFileUrl(), "/p/abc.def/thoughts-file");
    assert.deepEqual(await page.startFresh(), { ok: true, thoughts: [], rev: "r1", backup: "a.riddle.json.20260101T000000Z.backup" });
    assert.deepEqual(asked, [{ address: "/p/abc.def/start-fresh", method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }]);
  });

  it("answers a refusal as the server sent it", async () => {
    const refusal = { ok: false, kind: "stale", said: "plan.md: the thoughts changed" };
    assert.deepEqual(await api(BASE, standIn(200, JSON.stringify(refusal)).fetch).press(1, "dismiss"), refusal);
  });

  it("reads a 400's sentence as a refusal", async () => {
    assert.deepEqual(await api(BASE, standIn(400, "a request needs text\n").fetch).turn([]), { ok: false, kind: "invalid", said: "a request needs text" });
  });

  it("says no answer came for a thrown fetch, a 500, an empty 400 and a body that is no answer", async () => {
    const thrown = async () => { throw new TypeError("Failed to fetch"); };
    assert.deepEqual(await api(BASE, thrown).thoughts(), UNANSWERED);
    assert.deepEqual(await api(BASE, standIn(500, "Traceback").fetch).thoughts(), UNANSWERED);
    assert.deepEqual(await api(BASE, standIn(400, "  ").fetch).thoughts(), UNANSWERED);
    assert.deepEqual(await api(BASE, standIn(200, "[1, 2]").fetch).thoughts(), UNANSWERED);
    assert.deepEqual(await api(BASE, standIn(200, JSON.stringify({ thoughts: [] })).fetch).thoughts(), UNANSWERED);
  });

  it("says no answer came for an ok answer whose thoughts the page's store cannot take", async () => {
    const unfit = [undefined, null, "none", {}, [null], [7], ["one"], [{ id: 1 }], [{ id: 1, messages: "one" }], [{ id: 1, messages: [null] }], [{ id: 1, messages: [] }, { id: 2 }]];
    for (const thoughts of unfit) {
      const page = api(BASE, standIn(200, JSON.stringify({ ok: true, thoughts, rev: "r1" })).fetch);
      const answers = [await page.thoughts(), await page.turn([]), await page.press(1, "resolve")];
      assert.deepEqual(answers, [UNANSWERED, UNANSWERED, UNANSWERED], `thoughts: ${JSON.stringify(thoughts)}`);
    }
  });

  it("takes an ok answer whose thoughts each hold a list of messages, with whatever else it holds", async () => {
    const answer = { ok: true, layout: "riddle", thoughts: [{ id: 1, messages: [] }, { messages: [{ by: "you", text: "Why?" }, {}] }], rev: "r1", setup: null };
    const page = api(BASE, standIn(200, JSON.stringify(answer)).fetch);
    assert.deepEqual([await page.thoughts(), await page.turn([]), await page.press(1, "resolve")], [answer, answer, answer]);
  });

  it("gives every request 20 seconds, and says no answer came for one that is cut off", async (t) => {
    // The browser's clock is stood in for: the test cuts the requests off itself.
    const clock = new AbortController();
    const limit = t.mock.method(AbortSignal, "timeout", () => clock.signal);
    // A server that never answers: a request ends when its signal says so, as the browser's does.
    const fetch = (address, { signal }) => new Promise((_, reject) => signal.addEventListener("abort", () => reject(signal.reason)));
    const page = api(BASE, fetch);
    const asked = [page.thoughts(), page.turn([]), page.press(1, "resolve"), page.exported(true)];
    clock.abort(new DOMException("The operation timed out.", "TimeoutError"));

    assert.deepEqual(await Promise.all(asked), [UNANSWERED, UNANSWERED, UNANSWERED, UNANSWERED]);
    assert.deepEqual(limit.mock.calls.map((call) => call.arguments), [[20000], [20000], [20000], [20000]]);
  });

  it("asks with no time limit in a browser that has none to give", async (t) => {
    const { timeout } = AbortSignal;
    t.after(() => Object.assign(AbortSignal, { timeout }));
    AbortSignal.timeout = undefined;
    const signals = [];
    const fetch = async (address, sent = {}) => {
      signals.push("signal" in sent);
      return { status: 200, text: async () => JSON.stringify({ ok: true, thoughts: [], rev: "" }) };
    };
    assert.deepEqual(await api(BASE, fetch).thoughts(), { ok: true, thoughts: [], rev: "" });
    await api(BASE, fetch).exported(false);
    assert.deepEqual(signals, [false, false]);
  });

  it("reads an export as text, and a refused one as its sentence", async () => {
    const { asked, fetch } = standIn(200, "# Note\n");
    assert.deepEqual(await api(BASE, fetch).exported(true), { ok: true, text: "# Note\n" });
    assert.equal(asked[0].address, "/p/abc.def/export?thoughts=1");
    assert.deepEqual(await api(BASE, standIn(409, "plan.md.riddle.json is not a file av wrote").fetch).exported(false), { ok: false, kind: "invalid", said: "plan.md.riddle.json is not a file av wrote" });
    const thrown = async () => { throw new TypeError("Failed to fetch"); };
    assert.deepEqual(await api(BASE, thrown).exported(false), UNANSWERED);
    // A server error's page is no sentence of av's: a proxy's 502 or a crash's 500 is no answer.
    assert.deepEqual(await api(BASE, standIn(502, "<html><body>Bad Gateway</body></html>").fetch).exported(false), UNANSWERED);
  });

  it("names an export's and a drawing step's address under the page", () => {
    const page = api(BASE, () => {});
    assert.equal(page.exportUrl(false), "/p/abc.def/export?thoughts=0");
    assert.equal(page.exportUrl(true), "/p/abc.def/export?thoughts=1");
    assert.equal(page.drawingUrl("drawing/2/0/1.dark.svg"), "/p/abc.def/drawing/2/0/1.dark.svg");
    assert.equal(page.drawingUrl("drawing/12/3/0.light.svg"), "/p/abc.def/drawing/12/3/0.light.svg");
  });

  it("names no address for a step that is not one of the page's own drawing steps", () => {
    const page = api(BASE, () => {});
    // A browser takes `..`, `%2e%2e` and `\` as a step up, so each would leave the page's drawings
    // for any address of av's origin; the rest name no drawing step the server makes.
    for (const src of [
      "../../api/thoughts", "drawing/../../x.dark.svg", "drawing/%2e%2e/1/1.dark.svg", "drawing\\..\\..\\x",
      "/drawing/2/0/1.dark.svg", "//evil.example/1.dark.svg", "https://evil.example/drawing/2/0/1.dark.svg",
      "javascript:alert(1)", "data:image/svg+xml,<svg/>", "drawing/2/0/1.dark.svg?x=1", "drawing/2/0/1.dark.svg#x",
      "drawing/2/0/1.sepia.svg", "drawing/2/0/1.dark.svg\n", "drawing/a/0/1.dark.svg", "export?thoughts=1", "",
      undefined, null, 7, {},
    ]) {
      assert.equal(page.drawingUrl(src), undefined, JSON.stringify(src));
    }
  });
});
