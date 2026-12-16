// Shared SVG line drawings on a 16 by 16 grid, drawn in the text's colour.

// A copy icon and the check it becomes once the value is in the clipboard.
export const COPY = "M5.5 5.5h8v8h-8zM3.5 10.5h-.3A1.2 1.2 0 0 1 2 9.3V3.2A1.2 1.2 0 0 1 3.2 2h6.1a1.2 1.2 0 0 1 1.2 1.2v.3";
export const COPIED = "M3.5 8.5l3 3 6-6";
// A cross: Deny and toast close.
export const CROSS = "M4.5 4.5l7 7M11.5 4.5l-7 7";

// Each header control's line drawing on a 16 by 16 grid.
export const HEADER_ICONS = {
  // Three columns, one for each column's share.
  board: "M1.8 2.8h3.6v10.4H1.8zM6.2 2.8h3.6v7H6.2zM10.6 2.8h3.6v5h-3.6z",
  // Rows.
  list: "M2 4h12M2 8h12M2 12h12",
  // Two boxes an edge joins.
  graph: "M2 2.5h4v4H2zM10 9.5h4v4h-4zM6 4.5l4 5",
  // One block: the tasks as one list.
  none: "M2.5 4h11v8h-11z",
  // Two stacked blocks: the tasks under their epics.
  epic: "M2.5 3h11v4.4h-11zM2.5 8.6h11v4.4h-11z",
  // Three dots: more tools.
  more: "M3.5 8h.01M8 8h.01M12.5 8h.01",
  // A magnifier, its minus making the text smaller.
  "zoom-out": "M7 3.2a3.8 3.8 0 1 0 0 7.6 3.8 3.8 0 0 0 0-7.6zM9.8 9.8l3 3M5.6 7h2.8",
  // A back arrow around a dot: the text's own size again.
  "zoom-reset": "M12.5 8a4.5 4.5 0 1 1-1.3-3.2M12.5 2.5v2.3h-2.3",
  // The magnifier, its plus making the text larger.
  "zoom-in": "M7 3.2a3.8 3.8 0 1 0 0 7.6 3.8 3.8 0 0 0 0-7.6zM9.8 9.8l3 3M7 5.6v2.8M5.6 7h2.8",
  // A plus.
  plus: "M8 3.5v9M3.5 8h9",
};

// Each action verb's line drawing on a 16 by 16 grid.
export const ACTION_ICONS = {
  allow: "M3.5 8.5l3 3 6-7",
  cancel: "M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM6 6l4 4M10 6l-4 4",
  deny: CROSS,
  diff: "M8 3v5M5.5 5.5h5M5.5 12h5",
  merge: "M5 5.5v5M5 5.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM5 13.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM11 9a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM5 5.5c0 2 1.5 2 4.5 2",
  release: "M4 7.5h8v6H4zM6 7.5V5a2 2 0 0 1 3.9-.7",
  reopen: "M5.5 4.5l-3 3 3 3M2.5 7.5h7a3 3 0 0 1 0 6h-2",
  reply: "M6.5 4.5l-3.5 3 3.5 3M3 7.5h6a4 4 0 0 1 4 4v1",
  resume: "M5.5 3.5v9l7-4.5z",
  start: "M5.5 3.5v9l7-4.5z",
  stop: "M4.5 4.5h7v7h-7z",
  // Open: an arrow out of a box into a terminal.
  open: "M6.5 3H4v9h9V10.5M9.5 3.5H13v3.5M13 3.5L8 8.5",
  // Copy attach command: a clipboard.
  terminal: "M6 3.5H4v10h8v-10h-2M6 2.5h4v2H6z",
  trust_start: "M5.5 3.5v9l7-4.5z",
  try_again: "M12.5 8a4.5 4.5 0 1 1-1.3-3.2M12.5 3v2.5H10",
};

// A verb with no drawing of its own: one a later plan adds.
export const ACTION_OTHER = "M3.5 8h9M9 4.5L12.5 8 9 11.5";
