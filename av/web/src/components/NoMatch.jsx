// The no-match line shared by the board views: what the filter left out, the totals of what it
// matched, and the way out - Clear every constraint, or Widen by dropping the narrowest one
// (the search first, then one facet). One implementation: List and Graph had copies that had
// already diverged on when Widen is offered for a search-only filter.
import { setFilter, setQuery } from "../state/store.js";

/** What the filter left out, for the no-match line: each chosen facet and the search text. */
export function filteredOut(state) {
  const said = Object.entries(state.filters)
    .filter(([, value]) => value)
    .map(([field, value]) => `${field} ${value}`);
  if (state.query.trim()) said.push(`search "${state.query.trim()}"`);
  return said;
}

/** Clear every facet and the search. */
export function clearFilters(filters, dispatch) {
  for (const field of Object.keys(filters)) dispatch(setFilter(field, ""));
  dispatch(setQuery(""));
}

/** Drop the narrowest active constraint: the search first, then the first chosen facet. */
export function widen(state, dispatch) {
  if (state.query) return dispatch(setQuery(""));
  const [field] = Object.entries(state.filters).find(([, value]) => value) ?? [];
  if (field) dispatch(setFilter(field, ""));
}

export const NoMatch = ({ state, dispatch, prefix }) => {
  const said = filteredOut(state);
  return (
    <div id={`${prefix}-no-match`} className="board-state">
      <p>{said.length ? `No task matches the filter: ${said.join(", ")}.` : "No task matches the filter."}</p>
      {/* Announced as it changes, like the board's: a filter that leaves nothing says so unasked. */}
      <span id={`${prefix}-no-match-totals`} aria-live="polite">
        0 of {state.tasks.length} tasks
      </span>
      <button type="button" id={`${prefix}-clear`} onClick={() => clearFilters(state.filters, dispatch)}>
        Clear
      </button>
      {(state.query || said.length > 1) && (
        <button type="button" id={`${prefix}-widen`} onClick={() => widen(state, dispatch)}>
          Widen
        </button>
      )}
    </div>
  );
};
