// What a page keeps over a reload, against stand-ins for the browser's storage.
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { keep, kept, migrate, noteKey, noteOf, prune, watch } from "../../../../av/client/riddle/drafts.js";

function storageOf(held = {}) {
  return {
    held,
    get length() { return Object.keys(held).length; },
    key: (at) => Object.keys(held)[at] ?? null,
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

// Two tabs of one note: their own channels, and a window each that hears the storage event.
function tab() {
  const listeners = new Set();
  return {
    posts: [],
    addEventListener: (_type, fn) => listeners.add(fn),
    removeEventListener: (_type, fn) => listeners.delete(fn),
    hear: (data) => { for (const fn of [...listeners]) fn({ data }); },
  };
}

// Two tabs, each hearing what the other says: a channel does not carry its own posts.
function tabs() {
  const [a, b] = [tab(), tab()];
  a.postMessage = (key) => { a.posts.push(key); b.hear(key); };
  b.postMessage = (key) => { b.posts.push(key); a.hear(key); };
  return [a, b];
}

function windowOf() {
  const listeners = new Set();
  return {
    addEventListener: (_type, fn) => listeners.add(fn),
    removeEventListener: (_type, fn) => listeners.delete(fn),
    wrote: (key) => { for (const fn of [...listeners]) fn({ key }); },
  };
}

describe("what two tabs of a note share", () => {
  it("hands a draft kept in one tab to the other, and says nothing of its own write", () => {
    const storage = storageOf();
    const [a, b] = tabs();
    const heard = [];
    const stop = watch("k", () => heard.push(1), windowOf(), b);
    keep(storage, "k", [DRAFT], "half a thought", PASSAGE, a);
    assert.deepEqual(a.posts, ["k"]);
    assert.equal(heard.length, 1); // the other tab's channel heard it
    assert.deepEqual(kept(storage, "k"), { drafts: [DRAFT], text: "half a thought", target: PASSAGE });
    stop();
    keep(storage, "k", [], "", null, a);
    assert.equal(heard.length, 1); // listening is over
  });

  it("hears the storage event for its own key, the cleared storage, and no other key", () => {
    const [a] = tabs();
    const heard = [];
    const view = windowOf();
    const stop = watch("k", () => heard.push(1), view, a);
    view.wrote("k");
    view.wrote(null);
    view.wrote("another note");
    assert.equal(heard.length, 2);
    stop();
    view.wrote("k");
    assert.equal(heard.length, 2);
  });

  it("still says a write a storage refused, and watches where there is neither window nor channel", () => {
    const [a] = tabs();
    keep(refusing, "k", [DRAFT], "text", PASSAGE, a);
    assert.deepEqual(a.posts, ["k"]);
    assert.deepEqual(kept(refusing, "k"), NOTHING);
    assert.equal(typeof watch("k", () => {}, undefined, null), "function");
  });
});

describe("what a note's keys are", () => {
  it("keys a draft by the note, so a new page id still finds it", () => {
    // Two openings of one note: each page has its own signed address, and the caps name the note.
    const limits = { note: "/notes/plan.md", text: 100 };
    const first = noteKey(limits, "av-riddle:/p/one.aaa");
    const second = noteKey(limits, "av-riddle:/p/two.bbb");
    assert.equal(first, second);
    assert.equal(first, "av-riddle:note:/notes/plan.md");
    assert.equal(noteOf(first), "/notes/plan.md");
    const storage = storageOf();
    keep(storage, first, [DRAFT], "typed on the first page", PASSAGE);
    assert.deepEqual(kept(storage, second), { drafts: [DRAFT], text: "typed on the first page", target: PASSAGE });
    // A page with no note identity keeps the page address it was given, as an older page did.
    assert.equal(noteKey({}, "av-riddle:/p/one.aaa"), "av-riddle:/p/one.aaa");
    assert.equal(noteOf("av-riddle:/p/one.aaa"), null);
  });

  it("prunes the keys of notes that no longer resolve, and keeps the live ones", () => {
    const storage = storageOf({
      "av-riddle:note:/notes/live.md": JSON.stringify({ drafts: [DRAFT], text: "" }),
      "av-riddle:note:/notes/gone.md": JSON.stringify({ drafts: [], text: "a draft of a deleted note" }),
      "av-riddle:note:/notes/moved.md": JSON.stringify({ drafts: [], text: "its note moved away" }),
      "av-riddle:/p/old.aaa": JSON.stringify({ drafts: [], text: "a page-id key, not this module's" }),
      "av-board-alerts": "false",
    });
    assert.deepEqual(prune(storage, ["/notes/live.md"]), ["av-riddle:note:/notes/gone.md", "av-riddle:note:/notes/moved.md"]);
    assert.deepEqual(Object.keys(storage.held).sort(), ["av-board-alerts", "av-riddle:/p/old.aaa", "av-riddle:note:/notes/live.md"]);
    // Nothing is taken when nothing is known to be gone, and a storage that refuses is left alone.
    assert.deepEqual(prune(storageOf({ "av-riddle:note:/notes/live.md": "{}" }), ["/notes/live.md"]), []);
    assert.deepEqual(prune(refusing, ["/notes/live.md"]), []);
  });

  it("moves what a page kept under its address to the note's key, once", () => {
    const storage = storageOf({ "av-riddle:/p/one.aaa": JSON.stringify({ drafts: [], text: "half" }) });
    migrate(storage, "av-riddle:/p/one.aaa", "av-riddle:note:/notes/plan.md");
    assert.deepEqual(Object.keys(storage.held), ["av-riddle:note:/notes/plan.md"]);
    // A note key that holds something is never overwritten by a stale page address.
    migrate(storage, "av-riddle:/p/one.aaa", "av-riddle:note:/notes/plan.md");
    assert.equal(JSON.parse(storage.held["av-riddle:note:/notes/plan.md"]).text, "half");
    assert.deepEqual(migrate(refusing, "a", "b"), undefined);
  });
});
