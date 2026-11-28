// The board's header: one toolbar. The view and grouping switches first — each pressed state in
// the address — then the tools, each a Tool, then the text size and New task. The row wraps rather
// than squeezes; under a phone's width the labels move into the tools' tooltips.
import { Tooltip } from "@base-ui/react/tooltip";
import * as api from "../api.js";
import { saveGroup } from "../grouping.js";
import { openDialog, setGroup, setView, setZoom } from "../state/store.js";
import { zoomStep } from "../zoom.js";
import { Tool } from "./Tool.jsx";
import { AlertsTool } from "./tools/AlertsTool.jsx";
import { AttentionTool } from "./tools/AttentionTool.jsx";
import { NeedsYouTool } from "./tools/NeedsYouTool.jsx";
import "./Header.css";

// Each control's line drawing on a 16 by 16 grid, drawn in the text's colour.
const DRAWINGS = {
  // Three columns, one for each column's share.
  board: "M1.8 2.8h3.6v10.4H1.8zM6.2 2.8h3.6v7H6.2zM10.6 2.8h3.6v5h-3.6z",
  // Rows.
  list: "M2 4h12M2 8h12M2 12h12",
  // Two boxes an edge joins.
  graph: "M2 2.5h4v4H2zM10 9.5h4v4h-4zM6 4.5l4 5",
  // One block: the tasks as one list.
  none: "M2.5 4h11v8h-11z",
  // Two stacked blocks: the tasks under their epics.
  epic: "M2.5 3h11v4.4h-11zM2.5 8.6h11v4.4h-11z",
  // A circle half filled: light and dark.
  theme: "M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM8 2.5v11",
  // A keyboard.
  keys: "M1.5 4.5h13v7h-13zM4 7h1M7.5 7h1M11 7h1M5 9.5h6",
  // A magnifier, its minus making the text smaller.
  "zoom-out": "M7 3.2a3.8 3.8 0 1 0 0 7.6 3.8 3.8 0 0 0 0-7.6zM9.8 9.8l3 3M5.6 7h2.8",
  // A back arrow around a dot: the text's own size again.
  "zoom-reset": "M12.5 8a4.5 4.5 0 1 1-1.3-3.2M12.5 2.5v2.3h-2.3",
  // The magnifier, its plus making the text larger.
  "zoom-in": "M7 3.2a3.8 3.8 0 1 0 0 7.6 3.8 3.8 0 0 0 0-7.6zM9.8 9.8l3 3M7 5.6v2.8M5.6 7h2.8",
  // A plus.
  plus: "M8 3.5v9M3.5 8h9",
};

/**
 * One switch of a segmented pair or triple: drawn like a `Tool` — the same icon, label and tooltip —
 * but with `aria-pressed`, which a switch carries and a tool does not. `Tool` takes no extra
 * attributes, so the switch is its own button.
 */
function Switch({ id, icon, label, tip, pressed, onPress }) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger
        id={id}
        className="tool"
        aria-pressed={pressed}
        aria-description={tip}
        onClick={onPress}
      >
        <svg className="tool-icon" viewBox="0 0 16 16" aria-hidden="true">
          <path d={icon} />
        </svg>
        <span>{label}</span>
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Positioner sideOffset={6}>
          <Tooltip.Popup className="tool-tip">{tip}</Tooltip.Popup>
        </Tooltip.Positioner>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

const VIEWS = [
  ["board", "Board", "Show the tasks as a board"],
  ["list", "List", "Show the tasks as a list"],
  ["graph", "Graph", "Show the tasks as a graph"],
];
const GROUPS = [
  ["none", "No grouping", "Show the tasks in the columns alone"],
  ["epic", "By epic", "Group the tasks under their epic"],
];

// The press the shell's own theme switch makes, moved into the toolbar: the shown theme flips, a
// choice that lands on the system's is forgotten, and the choice is posted so every page shares it.
function pressTheme() {
  const root = document.documentElement;
  const next = root.dataset.avShown === "dark" ? "light" : "dark";
  const system = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  const theme = next === system ? "" : next;
  if (theme) root.dataset.avTheme = theme;
  else delete root.dataset.avTheme;
  root.dataset.avShown = next;
  api.post("/theme", { theme });
}

export function Header({ state, dispatch }) {
  const nowhere = state.repos.length === 0;
  return (
    <header id="app-header">
      <div className="seg" role="group" aria-label="View">
        {VIEWS.map(([view, label, tip]) => (
          <Switch
            key={view}
            id={`view-switch-${view}`}
            icon={DRAWINGS[view]}
            label={label}
            tip={tip}
            pressed={state.view === view}
            onPress={() => dispatch(setView(view))}
          />
        ))}
      </div>
      <div className="seg" role="group" aria-label="Group by">
        {GROUPS.map(([group, label, tip]) => (
          <Switch
            key={group}
            id={`group-switch-${group}`}
            icon={DRAWINGS[group]}
            label={label}
            tip={tip}
            pressed={state.group === group}
            onPress={() => {
              dispatch(setGroup(group));
              saveGroup(group);
            }}
          />
        ))}
      </div>
      <span className="spacer" />
      <div className="seg" role="group" aria-label="Board tools">
        <NeedsYouTool state={state} dispatch={dispatch} />
        <AlertsTool state={state} dispatch={dispatch} />
        <AttentionTool state={state} dispatch={dispatch} />
        <Tool
          id="header-theme"
          icon={DRAWINGS.theme}
          label="Theme"
          tip="Switch the board between light and dark"
          onPress={pressTheme}
        />
        <Tool
          id="header-help"
          icon={DRAWINGS.keys}
          label="Keys"
          tip="The board's keyboard shortcuts"
          onPress={() => dispatch(openDialog("help"))}
        />
      </div>
      <div className="seg" role="group" aria-label="Text size">
        <Tool
          id="zoom-out"
          icon={DRAWINGS["zoom-out"]}
          label="A−"
          tip="Make the text smaller"
          disabled={state.zoom <= 80}
          onPress={() => dispatch(setZoom(zoomStep(state.zoom, -1)))}
        />
        <Tool
          id="zoom-reset"
          icon={DRAWINGS["zoom-reset"]}
          label={`${state.zoom}%`}
          tip="Back to the text's own size"
          onPress={() => dispatch(setZoom(100))}
        />
        <Tool
          id="zoom-in"
          icon={DRAWINGS["zoom-in"]}
          label="A+"
          tip="Make the text larger"
          disabled={state.zoom >= 150}
          onPress={() => dispatch(setZoom(zoomStep(state.zoom, 1)))}
        />
      </div>
      <Tool
        id="header-new-task"
        icon={DRAWINGS.plus}
        label="New task"
        tip={
          nowhere
            ? "No repo is on the board, so a new task has nowhere to go"
            : "Open the dialog for a new task"
        }
        disabled={nowhere}
        onPress={() => dispatch(openDialog("new-task"))}
      />
    </header>
  );
}
