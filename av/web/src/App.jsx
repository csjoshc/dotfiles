// The board: the store wired to the server and to the address, and every component mounted in its
// place. Each component is handed the store's `state` and `dispatch`, and with them `tasks`, the
// tasks the filter leaves (the state's own `tasks` is all of them), `facets`, the values left to
// choose in each filter, and `now`, the time the filter read.
// A feature adds itself with no edit here: a dialog in overlays.js, a hook in effects.js, a verb in
// actions.js.
import { Component, useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { bindActions } from "./actions.js";
import * as api from "./api.js";
import { BoardView } from "./components/BoardView.jsx";
import { Drawer } from "./components/Drawer.jsx";
import { FilterBar } from "./components/FilterBar.jsx";
import { GUARD } from "./components/guard.js";
import { GraphView } from "./components/GraphView.jsx";
import { Header } from "./components/Header.jsx";
import { ListView } from "./components/ListView.jsx";
import { Toasts } from "./components/Toasts.jsx";
import { EFFECTS, readPrefs } from "./effects.js";
import { useKeys } from "./keys.js";
import { listen } from "./live.js";
import { OVERLAYS } from "./overlays.js";
import { parseQuery } from "./state/query.js";
import { facets, filterTasks } from "./state/selectors.js";
import {
  closeDrawer,
  initialState,
  openDrawer,
  reducer,
  select,
  setFilter,
  setGraphDone,
  setGraphFit,
  setGroup,
  setListSort,
  setQuery,
  setView,
  snapshot,
} from "./state/store.js";
import { decode, encode } from "./state/url.js";

const VIEWS = { board: BoardView, list: ListView, graph: GraphView };

// An address whose fragment holds `test` asks for the test hook, and keeps that key when App
// rewrites it. Read once, as the page loads.
const BOOT_PARAMS = new URLSearchParams(location.hash.slice(1));
const TESTED = BOOT_PARAMS.has("test");
// Under the hook, `now=<epoch ms>` fixes the time the filters read, so a test's seeded stamps are
// read against the time they were made at, whatever day it is. Kept in the address like `test`.
const FIXED_NOW = (TESTED && Number(BOOT_PARAMS.get("now"))) || 0;
// The mark on the history entry a drawer's opening added: closing that drawer steps back over it.
const OPENED = "avDrawerOpened";
// How often the time the filters read moves on.
const MINUTE = 60_000;
/** Exponential backoff delays (ms) for retrying a failed board.json read; stops once exhausted. */
export const RETRY_WAITS = [2_000, 4_000, 8_000, 16_000, 32_000];

/** What an address shows of a state: its fragment, and the two things a change of which Back undoes. */
const shownBy = (state) => ({
  hash: [encode(state), TESTED && "test=1", FIXED_NOW && `now=${FIXED_NOW}`].filter(Boolean).join("&"),
  view: state.view,
  drawer: Boolean(state.drawer),
});

/** The same of an address read from the bar. */
const shownAt = (hash, asked = decode(hash)) => ({
  hash,
  view: asked.view,
  drawer: Boolean(asked.drawer),
});

/**
 * Bring the address in line with `state`. A drawer that opens where none was and a switch of view
 * each add a history entry; every other change rewrites the address in place, so Back never steps
 * through letters or filters. Closing a drawer steps back over the entry its opening added, while
 * that entry is the current one, so opening and closing leaves nothing behind.
 * `at` holds what the current entry's address shows; `stepping` says such a step back is under way.
 */
function write(state, at, stepping) {
  const next = shownBy(state);
  const now = at.current;
  if (stepping.current || next.hash === now.hash) return;
  const opens = !now.drawer && next.drawer;
  const closes = now.drawer && !next.drawer;
  const switches = now.view !== next.view;
  if (closes && !switches && history.state?.[OPENED]) {
    // The entry it lands on is written then, by `read`: until then the address is left alone.
    stepping.current = true;
    history.back();
    return;
  }
  if (opens || switches) history.pushState(opens && !switches ? { [OPENED]: true } : null, "", `#${next.hash}`);
  else history.replaceState(history.state, "", `#${next.hash}`);
  at.current = next;
}

/**
 * An address read again, applied with the store's own actions. A part the address does not answer
 * (the grouping, when it names none) stays as the board has it.
 */
export function apply(asked, state, dispatch) {
  if ("view" in asked) dispatch(setView(asked.view));
  if ("group" in asked) dispatch(setGroup(asked.group));
  if ("query" in asked) dispatch(setQuery(asked.query));
  // The List's sort is the store's: an address that names none puts it back to the default.
  dispatch(setListSort(asked.listSort ?? null));
  dispatch(setGraphDone(asked.graphDone === true));
  dispatch(setGraphFit(asked.graphFit === true));
  for (const [field, value] of Object.entries(asked.filters ?? {})) dispatch(setFilter(field, value));
  if (!("drawer" in asked)) return;
  const { drawer } = asked;
  const open = state.drawer;
  if (!drawer) dispatch(closeDrawer());
  // The store opens a drawer anew on every press, and the one the address names may be open as it is.
  else if (drawer.uid !== open?.uid || drawer.part !== open.part) dispatch(openDrawer(drawer.uid, drawer.part));
}

/** Keeps the address and the state saying the same: `latest` is a ref to the state as last drawn. */
function useAddress(state, latest, dispatch, initial) {
  const at = useRef(null);
  at.current ??= shownAt(initial.hash, initial.asked);
  const stepping = useRef(false);

  // After every draw, the first included: the address in the bar always says what the board shows.
  useEffect(() => write(state, at, stepping));

  useEffect(() => {
    // Back, Forward, or a fragment typed by hand. What it brings is applied as it is and adds no entry.
    const read = () => {
      const hash = location.hash.slice(1);
      if (stepping.current) {
        // The step back over a closed drawer's entry landed: that entry takes the board as it is now.
        stepping.current = false;
        at.current = shownAt(hash);
        write(latest.current, at, stepping);
        return;
      }
      // What App wrote itself, or the second of the two events one move sends.
      if (hash === at.current.hash) return;
      const asked = decode(hash);
      at.current = shownAt(hash, asked);
      apply(asked, latest.current, dispatch);
    };
    addEventListener("popstate", read);
    addEventListener("hashchange", read);
    return () => {
      removeEventListener("popstate", read);
      removeEventListener("hashchange", read);
    };
  }, [latest, dispatch]);
}

function Board() {
  const boot = useRef(null);
  if (!boot.current) {
    const hash = location.hash.slice(1);
    boot.current = { hash, asked: decode(hash) };
  }
  const [state, dispatch] = useReducer(reducer, boot.current.asked, (asked) =>
    initialState({ ...readPrefs(), ...asked }),
  );
  const latest = useRef(state);
  latest.current = state;
  useAddress(state, latest, dispatch, boot.current);
  for (const effect of EFFECTS) effect(state, dispatch);

  // The page's own states, beside the store: none of them is board data.
  const [load, setLoad] = useState("loading"); // loading, loaded or failed: what came of board.json
  // The reads that failed: each one sets the next retry up to RETRY_WAITS.length, then stops.
  const [failures, setFailures] = useState(0);
  const [down, setDown] = useState(false); // the event stream dropped and has not opened again
  const [stale, setStale] = useState(false); // the server serves a newer build than this page is of
  // Whether the stream is up and has sent its snapshot. Its events are then the newer word, and a
  // board.json that answers late must not put older views over them.
  const streamed = useRef(false);
  const abortBoard = useRef(null);

  useEffect(() => {
    bindActions(dispatch);
    if (TESTED) window.__board = { getState: () => latest.current, dispatch, guard: GUARD };
    return () => abortBoard.current?.abort();
  }, []);

  const fetchBoard = useCallback(() => {
    abortBoard.current?.abort();
    const controller = new AbortController();
    abortBoard.current = controller;
    // A retry behind the streamed board leaves it shown, with its notice, until the read answers.
    setLoad((was) => (was === "failed" && latest.current.repos.length > 0 ? was : "loading"));
    api.board({ signal: controller.signal }).then(
      (answer) => {
        if (controller.signal.aborted) return;
        if (!streamed.current) dispatch(snapshot(answer));
        setLoad("loaded");
        setFailures(0);
      },
      () => {
        if (controller.signal.aborted) return;
        setLoad("failed");
        setFailures((n) => n + 1);
      },
    );
  }, []);
  const retryBoard = useCallback(() => {
    setFailures(0);
    fetchBoard();
  }, [fetchBoard]);
  useEffect(fetchBoard, [fetchBoard]);
  useEffect(() => {
    if (load !== "failed" || failures < 1 || failures > RETRY_WAITS.length) return;
    const timer = setTimeout(fetchBoard, RETRY_WAITS[failures - 1]);
    return () => clearTimeout(timer);
  }, [load, failures, fetchBoard]);

  useEffect(() => {
    // The build this page is of, read once: "" when it cannot be read.
    const built = api.build();
    let dropped = false;
    const heard = (action) => {
      if (action.type === "snapshot") streamed.current = true;
      dispatch(action);
    };
    return listen(heard, (up) => {
      setDown(!up);
      if (!up) {
        dropped = true;
        streamed.current = false;
      } else if (dropped) {
        // Open again after a drop: the server may be another one by now. A newer build is offered,
        // never taken, and a stamp that cannot be read offers nothing.
        dropped = false;
        Promise.all([built, api.build()]).then(([was, now]) => {
          if (was && now && was !== now) setStale(true);
        });
      }
    });
  }, []);

  // The time the filters read is held between draws, so what they answer keeps its identity.
  const [now, setNow] = useState(() => FIXED_NOW || Date.now());
  useEffect(() => {
    if (FIXED_NOW) return;
    const timer = setInterval(() => setNow(Date.now()), MINUTE);
    return () => clearInterval(timer);
  }, []);

  const { tasks: all, epics, repos, filters, query } = state;
  const terms = useMemo(() => parseQuery(query), [query]);
  const inputs = [all, epics, repos, filters, terms, now];
  const tasks = useMemo(() => filterTasks(...inputs), inputs);
  const counts = useMemo(() => facets(...inputs, state.rules), [...inputs, state.rules]);
  const board = { state, dispatch, tasks, facets: counts, now };
  useKeys(board);

  // A drawer that closes, by Esc or its close button, takes the selection with it: no card stays
  // picked and no relation bar stays up for a task no longer open.
  const hadDrawer = useRef(false);
  useEffect(() => {
    if (hadDrawer.current && !state.drawer && latest.current.selected) dispatch(select(null));
    hadDrawer.current = Boolean(state.drawer);
  }, [state.drawer]);
  // The slot under the view a view draws its bar in (the Board's relation bar): it takes its own
  // height, so the bar never stands over a card or a lane's band.
  const [foot, setFoot] = useState(null);

  const View = VIEWS[state.view];
  const Overlay = state.dialog && OVERLAYS[state.dialog.name];
  return (
    <div className="board">
      <Header {...board} />
      <FilterBar {...board} />
      <div role="status">
        {down && (
          <p id="conn-status" className="board-notice">
            Reconnecting… What the board shows may be out of date.
          </p>
        )}
        {load === "failed" && repos.length > 0 && (
          <p id="board-read" className="board-notice">
            {failures <= RETRY_WAITS.length
              ? "The board's full read failed — it is tried again."
              : "The board's full read failed."}
            {failures > RETRY_WAITS.length && (
              <button type="button" onClick={retryBoard}>
                Retry
              </button>
            )}
          </p>
        )}
        {stale && (
          <p id="board-stale" className="board-notice">
            A newer board has been built.
            <button type="button" onClick={() => location.reload()}>
              Reload
            </button>
          </p>
        )}
      </div>
      <div className="board-main">
        <div className="board-stage">
          <main className="board-view">
            {load === "loading" ? (
              <p id="board-loading" className="board-state" role="status">
                Loading the board…
              </p>
            ) : load === "failed" && repos.length === 0 ? (
              <p id="board-load-error" className="board-state" role="alert">
                The board could not be loaded.
                <button type="button" onClick={retryBoard}>
                  Retry
                </button>
              </p>
            ) : repos.length === 0 ? (
              <p id="board-empty" className="board-state">
                No repo is on the board yet. Run <code>av board</code> in a repo to add it.
              </p>
            ) : (
              <View {...board} foot={foot} />
            )}
          </main>
          <div className="board-foot" ref={setFoot} />
        </div>
        {state.drawer && (
          <div className="board-drawer">
            <Drawer {...board} />
          </div>
        )}
      </div>
      <Toasts {...board} />
      {Overlay && <Overlay {...board} />}
    </div>
  );
}

// A component that throws while it draws takes everything React drew off the page. This keeps the
// page: the board gives way to one line and a Reload.
class Guard extends Component {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="board">
        <p id="board-error" className="board-state" role="alert">
          The board could not be drawn.
          <button type="button" onClick={() => location.reload()}>
            Reload
          </button>
        </p>
      </div>
    );
  }
}

export function App() {
  return (
    <Guard>
      <Board />
    </Guard>
  );
}
