// The panel the header's attention tool opens: one row a finding of the repos the filter shows —
// the task it is about (a press opens its drawer), what is wrong, and the fix that puts it right or
// the command to copy when a fix takes a decision. A repo whose tracker cannot be read gets a row
// that names it and says so. A press on a fix posts its verb once while it is out, and a refusal is
// told in the row only, not as a toast; both are the store's, so they outlive the panel. Findings
// of one rule fold into one row that counts them and opens to theirs. Nothing is invented here but
// that row's name of the rule: each finding's words and command are the server's, and the verbs it
// maps are the only fixes run.
import { useEffect, useState } from "react";
import { Popover } from "@base-ui/react/popover";
import { Tooltip } from "@base-ui/react/tooltip";
import { runAction } from "../actions.js";
import { severalRepos, shortId } from "../state/names.js";
import { closeDialog, openDrawer, taskOf } from "../state/store.js";
import { pageStops } from "./Summary.jsx";
import "./Attention.css";

// The repos the repo filter leaves on the board, in the snapshot's order.
export const shownRepos = (state) =>
  state.repos.filter((repo) => !state.filters.repo || repo.key === state.filters.repo);

/** What the tool counts: each finding of a shown repo, and a repo whose tracker cannot be read. */
export const attentionCount = (state) =>
  shownRepos(state).reduce((count, repo) => count + repo.findings.length + (repo.error ? 1 : 0), 0);

// The word a fix button carries, by the verb the finding's command maps to — the same names the
// board's own findings page gives them — and the word it carries while that press is out.
const RUNS = { close: "Finish", reclaim: "Reclaim", release: "Release" };
const BUSY = { close: "Finishing…", reclaim: "Reclaiming…", release: "Releasing…" };

// A copy icon on a 16 by 16 grid, and the check it becomes once the command is in the clipboard.
const COPY = "M5.5 5.5h8v8h-8zM3.5 10.5h-.3A1.2 1.2 0 0 1 2 9.3V3.2A1.2 1.2 0 0 1 3.2 2h6.1a1.2 1.2 0 0 1 1.2 1.2v.3";
const COPIED = "M3.5 8.5l3 3 6-6";

/** How long a copy button keeps its check. */
const COPIED_MS = 1600;

// What a folded row calls the findings of a rule (sweep.py's rules); one not here goes by its name.
const RULES = {
  "missing-ticket": "ticket names no file in the project",
  "stale-claim": "claimed, with no recent update",
  merged: "pull request merged, task not closed",
  landed: "ticket landed, task not closed",
  "closed-pull": "pull request closed unmerged",
  "parent-done": "all children closed, task still open",
};

// A folded row of up to this many findings starts open; more start closed when none of them has a
// command to press (a fold with one starts open, its fixes at hand).
const OPEN_UP_TO = 3;

// A path in a finding's sentence: names joined by slashes, ending at a name, not at the comma after.
const PATH = /([\w.~-]*\/[\w./~-]*\w)/;

/** A path in the panel's narrow room: its start gives way to an ellipsis, its file's name stays, and
   the whole path is in the tip. */
function PathText({ path }) {
  const cut = path.lastIndexOf("/") + 1;
  return (
    <span className="attention-path" title={path}>
      <span className="attention-path-head">{path.slice(0, cut)}</span>
      <span className="attention-path-tail">{path.slice(cut)}</span>
    </span>
  );
}

/** A finding's sentence, its paths drawn to fit. */
const What = ({ text }) => (
  <span className="attention-what">
    {text.split(PATH).map((piece, at) => (at % 2 ? <PathText key={at} path={piece} /> : piece))}
  </span>
);

/** A row's key: the repo's, the finding's task's and the finding's rule's — two findings can share a task. */
const rowKey = (repo, finding) => `${repo.key}|${finding.uid || finding.rule}|${finding.rule}`;

/** The bead of a finding, from its uid (`<repo key>/<bead>`; "" when the finding is the tracker's). */
const beadOf = (repo, finding) =>
  finding.uid.startsWith(`${repo.key}/`) ? finding.uid.slice(repo.key.length + 1) : finding.uid;

