// How views name a task in little room. A pure module: it imports nothing.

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
