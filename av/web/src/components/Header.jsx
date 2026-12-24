// The board's tools in the shell's one header (pages.py): the view and grouping switches — each
// pressed state in the address — then the tools, each a Tool, and New task, in the header's page
// zone; the text size in the header's cluster, beside the shell's theme, help and panel toggle. On a
// desktop the zone is one row: the secondary tools fold into a "More" popover before New task would
// wrap. Under a phone's width the row wraps and the labels move into the tools' tooltips.
import { Popover } from "@base-ui/react/popover";
import { useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { saveGroup } from "../grouping.js";
import { attentionCount, urgentCount } from "../state/selectors.js";
import { openDialog, setGroup, setView, setZoom } from "../state/store.js";
import { ZOOM_MAX, ZOOM_MIN, zoomStep } from "../zoom.js";
import { usePageHelp } from "./HelpOverlay.jsx";
import { HEADER_ICONS } from "./icons.js";
import { Tool } from "./Tool.jsx";
import { AlertsTool } from "./tools/AlertsTool.jsx";
import { AttentionTool } from "./tools/AttentionTool.jsx";
import { NeedsYouTool } from "./tools/NeedsYouTool.jsx";
import "./Header.css";

const VIEWS = [
  ["board", "Board", "Show the tasks as a board"],
  ["list", "List", "Show the tasks as a list"],
  ["graph", "Graph", "Show the tasks as a graph"],
];
const GROUPS = [
  ["none", "No grouping", "Show the tasks in the columns alone"],
  ["epic", "By epic", "Group the tasks under their epic"],
];

// Why the grouping switches take no press in the list and the graph: only the board's columns group.
const NO_GROUPS = "Grouping applies to the board";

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
  const fitRef = useRef(null);
  fitRef.current = () => {
    const zone = row.current;
    if (!zone) return;
    // In rem, the unit of every size of the row: a width kept at one text size holds at another.
    const rem = () => Number.parseFloat(getComputedStyle(document.documentElement).fontSize);
    setFolded((was) => {
      // A row that wraps (under a desktop's width, Header.css) folds nothing.
      if (getComputedStyle(zone).flexWrap === "wrap") return 0;
      if (was < MOST_FOLDED && zone.scrollWidth > zone.clientWidth + 1) {
        needed.current[was] = zone.scrollWidth / rem();
        return was + 1;
      }
      if (was > 0 && zone.clientWidth / rem() >= needed.current[was - 1]) return was - 1;
      return was;
    });
  };
  useLayoutEffect(() => {
    const zone = row.current;
    if (!zone) return undefined;
    const run = () => fitRef.current?.();
    run();
    // The zone, and New task, whose size follows the text's: a new text size leaves the zone as wide.
    const watched = new ResizeObserver(run);
    watched.observe(zone);
    if (zone.lastElementChild) watched.observe(zone.lastElementChild);
    return () => watched.disconnect();
  }, [row]);
  useLayoutEffect(() => {
    fitRef.current?.();
  });
  return folded;
}

// How old the board is: each repo's snapshot mtime is when its board last changed, and the oldest
// one is shown, so one repo left behind is not hidden by a fresher one. Quiet text, not a warning:
// a healthy board with nothing to say is old too.
const ageSaid = (seconds) => {
  if (seconds < 90) return "just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)}h ago`;
  return `${Math.round(seconds / 86400)}d ago`;
};

// What the attention count says as it changes, for the live region: the badge is a mark, this is
// the sentence a screen reader hears when findings arrive or leave.
const attentionSaid = (count, urgent) => {
  if (!count) return "Nothing needs attention";
  const findings = `${count} finding${count === 1 ? "" : "s"} ${count === 1 ? "needs" : "need"} attention`;
  return urgent ? `${findings}, ${urgent} now` : findings;
};

