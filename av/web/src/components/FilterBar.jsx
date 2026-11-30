// The board's filter: the text input, then one Base UI Select per facet — state, repo, epic, agent
// and the time of a task — each listing "Any" (the repo's "All repos") and then only the values
// left among the tasks the other filters pass, each with its count. The totals read the share of
// the tasks shown, and Clear empties the text and every select at once.
import { useRef } from "react";
import { Select } from "@base-ui/react/select";
import { totals } from "../state/selectors.js";
import { setFilter, setQuery } from "../state/store.js";
import "./FilterBar.css";

// The facets in the order the bar draws them: their field, their visible name, and the word their
// "Any" reads.
const FIELDS = [
  ["state", "State", "Any"],
  ["repo", "Repo", "All repos"],
  ["epic", "Epic", "Any"],
  ["agent", "Agent", "Any"],
  ["time", "Activity", "Any"],
];

// What a facet's value reads in its select: a column or a time as words, and the taskless values
// named for their field.
function shown(field, value, name) {
  if (value === "none") return field === "epic" ? "(no epic)" : "(no agent)";
  if (field === "state" || field === "time") return value.replace(/[_-]/g, " ");
  return name;
}

/**
 * One facet: the field's name beside a select whose items are the facet's values left, each with
 * its count. A value the board still filters on stays listed at 0, so the select keeps reading it.
 */
function Facet({ field, title, any, values, chosen, dispatch }) {
  const items = { "": any };
  for (const { value, name, count } of values) items[value] = `${shown(field, value, name)} (${count})`;
  return (
    <span className="filter-facet">
      <b className="filter-name">{title}</b>
      <Select.Root
        items={items}
        value={chosen}
        onValueChange={(value) => dispatch(setFilter(field, value ?? ""))}
      >
        <Select.Trigger
          id={`filter-${field}`}
          className="filter-select"
          aria-label={`${title}: ${items[chosen] ?? chosen}`}
        >
          <Select.Value />
          <svg className="filter-caret" viewBox="0 0 16 16" aria-hidden="true">
            <path d="M4 6l4 4 4-4" />
          </svg>
        </Select.Trigger>
        <Select.Portal>
          {/* Not the library's item-over-trigger layout: the options above the chosen one would
              land under the header. The menu opens below the trigger instead. */}
          <Select.Positioner side="bottom" align="start" sideOffset={4} alignItemWithTrigger={false}>
            <Select.Popup id={`filter-${field}-menu`} className="filter-menu">
              <Select.Item value="" data-value="" className="filter-option">
                <Select.ItemText>{any}</Select.ItemText>
              </Select.Item>
              {values.map(({ value, name, count }) => (
                <Select.Item key={value} value={value} data-value={value} className="filter-option">
                  <Select.ItemText>
                    {shown(field, value, name)} <span className="filter-n">({count})</span>
                  </Select.ItemText>
                </Select.Item>
              ))}
            </Select.Popup>
          </Select.Positioner>
        </Select.Portal>
      </Select.Root>
    </span>
  );
}

// The longest text the filter takes.
const LIMIT = 200;

export function FilterBar({ state, dispatch, tasks, facets }) {
  const input = useRef(null);
  const filtered = Object.values(state.filters).some(Boolean) || Boolean(state.query);
  const count = totals(state.tasks, tasks);
  return (
    <div id="filter-row">
      <div id="filter-bar">
        <input
          ref={input}
          id="filter-input"
          aria-label="Filter tasks"
          placeholder="Filter… e.g. repo:dotfiles state:review"
          maxLength={LIMIT}
          value={state.query}
          onChange={(event) => dispatch(setQuery(event.target.value.slice(0, LIMIT)))}
        />
        {FIELDS.map(([field, title, any]) => (
          <Facet
            key={field}
            field={field}
            title={title}
            any={any}
            values={facets[field]}
            chosen={state.filters[field]}
            dispatch={dispatch}
          />
        ))}
        {filtered && (
          <button
            type="button"
            id="filter-clear"
            onClick={() => {
              for (const [field] of FIELDS) dispatch(setFilter(field, ""));
              dispatch(setQuery(""));
              // The button unmounts with the last filter; the focus it held goes to the field,
              // not the page.
              input.current?.focus();
            }}
          >
            Clear
          </button>
        )}
      </div>
      <span id="filter-totals">
        {count.shown} of {count.total} tasks
      </span>
    </div>
  );
}
