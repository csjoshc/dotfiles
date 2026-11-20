// The Graph view. A stub: one node for each task the filter leaves, in board order.

export function GraphView({ tasks }) {
  return tasks.map((task) => (
    <div key={task.uid} id={`node-${task.short}`}>
      {task.title}
    </div>
  ));
}
