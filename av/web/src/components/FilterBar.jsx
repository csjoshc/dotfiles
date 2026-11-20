// The board's filter. A stub: the text input, wired to the store's query.
import { setQuery } from "../state/store.js";

export function FilterBar({ state, dispatch }) {
  return (
    <div id="filter-bar">
      <input
        id="filter-input"
        aria-label="Filter tasks"
        value={state.query}
        onChange={(event) => dispatch(setQuery(event.target.value))}
      />
    </div>
  );
}
