// Capture: turning what the user pointed at into what a request carries, and what the shell and
// the bridge in a framed page say to each other about it. A decision is a plain function with no
// DOM in it, so node runs it in tests. What reads a page, or draws over one, takes the page's nodes
// as arguments and touches the DOM only when called, so node can still import this file.

// The box that lays a text out: its nearest ancestor that is not a piece of a line. Two texts with
// the same one share a run of inline text.
const blockOf = (text) => {
  let element = text.parentElement;
  // `contents` has no box of its own; `inline-block` and its like sit in a line as a word does.
  while (element.parentElement && /^(inline|contents)/.test(getComputedStyle(element).display)) {
    element = element.parentElement;
  }
  return element;
};

// The text `root` shows, and where the two ends of `range` fall in it. One walk over the text nodes
// gives all three, so the offsets always index the text they come with. Not root.textContent: it
// also holds script and style source and hidden text. `neverShown` selects what else in `root` is
// never text the page shows. `root` is an element, or a whole document.
// The text is the page's own, but for one space put where two texts are laid out apart (two blocks,
// two table cells, two SVG labels) and neither has white space there. The pieces of one run of
// inline text are joined as they are, so a word written as two elements stays one word.
export function shownText(root, neverShown, range) {
  // A document has no owner: it makes its own walker.
  const owner = root.ownerDocument || root;
  const walker = owner.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, (node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      // A closed details renders none of what it holds but its summary. An element in there has no
      // box and is rejected below; bare text has only the details to ask, and that one is rendered.
      if (node.parentElement.matches("details:not([open])")) return NodeFilter.FILTER_REJECT;
      // Asked of each text's own element: visibility is inherited, and a child can turn it back on.
      const visible = getComputedStyle(node.parentElement).visibility === "visible";
      return visible ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
    }
    // An element with no box is not rendered, and neither is anything inside it: rejecting it
    // leaves all of that out. `display: contents` has no box of its own, but what it holds is laid out.
    const rendered = node.checkVisibility() || getComputedStyle(node).display === "contents";
    return node.matches(neverShown) || !rendered ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_SKIP;
  });
  const space = (character) => /\s/.test(character);
  let text = "", start = -1, end = 0, last = null;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const block = blockOf(node);
    if (text && block !== last && !space(text.slice(-1)) && !space(node.data.slice(0, 1))) text += " ";
    last = block;
    // Where the node begins: before the range (-1), inside it (0) or after it (1).
    const begins = range.comparePoint(node, 0);
    // The passage starts in the node the range starts in, or else with the first text that begins
    // inside the range: after a space put before that text, not with it.
    if (node === range.startContainer) start = text.length + range.startOffset;
    else if (start < 0 && begins >= 0) start = text.length;
    // It ends in the node the range ends in, or else with the last text that begins before the
    // range's end.
    if (node === range.endContainer) end = text.length + range.endOffset;
    else if (begins <= 0) end = text.length + node.length;
    text += node.data;
  }
  return { text, start: start < 0 ? text.length : start, end };
}

// The passage between two offsets of a text and the text on each side of it, each cut to its cap.
// `caps` is what the kinds registry allows a comment: {selection, prefix, suffix}, in characters.
export function cutPassage(text, start, end, caps) {
  return {
    exact: text.slice(start, Math.min(end, start + caps.selection)),
    // Not below 0: a negative index would count from the end of the text.
    prefix: text.slice(Math.max(0, start - caps.prefix), start),
    // From the end of what was selected, not from where the passage was cut.
    suffix: text.slice(end, end + caps.suffix),
  };
}

