// The header's count of the tasks that wait on the owner. A stub: the count, and no press yet.
import { needsYou } from "../../state/selectors.js";
import { Tool } from "../Tool.jsx";

// A bell.
const ICON = "M4 11V7a4 4 0 0 1 8 0v4l1 1.5H3zM6.5 14a1.5 1.5 0 0 0 3 0";

export function NeedsYouTool({ state }) {
  return (
    <Tool
      id="header-needs-you"
      icon={ICON}
      label="Needs you"
      tip="The tasks that wait on you"
      count={needsYou(state.tasks)}
    />
  );
}
