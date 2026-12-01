// The board's tools in the shell's one header (pages.py): the view and grouping switches — each
// pressed state in the address — then the tools, each a Tool, and New task, in the header's page
// zone; the text size in the header's cluster, beside the shell's theme, help and panel toggle. On a
// desktop the zone is one row: the secondary tools fold into a "More" popover before New task would
// wrap. Under a phone's width the row wraps and the labels move into the tools' tooltips.
import { Popover } from "@base-ui/react/popover";
import { Tooltip } from "@base-ui/react/tooltip";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { saveGroup } from "../grouping.js";
import { openDialog, setGroup, setView, setZoom } from "../state/store.js";
import { ZOOM_MAX, ZOOM_MIN, zoomStep } from "../zoom.js";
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
  // Three dots: more tools.
  more: "M3.5 8h.01M8 8h.01M12.5 8h.01",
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
function Switch({ id, icon, label, tip, pressed, onPress, disabled = false }) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger
        id={id}
        className="tool"
        aria-pressed={pressed}
        aria-disabled={disabled || undefined}
        aria-description={tip}
        onClick={disabled ? undefined : onPress}
      >
        <svg className="tool-icon" viewBox="0 0 16 16" aria-hidden="true">
          <path d={icon} />
        </svg>
        <span>{label}</span>
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Positioner className="tool-tip-place" sideOffset={6}>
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

// Why the grouping switches take no press in the graph: its layout has no columns to group.
const NO_GROUPS = "The graph is not grouped: grouping applies to the board and list views";

// Where the shell keeps the board's tools: its header's page zone and its cluster's text-size place.
// Absent where the board is drawn without the shell (its unit tests): the tools stand in the board.
const ZONE = "av-tools";
const TEXT = "av-text";
const into = (children, id) => {
  const place = document.getElementById(id);
  return place ? createPortal(children, place) : children;
};

/**
 * How far the zone's row is folded to keep to one row: 0, every tool with its label; 1, the secondary
 * tools behind "More"; 2, the labels of the switches and tools into their tooltips too, New task's
 * kept. The width the row needed at each step is kept, and the step is undone once the zone has it.
 */
const MOST_FOLDED = 2;
function useFolded(row) {
  const [folded, setFolded] = useState(0);
  const needed = useRef([]);
  useLayoutEffect(() => {
    const zone = row.current;
    if (!zone) return undefined;
    // In rem, the unit of every size of the row: a width kept at one text size holds at another.
    const rem = () => Number.parseFloat(getComputedStyle(document.documentElement).fontSize);
    const fit = () => {
      // A row that wraps (under a desktop's width, Header.css) folds nothing.
      if (getComputedStyle(zone).flexWrap === "wrap") {
        if (folded) setFolded(0);
        return;
      }
      if (folded < MOST_FOLDED && zone.scrollWidth > zone.clientWidth + 1) {
        needed.current[folded] = zone.scrollWidth / rem();
        setFolded(folded + 1);
      } else if (folded > 0 && zone.clientWidth / rem() >= needed.current[folded - 1]) setFolded(folded - 1);
    };
    fit();
    // The zone, and New task, whose size follows the text's: a new text size leaves the zone as wide.
    const watched = new ResizeObserver(fit);
    watched.observe(zone);
    if (zone.lastElementChild) watched.observe(zone.lastElementChild);
    return () => watched.disconnect();
  });
  return folded;
}

// The shell's help button is the board's Keys: the root says the board has help of its own, and the
// press opens the board's help overlay in place of the shell's.
function useHelp(dispatch) {
  useEffect(() => {
    const root = document.documentElement;
    root.dataset.avHelp = "board";
    const asked = (event) => {
      event.preventDefault();
      dispatch(openDialog("help"));
    };
    document.addEventListener("av:help", asked);
    return () => {
      document.removeEventListener("av:help", asked);
      delete root.dataset.avHelp;
    };
  }, [dispatch]);
}

export function Header({ state, dispatch }) {
  const nowhere = state.repos.length === 0;
  const row = useRef(null);
  const folded = useFolded(row);
  useHelp(dispatch);
  const graph = state.view === "graph";
  const secondary = (
    <>
      <AlertsTool state={state} dispatch={dispatch} />
      <AttentionTool state={state} dispatch={dispatch} />
    </>
  );
  const zone = (
    <div id="app-header" ref={row} data-folded={folded || undefined}>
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
            disabled={graph}
            tip={graph ? NO_GROUPS : tip}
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
        {folded ? <More>{secondary}</More> : secondary}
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
    </div>
  );
  const size = (
    <div className="seg" role="group" aria-label="Text size">
        <Tool
          id="zoom-out"
          icon={DRAWINGS["zoom-out"]}
          label="A−"
          tip="Make the text smaller"
          disabled={state.zoom <= ZOOM_MIN}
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
          disabled={state.zoom >= ZOOM_MAX}
          onPress={() => dispatch(setZoom(zoomStep(state.zoom, 1)))}
        />
    </div>
  );
  return (
    <>
      {into(zone, ZONE)}
      {into(size, TEXT)}
    </>
  );
}

// The secondary tools, folded behind one button when the zone has no room for them on its row.
function More({ children }) {
  return (
    <Popover.Root>
      <Popover.Trigger id="header-more" className="tool" aria-label="More tools">
        <svg className="tool-icon" viewBox="0 0 16 16" aria-hidden="true">
          <path d={DRAWINGS.more} />
        </svg>
        <span>More</span>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner sideOffset={6} align="end">
          <Popover.Popup className="header-more">{children}</Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}