// The lines of its file that blocks of a doc span together, as a comment carries them: "12", or "12-14",
// from the block that starts first to the one that ends last. Each is a block's `data-sourcepos`, which
// cmark-gfm writes as <line>:<column>-<line>:<column>; what is not one is left out, and "" is the answer
// when none is. A block that ends at column 0 ends with the line before.
export function sourceLines(places) {
  let first = Infinity, last = 0;
  for (const place of places) {
    const found = /^(\d+):\d+-(\d+):(\d+)$/.exec(place ?? "");
    if (!found) continue;
    first = Math.min(first, Number(found[1]));
    last = Math.max(last, Number(found[2]) - (found[3] === "0" ? 1 : 0));
  }
  if (last < first) return "";
  return first === last ? `${first}` : `${first}-${last}`;
}

// The lines of its file a range of a doc covers: those of every block that holds text of the range,
// taken together. Not from the range's first text to its last: the page shows a footnote at its end,
// which the file has higher up. A text the range only touches is not in it: a triple-click ends its
// range at the start of the next block, and names one block all the same. "" when no text in the
// range is in a block that says where it is from.
export function linesOf(root, range) {
  const owner = root.ownerDocument || root;
  const walker = owner.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const held = owner.createRange();
  const places = new Set();
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.data.trim()) continue;
    held.selectNodeContents(node);
    // The text ends after the range starts, and starts before the range ends.
    const inside = range.compareBoundaryPoints(Range.END_TO_START, held) < 0
      && range.compareBoundaryPoints(Range.START_TO_END, held) > 0;
    if (inside) places.add(node.parentElement.closest("[data-sourcepos]")?.dataset.sourcepos);
  }
  return sourceLines(places);
}

// The attributes a page names an element by, for its tests first and then for itself.
const IDENTITY = ["data-testid", "data-test-id", "data-test", "data-cy", "data-qa", "name"];

// A class a person wrote reads as words: lower-case words joined by - or _, or one camelCase word.
// One with a digit or a hash in it (css-1q2w3e, sc-bdVaJa) is a build's, and the next build renames it.
const meaningful = (name) => /^(?:[a-z]+(?:[-_]+[a-z]+)*|[A-Za-z][a-z]+(?:[A-Z][a-z]+)*)$/.test(name);

const hex = (character) => `\\${character.codePointAt(0).toString(16)} `;
// A name as a CSS identifier, as the browser's CSS.escape writes one. Node has no CSS.escape.
const ident = (name) => name
  .replace(/[^\w\u0080-\uffff-]/g, (character) => (character < " " || character === "\x7f" ? hex(character) : `\\${character}`))
  .replace(/^(-?)(\d)/, (_, dash, digit) => dash + hex(digit))
  .replace(/^-$/, "\\-");
// A value as a CSS string.
const cssString = (value) => `"${value.replace(/["\\]|[\0-\x1f\x7f]/g, (character) => (
  character === '"' || character === "\\" ? `\\${character}` : hex(character)))}"`;

const classesOf = (facts) => facts.classes.filter(meaningful).slice(0, 2).map((name) => `.${ident(name)}`);

// The selectors an element can be named by without its place in the page, best first: its id, an
// identity attribute, its first meaningful class and its first two.
const named = (facts) => {
  const tag = ident(facts.tag);
  const classes = classesOf(facts);
  return [
    facts.id && `#${ident(facts.id)}`,
    ...IDENTITY.filter((name) => facts.attributes[name]).map((name) => `${tag}[${name}=${cssString(facts.attributes[name])}]`),
    classes.length > 0 && tag + classes[0],
    classes.length > 1 && tag + classes.join(""),
  ].filter(Boolean);
};

