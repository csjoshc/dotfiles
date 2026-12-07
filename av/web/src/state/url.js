// The address: the part of the store's state the page's hash holds, so a reload or a link shows the
// same board. `encode` writes it and `decode` reads it back. The hash is the one input of the client
// that anyone can type, so decode answers the default for what it does not know. Of the client it
// imports only the time filter's values and the List's sorts, which the selectors own.
//
//   view=list&group=epic&sort=-title&graph-done=1&graph-fit=1&state=needs_you&repo=<key>&epic=<key>
//   &agent=<harness>&time=created-7d&q=<text>&task=<uid>&part=permission
//
// A default is left out; the first of each list is its default. The board grouping is the one
// exception: the address always names it, so a pick is kept and a link shows the grouping its
// sender saw. An address that names none decodes to no `group` key at all, and the store's default
// stands. The List's sort is its column's name, after a minus when it runs descending; bd ready
// order is the default, and a name the List does not sort by is dropped. `graph-done=1` shows the
// Graph's done tasks, which it hides by default, and `graph-fit=1` fits the Graph to its view.

import { LIST_SORT, LIST_SORTS, TIMES } from "./selectors.js";

const VIEWS = ["board", "list", "graph"];
/** The board's groupings: the first is no grouping. */
export const GROUPS = ["none", "epic"];
// The time filter is a date of the task and how far back: a value the selectors do not know must not
// reach them from a typed address. The state filter is a column, which the server's rules name: the
// address is read before they arrive, so the store checks it when the first snapshot brings them.
// The parts the drawer draws, each one a place it can open at.
const PARTS = ["head", "actions", "permission", "description", "ticket", "fields", "activity", "reply", "history"];
// A filter's key is its field's name. null: any text is a value (a column, a repo's key, an epic's, a harness).
const FILTERS = { state: null, repo: null, epic: null, agent: null, time: TIMES };

const known = (value, among, otherwise) => (among.includes(value) ? value : otherwise);

// A uid holds a slash and a search term a colon, and a hash may hold both, so they stay readable.
const escaped = (text) => encodeURIComponent(text).replace(/%2F/g, "/").replace(/%3A/g, ":");

export function encode(state) {
  const pairs = [];
  const put = (key, value) => {
    if (value) pairs.push(`${key}=${escaped(value)}`);
  };
  if (state.view !== VIEWS[0]) put("view", state.view);
  put("group", state.group);
  const sort = state.listSort;
  if (sort && !(sort.by === LIST_SORT.by && sort.way === LIST_SORT.way)) {
    put("sort", `${sort.way === "descending" ? "-" : ""}${sort.by}`);
  }
  if (state.graphDone) put("graph-done", "1");
  if (state.graphFit) put("graph-fit", "1");
  for (const field of Object.keys(FILTERS)) put(field, state.filters[field]);
  put("q", state.query);
  put("task", state.drawer?.uid);
  put("part", state.drawer?.part);
  return pairs.join("&");
}

// Takes the hash with or without its #. A key it does not know is dropped.
export function decode(hash) {
  // URLSearchParams never throws on a cut escape, and reads only the keys asked of it.
  const pairs = new URLSearchParams(hash.replace(/^#/, ""));
  const text = (key) => pairs.get(key) ?? "";
  const filters = {};
  for (const [field, among] of Object.entries(FILTERS)) {
    filters[field] = among ? known(text(field), among, "") : text(field);
  }
  const uid = text("task");
  const group = text("group");
  const sort = text("sort");
  const by = sort.replace(/^-/, "");
  return {
    view: known(text("view"), VIEWS, VIEWS[0]),
    // Only an address that names one of the two groupings carries the key: a hash with none, or with
    // a word the board does not know, leaves it out so the store's default stands. Never undefined:
    // initialState spreads this answer over its defaults.
    ...(GROUPS.includes(group) ? { group } : {}),
    ...(Object.hasOwn(LIST_SORTS, by) ? { listSort: { by, way: sort.startsWith("-") ? "descending" : "ascending" } } : {}),
    ...(text("graph-done") === "1" ? { graphDone: true } : {}),
    ...(text("graph-fit") === "1" ? { graphFit: true } : {}),
    filters,
    query: text("q"),
    drawer: uid ? { uid, part: known(text("part"), PARTS, null) } : null,
  };
}
