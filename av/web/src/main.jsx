import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";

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
  }
  return [view, change];
}

function Board() {
  const [board, setBoard] = useState(null);
  const [error, setError] = useState("");
  const [view, change] = useView();
  useEffect(() => {
    read("board.json").then(setBoard).catch(e => setError(e.message));
  }, []);
  if (error) return <p role="alert">{error}</p>;
  if (!board) return <p>Loading tasks…</p>;
  const names = new Map(board.repos.map(repo => [repo.key, repo.name]));
  const repo = names.has(view.get("repo")) ? view.get("repo") : "";
  const grouped = view.get("group") === "epic";
  const visible = board.tasks.filter(task => !repo || task.repo === repo);
  const groups = Map.groupBy(visible, task => grouped ? task.epic : "");
  return <><h1>Joined board</h1>
    <label>Repository <select value={repo} onChange={e => change("repo", e.target.value)}>
      <option value="">All repositories</option>
      {board.repos.map(r => <option key={r.key} value={r.key}>{r.name}</option>)}
    </select></label>
    <label><input type="checkbox" checked={grouped} onChange={e => change("group", e.target.checked ? "epic" : "")}/>Group by epic</label>
    {board.repos.filter(r => !r.available).map(r => <p key={r.key}>{r.name}: tracker unavailable</p>)}
    {Array.from(groups, ([epic, tasks]) => <section key={epic}>
      {grouped && <h2>{epic || "No epic"}</h2>}
      <ul>{tasks.map(task => <li key={task.repo + "/" + task.id}>{names.get(task.repo)} · {task.title}</li>)}</ul>
    </section>)}
    {!visible.length && <p>No tasks</p>}
  </>;
}

createRoot(document.getElementById("board-root")).render(<Board />);