// The selector a request carries for an element, or null when none finds it alone. `chain` is the
// element and then each of its ancestors up to the page's root, each as {tag, id, attributes, classes,
// position}: `position` is its place among the children of its parent that have its tag, from 1, and 0
// when it is the only one. `matches(selector)` says how many elements of the page a selector matches.
// The first candidate that matches exactly one element is taken: a name of the element's own, then
// a path of places down from its nearest ancestor that has such a name, and last from the root, so
// an element with no name anywhere above it still gets one. One over `cap` is no candidate: cut, it
// would find nothing.
export function chooseSelector(chain, matches, cap) {
  const alone = (selector) => selector.length <= cap && matches(selector) === 1;
  let down = ""; // the places from the ancestor being tried down to the element
  for (const [depth, facts] of chain.entries()) {
    const root = depth === chain.length - 1;
    const from = named(facts).find(alone) ?? (root ? ident(facts.tag) : null);
    if (from && alone(from + down)) return from + down;
    down = ` > ${ident(facts.tag)}${facts.position ? `:nth-of-type(${facts.position})` : ""}${down}`;
  }
  return null;
}

// The role a tag has when the page gives it none. A tag that is not here has none worth a line.
const ROLES = {
  a: "link", button: "button", form: "form", h1: "heading", h2: "heading", h3: "heading", h4: "heading",
  h5: "heading", h6: "heading", img: "img", input: "textbox", "input:button": "button",
  "input:checkbox": "checkbox", "input:radio": "radio", "input:submit": "button", li: "listitem",
  main: "main", nav: "navigation", ol: "list", select: "combobox", table: "table", textarea: "textbox",
  ul: "list",
};

// What a request says of an element beside its selector: its tag and text, and bounded facts for
// the agent to find the code that renders it, each cut to its cap in `caps`. `facts` is what the
// adapter read: {chain, text, role, type, names, heading, inside}. `chain` is as for chooseSelector;
// `names` is what could name the element, best first; `inside` is the region around it as {tag, names},
// or null. A run of white space is the page's layout, not its text: it reads as one space.
export function describeElement(facts, caps) {
  const clean = (text) => text.replace(/\s+/g, " ").trim();
  const called = (names) => names.map(clean).find(Boolean) ?? "";
  const [own] = facts.chain;
  // The page's two outermost boxes say nothing of where an element is.
  const path = facts.chain.filter((step, depth) => depth === 0 || !["html", "body"].includes(step.tag))
    .map((step) => step.tag + (step.id ? `#${ident(step.id)}` : classesOf(step).join(""))).reverse().join(" > ");
  const region = facts.inside && [facts.inside.tag, called(facts.inside.names)];
  return {
    tag: own.tag.slice(0, caps.tag),
    text: clean(facts.text).slice(0, caps.text),
    role: clean(facts.role || ROLES[`${own.tag}:${facts.type}`] || ROLES[own.tag] || "").slice(0, caps.role),
    name: called(facts.names).slice(0, caps.name),
    // The end of a path is the element and what is nearest to it: that end is kept.
    path: path.slice(-caps.path),
    heading: clean(facts.heading).slice(0, caps.heading),
    inside: region ? (region[1] ? `${region[0]} "${region[1]}"` : region[0]).slice(0, caps.inside) : "",
  };
}

// What a click on `clicked` points at in `page`, or null for the page's own background. In an SVG
// drawing a shape says nothing by itself: the click points at the nearest group that holds text, a
// box with its label, or else at the drawing as a whole.
export function pickTarget(clicked, page) {
  if (clicked === page || !page.contains(clicked)) return null;
  let drawing = clicked.closest("svg");
  if (!drawing) return clicked;
  for (let outer = drawing; outer; outer = outer.parentElement.closest("svg")) drawing = outer;
  for (let part = clicked; part !== drawing; part = part.parentElement) {
    if (part.localName === "g" && part.textContent.trim()) return part;
  }
  return drawing;
}

// A part of a page with a name of its own, which says where an element in it is.
const REGIONS = "article, aside, details, dialog, fieldset, figure, footer, form, header, main, nav, section, svg, table, [role=dialog]";

