import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { mergeOf, passkeyWindow } from "../../client/capture.js";

async function read(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`Could not load board data (HTTP ${response.status})`);
  return response.json();
}

function useView() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const sync = () => setHash(location.hash);
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  const view = new URLSearchParams(hash.slice(1));
  function change(key, value) {
    const next = new URLSearchParams(location.hash.slice(1));
    if (value) next.set(key, value);
    else next.delete(key);
    location.hash = next.toString();
    setHash(location.hash);
  }
  return [view, change];
}

function Drawer({uid, close, request, actions}) {
  const [result, setResult] = useState(null);
  const [message, setMessage] = useState("");
  const [notice, setNotice] = useState("");
  const [changesUrl, setChangesUrl] = useState("");
  const [confirmStop, setConfirmStop] = useState(false);
  const [cancelPlan, setCancelPlan] = useState(null);
  const [mergePlan, setMergePlan] = useState(null);
  const [mergeReady, setMergeReady] = useState(false);
  const [attachCommand, setAttachCommand] = useState("");
  const [startPlan, setStartPlan] = useState(null);
  const [harness, setHarness] = useState("");
  const [sending, setSending] = useState(false);
  const dialog = React.useRef(null);
  useEffect(() => {
    dialog.current.showModal();
    const slash = uid.indexOf("/");
    const params = new URLSearchParams({repo: uid.slice(0, slash), bead: uid.slice(slash + 1)});
    let active = true;
    read("task.json?" + params).then(task => active && setResult(task))
      .catch(() => active && setResult({title: "Task unavailable"}));
    return () => { active = false; };
  }, [uid]);
  useEffect(() => {
    setMergeReady(false);
    if (!mergePlan) return undefined;
    const timer = setTimeout(() => setMergeReady(true), 1000);
    return () => clearTimeout(timer);
  }, [mergePlan]);
  async function reply(event) {
    event.preventDefault();
    setSending(true);
    try {
      const slash = uid.indexOf("/");
      const response = await fetch("reply", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({repo: uid.slice(0, slash), bead: uid.slice(slash + 1), text: message})});
      const answer = response.ok ? await response.json() : {done: false, said: await response.text()};
      setNotice(answer.said);
      if (answer.done) setMessage("");
    } catch (error) { setNotice(error.message); }
    finally { setSending(false); }
  }
  async function permission(verb) {
    setSending(true);
    try {
      const slash = uid.indexOf("/");
      const response = await fetch("permission", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({repo: uid.slice(0, slash), bead: uid.slice(slash + 1), request: request.id, verb})});
      const answer = response.ok ? await response.json() : {said: await response.text()};
      setNotice(answer.said);
    } catch (error) { setNotice(error.message); }
    finally { setSending(false); }
  }
  async function changes() {
    setSending(true);
    try {
      const slash = uid.indexOf("/");
      const response = await fetch("changes", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({repo: uid.slice(0, slash), bead: uid.slice(slash + 1)})});
      const answer = response.ok ? await response.json() : {said: await response.text()};
      setNotice(answer.said);
      setChangesUrl(answer.done && answer.url ? answer.url : "");
    } catch (error) { setNotice(error.message); }
    finally { setSending(false); }
  }
  async function stop() {
    setSending(true);
    try {
      const slash = uid.indexOf("/");
      const response = await fetch("stop", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({repo: uid.slice(0, slash), bead: uid.slice(slash + 1)})});
      const answer = response.ok ? await response.json() : {said: await response.text()};
      setNotice(answer.said);
      setConfirmStop(false);
    } catch (error) { setNotice(error.message); }
    finally { setSending(false); }
  }
  async function startRequest(route, extra = {}) {
    setSending(true);
    try {
      const slash = uid.indexOf("/");
      const response = await fetch(route, {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({repo: uid.slice(0, slash), bead: uid.slice(slash + 1), ...extra})});
      if (!response.ok) { setNotice(await response.text()); return; }
      const answer = await response.json();
      if (route === "start-plan") { setStartPlan(answer); setHarness(answer.chosen); }
      else { setNotice(answer.said); if (answer.done) setStartPlan(null); }
    } catch (error) { setNotice(error.message); }
    finally { setSending(false); }
  }
  async function continueTask(verb) {
    setSending(true);
    try {
      const slash = uid.indexOf("/");
      const response = await fetch("continue", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({repo: uid.slice(0, slash), bead: uid.slice(slash + 1), verb})});
      const answer = response.ok ? await response.json() : {said: await response.text()};
      setNotice(answer.said);
    } catch (error) { setNotice(error.message); }
    finally { setSending(false); }
  }
  async function handoff() {
    setSending(true);
    try {
      const slash = uid.indexOf("/");
      const response = await fetch("terminal", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({repo: uid.slice(0, slash), bead: uid.slice(slash + 1)})});
      const answer = response.ok ? await response.json() : {said: await response.text()};
      if (answer.done) { setAttachCommand(answer.said); setNotice("Paste this command in a terminal to continue."); }
      else setNotice(answer.said);
    } catch (error) { setNotice(error.message); }
    finally { setSending(false); }
  }
  async function cancellation(confirm = false) {
    setSending(true);
    try {
      const slash = uid.indexOf("/");
      const response = await fetch(confirm ? "cancel" : "cancel-plan", {method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({repo: uid.slice(0, slash), bead: uid.slice(slash + 1), plan: cancelPlan})});
      if (!response.ok) { setNotice(await response.text()); setCancelPlan(null); return; }
      const answer = await response.json();
      if (confirm) { setNotice(answer.said); setCancelPlan(null); }
      else setCancelPlan(answer);
    } catch (error) { setNotice(error.message); }
    finally { setSending(false); }
  }
  async function requestReview() {
    setSending(true);
    try {
      const slash = uid.indexOf("/");
      const response = await fetch("review", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({repo: uid.slice(0, slash), bead: uid.slice(slash + 1)})});
      const answer = response.ok ? await response.json() : {said: await response.text()};
      setNotice(answer.said);
    } catch (error) { setNotice(error.message); }
    finally { setSending(false); }
  }
  async function mergeRequest(route, extra = {}) {
    setSending(true);
    try {
      const slash = uid.indexOf("/");
      const bead = uid.slice(slash + 1);
      const response = await fetch(route, {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({repo: uid.slice(0, slash), bead, ...extra})});
      if (!response.ok) { setNotice(await response.text()); setMergePlan(null); return; }
      const answer = await response.json();
      if (route === "pull") {
        const plan = mergeOf(bead, answer);
        if (!plan) { setNotice("Unable to read the pull request."); return; }
        setMergePlan(plan);
      } else { setNotice(answer.said); setMergePlan(null); }
    } catch (error) { setNotice(error.message); }
    finally { setSending(false); }
  }
  function passkey(route, ticket) {
    window.open(passkeyWindow(location.port, ticket), "av-passkey", "popup,width=440,height=320,noopener");
    if (route === "merge") mergeRequest(route, {number: mergePlan.pull.number, ticket});
    else mergeRequest(route, {ticket});
  }
  const selectedHarness = startPlan?.harnesses.find(row => row.name === harness);
  return <dialog ref={dialog} aria-labelledby="task-title" onCancel={e => { e.preventDefault(); close(); }}>
    <h2 id="task-title">{result?.title || "Loading task…"}</h2>
    <p>{result?.description}</p><p>{result?.status}</p>
    {request && <section><p>Pending request: {request.title}</p><pre>{request.shown}</pre>
      {actions.includes("allow") && request.allow && <button disabled={sending} onClick={() => permission("allow")}>Allow</button>}
      {actions.includes("deny") && request.deny && <button disabled={sending} onClick={() => permission("deny")}>Deny</button>}
    </section>}
    {(actions.includes("start") || actions.includes("trust_start")) && <button data-action="start" disabled={sending} onClick={() => startRequest("start-plan")}>Start task</button>}
    {startPlan && (actions.includes("start") || actions.includes("trust_start")) && <section aria-label="Start task options">
      <label>Harness <select value={harness} onChange={e => setHarness(e.target.value)}>
        {startPlan.harnesses.map(row => <option key={row.name} value={row.name}>{row.name}</option>)}
      </select></label>
      {selectedHarness?.available && <p>{selectedHarness.available}</p>}
      {startPlan.trust[harness] && <p>Trust folder {startPlan.trust[harness]} for this harness.</p>}
      <button data-start-confirm disabled={sending || !selectedHarness || !!selectedHarness.available}
        onClick={() => startRequest("start", {harness, folder: startPlan.trust[harness] || null})}>Confirm start</button>
      <button onClick={() => setStartPlan(null)}>Cancel start</button>
    </section>}
    {actions.includes("terminal") && <button disabled={sending} onClick={handoff}>Hand off to terminal</button>}
    {attachCommand && <label>Attach command <textarea readOnly value={attachCommand}/></label>}
    {actions.includes("resume") && <button data-action="resume" disabled={sending} onClick={() => continueTask("resume")}>Resume agent</button>}
    {actions.includes("try_again") && <button disabled={sending} onClick={() => continueTask("try_again")}>Retry agent</button>}
    {actions.includes("reopen") && <button disabled={sending} onClick={() => continueTask("reopen")}>Reopen task</button>}
    {actions.includes("cancel") && <button disabled={sending} onClick={() => cancellation()}>Cancel task</button>}
    {cancelPlan && actions.includes("cancel") && <section aria-label="Cancellation effects">
      <p>{cancelPlan.agent ? "The running agent will be stopped." : "No running agent"}</p>
      {cancelPlan.children?.length > 0 && <><p>Live plan tickets will be cancelled:</p><ul>
        {cancelPlan.children.map(child => <li key={child.id}>{child.id}: {child.title}</li>)}
      </ul></>}
      {cancelPlan.pull && <p>Pull request #{cancelPlan.pull.number} will be closed.</p>}
      {cancelPlan.worktree && <p>Worktree: {cancelPlan.worktree}</p>}
      {cancelPlan.kept.length > 0 && <><p>Uncommitted files will be kept:</p><ul>
        {cancelPlan.kept.map(file => <li key={file}>{file}</li>)}
      </ul></>}
      {cancelPlan.branch && <p>Branch {cancelPlan.branch} will be kept.</p>}
      <button disabled={sending} onClick={() => cancellation(true)}>Confirm cancellation</button>
      <button onClick={() => setCancelPlan(null)}>Keep task</button>
    </section>}
    {actions.includes("stop") && <button disabled={sending} onClick={() => setConfirmStop(true)}>Stop agent</button>}
    {confirmStop && actions.includes("stop") && <div><p>Stop this task’s agent?</p><button disabled={sending} onClick={stop}>Confirm stop</button>
      <button onClick={() => setConfirmStop(false)}>Keep running</button></div>}
    {actions.includes("merge") && <button disabled={sending} onClick={() => mergeRequest("pull")}>Merge pull request</button>}
    {mergePlan && actions.includes("merge") && <section aria-label="Merge preview">
      <p>{mergePlan.pull.repo} #{mergePlan.pull.number}: {mergePlan.pull.title}</p>
      <p>Target: {mergePlan.pull.base} ({mergePlan.pull.state})</p>
      {!mergePlan.passkey || mergePlan.passkey.ready ? <p>{mergePlan.passkey?.ready || "Passkey unavailable"}</p> :
        mergePlan.passkey.registered ?
          <button data-merge-confirm disabled={sending || !mergeReady} onClick={() => passkey("merge", mergePlan.passkey.ticket)}>Confirm merge</button> :
          <button disabled={sending || !mergeReady} onClick={() => passkey("register", mergePlan.passkey.register)}>Register passkey</button>}
      <button disabled={sending} onClick={() => setMergePlan(null)}>Close merge preview</button>
    </section>}
    {actions.includes("review") && <button disabled={sending} onClick={requestReview}>Request review</button>}
    {actions.includes("diff") && <button disabled={sending} onClick={changes}>View changes</button>}
    {changesUrl && <a href={changesUrl} target="_blank" rel="noopener noreferrer">Open changes</a>}
    {actions.includes("reply") && <form onSubmit={reply}><label>Reply <textarea required value={message} onChange={e => setMessage(e.target.value)}/></label>
      <button disabled={sending} type="submit">Send reply</button></form>}
    <p role="status">{notice}</p>
    <button autoFocus onClick={close}>Close</button>
  </dialog>;
}

