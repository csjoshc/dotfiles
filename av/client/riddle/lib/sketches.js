// The geometry of a chart and the stages of a stack: the numbers and words of the drawings the
// page makes from data the server has checked. `amount`, `tracks`, `lineOf` and `slicesOf` lay a
// chart out; `stackAt` answers a call stack at a stage. It touches no page and imports nothing.

/** A number with its unit, short enough for a chart. */
export function amount(value, unit = "") {
  const size = Math.abs(value);
  const notation = size >= 10000 ? "compact" : "standard";
  // Three figures for a small number, so 0.11 and 0.14 do not both read 0.1; one decimal for a large one.
  const digits = size < 100 ? { maximumSignificantDigits: 3 } : { maximumFractionDigits: 1 };
  const said = new Intl.NumberFormat("en", { ...digits, notation }).format(value);
  if (unit === "%") return `${said}%`;
  if (/^[$€£¥]$/.test(unit)) return `${unit}${said}`;
  return unit ? `${said} ${unit}` : said;
}

/** Each point's place along a track, 0 to 1: a bar from zero to the greatest, a dot from the least to the greatest. */
export function tracks(points, type) {
  const values = points.map((point) => point.value);
  const most = Math.max(...values);
  const least = type === "bar" ? 0 : Math.min(...values);
  return points.map((point) => ({ ...point, at: most === least ? (type === "bar" ? 0 : 0.5) : (point.value - least) / (most - least) }));
}

/** A line chart's points inside a width by height box, left to right, greatest at the top. */
export function lineOf(points, width, height, pad) {
  const values = points.map((point) => point.value);
  const least = Math.min(...values);
  const span = Math.max(...values) - least || 1;
  return points.map((point, i) => {
    const beside = [values[i - 1], values[i + 1]].filter((value) => value !== undefined);
    return {
      ...point,
      x: pad + (i * (width - 2 * pad)) / (points.length - 1),
      y: pad + (1 - (point.value - least) / span) * (height - 2 * pad),
      // A dip takes its number underneath, clear of the line that climbs away from it.
      below: point.value < beside.reduce((sum, value) => sum + value, 0) / beside.length,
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