/** What a fix's press is of, as `runAction` takes a task: the store keeps the press and its refusal
   under the finding's uid (the repo's key for the tracker's own) and verb, so they outlive the panel. */
const fixTask = (repo, finding) => ({ uid: finding.uid || repo.key, repo: repo.key, id: beadOf(repo, finding) });

/** A repo's findings by rule, each rule where its first finding is: [rule, findings] pairs. */
const byRule = (findings) => [
  ...findings
    .reduce((rules, finding) => rules.set(finding.rule, [...(rules.get(finding.rule) ?? []), finding]), new Map())
    .entries(),
];

/** The button that hands a finding's command to the clipboard: briefly a check and a word once it
   is there, and a word and the command itself to select when the write is denied. */
function Copy({ id, command }) {
  const [copied, setCopied] = useState(false);
  const [said, setSaid] = useState("");
  const denied = said === "Could not copy.";
  return (
    <>
      <button
        type="button"
        id={id}
        className="av-button attention-copy"
        aria-label={`Copy command: ${command}`}
        data-copied={copied || undefined}
        onClick={() => {
          navigator.clipboard?.writeText(command).then(
            () => {
              setCopied(true);
              setSaid("Copied.");
              setTimeout(() => {
                setCopied(false);
                setSaid("");
              }, COPIED_MS);
            },
            () => setSaid("Could not copy."),
          );
        }}
      >
        <svg className="attention-icon" viewBox="0 0 16 16" aria-hidden="true">
          <path d={copied ? COPIED : COPY} />
        </svg>
      </button>
      {said && (
        <span className="attention-copy-said" role="status">
          {denied ? `${said} It stays here to select:` : said}
        </span>
      )}
      {denied && <code className="attention-command">{command}</code>}
    </>
  );
}

/**
 * One finding's row: its task when it has one, what is wrong, and the press or copy that puts it
 * right. A press runs the finding's verb once while its post is out, and a refusal the server gave
 * for it is told in the row and nowhere else (`inline`); both are the store's.
 */
function Row({ state, repo, finding, task, short, openTask }) {
  const { uid } = fixTask(repo, finding);
  const side = `${task?.short ?? repo.key}-${finding.rule}`;
  const pending = (state.pending[uid] ?? []).includes(finding.verb);
  const said = state.refusals.find((each) => each.uid === uid && each.verb === finding.verb)?.said;
  return (
    <li className="attention-row" data-rule={finding.rule}>
      {task && (
        <button
          type="button"
          id={`attention-${side}-task`}
          className="attention-task"
          onClick={() => openTask(task.uid)}
        >
          <code className="attention-id" title={task.id}>
            {short}
          </code>
          <span className="attention-task-title">{task.title}</span>
        </button>
      )}
      <What text={finding.what} />
      <span className="attention-side">
        {finding.verb ? (
          <Tooltip.Root>
            <Tooltip.Trigger
              id={`attention-${side}-fix`}
              className="av-button attention-fix"
              aria-description={finding.command}
              // Busy, not disabled: the press is out, the button keeps its focus, and the word says
              // so where a spinner or a grey-out would not.
              aria-busy={pending || undefined}
              onClick={() => runAction(fixTask(repo, finding), finding.verb, { inline: true })}
            >
              {pending ? BUSY[finding.verb] ?? "Working…" : RUNS[finding.verb] ?? finding.verb}
            </Tooltip.Trigger>
            <Tooltip.Portal>
              <Tooltip.Positioner sideOffset={6}>
                <Tooltip.Popup className="tool-tip attention-tip">{finding.command}</Tooltip.Popup>
              </Tooltip.Positioner>
            </Tooltip.Portal>
          </Tooltip.Root>
        ) : null}
        {finding.command ? <Copy id={`attention-${side}-copy`} command={finding.command} /> : null}
        {!finding.command && <span className="attention-decision">Needs a decision.</span>}
      </span>
      {said ? (
        <span className="attention-refusal" role="alert">
          {said}
        </span>
      ) : null}
    </li>
  );
}