function Board() {
  const [board, setBoard] = useState(null);
  const [error, setError] = useState("");
  const [createNotice, setCreateNotice] = useState("");
  const [creating, setCreating] = useState(false);
  const [createPlan, setCreatePlan] = useState(null);
  const [createHarness, setCreateHarness] = useState("");
  const [view, change] = useView();
  useEffect(() => {
    let generation = 0;
    const refresh = () => {
      const current = ++generation;
      read("board.json").then(snapshot => {
        if (current === generation) { setBoard(snapshot); setError(""); }
      }).catch(e => current === generation && setError(e.message));
    };
    const events = new EventSource("events");
    events.addEventListener("open", refresh);
    events.addEventListener("reload", refresh);
    refresh();
    return () => { generation++; events.close(); };
  }, []);
  const selectedRepo = view.get("repo");
  useEffect(() => {
    let active = true;
    setCreatePlan(null);
    if (selectedRepo) fetch("create-plan", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({repo: selectedRepo})}).then(async response => {
        if (!response.ok) throw new Error(await response.text());
        return response.json();
      }).then(plan => { if (active) { setCreatePlan(plan); setCreateHarness(plan.default); } })
      .catch(error => { if (active) setCreateNotice(error.message); });
    return () => { active = false; };
  }, [selectedRepo]);
  if (error) return <p role="alert">{error}</p>;
  if (!board) return <p>Loading tasks…</p>;
  const names = new Map(board.repos.map(repo => [repo.key, repo.name]));
  const repo = names.has(view.get("repo")) ? view.get("repo") : "";
  const grouped = view.get("group") === "epic";
  const scoped = board.tasks.filter(task => !repo || task.repo === repo);
  const pending = scoped.filter(task => task.pending);
  const attention = view.get("state") === "needs_you";
  const visible = attention ? pending : scoped;
  const uid = view.get("task");
  const selected = uid && board.tasks.find(task => task.repo + "/" + task.id === uid);
  function close() {
    change("task", "");
    requestAnimationFrame(() => document.getElementById("task-" + uid)?.focus());
  }
  const groups = Map.groupBy(visible, task => grouped ? task.epic : "");
  async function createTask(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    setCreating(true);
    try {
      const response = await fetch("create", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({repo, title: fields.get("title"), details: fields.get("details"), harness: createHarness})});
      const answer = response.ok ? await response.json() : {done: false, said: await response.text()};
      setCreateNotice(answer.said);
      if (answer.done) form.reset();
    } catch (error) { setCreateNotice(error.message); }
    finally { setCreating(false); }
  }
  return <><h1>Joined board</h1>
    <label>Repository <select value={repo} onChange={e => change("repo", e.target.value)}>
      <option value="">All repositories</option>
      {board.repos.map(r => <option key={r.key} value={r.key}>{r.name}</option>)}
    </select></label>
    {repo && <form onSubmit={createTask}>
      <label>Title <input name="title" required/></label>
      <label>Details <textarea name="details"/></label>
      {createPlan && <label>Harness <select name="harness" value={createHarness} onChange={e => setCreateHarness(e.target.value)}>
        {createPlan.harnesses.map(row => <option key={row.name} value={row.name} disabled={!!row.available}>
          {row.name}{row.available ? ` — ${row.available}` : ""}</option>)}
      </select></label>}
      <button type="submit" disabled={creating || !createPlan || !createPlan.harnesses.some(row => row.name === createHarness && !row.available)}>Create task</button>
      <p role="status">{createNotice}</p>
    </form>}
    <label><input type="checkbox" checked={grouped} onChange={e => change("group", e.target.checked ? "epic" : "")}/>Group by epic</label>
    <button aria-pressed={attention} onClick={() => change("state", attention ? "" : "needs_you")}>Needs attention</button>
    <span role="status">{pending.length} pending {pending.length === 1 ? "request" : "requests"}</span>
    {board.repos.filter(r => !r.available).map(r => <p key={r.key}>{r.name}: tracker unavailable</p>)}
    {Array.from(groups, ([epic, tasks]) => <section key={epic}>
      {grouped && <h2>{epic || "No epic"}</h2>}
      <ul>{tasks.map(task => <li key={task.repo + "/" + task.id}><button id={"task-" + task.repo + "/" + task.id} onClick={() => change("task", task.repo + "/" + task.id)}>{names.get(task.repo)} · {task.title}</button></li>)}</ul>
    </section>)}
    {uid && <Drawer key={uid} uid={uid} close={close} request={selected?.pending} actions={selected?.actions || []}/>}
    {!visible.length && <p>No tasks</p>}
  </>;
}

createRoot(document.getElementById("board-root")).render(<Board />);
