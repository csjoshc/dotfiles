// The header's count of the tasks that wait on the owner, of the whole board whatever a filter
// shows. Its press shows them all: the state filter to Needs you and every other filter and the
// text cleared, so no counted task stays hidden.
import { needsYou } from "../../state/selectors.js";
import { setFilter, setQuery } from "../../state/store.js";
import { Tool } from "../Tool.jsx";

// A person: tasks that wait on you. Attention, beside it, is a warning triangle: what is wrong in the
// trackers, which is no task's state.
const ICON = "M8 2.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM3 13.5a5 5 0 0 1 10 0";

export function NeedsYouTool({ state, dispatch }) {
  const count = needsYou(state.tasks);
  const press = () => {
    for (const field of ["repo", "epic", "agent", "time"]) dispatch(setFilter(field, ""));
    dispatch(setFilter("state", "needs_you"));
    dispatch(setQuery(""));
  };
  // The count read out as it changes: the tool's own number is drawn only while it is above 0.
  const said = count === 1 ? "1 task needs you" : count ? `${count} tasks need you` : "No task needs you";
  return (
    <>
      <Tool
        id="header-needs-you"
        icon={ICON}
        label="Needs you"
        tip="Show the tasks that wait on your answer or approval. Attention, beside it, is about the trackers, not tasks"
        count={count || undefined}
        onPress={press}
      />
      <span id="header-needs-you-status" className="tool-status" role="status">
        {state.repos.length ? said : ""}
      </span>
    </>
  );
}
