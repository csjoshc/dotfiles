// The geometry of a chart and the stages of a stack: what amount, tracks, lineOf, slicesOf and
// stackAt answer for the data the server has checked.
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { amount, lineOf, slicesOf, stackAt, tracks } from "../../../../av/client/riddle/lib/sketches.js";

const point = (label, value) => ({ label, value });

describe("a sketch", () => {
  it("writes a number with its unit", () => {
    assert.equal(amount(120, "ms"), "120 ms");
    assert.equal(amount(45.25, "%"), "45.3%");
    assert.equal(amount(1200000, "$"), "$1.2M");
    assert.equal(amount(3), "3");
  });

  it("writes two small numbers that differ differently", () => {
    assert.equal(amount(0.11), "0.11");
    assert.equal(amount(0.14), "0.14");
    assert.equal(amount(1.114), "1.11");
    assert.equal(amount(0.005, "%"), "0.005%");
    assert.equal(amount(99.96), "100");
    assert.equal(amount(0), "0");
  });

  it("writes a negative number as short as a positive one", () => {
    // How long a number is said does not depend on its sign: 12,000 below zero is "-12K" too.
    assert.equal(amount(-12000, "ms"), "-12K ms");
    assert.equal(amount(-3.5), "-3.5");
  });

  it("writes every money sign before its number", () => {
    assert.equal(amount(1500, "€"), "€1,500");
    assert.equal(amount(20, "£"), "£20");
    assert.equal(amount(980, "¥"), "¥980");
  });

  it("places each point along its track", () => {
    // A bar is measured from zero to the greatest; a dot from the least to the greatest.
    assert.deepEqual(tracks([point("a", 50), point("b", 100)], "bar"), [
      { label: "a", value: 50, at: 0.5 },
      { label: "b", value: 100, at: 1 },
    ]);
    assert.deepEqual(tracks([point("a", 10), point("b", 20), point("c", 30)], "dot"), [
      { label: "a", value: 10, at: 0 },
      { label: "b", value: 20, at: 0.5 },
      { label: "c", value: 30, at: 1 },
    ]);
    // When every value is the same, a bar is at 0 and a dot at 0.5.
    assert.deepEqual(tracks([point("a", 7), point("b", 7)], "dot").map((one) => one.at), [0.5, 0.5]);
    assert.deepEqual(tracks([point("a", 0), point("b", 0)], "bar").map((one) => one.at), [0, 0]);
  });

  it("lays a line out in its box", () => {
    const laid = lineOf([point("a", 0), point("b", 10)], 100, 50, 10);

    // Left to right inside the pad, the greatest at the top; a dip's number goes underneath.
    assert.deepEqual(laid, [
      { label: "a", value: 0, x: 10, y: 40, below: true },
      { label: "b", value: 10, x: 90, y: 10, below: false },
    ]);
  });

  it("lays a line of three points out with the middle one half way", () => {
    // A dip: the middle point is under both its neighbours, so its number goes underneath.
    assert.deepEqual(lineOf([point("a", 10), point("b", 0), point("c", 20)], 100, 50, 10), [
      { label: "a", value: 10, x: 10, y: 25, below: false },
      { label: "b", value: 0, x: 50, y: 40, below: true },
      { label: "c", value: 20, x: 90, y: 10, below: false },
    ]);
    // A rise: the middle point is under the neighbour after it, and over the line that joins the
    // two, so its number stays on top.
    assert.deepEqual(lineOf([point("a", 0), point("b", 12), point("c", 20)], 100, 50, 10), [
      { label: "a", value: 0, x: 10, y: 40, below: true },
      { label: "b", value: 12, x: 50, y: 22, below: false },
      { label: "c", value: 20, x: 90, y: 10, below: false },
    ]);
  });

  it("turns a pie clockwise from the top", () => {
    const halves = slicesOf([point("a", 2), point("b", 2)], 50);
    assert.deepEqual(halves.map(({ share, d }) => ({ share, d })), [
      { share: 0.5, d: "M 0 0 L 0 -50 A 50 50 0 0 1 0 50 Z" },
      { share: 0.5, d: "M 0 0 L 0 50 A 50 50 0 0 1 0 -50 Z" },
    ]);

    // One slice that is the whole pie is two half turns; a slice of nothing has an empty path.
    const whole = slicesOf([point("a", 1), point("b", 0)], 50);
    assert.deepEqual(whole.map((one) => one.d), ["M 0 -50 A 50 50 0 1 1 0 50 A 50 50 0 1 1 0 -50 Z", ""]);
    assert.deepEqual(whole.map((one) => one.share), [1, 0]);
  });

  it("draws a slice of over half the pie the long way round", () => {
    // Three quarters run from the top round to the left; the last quarter from the left back to the
    // top. The first takes the long arc between its corners, the second the short one.
    const slices = slicesOf([point("a", 3), point("b", 1)], 50);
    assert.deepEqual(slices.map(({ share, d }) => ({ share, d })), [
      { share: 0.75, d: "M 0 0 L 0 -50 A 50 50 0 1 1 -50 0 Z" },
      { share: 0.25, d: "M 0 0 L -50 0 A 50 50 0 0 1 0 -50 Z" },
    ]);
  });

  it("pushes each call then returns from the top", () => {
    const frames = [{ call: "fib(3)", returns: "2" }, { call: "fib(2)" }];

    assert.deepEqual(stackAt(frames, 1), { pushed: 1, returned: 0, said: "fib(3) is called." });
    assert.deepEqual(stackAt(frames, 2), { pushed: 2, returned: 0, said: "fib(2) is called, and fib(3) waits." });
    assert.deepEqual(stackAt(frames, 3), { pushed: 2, returned: 1, said: "fib(2) returns." });
    assert.deepEqual(stackAt(frames, 4), { pushed: 2, returned: 2, said: "fib(3) returns 2." });
  });

  it("leaves what it was handed as it was", () => {
    const frozen = (items) => Object.freeze(items.map((one) => Object.freeze({ ...one })));
    const points = frozen([point("a", 0), point("b", 10), point("c", 5)]);
    const bars = frozen([point("a", 50), point("b", 100)]);
    const slices = frozen([point("a", 2), point("b", 2)]);
    const frames = frozen([{ call: "fib(3)", returns: "2" }, { call: "fib(2)" }]);

    tracks(points, "dot");
    tracks(bars, "bar");
    lineOf(points, 100, 50, 10);
    slicesOf(slices, 50);
    stackAt(frames, 3);

    assert.deepEqual(points, [point("a", 0), point("b", 10), point("c", 5)]);
    assert.deepEqual(bars, [point("a", 50), point("b", 100)]);
    assert.deepEqual(slices, [point("a", 2), point("b", 2)]);
    assert.deepEqual(frames, [{ call: "fib(3)", returns: "2" }, { call: "fib(2)" }]);
  });
});
