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
const PASSAGE = { kind: "passage", quote: "any list", prefix: "works on ", suffix: ".", lines: "12" };
const NOTHING = { drafts: [], text: "", target: null };

describe("what a page keeps", () => {
  it("reads back the drafts and the text it kept", () => {
    const storage = storageOf();
    keep(storage, "k", [DRAFT], "half a thought", { kind: "note" });
    assert.deepEqual(kept(storage, "k"), { drafts: [DRAFT], text: "half a thought", target: null });
  });

  it("reads back what the text was typed on: a passage or a thought", () => {
    for (const target of [PASSAGE, { kind: "thought", id: 3 }]) {
      const storage = storageOf();
      keep(storage, "k", [], "half a question", target);
      assert.deepEqual(kept(storage, "k"), { drafts: [], text: "half a question", target });
    }
  });

  it("keeps nothing of what the bar is on with no text typed on it, or on the whole note", () => {
    const storage = storageOf();
    keep(storage, "k", [DRAFT], "", PASSAGE);
    assert.equal(storage.held.k, JSON.stringify({ drafts: [DRAFT], text: "" }));
    keep(storage, "k", [], "on the note", { kind: "note" });
    assert.equal(storage.held.k, JSON.stringify({ drafts: [], text: "on the note" }));
    // What the bar is on is no reason by itself to keep anything.
    keep(storage, "k", [], "", PASSAGE);
    assert.deepEqual(storage.held, {});
  });

  it("cuts the text it reads back to the page's cap, counted in whole characters", () => {
    const limits = { text: 5 };
    const read = (text) => {
      const storage = storageOf();
      keep(storage, "k", [DRAFT], text, PASSAGE);
      return kept(storage, "k", limits);
    };
    // At the cap it is whole; past it, its first characters. What was kept with it comes as it was.
    assert.deepEqual(read("12345"), { drafts: [DRAFT], text: "12345", target: PASSAGE });
    assert.deepEqual(read("123456"), { drafts: [DRAFT], text: "12345", target: PASSAGE });
    assert.equal(read("x".repeat(2_000_000)).text, "xxxxx");
    // An emoji is one character, and is never cut in half.
    assert.equal(read("😀😀😀😀😀").text, "😀😀😀😀😀");
    assert.equal(read("😀😀😀😀😀😀").text, "😀😀😀😀😀");
  });

  it("reads the text back whole when it is given no cap", () => {
    const storage = storageOf();
    keep(storage, "k", [], "x".repeat(20000));
    assert.equal(kept(storage, "k").text.length, 20000);
  });

  it("keeps nothing under the key once there is nothing to keep", () => {
    const storage = storageOf();
    keep(storage, "k", [DRAFT], "");
    keep(storage, "k", [], "");
    assert.deepEqual(storage.held, {});
    assert.deepEqual(kept(storage, "k"), NOTHING);
  });

  it("keeps two pages apart by their keys", () => {
    const storage = storageOf();
    keep(storage, "one", [DRAFT], "");
    assert.deepEqual(kept(storage, "two"), NOTHING);
  });

  it("answers nothing, and throws nothing, for a storage that refuses", () => {
    keep(refusing, "k", [DRAFT], "text", PASSAGE);
    assert.deepEqual(kept(refusing, "k"), NOTHING);
  });

  it("answers nothing for what is no kept page", () => {
    for (const held of ["not json", "null", "[1]", '{"drafts": 3, "text": 4}', '"text"']) {
      assert.deepEqual(kept(storageOf({ k: held }), "k"), NOTHING);
    }
    // What is under a name it knows is handed on as it is: the store takes only what is a draft or a target.
    assert.deepEqual(kept(storageOf({ k: '{"drafts": [1], "text": "t", "target": 7}' }), "k"), { drafts: [1], text: "t", target: 7 });
  });
});
