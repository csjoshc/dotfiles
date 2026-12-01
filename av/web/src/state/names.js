// How the List and the Graph name a task in little room. A pure module: it imports nothing.

/**
 * A task's id as a view shows it: without the repo's prefix while one repo is shown (`several`
 * false), whole otherwise. The server's `short` is that tail with its dots as hyphens; where two
 * repos shared a tail it made `short` the whole id or the uid, and the id stays whole here too.
 */
export function shortId(task, several) {
  const tail = task.id.slice(task.id.length - task.short.length);
  return !several && tail !== task.id && tail.replaceAll(".", "-") === task.short ? tail : task.id;
}

const WAITING = "Waiting on ";

/**
 * A state's label in one short line: a task waiting on several names the first and counts the rest
 * ("Waiting on 1a4.13 +2"). Any other label is the server's as it came (board/state.py `label`).
 */
export function brief(label) {
  if (!label?.startsWith(WAITING)) return label;
  const [first, ...rest] = label.slice(WAITING.length).split(", ");
  return rest.length ? `${WAITING}${first} +${rest.length}` : label;
}