export function Attention({ state, dispatch }) {
  const close = () => dispatch(closeDialog());
  const openTask = (uid) => dispatch(openDrawer(uid));

  // The panel is of the findings: when the last one leaves (a fix taken, a filter hiding what is
  // left) it closes itself, and focus goes back to the page where the open panel cannot hold it —
  // the header's next tool, since the opener itself unmounts with the last finding. Two frames:
  // the popover's own focus work runs on the first.
  useEffect(() => {
    if (attentionCount(state) !== 0) return;
    dispatch(closeDialog());
    requestAnimationFrame(() =>
      requestAnimationFrame(() => document.getElementById("header-new-task")?.focus()),
    );
  }, [state, dispatch]);

  // One finding's row, in its repo.
  const row = (repo) => (finding) => {
    const task = finding.uid ? taskOf(state, finding.uid) : null;
    return (
      <Row
        key={rowKey(repo, finding)}
        repo={repo}
        finding={finding}
        task={task}
        short={task && shortId(task, severalRepos(state))}
        state={state}
        openTask={openTask}
      />
    );
  };

  // A repo whose tracker cannot be read first: nothing else of it can be trusted until it is. The
  // rest keep the board's order (the sort is stable).
  const repos = shownRepos(state)
    .filter((repo) => repo.error || repo.findings.length > 0)
    .sort((a, b) => Number(Boolean(b.error)) - Number(Boolean(a.error)));
  return (
    <Popover.Root
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <Popover.Portal>
        {/* The tool is a plain button, no Popover.Trigger to anchor on; the element is. */}
        <Popover.Positioner
          side="bottom"
          align="end"
          sideOffset={6}
          collisionPadding={8}
          anchor={() => document.getElementById("header-attention")}
        >
          <Popover.Popup
            id="attention-panel"
            className="attention"
            role="dialog"
            aria-label="Needs attention"
            onKeyDown={(event) => {
              if (event.key !== "Tab") return;
              // The popup sits in a portal at the body's end, so a plain Tab from its last button
              // lands on the focus guard — an invisible stop — and from there leaves the page's
              // order. Forward leaves the way Escape does: the panel closes and focus goes on to
              // the header's next control; back returns to the tool, the panel keeping its place.
              const inside = [
                ...event.currentTarget.querySelectorAll("button, a[href], summary, [tabindex]"),
              ].filter((el) => el.tabIndex >= 0 && !el.disabled && el.checkVisibility());
              const anchor = document.getElementById("header-attention");
              if (event.shiftKey) {
                if (document.activeElement === inside[0] && anchor) {
                  event.preventDefault();
                  anchor.focus();
                }
                return;
              }
              if (document.activeElement !== inside[inside.length - 1]) return;
              event.preventDefault();
              close();
              const stops = pageStops();
              stops[stops.indexOf(anchor) + 1]?.focus();
            }}
          >
            <div className="attention-head">
              <Popover.Title render={<h2 className="attention-title" />}>Needs attention</Popover.Title>
              <Popover.Close className="attention-close" aria-label="Close the attention panel">
                ×
              </Popover.Close>
            </div>
            {repos.length === 0 && <p className="attention-empty">The trackers report nothing to fix.</p>}
            {repos.map((repo) => (
              <section className="attention-repo" key={repo.key}>
                <h3 className="attention-name">{repo.name}</h3>
                <ul className="attention-list">
                  {repo.error ? (
                    <li className="attention-row" data-rule="error">
                      <span className="attention-what">{repo.error}</span>
                    </li>
                  ) : (
                    byRule(repo.findings).map(([rule, findings]) => {
                      const rows = findings.map(row(repo));
                      if (findings.length < 2) return rows;
                      const decides = findings.every((finding) => !finding.command);
                      return (
                        <li key={rule} className="attention-fold">
                          {/* Closed only when it is all decisions and many: a fold with a command
                              to press starts open, so no Reclaim or Finish hides behind it. */}
                          <details
                            className="attention-group"
                            data-rule={rule}
                            data-decides={decides ? "" : undefined}
                            open={!decides || findings.length <= OPEN_UP_TO}
                          >
                            <summary className="attention-summary">
                              {`${findings.length} tasks: ${RULES[rule] ?? rule}`}
                              {decides && " — Needs a decision"}
                            </summary>
                            <ul className="attention-list">{rows}</ul>
                          </details>
                        </li>
                      );
                    })
                  )}
                </ul>
              </section>
            ))}
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}
