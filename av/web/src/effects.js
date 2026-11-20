// The hooks App runs on every render, in this order, each with the store's state and dispatch. A
// feature that must act on the state with no component of its own adds its hook here.
import { useGrouping } from "./grouping.js";
import { useAlerts } from "./notify.js";
import { useZoom } from "./zoom.js";

export const EFFECTS = [
  useZoom,
  useGrouping,
  useAlerts,
];
