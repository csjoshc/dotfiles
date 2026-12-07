// How views name a task in little room, and the states each board column holds. A pure module: it
// imports nothing.

/**
 * The states each column of the board holds, in the board's words: the visible key over the columns.
 * The server's `rules` names the columns; this map is the one copy of what each column holds, so the
 * board's heads and their tooltips cannot drift apart.
 */
export const COLUMN_STATES = {
  todo: ["Ready", "Waiting", "Held"],
  working: ["Starting", "Working"],
  needs_you: ["Needs you", "Failed", "Stopped"],
  in_review: ["In review"],
  done: ["Done", "Cancelled"],
};

/** Whether more than one repo is shown (no repo filter active and the board holds several). */
export const severalRepos = (state) => !state.filters?.repo && (state.repos?.length ?? 0) > 1;

/**
 * A task's id as a view shows it: without the repo's prefix while one repo is shown (`several`
 * false), whole otherwise. The server's `short` is that tail with its dots as hyphens; where two
 * repos shared a tail it made `short` the whole id or the uid, and the id stays whole here too.
 */
export function shortId(task, several) {
  const short = task.short ?? "";
  if (several || !short || short.length >= task.id.length) return task.id;
  const tail = task.id.slice(task.id.length - short.length);
  return tail.replaceAll(".", "-") === short ? tail : task.id;
}
