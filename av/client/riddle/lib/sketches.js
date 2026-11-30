// The geometry of a chart and the stages of a stack: the numbers and words of the drawings the
// page makes from data the server has checked. `amount`, `tracks`, `lineOf` and `slicesOf` lay a
// chart out; `stackAt` answers a call stack at a stage. It touches no page and imports nothing.

/** A number with its unit, short enough for a chart. */
export function amount(value, unit = "") {
  const size = Math.abs(value);
  // The greatest number a word names is 999T, and a number under a millionth is mostly zeros: past
  // either it is written by its power of ten. 1e308 in full is 309 digits, in a card 300 px wide.
  const powered = size >= 1e15 || (size > 0 && size < 1e-6);
  const notation = powered ? "scientific" : size >= 10000 ? "compact" : "standard";
  // Three figures for a small number, so 0.11 and 0.14 do not both read 0.1; one decimal for a large one.
  const digits = size < 100 ? { maximumSignificantDigits: 3 } : { maximumFractionDigits: 1 };
  const said = new Intl.NumberFormat("en", { ...digits, notation }).format(value);
  if (unit === "%") return `${said}%`;
  if (/^[$€£¥]$/.test(unit)) return `${unit}${said}`;
  return unit ? `${said} ${unit}` : said;
}

// The server takes every finite number, and two of them can differ or add up by more than a number
// holds: 1e308 and -1e308 are Infinity apart. Where that happens, halves of them are measured,
// whose ratio and order are the same. Elsewhere the numbers are used as they are: half of the
// least number there is would be zero.

// How far a value is from the least to the greatest, 0 to 1.
function along(value, least, most) {
  const span = most - least;
  return Number.isFinite(span) ? (value - least) / span : (value / 2 - least / 2) / (most / 2 - least / 2);
}

// The mean of one or two values.
function mean(values) {
  const sum = values.reduce((all, value) => all + value, 0);
  return Number.isFinite(sum) ? sum / values.length : values.reduce((all, value) => all + value / values.length, 0);
}

/** Each point's place along a track, 0 to 1: a bar from zero to the greatest, a dot from the least to the greatest. */
export function tracks(points, type) {
  const values = points.map((point) => point.value);
  const most = Math.max(...values);
  const least = type === "bar" ? 0 : Math.min(...values);
  return points.map((point) => ({ ...point, at: most === least ? (type === "bar" ? 0 : 0.5) : along(point.value, least, most) }));
}

/** A line chart's points inside a width by height box, left to right, greatest at the top. */
export function lineOf(points, width, height, pad) {
  const values = points.map((point) => point.value);
  const least = Math.min(...values);
  const most = Math.max(...values);
  return points.map((point, i) => {
    const beside = [values[i - 1], values[i + 1]].filter((value) => value !== undefined);
    return {
      ...point,
      x: pad + (i * (width - 2 * pad)) / (points.length - 1),
      // A flat line runs along the bottom.
      y: pad + (1 - (most === least ? 0 : along(point.value, least, most))) * (height - 2 * pad),
      // A dip takes its number underneath, clear of the line that climbs away from it.
      below: point.value < mean(beside),
    };
  });
}

/** A pie's slices around (0, 0), clockwise from the top: each with its share and its path. */
export function slicesOf(points, radius) {
  const total = points.reduce((sum, point) => sum + point.value, 0);
  const on = (turn) => [radius * Math.sin(turn * 2 * Math.PI), -radius * Math.cos(turn * 2 * Math.PI)].map((n) => +n.toFixed(2));
  let turned = 0;
  return points.map((point) => {
    const share = point.value / total;
    const [x1, y1] = on(turned);
    const [x2, y2] = on((turned += share));
    // One slice that is the whole pie has no second corner to draw to, so it is two half turns.
    const whole = `M 0 ${-radius} A ${radius} ${radius} 0 1 1 0 ${radius} A ${radius} ${radius} 0 1 1 0 ${-radius} Z`;
    const d = share > 0.9999 ? whole : share ? `M 0 0 L ${x1} ${y1} A ${radius} ${radius} 0 ${share > 0.5 ? 1 : 0} 1 ${x2} ${y2} Z` : "";
    return { ...point, share, d };
  });
}

/** A call stack at a stage: calls are pushed one a stage, then return one a stage from the top. */
export function stackAt(frames, stage) {
  const pushed = Math.min(stage, frames.length);
  const returned = Math.max(0, stage - frames.length);
  const frame = frames[stage <= frames.length ? stage - 1 : frames.length - returned];
  const waits = stage > 1 && stage <= frames.length ? `, and ${frames[stage - 2].call} waits` : "";
  const said = returned ? `${frame.call} returns${frame.returns ? ` ${frame.returns}` : ""}.` : `${frame.call} is called${waits}.`;
  return { pushed, returned, said };
}
