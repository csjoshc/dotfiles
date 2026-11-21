// What the task's agent did. A stub: each entry's text, those task.json answered and then those
// heard since, an entry once.

export function ActivityFeed({ state, task }) {
  // An entry's id is the agent client's: one heard again takes the place of the one it updates.
  const entries = new Map(
    [...(state.detail?.activity ?? []), ...(state.activity[task.uid] ?? [])].map((entry) => [entry.id, entry]),
  );
  return (
    <ol>
      {[...entries.values()].map((entry) => (
        <li key={entry.id}>{entry.who === "reviewer" ? "Reviewer: " : ""}{entry.text}</li>
      ))}
    </ol>
  );
}
