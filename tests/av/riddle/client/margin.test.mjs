// The margin: where each thought card sits beside its passage on a wide note, tested against numbers alone.
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { place } from "../../../../av/client/riddle/lib/margin.js";

// A card as the page measures it: what it is about, where its passage starts, how tall the card is.
const card = (id, top, height) => ({ id, top, height });

// A seeded draw, so a failure is repeatable: the same list every run.
const draws = (seed) => {
  let held = seed;
  return () => (held = (held * 1103515245 + 12345) % 2147483648);
};

describe("the margin", () => {
  it("a card that fits sits level with its passage", () => {
    const { cards } = place([card("a", 10, 40), card("b", 200, 60), card("c", 500, 30)], 8);
    assert.deepEqual(cards, [
      { id: "a", top: 10, moved: false },
      { id: "b", top: 200, moved: false },
      { id: "c", top: 500, moved: false },
    ]);
  });

  it("a card that would overlap is pushed below the card above", () => {
    // b's passage starts inside a's card, so b sits at a's bottom plus the gap.
    // c's passage would clear a, but the pushed b now reaches it, so c is pushed too.
    const { cards } = place([card("a", 10, 40), card("b", 20, 40), card("c", 100, 40)], 8);
    assert.deepEqual(cards, [
      { id: "a", top: 10, moved: false },
      { id: "b", top: 58, moved: true },
      { id: "c", top: 106, moved: true },
    ]);
  });

  it("no two cards overlap and each is at or below its passage", () => {
    for (let seed = 1; seed <= 200; seed += 1) {
      const draw = draws(seed);
      const count = draw() % 9;
      const gap = draw() % 21;
      let top = 0;
      const given = Array.from({ length: count }, (_, i) => {
        top += draw() % 120;
        return card(`c${i}`, top, draw() % 301);
      });

      const { cards } = place(given, gap);

      assert.deepEqual(cards.map(({ id }) => id), given.map(({ id }) => id));
      let floor = 0;
      given.forEach((want, i) => {
        const got = cards[i];
        // A card never sits above its passage, and is moved exactly when it sits below.
        assert.ok(got.top >= want.top, `seed ${seed}, card ${i}: above its passage`);
        assert.equal(got.moved, got.top > want.top, `seed ${seed}, card ${i}: moved`);
        // At least the gap holds between two cards, so none overlaps the one above.
        assert.ok(got.top >= floor, `seed ${seed}, card ${i}: over the card above`);
        floor = got.top + want.height + gap;
      });
    }
  });

  it("cards of one passage stack in their order", () => {
    const { cards } = place([card("a", 30, 50), card("b", 30, 20)], 8);
    assert.deepEqual(cards, [
      { id: "a", top: 30, moved: false },
      { id: "b", top: 88, moved: true },
    ]);
  });

  it("the bottom is where the last card ends", () => {
    assert.equal(place([card("a", 10, 40), card("b", 200, 60)], 8).bottom, 260);
    // A pushed last card ends where it was pushed to.
    assert.equal(place([card("a", 10, 100), card("b", 20, 30)], 8).bottom, 148);
    assert.deepEqual(place([], 8), { cards: [], bottom: 0 });
  });

  it("place leaves its cards as they were", () => {
    const given = Object.freeze([card("a", 10, 100), card("b", 20, 30)].map(Object.freeze));

    const { cards } = place(given, 8);

    assert.deepEqual(cards, [
      { id: "a", top: 10, moved: false },
      { id: "b", top: 118, moved: true },
    ]);
    assert.deepEqual(given, [card("a", 10, 100), card("b", 20, 30)]);
  });

  it("a passage that starts above the note's top has its card at the top", () => {
    // The floor starts at 0, the top of the region the cards are in: a card placed at its passage's
    // top of -20 would be cut off there.
    const { cards, bottom } = place([card("a", -20, 40), card("b", 30, 10)], 8);
    assert.deepEqual(cards, [
      { id: "a", top: 0, moved: true },
      { id: "b", top: 48, moved: true },
    ]);
    assert.equal(bottom, 58);
  });
});
