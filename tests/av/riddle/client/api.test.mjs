// The page's requests against a stand-in for the browser's fetch: where each goes, what it carries,
// and what each kind of answer becomes.
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { api } from "../../../../av/client/riddle/api.js";

const BASE = "/p/abc.def";

// A fetch that records what it was asked and answers `status` with `body` as text.
function standIn(status, body) {
  const asked = [];
  const fetch = async (address, sent = {}) => {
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

  it("answers a refusal as the server sent it", async () => {
    const refusal = { ok: false, kind: "stale", said: "plan.md: the thoughts changed" };
    assert.deepEqual(await api(BASE, standIn(200, JSON.stringify(refusal)).fetch).press(1, "dismiss"), refusal);
  });

  it("reads a 400's sentence as a refusal", async () => {
    assert.deepEqual(await api(BASE, standIn(400, "a request needs text\n").fetch).turn([]), { ok: false, kind: "invalid", said: "a request needs text" });
  });

  it("says no answer came for a thrown fetch, a 500, an empty 400 and a body that is no answer", async () => {
    const unanswered = { ok: false, kind: "unanswered" };
    const thrown = async () => { throw new TypeError("Failed to fetch"); };
    assert.deepEqual(await api(BASE, thrown).thoughts(), unanswered);
    assert.deepEqual(await api(BASE, standIn(500, "Traceback").fetch).thoughts(), unanswered);
    assert.deepEqual(await api(BASE, standIn(400, "  ").fetch).thoughts(), unanswered);
    assert.deepEqual(await api(BASE, standIn(200, "[1, 2]").fetch).thoughts(), unanswered);
    assert.deepEqual(await api(BASE, standIn(200, JSON.stringify({ thoughts: [] })).fetch).thoughts(), unanswered);
  });

  it("reads an export as text, and a refused one as its sentence", async () => {
    const { asked, fetch } = standIn(200, "# Note\n");
    assert.deepEqual(await api(BASE, fetch).exported(true), { ok: true, text: "# Note\n" });
    assert.equal(asked[0].address, "/p/abc.def/export?thoughts=1");
    assert.deepEqual(await api(BASE, standIn(409, "plan.md.riddle.json is not a file av wrote").fetch).exported(false), { ok: false, kind: "invalid", said: "plan.md.riddle.json is not a file av wrote" });
    const thrown = async () => { throw new TypeError("Failed to fetch"); };
    assert.deepEqual(await api(BASE, thrown).exported(false), { ok: false, kind: "unanswered" });
  });

  it("names an export's and a drawing step's address under the page", () => {
    const page = api(BASE, () => {});
    assert.equal(page.exportUrl(false), "/p/abc.def/export?thoughts=0");
    assert.equal(page.exportUrl(true), "/p/abc.def/export?thoughts=1");
    assert.equal(page.drawingUrl("drawing/2/0/1.dark.svg"), "/p/abc.def/drawing/2/0/1.dark.svg");
  });
});
