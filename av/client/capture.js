// Capture: turning what the user pointed at into what a request carries, and what the shell and
// the bridge in a framed page say to each other about it. A decision is a plain function with no
// DOM in it, so node runs it in tests. What reads a page takes the page's nodes as arguments and
// touches the DOM only when called, so node can still import this file.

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

// A message from a framed page as the shell takes it, or null for one it drops. Any script in the
// frame can post one, so a message is page data: it is one of the three types the bridge sends, a
// passage and its context are strings within `caps`, and only the fields of that shape come through.
export function bridgeMessage(data, caps) {
  if (!data || typeof data !== "object") return null;
  if (data.type === "ready" || data.type === "escape") return { type: data.type };
  if (data.type !== "selected" || !data.passage || typeof data.passage !== "object") return null;
  const { exact, prefix, suffix } = data.passage;
  const within = (value, cap) => typeof value === "string" && value.length <= cap;
  if (!within(exact, caps.selection) || !within(prefix, caps.prefix) || !within(suffix, caps.suffix)) return null;
  // White space alone is nothing the agent could find.
  return exact.trim() ? { type: "selected", passage: { exact, prefix, suffix } } : null;
}

// What the shell tells the bridge once the bridge is ready: the caps to cut a passage to and how the
// page takes clicks. `interact`: they reach the page.
// Every message for the frame is built here, with the one origin it may go to: the frame's own, so a
// frame that has left for another origin is told nothing. A message holds no address, no page id and
// nothing of the thread: the frame learns nothing about the shell from it.
export function initMessage(frameOrigin, limits) {
  return { message: { type: "init", limits, mode: "interact" }, origin: frameOrigin };
}