// What a page calls an element, best first: its label, its alt text, its caption or heading, the
// label of a form field, its title.
const namesOf = (element) => {
  const labelledBy = (element.getAttribute("aria-labelledby") ?? "").split(/\s+/).filter(Boolean)
    .map((id) => element.ownerDocument.getElementById(id)?.textContent ?? "");
  return [
    element.getAttribute("aria-label"),
    labelledBy.join(" "),
    element.getAttribute("alt"),
    element.querySelector(":scope > :is(legend, caption, figcaption, summary, title, h1, h2, h3, h4, h5, h6)")?.textContent,
    element.labels?.[0]?.textContent,
    element.getAttribute("title"),
  ].map((name) => name ?? "");
};

// The adapter: reads an element of a page for chooseSelector and describeElement, and returns the
// two parts of a `picked` message. The shell calls it on a doc and the bridge on a framed page, each
// with its own `neverShown` (see shownText). `caps` is what the kinds registry allows an element.
// No decision is made here: what is read goes to the two functions as it is.
export function readElement(element, neverShown, caps) {
  const page = element.ownerDocument;
  const chain = [];
  for (let step = element; step; step = step.parentElement) {
    const alike = [...(step.parentElement?.children ?? [])].filter((child) => child.localName === step.localName);
    chain.push({
      tag: step.localName,
      id: step.id,
      attributes: Object.fromEntries(IDENTITY.map((name) => [name, step.getAttribute(name)])),
      classes: [...step.classList],
      position: alike.length > 1 ? alike.indexOf(step) + 1 : 0,
    });
  }
  // A selector the page cannot parse matches nothing.
  const matches = (selector) => { try { return page.querySelectorAll(selector).length; } catch { return 0; } };
  const whole = page.createRange();
  whole.selectNodeContents(element);
  // The last heading that starts before the element: the one it reads under.
  const above = [...page.querySelectorAll("h1, h2, h3, h4, h5, h6")]
    .filter((heading) => heading.compareDocumentPosition(element) & Node.DOCUMENT_POSITION_FOLLOWING);
  const region = element.parentElement?.closest(REGIONS);
  const { tag, text, ...description } = describeElement({
    chain,
    text: shownText(element, neverShown, whole).text,
    role: element.getAttribute("role") ?? "",
    type: element.getAttribute("type") ?? "",
    names: namesOf(element),
    heading: above.at(-1)?.textContent ?? "",
    inside: region ? { tag: region.localName, names: namesOf(region) } : null,
  }, caps);
  return { target: { selector: chooseSelector(chain, matches, caps.selector) ?? "", tag, text }, description };
}

// Draws the marks of an overlay: a box over each target a draft is about, and an outline around
// the element a click would point at. A target is an element or a range of the page. `layer` lies
// over the window and takes no clicks, so nothing of the page itself is changed. A target that has
// left the page, or shows nothing, gets no box.
export function drawMarks(layer, drafted, hovered) {
  const boxes = (target, kind) => {
    // An element is marked whole; a range by each line of its text.
    const rects = target.nodeType ? [target.getBoundingClientRect()] : [...target.getClientRects()];
    return rects.filter((rect) => rect.width > 0 && rect.height > 0).map((rect) => {
      const box = layer.ownerDocument.createElement("div");
      box.className = `av-mark av-${kind}`;
      Object.assign(box.style, {
        left: `${rect.left}px`, top: `${rect.top}px`, width: `${rect.width}px`, height: `${rect.height}px`,
      });
      return box;
    });
  };
  layer.replaceChildren(...drafted.flatMap((target) => boxes(target, "draft")), ...(hovered ? boxes(hovered, "hover") : []));
}

// Calls `draw` whenever the marks may no longer be where their targets are: something scrolled,
// the window was resized, or `root` changed size as its content was laid out again.
export function onMoved(root, draw) {
  const view = root.ownerDocument.defaultView;
  view.addEventListener("scroll", draw, { capture: true, passive: true });
  view.addEventListener("resize", draw);
  new view.ResizeObserver(draw).observe(root);
}

// The two parts of a `picked` message, and the fields of each: what finds the element, and what is
// said of it.
const TARGET = ["selector", "tag", "text"];
const DESCRIPTION = ["role", "name", "path", "heading", "inside"];

