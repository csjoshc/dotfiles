// What the task's agent did: each of its messages, tool calls, permission asks, plans and turn
// notes, oldest first. task.json's entries open the feed and the events the board hears live follow;
// an entry heard twice — once in each — holds one line, a tool call's update landing on its own line.
// Every entry's text is drawn as text, never as markup. The feed holds the bottom while the owner
// reads there; scrolled up it keeps its place and offers the jump to what came in.
import { useEffect, useRef, useState } from "react";
import { drawerPart, drawerRoot } from "../ids.js";
import "./ActivityFeed.css";

// How close to the bottom, in pixels, the feed still counts as reading what is newest.
const EDGE = 6;
// What a tool call's status reads in its line; one not here shows as it came.
const STATUSES = { in_progress: "in progress" };

/** An entry's stamp as HH:MM, or "" when it is not a time. */
const when = (at) => {
  const date = new Date(at ?? "");
  if (Number.isNaN(date.getTime())) return "";
  return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
};

/** One tool call's line: its kind, its title and its status, cut to one line until a press unfolds
 * it. Not a `button`: one never reports how far its text overflows, and folded is what the line
 * knows. */
function ToolLine({ entry }) {
  const [open, setOpen] = useState(false);
  const tool = entry.tool ?? {};
  const status = STATUSES[tool.status] ?? tool.status;
  const toggle = () => setOpen(!open);
  return (
    <span
      role="button"
      tabIndex={0}
      className="feed-call"
      aria-expanded={open}
      onClick={toggle}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          toggle();
        }
      }}
    >
      {tool.kind ? `${tool.kind} · ` : ""}
      {entry.text}
      {status ? ` · ${status}` : ""}
    </span>
  );
}

/** The brief the agent was started with: one line until a press shows it whole. */
function BriefLine({ entry, id }) {
  const [open, setOpen] = useState(false);
  return (
    <span className="feed-text feed-brief">
      <button type="button" id={id} className="feed-brief-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Brief sent · hide" : "Brief sent · show"}
      </button>
      {open && <span className="feed-brief-text">{entry.text}</span>}
    </span>
  );
}

// Where the feed's entries are from, said where the feed is one quiet line.
const SINCE = "Activity since the agent started on this server";

/** The task's entries, oldest first. An entry's id is the agent client's: one heard again —
 * task.json's copy or a second event's — takes the place of the one it updates, in the place the
 * first one had. task.json's is used only while it is this task's: a drawer just moved on still
 * holds the last one's answer. */
export function feedEntries(state, task) {
  const detail = state.detail?.id === task.id ? state.detail.activity ?? [] : [];
  return [...new Map([...detail, ...(state.activity[task.uid] ?? [])].map((entry) => [entry.id, entry])).values()];
}

/** The feed. `quiet` draws an empty one as its one line, where the drawer gathers its empty parts;
 * the first entry heard draws it whole again, in its own part. */
export function ActivityFeed({ state, task, quiet = false }) {
  const box = useRef(null);
  const stick = useRef(true); // the feed holds the bottom until the owner scrolls away from it
  const [fresh, setFresh] = useState(false); // entries came in while the owner reads above them

  const entries = feedEntries(state, task);

  // What the agent started with: the feed's first entry, the owner's, when it runs over more than
  // a line. A reply is short, and comes after it.
  const brief = entries[0]?.kind === "you" && String(entries[0].text ?? "").includes("\n") ? entries[0] : null;

  // Another task's feed holds its bottom again until the owner leaves it.
  useEffect(() => {
    stick.current = true;
    setFresh(false);
  }, [task.uid]);
  // New entries are followed at the bottom and only offered above it. What tells one arrived is the
  // newest entry's own id, not how many there are: the store keeps the last 200, and past them the
  // count never changes again.
  const newest = entries.length ? entries[entries.length - 1].id : null;
  useEffect(() => {
    const feed = box.current;
    if (!feed) return;
    if (stick.current) feed.scrollTop = feed.scrollHeight;
    else if (newest !== null) setFresh(true);
  }, [task.uid, newest]);

  /** The owner's own scrolling decides what the next entry does to the feed. */
  const scrolled = () => {
    const feed = box.current;
    if (!feed) return;
    stick.current = feed.scrollTop + feed.clientHeight >= feed.scrollHeight - EDGE;
    if (stick.current) setFresh(false);
  };
  const jump = () => {
    const feed = box.current;
    if (!feed) return;
    feed.scrollTop = feed.scrollHeight;
    // The button that was pressed is gone with the jump; focus rests on the feed it landed in.
    feed.focus();
  };

  if (quiet && entries.length === 0) {
    return (
      <span className="feed-empty" title={SINCE}>
        No activity yet
      </span>
    );
  }

  return (
    <div className="feed">
      {entries.length === 0 && (
        <p className="feed-empty">{state.detail?.id === task.id ? "No activity yet." : "Loading the activity…"}</p>
      )}
      <ol className="feed-lines" role="log" ref={box} tabIndex={-1} onScroll={scrolled}>
        {entries.map((entry) => (
          <li key={entry.id} className="feed-line" data-kind={entry.kind}>
            <time className="feed-time" dateTime={entry.at || undefined}>
              {when(entry.at)}
            </time>
            <span className="feed-who">{entry.who === "reviewer" ? "Reviewer" : entry.kind === "you" ? "you" : "agent"}</span>
            {entry.kind === "tool" ? (
              <ToolLine entry={entry} />
            ) : entry === brief ? (
              <BriefLine entry={entry} id={drawerPart(drawerRoot(task.short), "brief")} />
            ) : (
              <span className="feed-text">{entry.text}</span>
            )}
          </li>
        ))}
      </ol>
      {fresh && (
        <button type="button" className="feed-new" onClick={jump}>
          New activity
        </button>
      )}
      <p className="feed-since">{SINCE}</p>
    </div>
  );
}
