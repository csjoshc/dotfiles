// Canonical task-view factory matching `avlib/views.py`'s `task_view` shape, shared across vitest suites.

export const RULES = {
  columns: ["todo", "working", "needs_you", "in_review", "done"],
  done_days: 7,
  text_cap: 10_000,
};

/**
 * Build a settled task view matching `avlib/views.py`'s `task_view` contract.
 * `idOrUid` may be `"repo/bead"` (splits into `repo` and `id`) or `"bead"` (defaults `repo` to `"r1"`).
 * @param {string | number} idOrUid
 * @param {Record<string, unknown>} [over]
 */
export function view(idOrUid, over = {}) {
  const raw = String(idOrUid);
  const slash = raw.indexOf("/");
  const repo = over.repo ?? (slash >= 0 ? raw.slice(0, slash) : "r1");
  const id = over.id ?? (slash >= 0 ? raw.slice(slash + 1) : raw);
  const uid = over.uid ?? `${repo}/${id}`;
  const short = id.replace(/^[a-z0-9]+-/, "").replaceAll(".", "-");
  return {
    uid,
    repo,
    id,
    short,
    title: `Task ${id}`,
    state: "ready",
    substate: "",
    column: "todo",
    label: "Ready",
    line: "",
    agent: null,
    harness: "",
    actions: [],
    primary: "",
    request: null,
    denied: null,
    epic: null,
    is_epic: false,
    priority: 2,
    labels: [],
    ready: true,
    blocked: 0,
    blocked_by: "",
    needs: [],
    layer: 0,
    dependents: [],
    pr: null,
    summary: "",
    ticket: false,
    created: "2026-11-01T00:00:00Z",
    updated: "2026-11-01T00:00:00Z",
    closed: "",
    close_reason: "",
    ...over,
  };
}

export const task = view;
