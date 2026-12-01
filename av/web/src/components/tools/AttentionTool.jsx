// The header's way to what the sweep found wrong in the trackers: the count of the shown repos'
// findings — an unreadable tracker counting as one — opening the attention panel on a press. A
// count of 0 is nothing to show: the tool is not drawn at all. While a finding needs the owner now,
// the tool shows how many do, marked; while none does, it shows every finding unmarked.
import { useEffect } from "react";
import { openDialog } from "../../state/store.js";
import { attentionCount, shownRepos } from "../Attention.jsx";
import { Tool } from "../Tool.jsx";

// The findings that need the owner now (sweep.py names the rules): a claim nobody works holds its
// task, and a pull request closed unmerged leaves its task's work to a decision. A tracker that cannot
// be read counts too. The rest — a close that only did not reach the tracker, a ticket path, old
// closed tasks to archive — is housekeeping that can wait.
const NOW = new Set(["stale-claim", "closed-pull"]);
const urgentCount = (state) =>
  shownRepos(state).reduce(
    (count, repo) => count + repo.findings.filter((finding) => NOW.has(finding.rule)).length + (repo.error ? 1 : 0),
    0,
  );

const TIP =
  "What the trackers need put right, such as a tracker that cannot be read. Needs you, beside it, is the tasks that wait on you";

// A warning triangle.
const ICON = "M8 2.5l6 10.5H2zM8 6.5v3M8 11.2v.3";

export function AttentionTool({ state, dispatch }) {
  const count = attentionCount(state);
  const open = state.dialog?.name === "attention";
  // Tool takes no extra attributes, so the button's expanded state is set on it directly: it is
  // the panel's control, and "false" must be told while the panel is closed, not left unset. No
  // aria-controls: the panel is not in the page while closed, so the attribute would dangle.
  useEffect(() => {
    document.getElementById("header-attention")?.setAttribute("aria-expanded", open ? "true" : "false");
  });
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
      onPress={() => dispatch(openDialog("attention"))}
    />
  );
}
