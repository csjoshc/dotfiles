// What a page keeps over a reload, against stand-ins for the browser's storage.
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { keep, kept } from "../../../../av/client/riddle/drafts.js";

function storageOf(held = {}) {
  return {
    held,
    getItem: (key) => (key in held ? held[key] : null),
    setItem: (key, value) => { held[key] = value; },
    removeItem: (key) => { delete held[key]; },
  };
}
const refusing = {
  getItem: () => { throw new Error("no storage"); },
  setItem: () => { throw new Error("full"); },
  removeItem: () => { throw new Error("no storage"); },
};
const DRAFT = { id: "a".repeat(24), call: "chat", text: "hello" };

describe("what a page keeps", () => {
  it("reads back the drafts and the text it kept", () => {
    const storage = storageOf();
    keep(storage, "k", [DRAFT], "half a thought");
    assert.deepEqual(kept(storage, "k"), { drafts: [DRAFT], text: "half a thought" });
  });

  it("keeps nothing under the key once there is nothing to keep", () => {
    const storage = storageOf();
    keep(storage, "k", [DRAFT], "");
    keep(storage, "k", [], "");
    assert.deepEqual(storage.held, {});
    assert.deepEqual(kept(storage, "k"), { drafts: [], text: "" });
  });

  it("keeps two pages apart by their keys", () => {
    const storage = storageOf();
    keep(storage, "one", [DRAFT], "");
    assert.deepEqual(kept(storage, "two"), { drafts: [], text: "" });
  });

  it("answers nothing, and throws nothing, for a storage that refuses", () => {
    keep(refusing, "k", [DRAFT], "text");
    assert.deepEqual(kept(refusing, "k"), { drafts: [], text: "" });
  });

  it("answers nothing for what is no kept page", () => {
    for (const held of ["not json", "null", "[1]", '{"drafts": 3, "text": 4}', '"text"']) {
      assert.deepEqual(kept(storageOf({ k: held }), "k"), { drafts: [], text: "" });
    }
    assert.deepEqual(kept(storageOf({ k: '{"drafts": [1], "text": "t"}' }), "k"), { drafts: [1], text: "t" });
  });
});
