// The board's calls to its server. Each goes under the page's own /p/<signed id> path: the shell is
// served there, and the signed id in it is the page's whole capability.

/** The page's path with no slash at its end: every route of the board follows it. */
export const base = location.pathname.replace(/\/+$/, "");

/** How long a read or post waits for the server before giving up. */
export const TIMEOUT_MS = 15_000;

function timed(signal, ms = TIMEOUT_MS) {
  const limit = AbortSignal.timeout(ms);
  return signal ? AbortSignal.any([signal, limit]) : limit;
}

async function read(route, { signal } = {}) {
  const answer = await fetch(`${base}/${route}`, { signal: timed(signal) });
  if (!answer.ok) throw new Error(`${route}: the server answered ${answer.status}`);
  return answer.json();
}

/** The whole board, `{version, repos, tasks, epics}`. Rejects when the server gives none. */
export const board = (options) => read("board.json", options);

/** task.json of the task `view` is of: what its drawer shows beyond the view. Rejects like `board`. */
export const task = (view, options) => read(`task.json?${new URLSearchParams({ repo: view.repo, bead: view.id })}`, options);

/** The stamp of the client the server serves now, or "" when it cannot be read. */
export async function build({ signal } = {}) {
  try {
    const answer = await fetch(`${base}/web/stamp`, { cache: "no-store", signal: timed(signal) });
    return answer.ok ? (await answer.text()).trim() : "";
  } catch {
    return "";
  }
}

/**
 * POST `body` as JSON to a route of the board (`/act`, `/reply`, `/create`, ...) and answer what the
 * server said, an object such as `{done, said}`. A body that holds `task`, a task's view, is sent
 * with that task's `repo` and `bead` in its place, which is how every route names a task.
 * It never rejects: a refusal and a server that does not answer both read `{done: false, said}`,
 * so a caller has one answer to show.
 * @param {string} route
 * @param {{task?: {repo: string, id: string}} & Record<string, unknown>} [body]
 * @param {{signal?: AbortSignal, ms?: number}} [options] `ms` replaces the default budget for one request
 */
export async function post(route, { task: about, ...body } = {}, { signal, ms } = {}) {
  const named = about ? { repo: about.repo, bead: about.id } : {};
  try {
    const answer = await fetch(`${base}${route}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...named, ...body }),
      signal: timed(signal, ms),
    });
    if (answer.ok) return await answer.json();
    // A refusal's body is {done: false, said}: the server's reason. Anything else is read as text.
    const text = (await answer.text()).trim();
    let said = "";
    try { said = JSON.parse(text)?.said ?? ""; } catch { /* not the refusal shape */ }
    return { done: false, said: said || text || `The server answered ${answer.status}` };
  } catch {
    return { done: false, said: "The server did not answer" };
  }
}
