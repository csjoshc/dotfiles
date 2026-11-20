// The header's way to what the sweep found wrong in the trackers. A stub: it opens the panel.
import { openDialog } from "../../state/store.js";
import { Tool } from "../Tool.jsx";

// A warning triangle.
const ICON = "M8 2.5l6 10.5H2zM8 6.5v3M8 11.2v.3";

export function AttentionTool({ dispatch }) {
  return (
    <Tool
      id="header-attention"
      icon={ICON}
      label="Attention"
      tip="What the trackers need put right"
      onPress={() => dispatch(openDialog("attention"))}
    />
  );
}
