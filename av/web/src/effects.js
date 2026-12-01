// The hooks App runs on every render, in this order, each with the store's state and dispatch. A
// feature that must act on the state with no component of its own adds its hook here.
import { useReplyCleanup } from "./components/ReplyBox.jsx";
import { readGroup } from "./grouping.js";
import { readAlerts, useAlerts } from "./notify.js";
import { readZoom, useZoom } from "./zoom.js";

/** Saved browser preferences to seed initialState before the first paint (hash values win over these). */
export function readPrefs() {
  const group = readGroup();
  return {
    ...(group ? { group } : {}),
    zoom: readZoom(),
    alerts: readAlerts(),
  };
}

export const EFFECTS = [
  useZoom,
  useAlerts,
  useReplyCleanup,
];
