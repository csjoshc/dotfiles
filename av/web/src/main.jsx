import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";

async function read(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`Could not load board data (HTTP ${response.status})`);
  return response.json();
}

function Board() {
  const [board, setBoard] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    read("board.json").then(setBoard).catch(e => setError(e.message));
  }, []);
  if (error) return <p role="alert">{error}</p>;
  if (!board) return <p>Loading tasks…</p>;
  const names = new Map(board.repos.map(repo => [repo.key, repo.name]));
  return <><h1>Joined board</h1>
    {board.repos.filter(repo => !repo.available).map(repo => <p key={repo.key}>{repo.name}: tracker unavailable</p>)}
    {board.tasks.length ? <ul>{board.tasks.map(task =>
      <li key={task.repo + "/" + task.id}>{names.get(task.repo)} · {task.title}</li>)}</ul> : <p>No tasks</p>}
  </>;
}

createRoot(document.getElementById("board-root")).render(<Board />);
