// The List view. A stub: one row for each task the filter leaves, in board order.

export function ListView({ tasks }) {
  return tasks.map((task) => (
    <div key={task.uid} id={`row-${task.short}`}>
      {task.title}
    </div>
  ));
}
