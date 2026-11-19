// The riddle page: a note, with each thought kept beside it shown under the words it is about.
// Plain functions come first, exported for the tests that run them in node; the page part is last.

const WORD = /[\p{L}\p{N}]/u;
// What the page never shows as the note's words: fence lines, list numbers and a link's address.
// scripts/riddle.py holds the same rule (UNSHOWN): a quote it accepts is one this page can find.
const UNSHOWN = /^[ \t]*(?:```|~~~).*$|^[ \t]*\d+[.)][ \t]+|!?\[([^\]]*)\]\((?:[^()]|\([^()]*\))*\)/gm;
const TAGS = new Set("svg g path line polyline polygon rect circle ellipse text tspan title desc defs marker use".split(" "));
const LOADS = /\\|\/\/|javascript:|url\((?!#)/;
const INLINE =
  /`([^`]+)`|\*\*([^*]+)\*\*|__([^_]+)__|\*([^*\s][^*]*)\*|(?<![\p{L}\p{N}])_([^_\s][^_]*)_(?![\p{L}\p{N}])|!?\[([^\]]*)\]\(((?:[^()\s]|\([^()\s]*\))*)(?:\s[^)]*)?\)/gu;

/** The letters and digits of text, lower-cased, with where each one starts and ends in the text. */
export function lettersOf(text) {
  const out = { string: "", from: [], to: [] };
  let at = 0;
  for (const char of text) {
    if (WORD.test(char)) {
      const low = char.toLowerCase();
      for (let i = 0; i < low.length; i++) {
        out.string += low[i];
        out.from.push(at);
        out.to.push(at + char.length);
      }
    }
    at += char.length;
  }
  return out;
}

/** Where a quote sits in the page's texts, as [{leaf, start, end}] in reading order; null when it is not there. */
export function locate(texts, quote) {
  const want = lettersOf(quote.replace(UNSHOWN, (_, linked) => linked ?? "")).string;
  const all = texts.map(lettersOf);
  const first = want ? all.map((one) => one.string).join("").indexOf(want) : -1;
  if (first < 0) return null;
  const found = [];
  let base = 0;
  all.forEach((one, leaf) => {
    const low = Math.max(first, base);
    const high = Math.min(first + want.length, base + one.string.length);
    if (low < high) found.push({ leaf, start: one.from[low - base], end: one.to[high - 1 - base] });
    base += one.string.length;
  });
  return found;
}

/** A note's text without its front matter, and the goal that front matter names. */
export function setup(markdown) {
  const front = markdown.match(/^---[ \t]*\r?\n([\s\S]*?)^---[ \t]*(?:\r?\n|$)/m);
  if (!front || front.index !== 0) return { body: markdown, goal: "" };
  const goal = front[1].match(/^[ \t]+goal:[ \t]*(.+)$/m);
  return { body: markdown.slice(front[0].length), goal: goal ? goal[1].trim().replace(/^(["'])(.*)\1$/, "$2") : "" };
}

/** The note as blocks: h, p, quote, code, ul, ol and hr. Markdown a note uses; the rest shows as typed. */
export function blocks(body) {
  const out = [];
  const lines = body.replace(/\r\n?/g, "\n").split("\n");
  const para = [];
  const flush = () => para.length && out.push({ type: "p", text: para.splice(0).join(" ") });
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fence = line.match(/^[ \t]*(```|~~~)/);
    const head = line.match(/^(#{1,6})[ \t]+(.*?)[ \t#]*$/);
    const item = line.match(/^[ \t]*(?:[-*+]|(\d+)[.)])[ \t]+(.*)$/);
    const under = para.length && line.match(/^[ \t]*(=+|-+)[ \t]*$/);
    if (fence) {
      flush();
      const code = [];
      for (i++; i < lines.length && !lines[i].trimStart().startsWith(fence[1]); i++) code.push(lines[i]);
      out.push({ type: "code", text: code.join("\n") });
    } else if (under) {
      out.push({ type: "h", level: under[1][0] === "=" ? 1 : 2, text: para.splice(0).join(" ") });
    } else if (head) {
      flush();
      out.push({ type: "h", level: head[1].length, text: head[2] });
    } else if (/^[ \t]*([-*_])(?:[ \t]*\1){2,}[ \t]*$/.test(line)) {
      flush();
      out.push({ type: "hr" });
    } else if (item) {
      flush();
      const list = { type: item[1] ? "ol" : "ul", items: [item[2]] };
      for (; i + 1 < lines.length && lines[i + 1].trim(); i++) {
        const more = lines[i + 1].match(/^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(.*)$/);
        if (more) list.items.push(more[1]);
        else list.items[list.items.length - 1] += ` ${lines[i + 1].trim()}`;
      }
      out.push(list);
    } else if (/^[ \t]*>/.test(line)) {
      flush();
      const quoted = [line];
      for (; i + 1 < lines.length && /^[ \t]*>/.test(lines[i + 1]); i++) quoted.push(lines[i + 1]);
      out.push({ type: "quote", text: quoted.map((one) => one.replace(/^[ \t]*>[ \t]?/, "")).join(" ") });
    } else if (line.trim()) {
      para.push(line.trim());
    } else {
      flush();
    }
  }
  flush();
  return out;
}

/** A line of the note as spans: plain, code, bold, italic, or a link to an http(s) address. */
export function inline(text) {
  const spans = [];
  let at = 0;
  for (const found of text.matchAll(INLINE)) {
    const [whole, code, bold, bold2, italic, italic2, linked, address] = found;
    if (found.index > at) spans.push({ text: text.slice(at, found.index) });
    if (code != null) spans.push({ text: code, code: true });
    else if ((bold ?? bold2) != null) spans.push({ text: bold ?? bold2, bold: true });
    else if ((italic ?? italic2) != null) spans.push({ text: italic ?? italic2, italic: true });
    // An image shows as its words: the page loads nothing from outside.
    else if (/^https?:\/\//i.test(address) && !whole.startsWith("!")) spans.push({ text: linked, href: address });
    else if (linked) spans.push({ text: linked });
    at = found.index + whole.length;
  }
  if (at < text.length) spans.push({ text: text.slice(at) });
  return spans;
}

/** Whether a drawing's element may be shown: a shape or text, with nothing that runs or loads. */
export function allowed(tag, attrs) {
  if (!TAGS.has(tag)) return false;
  return attrs.every(([name, value]) => {
    const attr = name.toLowerCase().split(":").pop();
    if (name.toLowerCase().startsWith("xmlns") || attr.startsWith("data-")) return true;
    if (attr.startsWith("on")) return false;
    if (attr === "href") return value.startsWith("#");
    return !LOADS.test(value.toLowerCase().replace(/[\s'"]/g, ""));
  });
}

/** How strongly each staged part of a drawing shows at a step: later steps can fade or remove earlier ones. */
export function opacities(steps, at) {
  const reached = steps.filter((one) => one.step <= at);
  const dim = new Set(reached.flatMap((one) => one.dim));
  const hide = new Set(reached.flatMap((one) => one.hide));
  return steps.map((one) => (one.step > at || hide.has(one.step) ? 0 : dim.has(one.step) ? 0.25 : 1));
}

/** A number with its unit, short enough for a chart. */
export function amount(value, unit = "") {
  const notation = Math.abs(value) >= 10000 ? "compact" : "standard";
  const said = new Intl.NumberFormat("en", { maximumFractionDigits: 1, notation }).format(value);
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

// --- the page ---------------------------------------------------------------------------------

const SVG = "http://www.w3.org/2000/svg";
const listed = (value) => (value || "").split(",").map(Number).filter(Boolean);
const moves = () => !matchMedia("(prefers-reduced-motion: reduce)").matches;

function node(tag, props = {}, ...kids) {
  const made = tag.startsWith("svg:") ? document.createElementNS(SVG, tag.slice(4)) : document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "text") made.textContent = value;
    else made.setAttribute(key, value);
  }
  made.append(...kids.filter(Boolean));
  return made;
}

function written(into, text) {
  for (const span of inline(text)) {
    const tag = span.code ? "code" : span.bold ? "strong" : span.italic ? "em" : span.href ? "a" : "";
    const link = span.href ? { href: span.href, target: "_blank", rel: "noreferrer" } : {};
    into.append(tag ? node(tag, { text: span.text, ...link }) : span.text);
  }
  return into;
}

/** The note's blocks as elements, and its leaves: the elements whose text a quote can sit in. */
function noteOf(body) {
  const tops = [];
  const leaves = [];
  const leaf = (el, top) => (leaves.push({ el, top }), el);
  for (const block of blocks(body)) {
    let top;
    if (block.type === "h") top = leaf(written(node(`h${block.level}`), block.text));
    else if (block.type === "p") top = leaf(written(node("p"), block.text));
    else if (block.type === "code") top = leaf(node("pre", {}, node("code", { text: block.text })));
    else if (block.type === "hr") top = node("hr");
    else if (block.type === "quote") {
      top = node("blockquote");
      top.append(leaf(written(node("p"), block.text), top));
    } else {
      top = node(block.type);
      for (const item of block.items) top.append(leaf(written(node("li"), item), top));
    }
    for (const one of leaves) one.top ??= top;
    tops.push(top);
  }
  return { tops, leaves };
}

function rangeIn(el, start, end) {
  const range = document.createRange();
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  let seen = 0;
  let begun = false;
  for (let text = walker.nextNode(); text; text = walker.nextNode()) {
    const size = text.data.length;
    if (!begun && start < seen + size) {
      range.setStart(text, start - seen);
      begun = true;
    }
    if (begun && end <= seen + size) {
      range.setEnd(text, end - seen);
      return range;
    }
    seen += size;
  }
  return null;
}

/** Back, Next and a caption over `total` stages. show(stage) draws a stage and returns its caption. */
function stepper(total, show, play) {
  const caption = node("p", { class: "caption", "aria-live": "polite" });
  const count = node("span", { class: "count" });
  const back = node("button", { type: "button", text: "Back" });
  const next = node("button", { type: "button", text: "Next" });
  let at = 0;
  let timer = 0;
  const go = (to) => {
    at = Math.min(Math.max(to, 1), total);
    caption.textContent = show(at) ?? "";
    count.textContent = `${at} / ${total}`;
    back.disabled = at === 1;
    next.disabled = at === total;
  };
  const stop = () => clearInterval(timer);
  back.addEventListener("click", () => (stop(), go(at - 1)));
  next.addEventListener("click", () => (stop(), go(at + 1)));
  // A new sketch plays itself once; one seen before rests on its last stage.
  go(play ? 1 : total);
  if (play) timer = setInterval(() => (at < total ? go(at + 1) : stop()), 1800);
  return [caption, node("nav", {}, back, count, next)];
}

function drawingOf(sketch, play) {
  const parsed = new DOMParser().parseFromString(sketch.svg, "image/svg+xml");
  const root = parsed.documentElement;
  // The file beside the note is read, not trusted: the same rule that kept the drawing checks it again.
  const fine =
    root.localName === "svg" &&
    root.namespaceURI === SVG &&
    [root, ...root.querySelectorAll("*")].every((el) => allowed(el.localName, [...el.attributes].map((attr) => [attr.name, attr.value])));
  if (!fine) return [node("p", { class: "caption", text: "This drawing could not be shown." })];
  const svg = document.importNode(root, true);
  const staged = [...svg.querySelectorAll("[data-step]")];
  const steps = staged.map((el) => ({ step: Number(el.dataset.step), dim: listed(el.dataset.dim), hide: listed(el.dataset.hide) }));
  const total = Math.max(0, ...steps.map((one) => one.step));
  const show = (at) => {
    opacities(steps, at).forEach((shown, i) => (staged[i].style.opacity = shown));
    return staged.find((el) => Number(el.dataset.step) === at && el.dataset.caption)?.dataset.caption;
  };
  return [svg, ...(total ? stepper(total, show, play) : [])];
}

function chartOf(sketch) {
  const { type, points, unit } = sketch;
  if (type === "bar" || type === "dot") {
    return [
      node("div", { class: `rows ${type}` }, ...tracks(points, type).map((point) =>
        node("div", { class: "row" },
          node("span", { class: "label", text: point.label }),
          node("span", { class: "track" }, node("span", { class: "mark", style: `--at: ${(point.at * 100).toFixed(1)}%` })),
          node("span", { class: "value", text: amount(point.value, unit) })))),
    ];
  }
  if (type === "line") {
    // The line keeps to the top 130 of 156 units, so a number under the lowest point clears the labels.
    const placed = lineOf(points, 320, 130, 26);
    return [
      node("svg:svg", { viewBox: "0 0 320 156", class: "line" },
        node("svg:polyline", { points: placed.map((point) => `${point.x.toFixed(1)},${point.y.toFixed(1)}`).join(" ") }),
        ...placed.flatMap((point) => [
          node("svg:circle", { cx: point.x.toFixed(1), cy: point.y.toFixed(1), r: 3 }),
          placed.length <= 7 &&
            node("svg:text", { x: point.x.toFixed(1), y: (point.y + (point.below ? 16 : -8)).toFixed(1), class: "value", text: amount(point.value, unit) }),
          node("svg:text", { x: point.x.toFixed(1), y: 150, text: point.label }),
        ])),
    ];
  }
  const slices = slicesOf(points, 50);
  const shade = (i) => `opacity: ${(1 - (i * 0.75) / Math.max(1, slices.length - 1)).toFixed(2)}`;
  return [
    node("div", { class: "pie" },
      node("svg:svg", { viewBox: "-52 -52 104 104" }, ...slices.map((slice, i) => slice.d && node("svg:path", { d: slice.d, style: shade(i) }))),
      node("ul", {}, ...slices.map((slice, i) =>
        node("li", {},
          node("span", { class: "swatch", style: shade(i) }),
          node("span", { text: `${slice.label}: ${amount(slice.value, unit)} (${Math.round(slice.share * 100)}%)` }))))),
  ];
}

function stackOf(sketch, play) {
  const frames = sketch.frames.map((frame) => node("div", { class: "frame" }, node("code", { text: frame.call }), node("span", { class: "returns" })));
  const show = (at) => {
    const { pushed, returned, said } = stackAt(sketch.frames, at);
    frames.forEach((frame, i) => {
      const done = i >= frames.length - returned;
      frame.classList.toggle("unseen", i >= pushed);
      frame.classList.toggle("done", done);
      frame.lastChild.textContent = done && sketch.frames[i].returns ? `returns ${sketch.frames[i].returns}` : "";
    });
    return said;
  };
  return [node("div", { class: "frames" }, ...frames), ...stepper(2 * frames.length, show, play)];
}

const SKETCHES = {
  drawing: drawingOf,
  chart: chartOf,
  stack: stackOf,
  flow: (sketch) => [node("ol", { class: "flow" }, ...sketch.steps.map((step, i) => node("li", { text: step, style: `--nth: ${i}` })))],
  compare: (sketch) => [
    node("div", { class: "compare" }, ...sketch.columns.map((column) =>
      node("div", {}, node("h4", { text: column.label }), node("ul", {}, ...column.items.map((item) => node("li", { text: item })))))),
  ],
};

function sketchOf(sketch, play) {
  const draw = Object.hasOwn(SKETCHES, sketch.kind) && SKETCHES[sketch.kind];
  if (!draw) return null;
  try {
    return node("figure", { class: `sketch ${sketch.kind}` }, sketch.title && node("figcaption", { text: sketch.title }), ...draw(sketch, play));
  } catch {
    // A sketch riddle.py did not write: the note and the other thoughts still show.
    return node("p", { class: "caption", text: "This sketch could not be shown." });
  }
}

function cardOf(thought, fresh) {
  const said = thought.messages.map((message) =>
    node("div", { class: `said ${message.by}` }, node("p", { text: message.text }), message.sketch && sketchOf(message.sketch, fresh && moves())));
  const id = { id: `thought-${thought.id}` };
  if (!thought.resolved) return node("aside", { class: fresh ? "thought fresh" : "thought", ...id }, ...said);
  const first = thought.messages[0].text;
  return node("details", { class: "thought", ...id }, node("summary", { text: first.length > 80 ? `${first.slice(0, 80)}...` : first }), ...said);
}

/** What this tab last showed, so a reload can tell a new thought from one already read. */
function remembered(key, value) {
  try {
    const before = JSON.parse(sessionStorage.getItem(key) ?? "null");
    if (value !== undefined) sessionStorage.setItem(key, JSON.stringify(value));
    return before;
  } catch {
    return null; // a browser that keeps nothing for this page: every load is a first one
  }
}

function show(page, markdown, thoughts) {
  const { body, goal } = setup(markdown);
  const { tops, leaves } = noteOf(body);
  const key = `riddle:${page.dataset.store}`;
  const marks = thoughts.map((thought) => `${thought.id}:${thought.messages.length}`);
  const before = remembered(key, marks);
  const fresh = (thought) => before !== null && !before.includes(`${thought.id}:${thought.messages.length}`);
  const texts = leaves.map((one) => one.el.textContent);
  const under = new Map();
  const lines = [];
  const whole = document.getElementById("whole");
  const loose = document.getElementById("loose");
  for (const thought of thoughts) {
    const card = cardOf(thought, fresh(thought));
    const found = thought.quote == null ? null : locate(texts, thought.quote);
    if (thought.quote == null) whole.append(card);
    else if (!found) loose.append(node("blockquote", { text: thought.quote }), card);
    else {
      const top = leaves[found.at(-1).leaf].top;
      under.set(top, [...(under.get(top) ?? []), card]);
      if (!thought.resolved) lines.push(...found.map((one) => rangeIn(leaves[one.leaf].el, one.start, one.end)));
    }
  }
  whole.hidden = whole.children.length < 2;
  loose.hidden = loose.children.length < 2;
  if (goal) document.getElementById("setup").append(node("p", { text: `Goal: ${goal}` }));
  document.getElementById("note").append(...tops.flatMap((top) => [top, ...(under.get(top) ?? [])]));
  if (globalThis.Highlight && CSS.highlights) CSS.highlights.set("riddle", new Highlight(...lines.filter(Boolean)));
  // A reload starts at the top: go back to where the reader was, then bring a new thought into view.
  addEventListener("pagehide", () => remembered(`${key}:y`, scrollY));
  scrollTo(0, remembered(`${key}:y`) ?? 0);
  document.querySelector(".thought.fresh")?.scrollIntoView({ block: "nearest", behavior: moves() ? "smooth" : "auto" });
}

async function start() {
  const page = document.getElementById("page");
  const read = (name) => fetch(encodeURIComponent(name), { cache: "no-store" });
  try {
    const [note, kept] = await Promise.all([read(page.dataset.note), read(page.dataset.store)]);
    if (!note.ok) throw new Error(`${page.dataset.note}: ${note.status}`);
    show(page, await note.text(), kept.ok ? ((await kept.json()).thoughts ?? []) : []);
  } catch (err) {
    const failed = document.getElementById("failed");
    failed.hidden = false;
    failed.textContent = `The note could not be read (${err.message}). Open this page with av page: it reads the note beside it.`;
  }
}

if (typeof document !== "undefined") start();
