// The marks of a riddle note: a tint and an underline over the words each open thought is about.
// The note's text is the shell's, which draws it again on every change, so a mark is a box in the
// layer over the page and never a node among the words. Where the boxes go is read from the page as
// it stands, and read again whenever the words may have moved. The layer is hidden from a screen
// reader and takes no clicks: a mark holds no text and is no control.
import "./Marks.css";

import { useCallback, useEffect, useLayoutEffect, useState } from "react";
import { flushSync } from "react-dom";

import { note, starts } from "./blocks.js";
import { SHOW, thoughtInk, usePage, useRiddle } from "./page.jsx";
import { boxesOf, framed, rangeOf, showIn } from "./passages.js";

// What the bar says when a passage is asked for and its words are not on the page.
const GONE = "These words are no longer in the note.";

const right = (box) => box.left + box.width;
const bottom = (box) => box.top + box.height;

// Whether a box covers all of another.
const holds = (outer, inner) => outer.left <= inner.left && outer.top <= inner.top && right(outer) >= right(inner) && bottom(outer) >= bottom(inner);

// Whether two boxes are on one line of text with less than a letter's room between them. The
// padding of a code span parts two runs of a line by a few pixels; the cells of a table by more.
function joins(one, other) {
  const room = Math.min(one.height, other.height) / 2;
  const level = Math.abs(one.top + one.height / 2 - (other.top + other.height / 2)) < room;
  return level && one.left <= right(other) + room && other.left <= right(one) + room;
}

function around(one, other) {
  const left = Math.min(one.left, other.left);
  const top = Math.min(one.top, other.top);
  return { left, top, width: Math.max(right(one), right(other)) - left, height: Math.max(bottom(one), bottom(other)) - top };
}

// A passage's boxes as one box a line of text. The page answers a box for each run of text, and
// one more for each element that is wholly inside the passage (an emphasis, a link, a whole list
// item), which lies over the boxes of its own text: two tints over the same words would show darker.
// So a box that covers a smaller one is left out, and what is left is joined line by line.
function lines(boxes) {
  const texts = boxes.filter((box) => !boxes.some((other) => holds(box, other) && !holds(other, box)));
  const runs = [];
  for (let box of texts) {
    // A box may stand between two runs: each run it joins is taken out and comes back as part of it.
    let at = runs.findIndex((run) => joins(run, box));
    while (at >= 0) {
      box = around(runs.splice(at, 1)[0], box);
      at = runs.findIndex((run) => joins(run, box));
    }
    runs.push(box);
  }
  return runs;
}

// A thought is marked while it is open, is about a passage, and its words are in the note.
const marked = (thought) => thought.state === "open" && thought.quote !== null && thought.quote !== undefined && thought.here;

// Every mark the page shows now, as plain boxes {id, left, top, width, height} in the page's
// coordinates. The note's blocks are read once for all the thoughts, and not at all for none.
function marksOf(thoughts) {
  const open = thoughts.filter(marked);
  if (!open.length) return [];
  const held = starts();
  return open.flatMap((thought) => lines(boxesOf(thought, held)).map((box) => ({ id: thought.id, ...box })));
}

const PARTS = ["id", "left", "top", "width", "height"];
const alike = (held, found) => held.length === found.length && held.every((box, at) => PARTS.every((part) => box[part] === found[at][part]));

export function Marks() {
  const { store } = usePage();
  const { thoughts, drawn, lit } = useRiddle();
  // Boxes only: the thoughts stay in the store, and are read from it at each measuring.
  const [boxes, setBoxes] = useState([]);

  // Measures the page. Boxes that are as the ones held change nothing, so measuring when nothing
  // moved draws nothing again.
  const place = useCallback(() => {
    const found = marksOf(store.get().thoughts);
    setBoxes((held) => (alike(held, found) ? held : found));
  }, [store]);

  // Before the browser paints: when the thoughts changed, and when the note was drawn again, which
  // can move a passage though no thought changed.
  useLayoutEffect(place, [place, thoughts, drawn]);

  // And when the words move under thoughts that stay as they were: the window's width changed
  // (the page's size tells, and the note's when its lines wrap anew), a font or an image of the
  // note arrived, or something above the note grew. Several tell of one change, so the page is
  // measured once, at its next frame, and the marks are drawn in that frame.
  useEffect(() => {
    const region = note();
    const soon = framed(() => flushSync(place));
    const sizes = new ResizeObserver(soon);
    for (const watched of [region, document.body]) if (watched) sizes.observe(watched);
    // `load` does not bubble, so an image's is heard on its way down to it.
    region?.addEventListener("load", soon, true);
    let shown = true;
    document.fonts.ready.then(() => shown && soon());
    return () => {
      shown = false;
      soon.forget();
      sizes.disconnect();
      region?.removeEventListener("load", soon, true);
    };
  }, [place]);

  // A card asks for its passage: the page scrolls to the words and their marks light. Words the
  // page cannot find are not scrolled to, since the lines they were on may hold other words now.
  // That they are gone is said until a passage is shown; a sentence of another view's is left.
  useEffect(() => {
    const show = (event) => {
      const thought = store.get().thoughts.find((one) => one.id === event.detail?.id);
      if (!thought || !rangeOf(thought)) {
        store.send({ type: "say", status: GONE });
        return;
      }
      if (store.get().status === GONE) store.send({ type: "say", status: "" });
      showIn(thought);
      store.send({ type: "lit", id: thought.id });
    };
    document.addEventListener(SHOW, show);
    return () => document.removeEventListener(SHOW, show);
  }, [store]);

  return boxes.map((box, at) => (
    <div
      key={at}
      className={box.id === lit ? "rd-mark rd-lit" : "rd-mark"}
      data-thought={box.id}
      style={{ left: box.left, top: box.top, width: box.width, height: box.height, "--rd-ink": thoughtInk(box.id) }}
    />
  ));
}
