// The board's filter: the text input, then one Base UI Select per facet — state, repo, epic, agent
// and the time of a task — each listing "Any" (the repo's "All repos") and then only the values
// left among the tasks the other filters pass, each with its count; the state's lists the board's
// columns, every one. The counts and the totals count the tasks the filter passes, as the board's
// column heads do: a Done column whose cards are hidden still counts them, and by epic an epic's
// own bead heads its lane and is in no column, so it is counted nowhere. Clear, shown while something is
// filtered, empties the text and every select at once; Restore, shown while Needs you has layered on
// them, puts back the filters and text from before that press.
import { useMemo, useRef, useState } from "react";
import { Select } from "@base-ui/react/select";
import { columnsOf } from "../rules.js";
import { parseQuery } from "../state/query.js";
import { facets as facetsOf, totals } from "../state/selectors.js";
import { restoreFilters, setFilter, setQuery } from "../state/store.js";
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

// The columns' names, as the board heads them (Lane.jsx).
const COLUMNS = { todo: "To do", working: "Working", needs_you: "Needs you", in_review: "In review", done: "Done" };

// What a facet's value reads in its select: a column by its name, a time as words, and the taskless
// values named for their field.
function shown(field, value, name) {
  if (value === "none") return field === "epic" ? "(no epic)" : "(no agent)";
  if (field === "state" && COLUMNS[value]) return COLUMNS[value];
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

const notEpic = (task) => !task.is_epic;

/**
 * The facets and the totals over the tasks the view's columns hold, hidden done ones included. By
 * epic no column holds an epic's own bead, so its facets are counted again without them; every
 * other view holds each task given.
 */
function useCards(state, tasks, given, now) {
  const lanes = state.view === "board" && state.group === "epic";
  const { tasks: all, epics, repos, filters, query, rules } = state;
  const counted = useMemo(
    () => (lanes ? facetsOf(all.filter(notEpic), epics, repos, filters, parseQuery(query), now, rules) : given),
    [lanes, all, epics, repos, filters, query, now, rules, given],
  );
  const count = lanes ? totals(all.filter(notEpic), tasks.filter(notEpic)) : totals(all, tasks);
  // Every column is offered, an empty one at 0, in the board's order; a value of no column stays after.
  const keys = columnsOf(rules);
  const listed = new Map(counted.state.map((value) => [value.value, value]));
  const columns = keys.map((key) => listed.get(key) ?? { value: key, name: key, count: 0 });
  const others = counted.state.filter((value) => !keys.includes(value.value));
  return { facets: { ...counted, state: [...columns, ...others] }, count };
}

export function FilterBar({ state, dispatch, tasks, facets: given, now }) {
  const input = useRef(null);
  const toggle = useRef(null);
  // The repo filter on the one repo there is filters nothing: Clear would change nothing.
  const filtered =
    Object.entries(state.filters).some(
      ([field, value]) => value && !(field === "repo" && state.repos.length === 1 && state.repos[0].key === value),
    ) || Boolean(state.query);
  const { facets, count } = useCards(state, tasks, given, now);
  // At a phone's width the bar is a sheet behind this press (FilterBar.css); wider, it stands open.
  const [sheet, setSheet] = useState(false);
  return (
    <div id="filter-row" className={sheet ? "sheet-open" : undefined}>
      <button
        type="button"
        id="filter-sheet-toggle"
        ref={toggle}
        className="filter-sheet-toggle"
        aria-expanded={sheet}
        aria-controls="filter-bar"
        onClick={() => setSheet((was) => !was)}
      >
        Filters{filtered ? " on" : ""}
      </button>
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
        {state.filterContext && (
          <button
            type="button"
            id="filter-restore"
            title="Put back the filters you had before Needs you"
            onClick={() => dispatch(restoreFilters())}
          >
            Restore
          </button>
        )}
        <button
          type="button"
          id="filter-sheet-close"
          className="filter-sheet-close"
          onClick={() => {
            setSheet(false);
            toggle.current?.focus();
          }}
        >
          Done
        </button>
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
      {/* Announced as it changes: a filter that leaves nothing says so without being looked at. */}
      <span id="filter-totals" role="status" aria-live="polite">
        {count.shown} of {count.total} tasks
      </span>
    </div>
  );
}
