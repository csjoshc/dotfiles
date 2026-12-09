// The panel the header's attention tool opens: one row a finding of the repos the filter shows —
// the task it is about (a press opens its drawer), what is wrong, and the fix that puts it right or
// the command to copy when a fix takes a decision. A repo whose tracker cannot be read gets a row
// that names it and says so. A press on a fix posts its verb once while it is out, and a refusal is
// told in the row only, not as a toast; both are the store's, so they outlive the panel. A fix that
// cannot be undone by pressing it again asks first. Findings of one rule fold into one row that
// counts them and opens to theirs. The panel stays open, empty state and all, until the owner closes
// it: it never closes itself or moves focus. Nothing is invented here but that row's name of the
// rule: each finding's words and command are the server's, and the verbs it maps are the only fixes
// run.
import { useState } from "react";
import { Popover } from "@base-ui/react/popover";
import { runAction } from "../actions.js";
import { severalRepos, shortId } from "../state/names.js";
import { RULES, shownRepos } from "../state/selectors.js";
import { closeDialog, findingKey, openDrawer, taskOf } from "../state/store.js";
import { Copy, PathText } from "./Copy.jsx";
import { focusables, pageStops } from "./focus.js";
import { Tip } from "./Tool.jsx";
import "./Attention.css";

// The word a fix button carries, by the verb the finding's command maps to — the same names the
// board's own findings page gives them — and the word it carries while that press is out.
const RUNS = { close: "Finish", reclaim: "Reclaim", release: "Release", resume: "Resume" };
const BUSY = { close: "Finishing…", reclaim: "Reclaiming…", release: "Releasing…", resume: "Resuming…" };
// The fixes a second press cannot put back: a close finishes the task. Reclaim and release only take
// or let go of a claim the sweep already found dead, which a task can be claimed from again.
const IRREVERSIBLE = new Set(["close"]);

// A finding whose bead has a fix even when the server gave no command: a failed reattach is
// continued again from the task, which Resume does. The task's drawer holds the rest.
const RULE_VERBS = { "reattach-failed": "resume" };

// A folded row of up to this many findings starts open; more start closed when none of them has a
// command to press (a fold with one starts open, its fixes at hand).
const OPEN_UP_TO = 3;

// A path in a finding's sentence: names joined by slashes, ending at a name, not at the comma after.
const PATH = /([\w.~-]*\/[\w./~-]*\w)/;

/** A finding's sentence, its paths drawn to fit. */
const What = ({ text }) => (
  <span className="attention-what">
    {text.split(PATH).map((piece, at) => (at % 2 ? <PathText key={at} path={piece} cut="head" copy={false} className="attention-path" /> : piece))}
  </span>
);

/** A row's key: the repo's, the finding's task's and the finding's rule's — two findings can share a task. */
const rowKey = (repo, finding) => findingKey(repo.key, finding);

/** The bead of a finding, from its uid (`<repo key>/<bead>`; "" when the finding is the tracker's). */
const beadOf = (repo, finding) =>
  finding.uid.startsWith(`${repo.key}/`) ? finding.uid.slice(repo.key.length + 1) : finding.uid;

/** What a fix's press is of, as `runAction` takes a task: repo and bead for the server post. */
const fixTask = (repo, finding) => ({ uid: finding.uid || repo.key, repo: repo.key, id: beadOf(repo, finding) });

/** A repo's findings by rule, each rule where its first finding is: [rule, findings] pairs. */
const byRule = (findings) => [
  ...findings
    .reduce((rules, finding) => rules.set(finding.rule, [...(rules.get(finding.rule) ?? []), finding]), new Map())
    .entries(),
];

// A finding's fix verb: the server's, or the one a rule's task press gives when it has no command.
const verbOf = (finding) => finding.verb || RULE_VERBS[finding.rule] || "";
// The word a fix button carries, and what its tip says before a press.
const fixWord = (verb, pending) => (pending ? BUSY[verb] ?? "Working…" : RUNS[verb] ?? verb);
const fixTip = (finding, verb) => finding.command || (verb === "resume" ? "Continues the task again from its drawer." : "");

// A finding with nothing to press is a decision; one with a command or a rule's verb has its fix.
const needsDecision = (finding) => !finding.command && !verbOf(finding);

/**
 * The press that puts a finding right, or the confirm for a fix that cannot be put back: its word
 * while the post is out, and the warning and two presses that gate an irreversible one. Nothing
 * posts before the confirm.
 */
function Fix({ state, repo, finding, task, rowKey: key }) {
  const verb = verbOf(finding);
  const pending = (state.pending[key] ?? []).includes(verb);
  const [confirming, setConfirming] = useState(false);
  const run = () => {
    setConfirming(false);
    runAction(fixTask(repo, finding), verb, { inline: true, key });
  };
  const press = () => {
    if (pending) return;
    if (IRREVERSIBLE.has(verb)) setConfirming(true);
    else run();
  };
  if (!verb) return null;
  if (confirming) {
    return (
      <span className="attention-confirm" role="group" aria-label="Confirm the fix">
        <span className="attention-decision">Finishing closes the task.</span>
        <button type="button" className="av-button attention-fix" onClick={run}>
          Confirm finish
        </button>
        <button type="button" className="av-button" onClick={() => setConfirming(false)}>
          Keep
        </button>
      </span>
    );
  }
  const side = `${task?.short ?? repo.key}-${finding.rule}`;
  return (
    <Tip
      tip={fixTip(finding, verb)}
      popupClassName="tool-tip attention-tip"
      id={`attention-${side}-fix`}
      className="av-button attention-fix"
      // Busy, not disabled: the press is out, the button keeps its focus, and the word says so
      // where a spinner or a grey-out would not.
      aria-busy={pending || undefined}
      onClick={press}
    >
      {fixWord(verb, pending)}
    </Tip>
  );
}

/**
 * One finding's row: its task when it has one, what is wrong, and the press or copy that puts it
 * right. A press runs the finding's verb once while its post is out, and a refusal the server gave
 * for it is told in the row and nowhere else (`inline`); both are the store's.
 */
function Row({ state, repo, finding, task, short, openTask }) {
  const key = rowKey(repo, finding);
  const side = `${task?.short ?? repo.key}-${finding.rule}`;
  const verb = verbOf(finding);
  const said = state.refusals.find((each) => each.uid === key && each.verb === verb)?.said;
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
        <Fix state={state} repo={repo} finding={finding} task={task} rowKey={key} />
        {finding.command ? <Copy id={`attention-${side}-copy`} command={finding.command} /> : null}
        {!finding.command && !verb && <span className="attention-decision">Needs a decision.</span>}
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
              const inside = focusables(event.currentTarget);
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
                      const decides = findings.every(needsDecision);
                      return (
                        <li key={rule} className="attention-fold">
                          {/* Closed only when it is all decisions and many: a fold with a fix
                              to press starts open, so no Reclaim, Finish or Resume hides behind it. */}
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
