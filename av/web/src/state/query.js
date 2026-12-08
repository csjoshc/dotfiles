// The board's filter text, read into terms. A pure module: it imports nothing.

/**
 * @typedef {{repo: string, epic: string}} Names A task's repo name and epic title ("" with no
 *   epic): the task itself holds only their keys.
 * @typedef {{field: string, value: string, matches: (task: object, names: Names) => boolean}} Term
 */

/** The text of a task that a `field:value` term reads. */
const FIELDS = {
  state: (task) => `${task.column} ${task.state}`,
  repo: (task, names) => names.repo,
  epic: (task, names) => names.epic,
  agent: (task) => (task.agent ? task.agent.label : ""),
  id: (task) => task.id,
};
/** The text a bare term reads: the task's id and title, its epic, the first lines of its
 *   description, its card line (a failure's cause) and its pull request's number. */
const bare = (task, names) =>
  `${task.id} ${task.title} ${names.epic} ${task.summary ?? ""} ${task.line ?? ""} ${task.pr?.number ?? ""}`;

/**
 * The terms of a filter text, one per word; a task passes the text when every term matches it.
 * A term looks for its value as a substring, in any case. A word whose field is not in FIELDS is
 * a bare term, colon included, and a field with no value yet is no term, so text that is half
 * typed does not empty the board.
 * @param {string} text
 * @returns {Term[]}
 */
export function parseQuery(text) {
  const terms = [];
  for (const word of text.toLowerCase().split(/\s+/)) {
    const cut = word.indexOf(":");
    // Its own keys only: `constructor:x` names no field.
    const field = cut > 0 && Object.hasOwn(FIELDS, word.slice(0, cut)) ? word.slice(0, cut) : "";
    const value = field ? word.slice(cut + 1) : word;
    const read = field ? FIELDS[field] : bare;
    const matches = (task, names) => read(task, names).toLowerCase().includes(value);
    if (value) terms.push({ field, value, matches });
  }
  return terms;
}
