// The header's way to what the sweep found wrong in the trackers: the count of the shown repos'
// findings — an unreadable tracker counting as one — opening the attention panel on a press. A
// count of 0 is nothing to show: the tool is not drawn at all. While a finding needs the owner now,
// the tool shows how many do, marked; while none does, it shows every finding unmarked.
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
  if (!count) return null;
  const urgent = urgentCount(state);
  const rest = count - urgent;
  const said = `${urgent} need${urgent === 1 ? "s" : ""} you now, ${rest} ${rest === 1 ? "is" : "are"} housekeeping. `;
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
