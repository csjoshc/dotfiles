// The margin: where each thought card sits beside the passage it is about on a wide window.
// `place` works the rule out from numbers alone: a floor that starts at 0, each card at the
// greater of its passage's top and the floor, and the floor then set to the card's bottom
// plus the gap. It touches no page and imports nothing, so it runs in the unit runner.

// Cards go in as { id, top, height } in reading order and come out as { id, top, moved } in
// the same order: top is the passage's top, or the bottom of the card above plus the gap when
// that is lower, and moved says the card sits below its passage. `bottom` is where the last
// card ends: the least height the note must be.
export function place(cards, gap) {
  let floor = 0;
  let bottom = 0;
  const placed = cards.map((card) => {
    const top = Math.max(card.top, floor);
    floor = top + card.height + gap;
    bottom = top + card.height;
    return { id: card.id, top, moved: top > card.top };
  });
  return { cards: placed, bottom };
}
