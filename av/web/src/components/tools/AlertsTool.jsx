// The header's switch for desktop alerts. A stub: the tool, and no press yet.
import { Tool } from "../Tool.jsx";

// A speech bubble.
const ICON = "M2.5 3.5h11v7h-6l-3 2.5v-2.5h-2z";

export function AlertsTool() {
  return <Tool id="header-notify" icon={ICON} label="Alerts" tip="Desktop alerts for tasks that need you" />;
}
