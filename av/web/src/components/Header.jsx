// The board's header. A stub: the view switches, New task, the keys' help and the three tools, each
// wired to the store.
import { openDialog, setView } from "../state/store.js";
import { Tool } from "./Tool.jsx";
import { AlertsTool } from "./tools/AlertsTool.jsx";
import { AttentionTool } from "./tools/AttentionTool.jsx";
import { NeedsYouTool } from "./tools/NeedsYouTool.jsx";

const VIEWS = [
  ["board", "Board"],
  ["list", "List"],
  ["graph", "Graph"],
];
// A keyboard.
const KEYS = "M1.5 4.5h13v7h-13zM4 7h1M7.5 7h1M11 7h1M5 9.5h6";

export function Header({ state, dispatch }) {
  return (
    <header id="app-header">
      {VIEWS.map(([view, label]) => (
        <button
          key={view}
          type="button"
          id={`view-switch-${view}`}
          aria-pressed={state.view === view}
          onClick={() => dispatch(setView(view))}
        >
          {label}
        </button>
      ))}
      <NeedsYouTool state={state} dispatch={dispatch} />
      <AlertsTool state={state} dispatch={dispatch} />
      <AttentionTool state={state} dispatch={dispatch} />
      <Tool
        id="header-help"
        icon={KEYS}
        label="Keys"
        tip="The board's keyboard shortcuts"
        onPress={() => dispatch(openDialog("help"))}
      />
      <button type="button" id="header-new-task" onClick={() => dispatch(openDialog("new-task"))}>
        New task
      </button>
    </header>
  );
}