// The fields of one part of a message, when the part holds each of them as a string within its
// cap in `caps`; null when it does not.
const strings = (part, fields, caps) => {
  if (!part || typeof part !== "object") return null;
  const within = fields.every((field) => typeof part[field] === "string" && part[field].length <= caps[field]);
  return within ? Object.fromEntries(fields.map((field) => [field, part[field]])) : null;
};

// The route a message says its page was on, as the part of the checked message that holds it: {route}
// for a string within `cap`, {} for a message that names none, as a doc's own capture does, and null
// for any other value.
const routeOf = (data, cap) => {
  if (data.route === undefined) return {};
  return typeof data.route === "string" && data.route.length <= cap ? { route: data.route } : null;
};

// The fields of an ask, as a board button holds them. `request` is the id of the permission request an
// Allow or a Deny answers, as the card showed it, and "" on any other button.
const ASK = ["verb", "bead", "detail", "request"];

// A message from a framed page as the shell takes it, or null for one it drops. Any script in the
// frame can post one, so a message is page data: it is one of the seven types the bridge sends, each
// value it holds is a string within its cap, and only the fields of its shape come through. `caps`
// is what the kinds registry allows each kind: {comment: {selection, prefix, suffix, route}, element: {...}}.
// `press` is {verbs, caps}: the verbs a board button may hold and the caps of a press's fields, given
// only by the shell of a board page: without it an `asked` message is dropped like any unknown type.
// A press has no route of its own to cap, so the route beside one is held to a comment's cap.
export function bridgeMessage(data, caps, press) {
  if (!data || typeof data !== "object") return null;
  if (data.type === "ready" || data.type === "escape" || data.type === "pick-toggle") return { type: data.type };
  if (data.type === "open") {
    // The address of a page a link names, for the shell to follow itself. Held to a route's cap:
    // it is what the shell checks against its own before it moves, not a destination it takes.
    return typeof data.url === "string" && data.url.length <= caps.comment.route ? { type: "open", url: data.url } : null;
  }
  if (data.type === "asked") {
    if (!press) return null;
    const ask = strings(data.ask, ASK, press.caps);
    // Its four fields and no other: a button holds nothing else, so more is not a button's press.
    const known = ask && Object.keys(data.ask).length === ASK.length && press.verbs.includes(ask.verb);
    const route = routeOf(data, caps.comment.route);
    return known && ask.bead.trim() && route ? { type: "asked", ask, ...route } : null;
  }
  if (data.type === "selected") {
    const { selection, prefix, suffix } = caps.comment;
    const passage = strings(data.passage, ["exact", "prefix", "suffix"], { exact: selection, prefix, suffix });
    const route = routeOf(data, caps.comment.route);
    // White space alone is nothing the agent could find.
    return passage && passage.exact.trim() && route ? { type: "selected", passage, ...route } : null;
  }
  if (data.type !== "picked") return null;
  const target = strings(data.target, TARGET, caps.element);
  const description = strings(data.description, DESCRIPTION, caps.element);
  const route = routeOf(data, caps.element.route);
  // An element with neither a selector nor text is one the agent could not find, and the registry
  // would not file.
  const found = target && (target.selector || target.text.trim());
  return found && description && route ? { type: "picked", target, description, ...route } : null;
}

// Whether a key press is the Comment toggle's key, `c`, as the user means it: a bare one. A
// modifier held makes it the page's own shortcut, and one pressed in a field is a letter typed.
export function pickKey(event) {
  return (
    event.key === "c" && !event.metaKey && !event.ctrlKey && !event.altKey &&
    !(event.target instanceof Element && event.target.closest("input, textarea, select, [contenteditable]"))
  );
}