export function Header({ state, dispatch, down = false, stale = false, now = Date.now() }) {
  const nowhere = state.repos.length === 0;
  const row = useRef(null);
  const folded = useFolded(row);
  usePageHelp(() => dispatch(openDialog("help")));
  const ungrouped = state.view !== "board";
  const attention = attentionCount(state);
  const urgent = urgentCount(state);
  const written = state.repos.map((repo) => repo.at).filter(Boolean);
  // A server older than the field sends no watcher: then nothing is said of one.
  const watchers = state.repos.map((repo) => repo.watcher).filter((watcher) => watcher !== undefined);
  const noWatcher = watchers.length > 0 && !watchers.some(Boolean);
  const secondary = (
    <>
      <AlertsTool state={state} dispatch={dispatch} />
      <AttentionTool state={state} dispatch={dispatch} />
    </>
  );
  const zone = (
    <div id="app-header" ref={row} data-folded={folded || undefined}>
      <RestartNotices restart={state.restart} serving={state.serving} />
      <StalenessNotices down={down} stale={stale} />
      {written.length > 0 && (
        <span
          id="board-age"
          className="header-notice"
          title={
            noWatcher
              ? "When the board last changed; with no watcher, the server refreshes boards with agents"
              : "When the board last changed"
          }
        >
          updated {ageSaid(Math.max(0, now / 1000 - Math.min(...written)))}
          {noWatcher ? " · no watcher" : ""}
        </span>
      )}
      <div className="seg" role="group" aria-label="View">
        {VIEWS.map(([view, label, tip]) => (
          <Tool
            key={view}
            id={`view-switch-${view}`}
            icon={HEADER_ICONS[view]}
            label={label}
            tip={tip}
            pressed={state.view === view}
            onPress={() => dispatch(setView(view))}
          />
        ))}
      </div>
      <div className="seg" role="group" aria-label="Group by">
        {GROUPS.map(([group, label, tip]) => (
          <Tool
            key={group}
            id={`group-switch-${group}`}
            icon={HEADER_ICONS[group]}
            label={label}
            tip={ungrouped ? NO_GROUPS : tip}
            pressed={state.group === group}
            disabled={ungrouped}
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
        {folded ? <More count={attention} urgent={urgent}>{secondary}</More> : secondary}
      </div>
      {/* The count in words, for a screen reader: the badge changes without moving focus. */}
      <span id="header-attention-status" className="tool-status" role="status" aria-live="polite">
        {attentionSaid(attention, urgent)}
      </span>
      <Tool
        id="header-new-task"
        icon={HEADER_ICONS.plus}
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
          icon={HEADER_ICONS["zoom-out"]}
          label="A−"
          tip="Make the text smaller"
          disabled={state.zoom <= ZOOM_MIN}
          onPress={() => dispatch(setZoom(zoomStep(state.zoom, -1)))}
        />
        <Tool
          id="zoom-reset"
          icon={HEADER_ICONS["zoom-reset"]}
          label={`${state.zoom}%`}
          tip="Back to the text's own size"
          onPress={() => dispatch(setZoom(100))}
        />
        <Tool
          id="zoom-in"
          icon={HEADER_ICONS["zoom-in"]}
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

// What the server says of a restart and of the versions serving it: a pending restart, the last
// failure with its reason, and a page served by two versions at once (a handover). Each is drawn
// only while it is true, and a version skew is the one that asks for a reload.
function RestartNotices({ restart, serving = [] }) {
  const skew = serving.length > 1 ? `Pages are served by ${serving.length} versions (${serving.join(", ")}): reload before acting.` : "";
  const pending =
    restart?.state === "pending"
      ? `Restart pending: a turn is in flight, so the server waits to restart${restart.version ? ` onto ${restart.version}` : ""}.`
      : "";
  const failed =
    restart?.state === "failed"
      ? `The last restart failed${restart.version ? ` onto ${restart.version}` : ""}: ${restart.reason || "no reason was given"}.`
      : "";
  const lines = [
    ["restart-pending", pending],
    ["restart-failed", failed],
    ["version-skew", skew],
  ].filter(([, text]) => text);
  if (lines.length === 0) return null;
  return (
    <div className="header-notices">
      {lines.map(([id, text]) => (
        <span key={id} id={id} className={`header-notice${id === "restart-pending" ? "" : " header-notice-error"}`} title={text}>
          {text}
        </span>
      ))}
    </div>
  );
}

// What the page itself knows of its own staleness, beside the server's notices above: the event
// stream is down and has not reopened, so what is shown may be out of date; or the server now
// serves a newer build than this page is of, offered with a reload and never taken for it. One
// polite live region for both, as App's old status wrapper held them, so a drop is announced.
function StalenessNotices({ down, stale }) {
  if (!down && !stale) return null;
  return (
    <div className="header-notices" role="status" aria-live="polite">
      {down && (
        <span
          id="conn-status"
          className="header-notice header-notice-error"
          title="Reconnecting. What the board shows may be out of date."
        >
          Reconnecting… What the board shows may be out of date.
        </span>
      )}
      {stale && (
        <span id="board-stale" className="header-notice header-notice-error">
          A newer board has been built.
          <button type="button" onClick={() => location.reload()}>
            Reload
          </button>
        </span>
      )}
    </div>
  );
}

// The secondary tools, folded behind one button when the zone has no room for them on its row. The
// button carries the attention count, so folding the tool away never hides its badge.
function More({ count, urgent, children }) {
  const quiet = urgent === 0;
  const said = count ? `, ${count} need attention` : "";
  return (
    <Popover.Root>
      <Popover.Trigger
        id="header-more"
        className="tool"
        aria-label={`More tools${said}`}
        data-count={count}
        data-urgent={urgent}
      >
        <svg className="tool-icon" viewBox="0 0 16 16" aria-hidden="true">
          <path d={HEADER_ICONS.more} />
        </svg>
        <span>More</span>
        <span className="tool-count" data-quiet={quiet || undefined}>
          {urgent || count}
        </span>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner sideOffset={6} align="end">
          <Popover.Popup className="header-more">{children}</Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}
