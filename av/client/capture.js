// Capture: turning what the user pointed at into what a request carries. The decisions are plain
// functions with no DOM in them, so node runs them in tests; the shell reads the page for them.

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
