// The board's rules as the server states them once, in a snapshot's `rules` (routes/board_api.py):
// the columns in order, how long Done keeps a closed task, and the most characters a reply holds.
// Every reader of a rule asks here, so the client restates none. It imports nothing.

const DAY = 24 * 60 * 60 * 1000;

/** The board's columns in order, the values of a task's `column`; none before the first snapshot. */
export const columnsOf = (rules) => rules?.columns ?? [];

/** How many days the Done column keeps a closed task. */
export const doneDays = (rules) => rules?.done_days;

/** The Done window in milliseconds; no limit before the first snapshot. */
export const doneWindow = (rules) => (rules ? doneDays(rules) * DAY : Infinity);

/** The most characters a reply holds; no limit before the first snapshot, as the server still checks. */
export const textCap = (rules) => rules?.text_cap ?? Infinity;