// Whether a comment keeps the route its page was on when it was made. One on an app does: the route
// tells the app's screens apart. One on an HTML page does only when a link has taken the frame to
// another file of the page's directory: the comment is filed in the thread of the file the page was
// opened for, and the route is all that names the file it was made on. `opened` is the path of the
// file the page was opened for, as the frame's address spells it; an app has none.
export const keepsRoute = (route, app, opened) => app || (route ?? opened).split(/[?#]/)[0] !== opened;

// Whether the shell of a board takes an `asked` report: only one made on the file the page was opened
// for (`opened`, as for keepsRoute). A link can take the frame to another HTML file of the board's
// directory, and that file is not the board: nothing it reports is a press on a board button. A report
// that names no route is not taken either: the bridge names one with every ask. The frame is on another
// origin, so the route is what its page says and not what the shell saw: this keeps out a page whose
// bridge reports honestly, and not a script that names the board's route.
export const takesAsk = (route, opened) => typeof route === "string" && route.split(/[?#]/)[0] === opened;

// The request a checked `selected` or `picked` message is about: its kind, and its arguments under
// the names the kinds registry gives them. A value the page did not have is no argument, so an
// element no selector finds alone is filed without one, and a message with no route makes a request
// with none. `lines` is what a doc's shell adds to its own message once it is checked (linesOf): a
// frame's message holds none, since only the fields of its shape come through the check.
export function requestFor(message) {
  const { route } = message;
  if (message.type === "selected") {
    const { exact, prefix, suffix } = message.passage;
    const lines = message.lines ? { lines: message.lines } : {};
    return { kind: "comment", args: { selection: exact, prefix, suffix, ...lines, ...(route ? { route } : {}) } };
  }
  const held = Object.entries({ ...message.target, ...message.description, route }).filter(([, value]) => value);
  return { kind: "element", args: Object.fromEntries(held) };
}

// What the shell posts for a checked `asked` message whose verb is a step the server runs: the verb
// and the bead, and for an Allow or a Deny the request the card showed, so the press answers that one
// and never a newer one. The server builds the call from those, so the command the page shows beside
// the button and the route it says it is on are never sent.
export const stepBody = (message) => ({
  verb: message.ask.verb, bead: message.ask.bead, ...(message.ask.request ? { request: message.ask.request } : {}),
});

// The verb of a board's Merge button. A press on it runs nothing and files nothing: the shell opens
// the merge section of its panel for the bead.
export const MERGE = "merge";

// The section of the panel a press on a board button opens for its bead, running nothing itself: the
// merge's, the Start's (its harness picker) for Start and Trust and start, the Cancel's. "" for a step
// the server runs at once.
const SECTIONS = { merge: "merge", start: "start", trust_start: "start", cancel: "cancel" };
export const sectionOf = (message) => SECTIONS[message.ask.verb] ?? "";

const isText = (value) => typeof value === "string";

// What the Start section is open for: the bead a press named, and what the server read for it
// (act.start_plan): each harness with why it cannot start here ("" when it can), the one chosen first,
// and the folder each asks to trust first. null for an answer of another shape. All of it is text to show.
export function startPlanOf(bead, answer) {
  if (!answer || typeof answer !== "object" || !Array.isArray(answer.harnesses) || !isText(answer.chosen)) return null;
  const harnesses = answer.harnesses.map((row) => (row && isText(row.name) && isText(row.available)
    ? { name: row.name, available: row.available } : null));
  const trust = answer.trust && typeof answer.trust === "object" ? answer.trust : null;
  if (!harnesses.length || harnesses.includes(null) || !trust || !Object.values(trust).every(isText)) return null;
  // The board's words for each verb a press may post: the button names the verb it posts even when
  // no action the task offers spells it. A server before #722 sends none (verbs null: the action's
  // own words stand); words of another shape are no plan.
  const verbs = answer.verbs ?? null;
  if (verbs !== null && (typeof verbs !== "object"
    || !["start", "trust_start"].every((verb) => isText(verbs[verb]?.label) && isText(verbs[verb]?.tip)))) return null;
  return { bead, harnesses, chosen: answer.chosen, trust: { ...trust },
    verbs: verbs && { start: { ...verbs.start }, trust_start: { ...verbs.trust_start } } };
}

// What the Start section's button posts for the harness picked: Trust and start, with the folder the
// section showed, when that harness asks to trust one first, else Start. The server reads the trust
// again, and refuses when the folder it names is not the one shown.
export function startBody(starting, harness) {
  const folder = Object.hasOwn(starting.trust, harness) ? starting.trust[harness] : null;
  return folder === null
    ? { verb: "start", bead: starting.bead, harness }
    : { verb: "trust_start", bead: starting.bead, harness, folder };
}

// What the Cancel section is open for: the bead a press named, and what the server read a Cancel of it
// would do (act.cancel_plan). null for an answer of another shape.
export function cancelPlanOf(bead, answer) {
  if (!answer || typeof answer !== "object" || typeof answer.agent !== "boolean") return null;
  const pull = answer.pull;
  const pullOk = pull === null || (pull && Number.isInteger(pull.number) && pull.number > 0 && isText(pull.url));
  if (!pullOk || !isText(answer.worktree) || !isText(answer.branch) || !Array.isArray(answer.kept) || !answer.kept.every(isText)) return null;
  return { bead, agent: answer.agent, pull: pull && { number: pull.number, url: pull.url }, worktree: answer.worktree,
    kept: [...answer.kept], branch: answer.branch };
}

// What the Cancel section says a Cancel will do, one sentence a line, from what the server read.
export function cancelSays(plan) {
  const kept = plan.kept.length ? `is kept: it holds files that are not committed: ${plan.kept.join(", ")}.` : "is removed.";
  return [
    plan.agent ? "Its agent is stopped." : "No agent runs it.",
    plan.pull ? `Pull request #${plan.pull.number} is closed.` : "It has no open pull request.",
    plan.worktree ? `Its worktree at ${plan.worktree} ${kept}` : "It has no worktree.",
    ...(plan.branch ? [`Its branch ${plan.branch} stays, here and on GitHub.`] : []),
  ];
}

// What the Cancel section's Confirm posts: the verb and the bead. The server reads everything again.
export const cancelBody = (cancelling) => ({ verb: "cancel", bead: cancelling.bead });

// What the merge section of the panel is open for: the bead a press named, and the pull request the
// server answered for it, as {repo, base, number, title, state}. null for an answer of another shape.
// Only the bead is the page's; the pull is what the server read from gh, and it is text to show.
// `passkey` is the passkey step of its Confirm, when the server answered one (passkeyOf).
const PULL_TEXT = ["repo", "base", "title", "state"];
export function mergeOf(bead, answer) {
  if (!answer || typeof answer !== "object") return null;
  if (!Number.isInteger(answer.number) || answer.number < 1) return null;
  if (!PULL_TEXT.every((name) => typeof answer[name] === "string")) return null;
  const { repo, base, number, title, state } = answer;
  const passkey = passkeyOf(answer.passkey);
  return { bead, pull: { repo, base, number, title, state }, ...(passkey ? { passkey } : {}) };
}

// The passkey step the server answered with a pull (_pull in routes/board_posts.py): why Merge cannot run
// here ("" when it can), whether a passkey is registered, the challenge a Confirm's window answers, and
// while none is registered the challenge of the window that registers one. Each challenge is base64url
// and goes into the window's address. null for anything else.
const TICKET = /^[A-Za-z0-9_-]{43}$/;
export function passkeyOf(step) {
  if (!step || typeof step !== "object" || typeof step.ready !== "string" || typeof step.registered !== "boolean") return null;
  if (!TICKET.test(step.ticket) || !(step.registered ? step.register === "" : TICKET.test(step.register))) return null;
  return { ready: step.ready, registered: step.registered, ticket: step.ticket, register: step.register };
}

// Where the passkey window for a challenge is: the shell port under localhost, the origin the RP ID
// allows (passkey.py). The shell's own port, so no address a page wrote is opened.
export const passkeyWindow = (shellPort, ticket) => `http://localhost:${shellPort}/passkey/${ticket}`;

// What Confirm posts: the bead, the number of the pull request the panel showed, and the passkey
// challenge its window answers. The server merges that number only while the bead still tracks it,
// reads everything else again, and waits for the window's answer.
export const confirmBody = (merging) => ({
  bead: merging.bead, number: merging.pull.number, ...(merging.passkey ? { ticket: merging.passkey.ticket } : {}),
});

// What a phase quotes of the request it answers: the comment, cut to one line, then where it
// pointed — the summary the panel gives the request and the region or route around it. A page
// re-renders, so a reply that names only its phase loses what it was about. `summaries` is the
// kinds registry's {kind: [arg names]}: the first arg a request holds is its summary.
export function quoteRequest(request, summaries) {
  const clip = (text, cap) => (text.length > cap ? `${text.slice(0, cap - 1)}…` : text);
  const args = request.args || {};
  const names = summaries[request.kind] || [];
  const about = names.map((name) => args[name]).find((value) => typeof value === "string" && value) || "";
  const where = [about, args.inside, args.heading, args.route]
    .filter((value) => typeof value === "string" && value.trim())
    .map((value) => clip(value.replace(/\s+/g, " ").trim(), 80));
  const said = clip((request.text || "").replace(/\s+/g, " ").trim(), 160);
  return `"${said}"` + (where.length ? ` — ${[...new Set(where)].join(" · ")}` : "");
}

// Whether two targets are one: the same passage with the same text around it, or the same element.
// The bridge keeps what it reported, and finds among it the targets a `highlight` names.
export const sameTarget = (one, other) => ["exact", "prefix", "suffix", ...TARGET].every((field) => one[field] === other[field]);

// Every message for the frame is built below, with the one origin it may go to: the frame's own, so
// a frame that has left for another origin is told nothing. A message holds no address, no page id
// and nothing of the thread: the frame learns nothing about the shell from it.

// What the shell tells the bridge once the bridge is ready: the caps to cut what it captures to, and
// how the page takes clicks. `pick`: a click points at an element. `interact`: it reaches the page.
// `press` is the caps of a press on a board button, for a board's bridge alone: a bridge that was
// given none reports no press.
export function initMessage(frameOrigin, limits, mode, press) {
  return { message: { type: "init", limits, mode, ...(press ? { press } : {}) }, origin: frameOrigin };
}

// What the server answered a step with, for the page to show on the button that was pressed: the
// step, whether bd did it, and what bd said. The words are bd's: text for the page, never markup.
export function answeredMessage(frameOrigin, step, answer) {
  const done = answer?.done === true;
  const said = typeof answer?.said === "string" ? answer.said : "";
  return { message: { type: "answered", verb: step.verb, bead: step.bead, done, said }, origin: frameOrigin };
}

// How the page takes clicks from now on.
export function modeMessage(frameOrigin, value) {
  return { message: { type: "mode", value }, origin: frameOrigin };
}

// The theme the user chose with the panel's toggle: "light", "dark", or "" for the system's.
export function themeMessage(frameOrigin, value) {
  return { message: { type: "theme", value }, origin: frameOrigin };
}

// The targets to mark in the page: the one of each draft, as the bridge reported it, and so of no
// draft that was removed or sent. What the user wrote about a target is not in it.
export function highlightMessage(frameOrigin, drafts) {
  const targets = drafts.map(({ kind, args }) => (kind === "comment"
    ? { exact: args.selection, prefix: args.prefix, suffix: args.suffix }
    : Object.fromEntries(TARGET.map((field) => [field, args[field] ?? ""]))));
  return { message: { type: "highlight", targets }, origin: frameOrigin };
}
