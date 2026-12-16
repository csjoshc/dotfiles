// The component App mounts for each dialog the store can hold open, by the dialog's name.
import { Attention } from "./components/Attention.jsx";
import { ConfirmDialog } from "./components/ConfirmDialog.jsx";
import { HelpOverlay } from "./components/HelpOverlay.jsx";
import { NewTaskDialog } from "./components/NewTaskDialog.jsx";

export const OVERLAYS = {
  attention: Attention,
  cancel: ConfirmDialog,
  help: HelpOverlay,
  merge: ConfirmDialog,
  stop: ConfirmDialog,
  "new-task": NewTaskDialog,
};
