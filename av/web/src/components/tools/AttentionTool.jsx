// The header's way to what the sweep found wrong in the trackers: the count of the shown repos'
// findings — an unreadable tracker counting as one — opening the attention panel on a press. The
// tool is always drawn, its count 0 when nothing is wrong, so the panel is reachable at any time.
// While a finding needs the owner now, the tool shows how many do, marked; while none does, it shows
// every finding unmarked.
import { attentionCount, urgentCount } from "../../state/selectors.js";
import { openDialog } from "../../state/store.js";
import { Tool } from "../Tool.jsx";

const TIP =
  "What the trackers need put right, such as a tracker that cannot be read. Needs you, beside it, is the tasks that wait on you";

// A warning triangle.
const ICON = "M8 2.5l6 10.5H2zM8 6.5v3M8 11.2v.3";

export function AttentionTool({ state, dispatch }) {
  const count = attentionCount(state);
  const open = state.dialog?.name === "attention";
  const urgent = urgentCount(state);
  const rest = count - urgent;
  const said = !count
    ? "Nothing needs attention right now. "
    : urgent
      ? `${urgent} need${urgent === 1 ? "s" : ""} you now, ${rest} ${rest === 1 ? "is" : "are"} housekeeping. `
      : `None need you now; ${rest} ${rest === 1 ? "is" : "are"} housekeeping. `;
  return (
    <Tool
      id="header-attention"
      icon={ICON}
      label="Attention"
      tip={said + TIP}
      count={count}
      urgent={urgent}
      // No aria-controls: the panel is not in the page while closed, so the attribute would dangle.
      expanded={open}
      onPress={() => dispatch(openDialog("attention"))}
    />
  );
}
